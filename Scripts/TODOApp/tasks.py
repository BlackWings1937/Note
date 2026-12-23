"""任务数据模型与持久化（tasks.json）。"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

STATUS_PENDING = "pending"          # 等待执行
STATUS_RUNNING = "running"          # 正在执行
STATUS_BLOCKED = "blocked_quota"    # 额度耗尽，等待重置
STATUS_DONE = "done"                # 已完成
STATUS_FAILED = "failed"            # 失败（跳过）

STATUS_LABELS = {
    STATUS_PENDING: "等待中",
    STATUS_RUNNING: "执行中",
    STATUS_BLOCKED: "等待额度重置",
    STATUS_DONE: "已完成",
    STATUS_FAILED: "失败",
}


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Task:
    title: str
    prompt: str
    workdir: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    max_turns: int = 200
    status: str = STATUS_PENDING
    session_id: Optional[str] = None   # claude 会话 id，用于额度恢复后 --resume 续跑
    progress_file: str = ""            # claude 侧维护的进度记录文件
    retries: int = 0                   # 因限流中断后恢复执行的次数
    nudges: int = 0                    # “未输出完成标记”时的催促次数
    last_error: str = ""
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = _now()
        if not self.updated_at:
            self.updated_at = _now()
        if not self.progress_file:
            # 每个任务独立的进度文件，避免多任务同目录互相覆盖
            self.progress_file = str(Path(self.workdir) / f"TASK_PROGRESS_{self.id}.md")

    def touch(self):
        self.updated_at = _now()


class TaskStore:
    def __init__(self, path):
        self.path = Path(path)
        self.tasks: list[Task] = []
        self.load()

    def load(self):
        if not self.path.exists():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.tasks = [Task(**t) for t in data.get("tasks", [])]
        # 程序重启后，上次中断的“执行中/等待额度”任务恢复为待执行（保留 session_id 以便续跑）
        for t in self.tasks:
            if t.status in (STATUS_RUNNING, STATUS_BLOCKED):
                t.status = STATUS_PENDING

    def save(self):
        self.path.write_text(
            json.dumps({"tasks": [asdict(t) for t in self.tasks]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add(self, task: Task):
        self.tasks.append(task)
        self.save()

    def remove(self, task_id: str):
        self.tasks = [t for t in self.tasks if t.id != task_id]
        self.save()

    def get(self, task_id: str) -> Optional[Task]:
        return next((t for t in self.tasks if t.id == task_id), None)

    def move(self, task_id: str, delta: int):
        idx = next((i for i, t in enumerate(self.tasks) if t.id == task_id), None)
        if idx is None:
            return
        new_idx = idx + delta
        if 0 <= new_idx < len(self.tasks):
            self.tasks.insert(new_idx, self.tasks.pop(idx))
            self.save()

    def next_pending(self) -> Optional[Task]:
        """按列表顺序取第一个待执行任务。"""
        return next((t for t in self.tasks if t.status == STATUS_PENDING), None)

    def reset_failed(self) -> int:
        n = 0
        for t in self.tasks:
            if t.status == STATUS_FAILED:
                t.status = STATUS_PENDING
                t.last_error = ""
                t.touch()
                n += 1
        if n:
            self.save()
        return n
