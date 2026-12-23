# Claude TODO 队列

图形化的 Claude Code 任务队列调度器：预定义一批任务，程序自动逐个调用
Claude Code 执行；检测到 API 额度（如 Kimi K3 coding plan 的 5 小时窗口）
耗尽时自动暂停，定时探针检测额度恢复后断点续跑，避免浪费额度。

## 运行

```
pip install -r requirements.txt
python main.py
```

前提：已安装 Claude Code CLI（`claude` 在 PATH 中），并配置好 API 端点
（如 Kimi 的 `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN`，程序继承系统环境变量）。

## 使用

1. 「新增」创建任务：标题、工作目录、任务描述、最大轮数。
   任务按列表顺序串行执行，可用「上移/下移」调整顺序。
2. 「开始队列」后自动执行；右侧实时显示执行日志。
3. 额度耗尽时任务进入“等待额度重置”，每 10 分钟自动探针检测，
   恢复后通过 `--resume` 带上原会话上下文续跑。
4. 失败任务自动跳过；「重置失败」可将其重新排入队列。

## 工作原理

- 每个任务以 `claude -p --output-format stream-json --verbose
  --dangerously-skip-permissions --max-turns N` 无头执行，提示词经 stdin 传入
  （规避 Windows 下 QProcess 不转义引号导致的命令行截断问题）。
- 提示词要求 Claude 在工作目录维护 `TASK_PROGRESS_<id>.md` 进度文件，
  中断后凭它无缝续作；全部完成时输出 `TASK_COMPLETE` 标记，程序据此判定完成。
- 限流检测：**只对结构化错误信号做判定**——assistant 事件的顶层 `error` 字段、
  result 事件的 `is_error:true`，以及 CLI 启动期的非 JSON 报错行。对这些文本匹配
  特征（`QUOTA_PATTERNS`，见 `claude_runner.py`）。**模型的正常输出（thinking、
  文本、tool_use、tool_result）一律不匹配**，否则任务自身讨论"额度/403/quota"
  就会误报并陷入续跑死循环。若最终 result 是干净的 `success`（`is_error` 为假），
  即使中途出现过瞬时 API 错误也视为正常完成。
- 状态持久化在 `tasks.json`，程序重启后自动恢复队列。

## 文件

| 文件 | 说明 |
|---|---|
| `main.py` | 入口 |
| `main_window.py` | PySide6 主窗口 |
| `controller.py` | 队列调度：执行/限流/探针/续跑 |
| `claude_runner.py` | claude 子进程封装、stream-json 解析、限流识别 |
| `tasks.py` | 任务模型与 `tasks.json` 持久化 |
| `test_runner.py` / `test_queue.py` | 无头冒烟测试 |

## 注意

- 系统 PATH 中若混入残留引号（如 `...\jre\bin"`），cmd.exe 将无法找到其后
  条目中的程序（node 等），建议在系统环境变量里修正；程序对子进程环境
  已做剔除引号的兜底处理。
- `--dangerously-skip-permissions` 会让 Claude 在任务工作目录内拥有全部
  工具权限且不再询问，请确保任务描述可信。
