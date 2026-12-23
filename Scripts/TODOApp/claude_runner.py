"""Claude Code 子进程执行器：启动 claude -p，解析 stream-json 事件流，识别限流。

用法：
    runner = ClaudeRunner()
    runner.start(args, workdir)   # args 为 claude 命令行参数
    runner.stop()

通过信号输出：log_line（可读日志）、raw_line（原始行，用于写日志文件）、
session_found（拿到会话 id）、finished（结局 dict）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal

# 从父进程（本程序若是在 Claude Code 会话内启动）继承的环境变量会导致
# 子进程 claude 拒绝启动（"nested session" 检查），需要在子进程环境中剔除
_STRIP_ENV_VARS = [
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_PID",
    "CLAUDE_CODE_ENABLE_SDK_FILE_CHECKPOINTING",
]


def _find_git_bash() -> Optional[str]:
    """Windows 下定位 git-bash，供子进程 claude 使用。"""
    if os.name != "nt":
        return None
    # 1) PATH 中的 bash（排除 WSL 的 System32\bash.exe）
    bash = shutil.which("bash")
    if bash and "system32" not in bash.lower():
        return bash
    # 2) 由 git 的位置推导（...\Git\cmd\git.exe -> ...\Git\bin\bash.exe）
    git = shutil.which("git")
    if git:
        candidate = Path(git).resolve().parent.parent / "bin" / "bash.exe"
        if candidate.exists():
            return str(candidate)
    # 3) 常见安装路径
    for p in (r"C:\Program Files\Git\bin\bash.exe",
              r"C:\Program Files (x86)\Git\bin\bash.exe"):
        if os.path.exists(p):
            return p
    return None


def build_child_env() -> QProcessEnvironment:
    env = dict(os.environ)
    for k in _STRIP_ENV_VARS:
        env.pop(k, None)
    # 系统 PATH 中若混入残留引号（如 ...\jre\bin"），会导致 cmd.exe 无法解析
    # 其后的条目（典型症状：where 找得到 node，cmd 却提示“不是内部或外部命令”）。
    # 子进程环境中剔除引号即可，不影响系统设置。
    for key in list(env):
        if key.lower() == "path":
            env[key] = env[key].replace('"', "")
    if "CLAUDE_CODE_GIT_BASH_PATH" not in env:
        bash = _find_git_bash()
        if bash:
            env["CLAUDE_CODE_GIT_BASH_PATH"] = bash
    qenv = QProcessEnvironment()
    for k, v in env.items():
        qenv.insert(k, v)
    return qenv

# 限流/额度耗尽的输出特征。注意：这些关键词只用于识别【结构化错误信号】的文本
# （assistant 顶层 error 字段、result 的 is_error 内容、以及 CLI 启动期的非 JSON 报错），
# 绝不匹配模型的正常输出——否则任务本身讨论"额度/403/quota"就会误报（曾因此死循环）。
# 关键词依据 Kimi K3 实测报错（"Failed to authenticate. API Error: 403
# permission_error ... usage limit ... quota will be refreshed ..."）补充。
QUOTA_PATTERNS = [
    r"\b429\b",
    r"\b403\b",
    r"rate.?limit",
    r"usage.?limit",
    r"too many requests",
    r"overloaded",
    r"quota",
    r"limit reached",
    r"permission_error",
    r"credit balance",
    r"billing cycle",
    r"upgrade your plan",
    r"purchase extra",
    r"额度",
    r"已达上限",
    r"用量上限",
    r"充值",
]
_QUOTA_RE = re.compile("|".join(QUOTA_PATTERNS), re.IGNORECASE)

COMPLETE_MARKER = "TASK_COMPLETE"

# 结局类型
OUTCOME_DONE = "done"            # 任务完成（输出了 TASK_COMPLETE）
OUTCOME_INCOMPLETE = "incomplete"  # 进程正常结束但没输出完成标记
OUTCOME_QUOTA = "quota"          # 检测到限流/额度耗尽
OUTCOME_MAX_TURNS = "max_turns"  # 达到轮数上限
OUTCOME_FAILED = "failed"        # 其他失败
OUTCOME_STOPPED = "stopped"      # 用户主动停止


def looks_like_quota(text: str) -> bool:
    return bool(_QUOTA_RE.search(text))


def _summarize_tool_input(inp: dict) -> str:
    s = json.dumps(inp, ensure_ascii=False)
    return s[:120] + ("..." if len(s) > 120 else "")


class ClaudeRunner(QObject):
    log_line = Signal(str)
    raw_line = Signal(str)
    session_found = Signal(str)
    finished = Signal(dict)  # {outcome, exit_code, text, session_id}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: Optional[QProcess] = None
        self._buf = ""
        self._quota_hit = False
        self._api_error = False       # 出现过结构化错误信号（is_error / error 字段）
        self._result: Optional[dict] = None
        self._session_id: Optional[str] = None
        self._stopped_by_user = False

    @staticmethod
    def find_claude() -> str:
        p = shutil.which("claude")
        if not p:
            raise RuntimeError("未找到 claude 命令，请确认 Claude Code 已安装并加入 PATH")
        return p

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    def start(self, args: list, workdir: str, stdin_data: str = None):
        """启动 claude 子进程。

        提示词等含引号/换行的内容必须通过 stdin_data 传入（claude -p 会从
        stdin 读取提示词），不能作为命令行参数：Windows 下 QProcess 不会转义
        参数内嵌的引号，会导致 cmd /c 命令行被截断、参数错位。
        """
        program = self.find_claude()
        self._buf = ""
        self._quota_hit = False
        self._api_error = False
        self._result = None
        self._session_id = None
        self._stopped_by_user = False

        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(workdir)
        self.proc.setProcessEnvironment(build_child_env())
        # 合并 stderr 到 stdout，限流等错误信息也能被捕获
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._on_ready_read)
        self.proc.finished.connect(self._on_finished)
        if program.lower().endswith((".cmd", ".bat")):
            # Windows 下 .cmd 启动器需要经由 cmd.exe 执行
            self.proc.setProgram(os.environ.get("COMSPEC", "cmd.exe"))
            self.proc.setArguments(["/c", program, *args])
        else:
            self.proc.setProgram(program)
            self.proc.setArguments(args)
        self.proc.start()
        if stdin_data is not None:
            self.proc.write(stdin_data.encode("utf-8"))
        # 写完后关闭子进程 stdin：既作为提示词的 EOF，也避免 claude 等待管道输入
        self.proc.closeWriteChannel()

    def stop(self):
        self._stopped_by_user = True
        if self.is_running():
            self.proc.kill()

    # ------------------------------------------------------------------
    def _on_ready_read(self):
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self._buf += data
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._handle_line(line.rstrip("\r"))

    def _classify_error(self, text: str):
        """对【结构化错误信号】的文本做限流判定。模型正常输出不会走到这里。"""
        if not self._quota_hit and looks_like_quota(text):
            self._quota_hit = True
            self.log_line.emit("[!] 检测到限流/额度耗尽特征")

    def _handle_line(self, line: str):
        if not line.strip():
            return
        self.raw_line.emit(line)
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            # 非 JSON 行：CLI 启动/引导阶段的报错（如缺 bash、权限错误），不是模型
            # 输出，对它们做限流关键词匹配是安全的
            self._classify_error(line)
            self.log_line.emit(line)
            return

        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            self._session_id = ev.get("session_id")
            if self._session_id:
                self.session_found.emit(self._session_id)
            self.log_line.emit(f"[session] {self._session_id}")
        elif t == "assistant":
            err = ev.get("error")
            if err:
                # 结构化错误信号：Claude Code 把 API 错误放到顶层 error 字段，
                # 且该事件的 text 块就是错误文案
                self._api_error = True
                self._classify_error(str(err))
            for block in ev.get("message", {}).get("content", []):
                btype = block.get("type")
                if btype == "text":
                    text = block.get("text", "")
                    if err:
                        self._classify_error(text)
                    self.log_line.emit(text)
                elif btype == "tool_use":
                    name = block.get("name", "?")
                    self.log_line.emit(f"[tool] {name}: {_summarize_tool_input(block.get('input', {}))}")
        elif t == "user":
            # tool_result：内容可能是任务自身的文本（如读到的文档、日志），绝不匹配
            pass
        elif t == "result":
            self._result = ev
            self._session_id = ev.get("session_id", self._session_id)
            if ev.get("is_error"):
                # 结构化错误信号：subtype 为 success 但 is_error 为 true 也是
                # "API 中途失败"的常见表达
                self._api_error = True
                self._classify_error(ev.get("result") or "")
            self.log_line.emit(f"[result] {ev.get('subtype', '')}")

    def _on_finished(self, exit_code: int, _status):
        # 处理缓冲区残留的最后一行
        if self._buf.strip():
            self._handle_line(self._buf.strip())
            self._buf = ""

        text = ""
        if self._result:
            text = self._result.get("result") or ""

        # 干净成功：最终 result 是 success 且非 error。即使中途出现过瞬时 API 错误
        # （模型自行重试成功），也应视为正常完成，不据此判定中断。
        clean_success = (
            bool(self._result)
            and self._result.get("subtype") == "success"
            and not self._result.get("is_error")
        )

        if self._stopped_by_user:
            outcome = OUTCOME_STOPPED
        elif self._quota_hit and not clean_success:
            outcome = OUTCOME_QUOTA
        elif self._result and self._result.get("subtype") == "error_max_turns" \
                and not clean_success:
            outcome = OUTCOME_MAX_TURNS
        elif self._api_error and not clean_success:
            outcome = OUTCOME_FAILED
        elif clean_success:
            outcome = OUTCOME_DONE if COMPLETE_MARKER in text else OUTCOME_INCOMPLETE
        else:
            outcome = OUTCOME_FAILED

        self.finished.emit({
            "outcome": outcome,
            "exit_code": exit_code,
            "text": text,
            "session_id": self._session_id,
            "api_error": self._api_error,
            "is_error": bool(self._result and self._result.get("is_error")),
        })
