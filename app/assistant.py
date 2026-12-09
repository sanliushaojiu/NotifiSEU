# -*- coding: utf-8 -*-
"""助手模式：pi 式只读工具循环（参考 earendil-works/pi 的 agent loop 设计）。

LLM 只能调用这里声明的四个只读工具；任何写操作（提醒、改状态、发请求）都不提供。
循环上限 4 轮；服务方不支持 tools 时退回「静态上下文包」单轮问答。
"""
import json
import re
import sqlite3
import time

from app import ai as aimod
from app.textutil import query_tokens

MAX_ROUNDS = 3
BUDGET_S = 100      # 整轮总预算（秒）：慢模型也不让用户干等
MIN_ROUND_S = 18    # 剩余预算低于这个值就不再发起新的一轮

PROVIDER_PRESETS = {
    "deepseek": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "kimi": {"base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k"},
    "qwen": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "ollama": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b"},
}

TOOLS = [
    {"type": "function", "function": {
        "name": "get_todos",
        "description": "获取最近的待办通知（未过期，按截止日期升序，最多 10 条）",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_upcoming",
        "description": "获取未来 N 天内的事件（考试、讲座、活动、截止），默认 14 天",
        "parameters": {"type": "object", "properties": {"days": {"type": "integer", "description": "天数，默认 14"}}}}},
    {"type": "function", "function": {
        "name": "search_notices",
        "description": "按关键词搜索已收录的通知，返回标题、来源、日期与摘要",
        "parameters": {"type": "object", "properties": {"q": {"type": "string", "description": "关键词"}}}}},
    {"type": "function", "function": {
        "name": "get_notice",
        "description": "按 id 读取一条通知的正文（截断 800 字）",
        "parameters": {"type": "object", "properties": {"id": {"type": "integer"}}}}},
]

SYSTEM = ("你是晓事 SEU 的日程助手。每轮会预取用户的待办与近 14 天事件；"
          "若问题还需要别的通知，再调用 search_notices / get_notice 查询本机收录的官方通知。"
          "直接使用已有数据，不要重复查同样的东西；每条结论后用（见《标题》）指明出处。"
          "最后用一段话给建议：先做什么、后做什么、什么可以放着。不编造数据。")


def _tool_result(conn, name, args):
    if name == "get_todos":
        rows = conn.execute(
            "SELECT id,title,source_name,deadline FROM notices "
            "WHERE status='active' AND deadline>=date('now') AND actions_json IS NOT NULL "
            "ORDER BY deadline LIMIT 10").fetchall()
        return [{"id": r["id"], "title": r["title"], "source": r["source_name"], "deadline": r["deadline"]} for r in rows]
    if name == "get_upcoming":
        days = 14
        try:
            days = max(1, min(90, int((args or {}).get("days") or 14)))
        except Exception:
            pass
        rows = conn.execute(
            "SELECT id,title,event_date,event_kind,deadline FROM notices "
            "WHERE status='active' AND (event_date BETWEEN date('now') AND date('now','+%d day')"
            " OR deadline BETWEEN date('now') AND date('now','+%d day')) "
            "ORDER BY COALESCE(event_date,deadline) LIMIT 12" % (days, days)).fetchall()
        return [{"id": r["id"], "title": r["title"], "date": r["event_date"] or r["deadline"],
                 "kind": r["event_kind"] or ("deadline" if r["deadline"] else "")} for r in rows]
    if name == "search_notices":
        q = ((args or {}).get("q") or "").strip()
        if not q:
            return []
        # 与 /api/ask 同一套分词（bigram），否则「四六级」这种词 FTS 命不中
        toks = query_tokens(re.sub(r"[？?。！!，,]", " ", q))[:8]

        def _fts(expr, lim):
            try:
                return conn.execute(
                    "SELECT n.id,n.title,n.source_name,n.publish_date,n.summary,n.body_text FROM notices_fts f "
                    "JOIN notices n ON n.id=f.rowid WHERE notices_fts MATCH ? AND n.status='active' "
                    "ORDER BY bm25(notices_fts,10.0,1.0) LIMIT ?", (expr, lim)).fetchall()
            except sqlite3.OperationalError:
                return []

        rows = _fts(" AND ".join('"%s"' % t for t in toks), 6) if toks else []
        if not rows and len(toks) > 1:
            cand = _fts(" OR ".join('"%s"' % t for t in toks), 20)
            need = max(2, int(len(toks) * 0.5 + 0.999))
            rows = [r for r in cand if sum(1 for t in toks
                    if t in ((r["title"] or "") + (r["body_text"] or "")).lower()) >= need][:6]
        if not rows:
            rows = conn.execute(
                "SELECT id,title,source_name,publish_date,summary FROM notices "
                "WHERE status='active' AND title LIKE ? LIMIT 6", ("%" + q + "%",)).fetchall()
        return [{"id": r["id"], "title": r["title"], "source": r["source_name"],
                 "publish_date": r["publish_date"], "summary": (r["summary"] or "")[:100]} for r in rows]
    if name == "get_notice":
        try:
            nid = int((args or {}).get("id") or 0)
        except Exception:
            nid = 0
        r = conn.execute("SELECT id,title,body_text FROM notices WHERE id=?", (nid,)).fetchone()
        if not r:
            return {"error": "no such notice"}
        return {"id": r["id"], "title": r["title"], "body": (r["body_text"] or "")[:800]}
    return {"error": "unknown tool"}


