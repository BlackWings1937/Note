"""串行任务队列调度：执行 → 完成/失败/限流 → 定时探针 → 额度恢复后续跑。

调度规则（与需求确认一致）：
- 串行执行，一次只跑一个任务；
- 限流中断后保留 session_id，等待探针确认额度恢复后 --resume 续跑；
- 进程正常结束但未输出 TASK_COMPLETE：催促一次（resume 续作），再不行则失败；
- 失败/超轮数：标记失败并跳过，继续下一个任务；
- 所有原始输出行追加写入 logs/<task_id>.log，便于事后核对限流报错的真实文本。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from tasks import (
    Task, TaskStore,
    STATUS_PENDING, STATUS_RUNNING, STATUS_BLOCKED, STATUS_DONE, STATUS_FAILED,
)
from claude_runner import (
    ClaudeRunner,
    OUTCOME_DONE, OUTCOME_INCOMPLETE, OUTCOME_QUOTA,
    OUTCOME_MAX_TURNS, OUTCOME_FAILED, OUTCOME_STOPPED,
)

PROBE_INTERVAL_S = 10 * 60   # 限流后探针间隔（秒）
MAX_NUDGES = 1               # 未输出完成标记时的最大催促次数
MAX_RETRIES_WARN = 5         # 被额度中断达到该次数后开始告警（每 5 次告警一次）

PROMPT_TEMPLATE = """{prompt}

---
执行要求（必须遵守）：
1. 本任务可能因 API 额度限制被随时中断。你必须在文件 "{progress_file}" 中持续维护进度记录：已完成的内容、关键决策、未完成的事项和下一步计划。每完成一个子步骤立即更新该文件，保证中断后仅凭该文件就能无缝续作。
2. 将任务拆分成小步骤，逐个完成并验证。
3. 任务全部完成后，最后一次更新进度文件（标记全部完成），并在输出的最后一行单独输出：TASK_COMPLETE
4. 除非任务确实已全部完成，否则不要输出 TASK_COMPLETE。"""

RESUME_TEMPLATE = """此任务之前因 API 额度限制而中断。请先阅读进度文件 "{progress_file}" 了解已完成的进度，然后继续完成剩余工作。

原始任务描述：
{prompt}

