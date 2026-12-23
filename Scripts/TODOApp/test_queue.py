"""QueueController 端到端冒烟测试：python test_queue.py
跑一个真实小任务（创建文件并输出完成标记），验证队列调度全流程。
"""
import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTimer

from tasks import Task, TaskStore, STATUS_DONE
from controller import QueueController


def main():
    app = QCoreApplication(sys.argv)

    workdir = tempfile.mkdtemp(prefix="todoapp_test_")
    store_path = Path(workdir) / "tasks.json"
    store = TaskStore(store_path)
    store.add(Task(
        title="冒烟测试",
        prompt="在当前目录创建文件 hello.txt，内容为 hello world。",
        workdir=workdir,
        max_turns=20,
    ))

    ctl = QueueController(store, Path(workdir) / "logs")
    ctl.log.connect(lambda l: print("LOG:", l[:120], flush=True))
    ctl.state_changed.connect(lambda s: print("STATE:", s, flush=True))

    def check_end():
        t = store.tasks[0]
        if not ctl.active:
            print("=== 队列结束，任务状态:", t.status, flush=True)
            hello = Path(workdir) / "hello.txt"
            print("=== hello.txt 存在:", hello.exists(), flush=True)
            print("=== 进度文件存在:", Path(t.progress_file).exists(), flush=True)
            ok = t.status == STATUS_DONE and hello.exists()
            print("=== 测试结果:", "PASS" if ok else "FAIL", flush=True)
            app.quit()

    ctl.tasks_changed.connect(check_end)
    QTimer.singleShot(0, ctl.start)
    QTimer.singleShot(300000, lambda: (print("TIMEOUT", flush=True), ctl.stop(), app.quit()))
    app.exec()

    if "--keep" not in sys.argv:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    main()
