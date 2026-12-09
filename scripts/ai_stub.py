# -*- coding: utf-8 -*-
"""本地 AI stub：模拟 OpenAI 兼容 /v1/chat/completions，端口 18765。

行为矩阵（给 scripts/check_ai.js 用）：
- 请求带 tools 且尚无 tool 结果 → 回 tool_call get_todos（下一轮带结果则给终稿）
- user 内容含「官方通知片段」→ 回带 [1] 引用标记的答案
- Authorization 不是 Bearer stub-key-1234 → 401
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "stub-key-1234"


def reply_for(body):
    msgs = body.get("messages", [])
    has_tool_result = any(m.get("role") == "tool" for m in msgs)
    if body.get("tools") and not has_tool_result:
        return {"choices": [{"finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": "",
            "tool_calls": [{"id": "call_1", "type": "function",
                            "function": {"name": "get_todos", "arguments": "{}"}}]}}],
            "model": "stub-chat", "usage": {"total_tokens": 10}}
    user = " ".join((m.get("content") or "") for m in msgs if m.get("role") == "user")
    if "官方通知片段" in user:
        return {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content":
            "根据片段 [1]：转专业申请截止 2026-12-15。建议尽快在截止前提交材料 [1]。"}}],
            "model": "stub-chat", "usage": {"total_tokens": 20}}
    if has_tool_result:
        return {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content":
            "你现在有若干条待办，最近的一条截止 2026-12-12。建议先做截止最近的一件，其余按日期排开。\n\n"
            "接下来做：\n1. 12-12 期末考试安排查询\n2. 12-13 MOOC 结课测试\n3. 12-14 公示期核对"}}],
            "model": "stub-chat", "usage": {"total_tokens": 30}}
    return {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content":
        "stub 收到：" + user[:40]}}], "model": "stub-chat", "usage": {"total_tokens": 5}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            body = {}
        if (self.headers.get("Authorization") or "") != "Bearer " + KEY:
            return self._send(401, {"error": {"message": "bad key"}})
        if "/chat/completions" in self.path:
            return self._send(200, reply_for(body))
        return self._send(404, {"error": {"message": "no route"}})


if __name__ == "__main__":
    print("ai_stub on 127.0.0.1:18765")
    ThreadingHTTPServer(("127.0.0.1", 18765), H).serve_forever()