def _fallback_answer(steps):
    """预算用完时不再调模型：用已查到的数据给一份确定性答复。"""
    # 优先用模型真的搜过的结果；没搜过就退回预取的待办
    src, searched = [], False
    for s in steps:
        if s.get("tool") in ("search_notices", "get_notice"):
            searched = True
            r = s.get("result")
            if isinstance(r, list) and r:
                src = r
    if not src and not searched:
        for s in steps:
            if s.get("tool") == "prefetch":
                src = s.get("result") or []
    out = ["模型这次响应太慢，我先把查到的直接给你（还没经过模型润色）："]
    if src:
        out.append("")
        out.append("按时间最近的 %d 件：" % min(len(src), 5))
        for t in src[:5]:
            when = t.get("deadline") or t.get("date") or "未注明"
            out.append("· %s（%s，%s）" % (t.get("title") or "", when, t.get("source") or "未知来源"))
    else:
        out.append("这条问题没查到相关通知，换个关键词再试。")
    out.append("")
    out.append("建议先把最近截止的一件做完，其余按日期排。想要模型的完整分析，可在「我的 → 模型接入」换成更快的模型再问一次。")
    return "\n".join(out)


def run(conn, q, base_url, api_key, model, budget_s=BUDGET_S):
    """返回 {answer, steps, rounds, model, budget_exhausted}。AIError 直接向上抛。"""
    steps = []
    # 预取待办与近 14 天事件塞进首轮消息：40 秒级延迟下，少一次往返就是省 40 秒
    prefetch = _tool_result(conn, "get_todos", {})
    upcoming = _tool_result(conn, "get_upcoming", {"days": 14})
    steps.append({"tool": "prefetch", "args": {"days": 14}, "result": prefetch})
    ctx = json.dumps({"todos": prefetch, "upcoming": upcoming}, ensure_ascii=False)
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": q + "\n\n（本机已预取的待办与近 14 天事件，可直接使用；要别的内容再调工具。）\n" + ctx}]
    rounds = 0
    t0 = time.time()

    def _left():
        return budget_s - (time.time() - t0)

    while rounds < MAX_ROUNDS:
        left = _left()
        if left < MIN_ROUND_S:
            break
        rounds += 1
        timeout = int(max(10, min(60, left)))
        try:
            out = aimod.call_chat(msgs, base_url=base_url, api_key=api_key, model=model,
                                  tools=TOOLS, timeout=timeout)
        except aimod.AIError as e:
            if rounds == 1 and not steps:
                # 服务方可能不支持 tools：退回静态上下文包单轮问答
                todos = _tool_result(conn, "get_todos", {})
                upcoming = _tool_result(conn, "get_upcoming", {"days": 14})
                static = json.dumps({"todos": todos, "upcoming": upcoming}, ensure_ascii=False)
                out = aimod.call_chat(
                    [{"role": "system", "content": SYSTEM + "（本模型不支持工具调用，下面直接给出查询结果。）"},
                     {"role": "user", "content": q + "\n\n查询结果：\n" + static}],
                    base_url=base_url, api_key=api_key, model=model,
                    timeout=int(max(10, min(60, _left()))))
                steps.append({"tool": "static_context", "args": {}, "result": todos})
                return {"answer": out["text"], "steps": steps, "rounds": rounds,
                        "model": out["model"], "budget_exhausted": False}
            if steps:
                return {"answer": _fallback_answer(steps), "steps": steps, "rounds": rounds,
                        "model": model, "budget_exhausted": True, "note": str(e)}
            raise
        if out["tool_calls"]:
            msgs.append({"role": "assistant", "content": out["text"] or "",
                         "tool_calls": out["tool_calls"]})
            for tc in out["tool_calls"]:
                fn = (tc.get("function") or {})
                name = fn.get("name") or ""
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    args = {}
                result = _tool_result(conn, name, args)
                steps.append({"tool": name, "args": args, "result": result})
                msgs.append({"role": "tool", "tool_call_id": tc.get("id") or "",
                             "content": json.dumps(result, ensure_ascii=False)})
            continue
        return {"answer": out["text"], "steps": steps, "rounds": rounds,
                "model": out["model"], "budget_exhausted": False}
    if steps:
        # 步数用完或时间不够：已有数据也要能交付
        return {"answer": _fallback_answer(steps), "steps": steps, "rounds": rounds,
                "model": model, "budget_exhausted": True}
    return {"answer": "查了几轮还没收敛，先给你已有的信息。建议换个更具体的说法再试。",
            "steps": steps, "rounds": rounds, "model": model, "budget_exhausted": True}
