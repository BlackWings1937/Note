"""限流检测逻辑单元测试（不启动真实 claude，直接喂事件流）。

复现报告中的两类场景，验证 P0/P1 修复：
1. 真实额度报错（assistant 带 error 字段 + result is_error:true）→ 判 QUOTA；
2. 任务自身文本讨论“额度/quota/403”（thinking、正常 text、tool_result）→ 绝不误判。
"""
import json
import sys

from PySide6.QtCore import QCoreApplication

from claude_runner import ClaudeRunner
from claude_runner import OUTCOME_QUOTA, OUTCOME_DONE, OUTCOME_INCOMPLETE, OUTCOME_FAILED


def json_of(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)

KIMI_ERROR = ("Failed to authenticate. API Error: 403 {\"error\":{\"type\":\"permission_error\","
              "\"message\":\"You've reached your usage limit for this billing cycle. "
              "Your quota will be refreshed in the next cycle. To continue now, purchase extra "
              "usage or upgrade your plan: https://www.kimi.com/code/#pricing\"},\"type\":\"error\"}")


def runner() -> ClaudeRunner:
    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    r = ClaudeRunner()
    r._finished = {}

    def on_finished(res):
        r._finished = res
    r.finished.connect(on_finished)
    return r


def feed_and_finish(r: ClaudeRunner, lines, exit_code=0):
    for ln in lines:
        r._handle_line(ln)
    r._on_finished(exit_code, None)
    return r._finished


def check(name, cond):
    print(("PASS" if cond else "FAIL"), "-", name)
    if not cond:
        raise SystemExit(1)


# ---- 场景1：真实额度报错（assistant 带 error 字段）→ QUOTA ----
r = runner()
r._handle_line(json_of({
    "type": "assistant",
    "message": {"id": "x", "model": "<synthetic>", "role": "assistant", "type": "message",
                "content": [{"type": "text", "text": KIMI_ERROR}]},
    "error": "authentication_failed",
}))
check("真实额度报错（error 字段）被识别为限流", r._quota_hit is True)
r._handle_line(json_of({"type": "result", "subtype": "success", "is_error": True,
                        "result": KIMI_ERROR, "session_id": "s1"}))
res = feed_and_finish(r, [], exit_code=0)
check("结局判定为 QUOTA", res["outcome"] == OUTCOME_QUOTA)

# ---- 场景2：任务自身文本讨论额度（thinking 块）→ 不误判 ----
r = runner()
r._handle_line(json_of({
    "type": "assistant",
    "message": {"id": "x", "role": "assistant", "type": "message",
                "content": [{"type": "thinking",
                             "thinking": "The task is about API rate limits, quota exhaustion, "
                                         "403 permission_error, and usage limits analysis."}]},
}))
check("thinking 块讨论额度不误判", r._quota_hit is False)

# ---- 场景3：任务自身正常文本输出讨论额度（无 error 字段）→ 不误判 ----
r = runner()
r._handle_line(json_of({
    "type": "assistant",
    "message": {"id": "x", "role": "assistant", "type": "message",
                "content": [{"type": "text", "text": "分析发现该程序的 quota 判断逻辑在 403/额度/usage limit 场景下会导致误报。"}]},
}))
check("正常 text 讨论额度不误判", r._quota_hit is False)

# ---- 场景4：result is_error:true 但非额度错误 → 判 FAILED 而非 QUOTA/INCOMPLETE ----
r = runner()
res = feed_and_finish(r, [json_of({
    "type": "result", "subtype": "success", "is_error": True,
    "result": "Failed to authenticate. Invalid API key provided.", "session_id": "s1"})])
check("非额度错误判 FAILED（不误判额度）", res["outcome"] == OUTCOME_FAILED)

# ---- 场景5：干净成功（is_error:false）→ 正常完成 ----
r = runner()
res = feed_and_finish(r, [json_of({
    "type": "result", "subtype": "success", "is_error": False,
    "result": "任务完成\nTASK_COMPLETE", "session_id": "s1"})])
check("干净成功判 DONE", res["outcome"] == OUTCOME_DONE)

r = runner()
res = feed_and_finish(r, [json_of({
    "type": "result", "subtype": "success", "is_error": False,
    "result": "回答完毕", "session_id": "s1"})])
check("干净成功无标记判 INCOMPLETE", res["outcome"] == OUTCOME_INCOMPLETE)

# ---- 场景6：中间出现瞬时额度错误，但最终干净成功 → 视为完成 ----
r = runner()
lines = [
    json_of({"type": "assistant",
             "message": {"id": "x", "role": "assistant", "type": "message",
                         "content": [{"type": "text", "text": KIMI_ERROR}]},
             "error": "authentication_failed"}),
    json_of({"type": "result", "subtype": "success", "is_error": False,
             "result": "任务完成\nTASK_COMPLETE", "session_id": "s1"}),
]
res = feed_and_finish(r, lines)
check("瞬时额度错误后干净成功判 DONE", res["outcome"] == OUTCOME_DONE)

# ---- 场景7：非 JSON 行（CLI 报错）含额度词 → 判 QUOTA ----
r = runner()
res = feed_and_finish(r, ["Rate limit reached for this billing cycle: quota exhausted"], exit_code=1)
check("CLI 非 JSON 行额度报错判 QUOTA", res["outcome"] == OUTCOME_QUOTA)

print("\n全部通过 ✅")
