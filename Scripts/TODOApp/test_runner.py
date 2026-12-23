"""ClaudeRunner 无头冒烟测试：python test_runner.py"""
import sys
import time

from PySide6.QtCore import QCoreApplication, QTimer

from claude_runner import ClaudeRunner, build_child_env


def main():
    app = QCoreApplication(sys.argv)

    r = ClaudeRunner()
    r.session_found.connect(lambda s: print("SESSION:", s, flush=True))
    r.log_line.connect(lambda l: print("LOG:", l[:100], flush=True))

    def done(res):
        print("FINISHED:", res["outcome"], "| exit=", res["exit_code"],
              "| text=", res["text"][:50], flush=True)
        app.quit()

    r.finished.connect(done)

    print("starting...", flush=True)
    r.start(["-p", "Reply with exactly: OK", "--output-format", "stream-json",
             "--verbose", "--max-turns", "1"], r".")
    print("state after start():", r.proc.state(), flush=True)
    print("error:", r.proc.errorString(), flush=True)

    QTimer.singleShot(60000, lambda: (print("TIMEOUT", flush=True),
                                      r.proc.kill(),
                                      app.quit()))
    app.exec()


if __name__ == "__main__":
    main()