---
执行要求（必须遵守）：
1. 继续在 "{progress_file}" 中维护进度记录。
2. 任务全部完成后，最后一次更新进度文件，并在输出的最后一行单独输出：TASK_COMPLETE
3. 除非任务确实已全部完成，否则不要输出 TASK_COMPLETE。"""

NUDGE_TEMPLATE = """任务似乎尚未完成（未收到 TASK_COMPLETE 标记）。请检查进度文件 "{progress_file}"，继续完成剩余工作；如果确实已全部完成，请更新进度文件并在最后一行单独输出 TASK_COMPLETE。"""

PROBE_PROMPT = "Reply with exactly: OK"


class QueueController(QObject):
    log = Signal(str)
    tasks_changed = Signal()
    state_changed = Signal(str)   # 状态栏文本

    def __init__(self, store: TaskStore, log_dir, parent=None):
        super().__init__(parent)
        self.store = store
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

        self.runner = ClaudeRunner(self)
        self.runner.log_line.connect(self._on_task_log)
        self.runner.raw_line.connect(self._on_raw_line)
        self.runner.session_found.connect(self._on_session)
        self.runner.finished.connect(self._on_runner_finished)

        self.probe_runner = ClaudeRunner(self)
        self.probe_runner.finished.connect(self._on_probe_finished)

        self.probe_timer = QTimer(self)
        self.probe_timer.setSingleShot(True)
        self.probe_timer.timeout.connect(self._run_probe)

        self.active = False
        self.current: Optional[Task] = None
        self.probe_interval_s = PROBE_INTERVAL_S
        self._log_file = None

    # ------------------------------------------------------------------
    # 对外操作
    # ------------------------------------------------------------------
    def start(self):
        if self.active:
            return
        self.active = True
        self._emit_log("队列启动")
        self._run_next()

    def stop(self):
        if not self.active:
            return
        self.active = False
        self.probe_timer.stop()
        if self.probe_runner.is_running():
            self.probe_runner.stop()
        if self.runner.is_running():
            self.runner.stop()
        if self.current and self.current.status in (STATUS_RUNNING, STATUS_BLOCKED):
            # 保留 session_id，下次启动可续跑
            self.current.status = STATUS_PENDING
            self.current.touch()
            self.store.save()
        self.current = None
        self._close_log()
        self._emit_log("队列已停止")
        self.state_changed.emit("已停止")
        self.tasks_changed.emit()

    # ------------------------------------------------------------------
    # 调度主流程
    # ------------------------------------------------------------------
    def _run_next(self):
        if not self.active:
            return
        task = self.store.next_pending()
        if not task:
            self.active = False
            self.current = None
            self._emit_log("没有待执行任务，队列结束")
            self.state_changed.emit("队列结束")
            self.tasks_changed.emit()
            return
        self._start_task(task)

    def _start_task(self, task: Task):
        self.current = task
        task.status = STATUS_RUNNING
        task.touch()
        self.store.save()
        self.tasks_changed.emit()

        resume = bool(task.session_id)
        template = RESUME_TEMPLATE if resume else PROMPT_TEMPLATE
        prompt = template.format(prompt=task.prompt, progress_file=task.progress_file)
        self._open_log(task)
        self._emit_log(f"===== 开始任务 [{task.title}]（{'续跑' if resume else '首次执行'}） =====")
        self.state_changed.emit(f"执行中：{task.title}")
        self.runner.start(self._build_args(task, resume), task.workdir,
                          stdin_data=prompt)

    def _build_args(self, task: Task, resume: bool) -> list:
        # 提示词走 stdin（见 ClaudeRunner.start 的说明），这里只放标志参数
        args = [
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--dangerously-skip-permissions",
            "--max-turns", str(task.max_turns),
        ]
        if resume and task.session_id:
            args += ["--resume", task.session_id]
        return args

    def _nudge(self):
        """正常结束但未输出完成标记：通过 resume 催促一次。"""
        task = self.current
        task.nudges += 1
        task.touch()
        self.store.save()
        prompt = NUDGE_TEMPLATE.format(progress_file=task.progress_file)
        self._emit_log(f"任务未输出完成标记，催促续作（第 {task.nudges} 次）")
        self.runner.start(self._build_args(task, resume=True), task.workdir,
                          stdin_data=prompt)

    def _on_runner_finished(self, res: dict):
        task = self.current
        self._close_log()
        if task is None:
            return
        if res.get("session_id"):
            task.session_id = res["session_id"]

        outcome = res["outcome"]
        if outcome == OUTCOME_DONE:
            task.status = STATUS_DONE
            task.last_error = ""
            task.touch()
            self.store.save()
            self._emit_log(f"===== 任务完成 [{task.title}] =====")
            self.current = None
            self.tasks_changed.emit()
            self._run_next()
        elif outcome == OUTCOME_INCOMPLETE and task.nudges < MAX_NUDGES:
            self._nudge()
        elif outcome == OUTCOME_QUOTA:
            task.status = STATUS_BLOCKED
            task.retries += 1
            if task.retries >= MAX_RETRIES_WARN and task.retries % 5 == 0:
                self._emit_log(
                    f"警告：任务 [{task.title}] 已被额度中断 {task.retries} 次，"
                    f"若反复如此请人工检查任务是否有问题")
            task.touch()
            self.store.save()
            self.tasks_changed.emit()
            self._emit_log(f"任务 [{task.title}] 因额度耗尽暂停，等待重置（已保存会话，可续跑）")
            self._schedule_probe()
        elif outcome == OUTCOME_STOPPED:
            # stop() 已处理状态回滚
            pass
        else:  # INCOMPLETE(催促次数用尽) / MAX_TURNS / FAILED
            reason = {
                OUTCOME_INCOMPLETE: "未输出完成标记",
                OUTCOME_MAX_TURNS: "达到最大轮数上限",
            }.get(outcome, f"执行失败（退出码 {res['exit_code']}）")
            task.status = STATUS_FAILED
            task.last_error = reason
            task.touch()
            self.store.save()
            self._emit_log(f"===== 任务失败 [{task.title}]：{reason}，跳过 =====")
            self.current = None
            self.tasks_changed.emit()
            self._run_next()

    # ------------------------------------------------------------------
    # 额度探针
    # ------------------------------------------------------------------
    def _schedule_probe(self):
        self.probe_timer.start(self.probe_interval_s * 1000)
        eta = time.strftime("%H:%M:%S", time.localtime(time.time() + self.probe_interval_s))
        self.state_changed.emit(f"等待额度重置，{eta} 探针检测")

    def _run_probe(self):
        if not self.active or not self.current or self.current.status != STATUS_BLOCKED:
            return
        self._emit_log("探针检测额度是否恢复...")
        self.state_changed.emit("探针检测中...")
        # 探针同样走 stream-json，以“干净的 success 结果”作为恢复判据，
        # 而不是碰运气地依赖退出码
        self.probe_runner.start(
            ["-p", "--output-format", "stream-json", "--max-turns", "1"],
            self.current.workdir,
            stdin_data=PROBE_PROMPT,
        )

    def _on_probe_finished(self, res: dict):
        if not self.active or not self.current:
            return
        # 探针提示词不含 TASK_COMPLETE 标记，干净的 success 会判为 DONE 或 INCOMPLETE；
        # 额度未恢复时探针会命中 OUTCOME_QUOTA / 结构化错误 / 非零退出码
        recovered = res["outcome"] in (OUTCOME_DONE, OUTCOME_INCOMPLETE)
        if recovered:
            task = self.current
            self._emit_log("额度已恢复，继续执行任务")
            # P3：额度中断不应消耗催促预算；恢复续跑时重置
            task.nudges = 0
            task.touch()
            self.store.save()
            # P4：直接续跑被阻塞的任务本身，而不是“队列中第一个 pending”
            self._start_task(task)
        else:
            self._emit_log("额度尚未恢复，继续等待")
            self._schedule_probe()

    # ------------------------------------------------------------------
    # 日志
    # ------------------------------------------------------------------
    def _on_session(self, session_id: str):
        if self.current:
            self.current.session_id = session_id
            self.current.touch()
            self.store.save()

    def _on_task_log(self, line: str):
        self._write_log(line)
        self.log.emit(line)

    def _on_raw_line(self, line: str):
        # 原始 stream-json 行只进日志文件，便于核对限流报错的真实文本。
        # 纯 thinking 的 assistant 行体积巨大（几千字符 signature）且与诊断无关，跳过。
        try:
            ev = json.loads(line)
            if ev.get("type") == "assistant":
                content = ev.get("message", {}).get("content", [])
                if content and all(b.get("type") == "thinking" for b in content):
                    return
        except json.JSONDecodeError:
            pass
        self._write_log(line)

    def _emit_log(self, msg: str):
        stamped = f"[{time.strftime('%H:%M:%S')}] {msg}"
        self._write_log(stamped)
        self.log.emit(stamped)

    def _open_log(self, task: Task):
        self._close_log()
        path = self.log_dir / f"{task.id}.log"
        self._log_file = open(path, "a", encoding="utf-8")

    def _write_log(self, line: str):
        if self._log_file:
            try:
                self._log_file.write(line + "\n")
                self._log_file.flush()
            except OSError:
                pass

    def _close_log(self):
        if self._log_file:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None
