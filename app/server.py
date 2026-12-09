# -*- coding: utf-8 -*-
"""晓事 SEU 本地服务：静态页面 + JSON API（仅标准库）。"""
import difflib
import gzip
import json
import math
import os
import re
import sqlite3
import sys
import urllib.parse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import threading
from concurrent.futures import ThreadPoolExecutor

from xml.sax.saxutils import escape

from app import config, db
from app import ai as aimod
from app import assistant
from app.textutil import query_tokens, split_sentences

WEB_DIR = config.BASE_DIR / "web"
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon", ".json": "application/json; charset=utf-8",
        ".webmanifest": "application/manifest+json; charset=utf-8"}


REFRESH = {"running": False, "started_at": None, "finished_at": None, "inserted": 0,
           "updated": 0, "failed": 0, "inserted_total": 0, "note": "", "sources": 0}


_PEER_CACHE = {"sig": None, "clusters": {}}
_KEEP_RE = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9]+")


SUGGEST_TERMS = [
    "期末考试", "期中考试", "四六级", "大学英语", "奖学金", "助学金", "勤工助学", "助学贷款",
    "竞赛", "招聘", "选课", "退课", "讲座", "体检", "评教", "毕业设计", "推免", "转专业",
    "交换生", "访学", "开课", "停开", "MOOC", "学分", "成绩", "论文", "答辩", "实习",
    "就业", "招生", "培训", "宿舍", "食堂", "校园卡", "图书馆", "数据库", "借阅",
    "考试安排", "补考", "缓考", "重修", "学籍", "住宿", "医疗", "报销", "校园网",
]


def _has_any(conn, s):
    if not s or len(s) < 2:
        return False
    row = conn.execute(
        "SELECT 1 FROM notices WHERE status='active' AND (title LIKE ? OR IFNULL(body_text,'') LIKE ?) LIMIT 1",
        ("%" + s + "%", "%" + s + "%"),
    ).fetchone()
    return bool(row)


def _has_any(conn, s):
    if not s or len(s) < 2:
        return False
    row = conn.execute(
        "SELECT 1 FROM notices WHERE status='active' AND (title LIKE ? OR IFNULL(body_text,'') LIKE ?) LIMIT 1",
        ("%" + s + "%", "%" + s + "%"),
    ).fetchone()
    return bool(row)


def suggest_terms(conn, q, limit=3):
    """搜索没有结果时的建议：先试更短的词，再从词表里找字面接近、且真能搜到东西的词。"""
    out = []
    n = len(q)
    cands = []
    for k in range(n - 1, 1, -1):
        cands.append(q[:k])
        cands.append(q[-k:])
    for c in cands:
        if c == q or c in out or not c.strip():
            continue
        if len(c) == 2 and any(c in s for s in out):
            continue
        if _has_any(conn, c):
            out.append(c)
            if len(out) >= limit:
                return out
    qs = set(q)
    scored = []
    for t in SUGGEST_TERMS:
        inter = len(qs & set(t))
        if inter >= 2:
            scored.append((inter * 0.1 + inter / max(1, len(t)), t))
    scored.sort(reverse=True)
    for _, t in scored:
        if t == q or t in out:
            continue
        if not _has_any(conn, t):
            continue
        out.append(t)
        if len(out) >= limit:
            break
    return out[:limit]


def suggest_categories(q, limit=2):
    qs = set(q)
    scored = []
    for cat, words in config.CATEGORY_KEYWORDS.items():
        best = 0
        for w in words:
            if w in q or q in w:
                best = max(best, 3)
            else:
                best = max(best, len(qs & set(w)))
        if best >= 2:
            scored.append((best, cat))
    scored.sort(reverse=True)
    return [c for _, c in scored[:limit]]


def title_key(t):
    """标题归一化：去掉标点空白与“关于/的通知”这类外壳，便于比较同一件事。"""
    k = _KEEP_RE.sub("", t or "")
    k = re.sub(r"^关于", "", k)
    k = re.sub(r"(的通知|的公告|通知|公告)$", "", k)
    return k


def key_grams(k):
    if len(k) < 2:
        return {k} if k else set()
    return {k[i:i + 2] for i in range(len(k) - 1)}


STAGE_WORDS = ("补充", "延期", "结果", "名单", "公示", "公布", "报名", "申请", "评选", "推荐", "通知", "公告")


def topic_key(t):
    """把“公布…名单的通知”“…结果的公示”归到同一个主题，用于把一系列通知串起来。"""
    k = re.sub(r"【[^】]*】", "", t or "")
    k = title_key(k)
    k = re.sub(r"(补充|延期)", "", k)
    k = re.sub(r"(结果|名单|公示|公布|报名|申请|评选|推荐|通知|公告)", "", k)
    k = re.sub(r"^的+|的+$", "", k)
    return k


def stage_of(t):
    if "延期" in t:
        return "延期"
    if "补充" in t:
        return "补充"
    if "结果" in t or "名单" in t or "公示" in t or "公布" in t:
        return "结果"
    if "报名" in t or "申请" in t:
        return "报名"
    return "通知"

YEAR_RE = re.compile(r"(20\d{2})")
MONTH_RE = re.compile(r"20\d{2}\s*年\s*(\d{1,2})\s*月")
TERM_WORDS = ("期中", "期末", "上半年", "下半年", "寒假", "暑假")
BATCH_RE = re.compile(r"第([一二三四五六七八九十\d]+)(批|届|期|轮)")


def _last(regex, s):
    found = regex.findall(s)
    return found[-1] if found else None


def conflict(a, b):
    """两个标题若指向不同年份、不同月份、不同学期或不同批次，就不是同一件事。"""
    ya, yb = set(YEAR_RE.findall(a)), set(YEAR_RE.findall(b))
    if ya and yb and not (ya & yb):
        return True
    ma, mb = _last(MONTH_RE, a), _last(MONTH_RE, b)
    if ma and mb and ma != mb:
        return True
    ta = [w for w in TERM_WORDS if w in a]
    tb = [w for w in TERM_WORDS if w in b]
    if ta and tb and not (set(ta) & set(tb)):
        return True
    ba, bb = _last(BATCH_RE, a), _last(BATCH_RE, b)
    if ba and bb and ba != bb:
        return True
    for w in ("首期", "首批", "首届"):
        if (w in a) != (w in b) and (ba or bb):
            return True
    return False


def build_clusters(rows):
    """把标题高度相似的活跃通知并成一组：同一件事常常在教务、学工、学院各发一次。"""
    keys = [(r["id"], title_key(r["title"])) for r in rows]
    keys = [(i, k) for i, k in keys if len(k) >= 8]
    tk = dict(keys)
    grams = {i: key_grams(k) for i, k in keys}
    edges = []
    for a in range(len(keys)):
        ia, ga = keys[a][0], grams[keys[a][0]]
        for b in range(a + 1, len(keys)):
            ib, gb = keys[b][0], grams[keys[b][0]]
            inter = len(ga & gb)
            if inter < 6:
                continue
            if inter / float(len(ga | gb)) < 0.72:
                continue
            if conflict(tk[ia], tk[ib]):
                continue
            edges.append((ia, ib))
    adj = {}
    for x, y in edges:
        adj.setdefault(x, set()).add(y)
        adj.setdefault(y, set()).add(x)
    seen, clusters = set(), {}
    for start in adj:
        if start in seen:
            continue
        stack, comp = [start], []
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            comp.append(cur)
            stack.extend(adj.get(cur, ()))
        comp.sort()
        subs = []
        for i in comp:
            for sub in subs:
                if all(not conflict(tk[i], tk[j]) for j in sub):
                    sub.append(i)
                    break
            else:
                subs.append([i])
        for sub in subs:
            if len(sub) > 1:
                for i in sub:
                    clusters[i] = sorted(x for x in sub if x != i)
    return clusters


Q_STOP = re.compile(r"(请问|我想知道|帮我|查一下|一下|有没有|哪些|什么|怎么|如何|是否|哪里|在哪|吗|呢|的|了|在)")


def question_keywords(q):
    """从问句里剥出可以重搜的关键词：去掉疑问词与助词，留下成段的实词。"""
    out = []
    for part in Q_STOP.split(q or ""):
        part = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", part or "")
        if len(part) >= 2 and part not in out:
            out.append(part[:12])
    return out[:3]


def peers_of(conn):
    sig = conn.execute("SELECT COUNT(*) c, IFNULL(MAX(id),0) m, IFNULL(MAX(last_checked_at),'') t "
                       "FROM notices WHERE status='active'").fetchone()
    key = (sig["c"], sig["m"], sig["t"])
    if _PEER_CACHE["sig"] == key:
        return _PEER_CACHE["clusters"]
    rows = conn.execute("SELECT id, title FROM notices WHERE status='active'").fetchall()
    clusters = build_clusters(rows)
    _PEER_CACHE.update(sig=key, clusters=clusters)
    return clusters

GENERIC_ATOMS = ("东南大学", "学年", "学期", "通知", "公告", "关于", "工作",
                 "本科生", "研究生", "学校", "大学", "名单", "公示")


REL_KEYWORDS = ("期末考试", "期中考试", "四六级", "大学英语", "奖学金", "助学金", "竞赛", "招聘",
                "选课", "退课", "讲座", "体检", "评教", "毕业设计", "推免", "转专业",
                "交换生", "访学", "开课", "停开", "MOOC", "学分", "成绩", "论文",
                "答辩", "实习", "就业", "招生", "培训", "宿舍", "食堂", "校园卡",
                "图书馆", "数据库", "借阅", "报名", "公示", "名单", "考试安排", "课程")


def _sig_grams(k):
    """去掉年份、校名、通知套话之后的二字词，才是“真的在说同一件事”。"""
    bad = set()
    for w in GENERIC_ATOMS:
        bad |= key_grams(w)
    return {g for g in key_grams(k) if g not in bad and not re.search(r"\d", g)}


def common_terms(a, b, limit=2):
    """两条标题里最长的公共片段，用来解释“为什么相关”。"""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    parts = []
    for blk in sm.get_matching_blocks():
        if blk.size < 2:
            continue
        raw = a[blk.a:blk.a + blk.size]
        for run in re.split(r"[^\u4e00-\u9fff]+", raw):
            t = run.strip("的第")
            while t and t[0] in "年月的届期":
                t = t[1:]
            while t and t[-1] in "年月的届":
                t = t[:-1]
            if len(t) >= 2 and len(t) <= 10 and t not in parts and t not in GENERIC_ATOMS:
                parts.append(t)
    parts.sort(key=len, reverse=True)
    keep = []
    for t in parts:
        if all(t not in k for k in keep):
            keep.append(t)
    return keep[:limit]


def related_of(conn, row, limit=5):
    """相关通知不是“同栏目最新几条”，而是标题里真有关联、并能说出理由的那几条。"""
    me = title_key(row["title"] or "")
    if len(me) < 4:
        return []
    mine_g = _sig_grams(me)
    mine_a = set(loads(row["audience_json"], []) or [])
    mine_c = set(loads(row["campus_json"], []) or [])
    excl = set(peers_of(conn).get(row["id"]) or [])
    now = today()
    out = []
    for x in conn.execute("SELECT id,title,category,audience_json,campus_json,publish_date,deadline,summary "
                          "FROM notices WHERE status='active' AND id<>?", (row["id"],)).fetchall():
        if x["id"] in excl:
            continue
        k = title_key(x["title"] or "")
        if len(k) < 4:
            continue
        inter = len(mine_g & _sig_grams(k))
        hits = [w for w in REL_KEYWORDS
                if w in (row["title"] or "") and w in (x["title"] or "")][:2]
        terms = []
        if not hits:
            terms = [t for t in common_terms(me, k) if len(t) >= 4]
            if not terms:
                continue
        if inter < 2 and not hits:
            continue
        reasons = []
        score = min(6.0, inter * 0.9)
        if hits:
            score += 1.2 * len(hits)
            reasons.append("同样涉及「%s」" % "」「".join(hits))
        else:
            reasons.append("同样提到「%s」" % "」「".join(terms[:2]))
        if x["category"] == row["category"]:
            score += 1.6
            reasons.append("同属%s" % (x["category"] or "同一栏目"))
        ov = mine_a & set(loads(x["audience_json"], []) or [])
        if ov:
            score += 0.8
            reasons.append("同一受众：%s" % "、".join(sorted(ov)[:2]))
        if mine_c & set(loads(x["campus_json"], []) or []):
            score += 0.6
            reasons.append("同一校区")
        dd = d(x["publish_date"])
        if dd:
            score += max(0.0, 1.4 - abs((now - dd).days) / 180.0)
        if score < 4.2:
            continue
        out.append({"id": x["id"], "score": round(min(10.0, score), 1), "why": reasons[:3]})
    out.sort(key=lambda z: z["score"], reverse=True)
    out = out[:limit]
    if not out:
        return []
    ids = [z["id"] for z in out]
    full = {fr["id"]: fr for fr in conn.execute(
        "SELECT * FROM notices WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)}
    res = []
    for z in out:
        fr = full.get(z["id"])
        if not fr:
            continue
        b = notice_brief(fr)
        b["score"] = z["score"]
        b["why"] = z["why"]
        res.append(b)
    return res

def _run_refresh(limit=60, workers=4):
    """后台重新抓取全部来源：只在用户点“立即更新”时触发，不阻塞请求线程。"""
    from app import crawl
    REFRESH.update(running=True, started_at=db.now(), finished_at=None, inserted=0,
                   updated=0, failed=0, note="", sources=len(config.SOURCES))
    total = {"inserted": 0, "updated": 0, "failed": 0}
    lock = threading.Lock()

    def job(src):
        try:
            r = crawl.crawl_source(src, limit)
        except Exception as e:
            with lock:
                total["failed"] += 1
                REFRESH["note"] = (REFRESH["note"] + "%s:%s " % (src["id"], type(e).__name__))[:200]
            return
        with lock:
            total["inserted"] += r.get("inserted", 0)
            total["updated"] += r.get("updated", 0)
            total["failed"] += r.get("failed", 0)
            REFRESH.update(inserted=total["inserted"], updated=total["updated"], failed=total["failed"])

    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(job, config.SOURCES))
        conn = db.init_db()
        db.dedupe(conn)
        db.cleanup(conn)
        conn.close()
    except Exception as e:
        REFRESH["note"] = ("%s: %s" % (type(e).__name__, e))[:200]
    finally:
        REFRESH.update(running=False, finished_at=db.now())


def today():
    return date.today()


def d(s):
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def loads(s, default):
    try:
        v = json.loads(s) if s else default
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


def snippet(body, q, width=110):
    if not body:
        return ""
    if q:
        toks = [t for t in query_tokens(q) if len(t) >= 2]
        for t in toks:
            i = body.find(t)
            if i >= 0:
                start = max(0, i - width // 3)
                return ("…" if start else "") + body[start:start + width].replace("\n", " ") + "…"
    return body[:width].replace("\n", " ") + ("…" if len(body) > width else "")


ATTACH_KIND = {".pdf": "pdf", ".doc": "word", ".docx": "word", ".xls": "excel", ".xlsx": "excel",
               ".csv": "excel", ".ppt": "slide", ".pptx": "slide", ".zip": "zip", ".rar": "zip",
               ".7z": "zip", ".jpg": "image", ".jpeg": "image", ".png": "image", ".mp4": "video"}
ATTACH_NEED = re.compile(r"(报名|申请|申报|登记|审批|汇总|承诺书|推荐表|名单|表格)")


def attach_items(raw):
    """附件不只是链接：标出文件类型，以及“这份是要你下载填好再交的”。"""
    out = []
    for a in raw or []:
        if isinstance(a, str):
            a = {"name": a, "url": a}
        name = (a.get("name") or "").strip()
        url = a.get("url") or ""
        ext = os.path.splitext(name)[1].lower()
        if not ext:
            ext = os.path.splitext(url.split("?")[0])[1].lower()
        out.append({"name": name or url.rsplit("/", 1)[-1], "url": url,
                    "kind": ATTACH_KIND.get(ext, "other"),
                    "ext": ext.lstrip(".").upper() or "FILE",
                    "need_fill": bool(ATTACH_NEED.search(name))})
    return out


def notice_brief(row, q=""):
    dl = d(row["deadline"])
    left = (dl - today()).days if dl else None
    atts = attach_items(loads(row["attachments_json"], []))
    return {
        "id": row["id"], "title": row["title"], "url": row["url"],
        "source": row["source_name"] or row["source_id"], "source_id": row["source_id"],
        "category": row["category"] or "其他", "publish_date": row["publish_date"],
        "deadline": row["deadline"], "days_left": left,
        "event_date": row["event_date"], "event_kind": row["event_kind"],
        "event_count": len(loads(row["events_json"], [])),
        "event_end": (loads(row["events_json"], []) or [{}])[0].get("end") if loads(row["events_json"], []) else None,
        "importance": row["importance"], "summary": row["summary"] or snippet(row["body_text"], q),
        "has_body": len((row["body_text"] or "").strip()) >= 80,
        "audience": loads(row["audience_json"], []), "campus": loads(row["campus_json"], []),
        "has_actions": bool(loads(row["actions_json"], [])),
        "attachments": len(atts), "attach_forms": sum(1 for a in atts if a["need_fill"]),
        "version": row["version"],
        "snippet": snippet(row["body_text"], q) if q else "",
    }


def relevance(row, profile, fb):
    rel, why = 0.55, []
    aud = loads(row["audience_json"], [])
    campus = loads(row["campus_json"], [])
    role = (profile.get("role") or "").strip()
    if role and role in aud:
        rel += 0.14
        why.append("面向" + role)
    grade = (profile.get("grade") or "").strip()
    if grade and (grade + "级") in aud:
        rel += 0.10
        why.append("面向" + grade + "级")
    pc = (profile.get("campus") or "").strip()
    if pc and pc in campus:
        rel += 0.08
        why.append(pc + "校区")
    tags = profile.get("tags") or []
    if row["category"] in tags:
        rel += 0.12
        why.append("你关注「" + row["category"] + "」")
    if fb > 0:
        rel += min(0.1, 0.03 * fb)
        why.append("你标记过「有用」")
    elif fb < 0:
        rel -= min(0.25, 0.08 * abs(fb))
        why.append("你标记过「与我无关 / 日期不对」")
    return max(0.0, min(1.0, rel)), why


def score(row, profile, fb):
    rel, why = relevance(row, profile, fb)
    dl = d(row["deadline"])
    if dl:
        left = (dl - today()).days
        urg = max(0.0, min(1.0, 1 - left / 14.0)) if left >= 0 else 0.0
    else:
        urg = 0.15
    pub = d(row["publish_date"])
    rec = math.exp(-((today() - pub).days / 45.0)) if pub else 0.3
    imp = (row["importance"] or 3) / 5.0
    s = 100 * (0.40 * rel + 0.25 * urg + 0.15 * imp + 0.12 * rec + 0.08 * max(-1.0, min(1.0, fb / 5.0)))
    return round(s, 1), why, rel, urg


def sentence_diff(prev, cur, limit=6):
    """把两次抓到的正文按句子对比，只保留真正新增 / 删除的句子。"""
    from difflib import SequenceMatcher
    a = split_sentences(prev or "")
    b = split_sentences(cur or "")
    sm = SequenceMatcher(None, a, b, autojunk=False)
    added, removed = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("insert", "replace"):
            added.extend(b[j1:j2])
        if tag in ("delete", "replace"):
            removed.extend(a[i1:i2])

    def clean(xs):
        out = []
        for s in xs:
            s = (s or "").strip()
            if len(s) >= 6 and s not in out:
                out.append(s[:200])
        return out[:limit]

    pt, ct = (prev or "").replace(" ", ""), (cur or "").replace(" ", "")
    added = [s for s in added if s.replace(" ", "") not in pt]
    removed = [s for s in removed if s.replace(" ", "") not in ct]
    added, removed = clean(added), clean(removed)
    return {"added": added, "removed": removed,
            "added_count": len(added), "removed_count": len(removed),
            "changed": bool(added or removed)}

def ics_escape(s):
    s = s or ""
    s = s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return re.sub(r"[\r\n]+", " ", s)


def ics_fold(line):
    """RFC 5545: fold lines longer than 75 octets without splitting a UTF-8 char."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    out, buf, size = [], [], 0
    limit = 75
    for ch in line:
        b = len(ch.encode("utf-8"))
        if size + b > limit:
            out.append("".join(buf))
            buf, size = [" "], 1
            limit = 75
        buf.append(ch)
        size += b
    out.append("".join(buf))
    return "\r\n".join(out)


def ics_vevent(uid, date_iso, end_iso, summary, desc, url, alarm_desc):
    d0 = (date_iso or "").replace("-", "")
    if not d0:
        return []
    d1 = (end_iso or date_iso or "").replace("-", "")
    if d1 < d0:
        d1 = d0
    try:
        from datetime import date as _d, timedelta as _td
        d1 = (_d(int(d1[:4]), int(d1[4:6]), int(d1[6:8])) + _td(days=1)).strftime("%Y%m%d")
    except Exception:
        d1 = d0
    lines = ["BEGIN:VEVENT", "UID:" + uid,
             "DTSTAMP:" + datetime.utcnow().strftime("%Y%m%dT%H%M%SZ"),
             "DTSTART;VALUE=DATE:" + d0, "DTEND;VALUE=DATE:" + d1,
             "SUMMARY:" + ics_escape(summary), "DESCRIPTION:" + ics_escape(desc),
             "URL:" + (url or "")]
    if alarm_desc:
        lines += ["BEGIN:VALARM", "TRIGGER:-P1D", "ACTION:DISPLAY",
                  "DESCRIPTION:" + ics_escape(alarm_desc)[:60], "END:VALARM"]
    lines.append("END:VEVENT")
    return lines


def handler_factory():
    class H(BaseHTTPRequestHandler):
        server_version = "XiaoshiSEU/1.0"

        def log_message(self, fmt, *args):
            pass


        def _send(self, code, body, ctype="application/json; charset=utf-8", cache="no-store", extra=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            enc = ""
            gz = self.headers.get("Accept-Encoding", "") or ""
            if (code == 200 and len(body) >= 1024 and "gzip" in gz
                    and (ctype.startswith("text/") or ctype.startswith("application/json")
                         or ctype.startswith("application/javascript")
                         or ctype.startswith("application/atom") or ctype.startswith("application/xml"))):
                try:
                    body = gzip.compress(body, 6)
                    enc = "gzip"
                except Exception:
                    enc = ""
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            if enc:
                self.send_header("Content-Encoding", enc)
                self.send_header("Vary", "Accept-Encoding")
            for k, v in (extra or []):
                self.send_header(k, v)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False))

        def do_GET(self):
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            qs = urllib.parse.parse_qs(parsed.query)
            params = {k: v[0] for k, v in qs.items()}
            try:
                if path in ("/list", "/list.html"):
                    conn = db.init_db()
                    try:
                        return self.html_list(conn, params)
                    finally:
                        conn.close()
                if path in ("/feed.xml", "/rss.xml"):
                    conn = db.init_db()
                    try:
                        return self.feed(conn, params)
                    finally:
                        conn.close()
                if path in ("/weekly.md", "/api/weekly.md"):
                    from app import db as _db
                    conn = _db.init_db()
                    try:
                        w = self.weekly(conn, params)
                    finally:
                        conn.close()
                    data = w["markdown"].encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Disposition", "attachment; filename=\"xiaoshi-weekly.md\"")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if path in ("/export.csv", "/api/export.csv"):
                    conn = db.init_db()
                    try:
                        data, n = self.export_csv(conn, params)
                    finally:
                        conn.close()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", "attachment; filename=\"xiaoshi-notices.csv\"")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if path.startswith("/api/"):
                    return self.api(path, params)
                return self.static(path)
            except BrokenPipeError:
                pass
            except Exception as e:
                self._json({"error": type(e).__name__, "message": str(e)}, 500)

        def do_POST(self):
            parsed = urllib.parse.urlsplit(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                payload = {}
            try:
                if parsed.path == "/api/feedback":
                    kind = str(payload.get("kind") or "view")
                    if kind not in ("useful", "deadline_wrong", "not_mine", "done", "restore", "view"):
                        return self._json({"error": "unknown kind"}, 400)
                    if not payload.get("notice_id"):
                        return self._json({"error": "notice_id required"}, 400)
                    conn = db.init_db()
                    conn.execute("INSERT INTO feedback(notice_id,kind,value,created_at) VALUES(?,?,?,?)",
                                 (int(payload["notice_id"]), kind,
                                  str(payload.get("value", ""))[:200], db.now()))
                    conn.commit()
                    conn.close()
                    return self._json({"ok": True})
                if parsed.path == "/api/refresh":
                    if REFRESH["running"]:
                        return self._json({"started": False, "state": REFRESH})
                    threading.Thread(target=_run_refresh, daemon=True).start()
                    return self._json({"started": True, "state": REFRESH})
                if parsed.path == "/api/ai/config":
                    conn = db.init_db()
                    pv = str(payload.get("provider") or db.get_setting(conn, "ai_provider") or "").strip()
                    if pv not in assistant.PROVIDER_PRESETS:
                        return self._json({"error": "unknown provider"}, 400)
                    db.set_setting(conn, "ai_provider", pv)
                    for k, field in (("ai_model", "model"), ("ai_base_url", "base_url"), ("ai_key", "api_key")):
                        v = str(payload.get(field) or "").strip()
                        if v:
                            db.set_setting(conn, k, v)
                    st_ = self.ai_test(conn)
                    return self._json({"ok": True, "test": st_})
                if parsed.path in ("/api/ai/chat", "/api/ai/assistant", "/api/ai/test"):
                    return self.api(parsed.path, payload)
                return self._json({"error": "not found"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 500)

        def boot_fragment(self, conn):
            """首屏真实内容：没有 JS 也能看到今天的通知，JS 到位后整块被替换。"""
            today = date.today().isoformat()
            try:
                total = conn.execute("SELECT COUNT(*) c FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态'").fetchone()["c"]
                soon = conn.execute("SELECT COUNT(*) c FROM notices WHERE status='active' AND deadline BETWEEN date('now') AND date('now','+14 day')").fetchone()["c"]
                base = ("SELECT * FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' ")
                rows = conn.execute(base + "AND deadline BETWEEN date('now') AND date('now','+21 day') "
                                    "ORDER BY deadline ASC LIMIT 5").fetchall()
                seen = {r["id"] for r in rows}
                for r in conn.execute(base + "ORDER BY COALESCE(publish_date,'') DESC, id DESC LIMIT 14"):
                    if len(rows) >= 8:
                        break
                    if r["id"] not in seen:
                        rows.append(r)
                        seen.add(r["id"])
            except sqlite3.Error:
                return ""
            out = ['<div class="boot"><div class="boot-head"><b>今天，学校发了 ', str(total), ' 条通知</b>',
                   '<span>其中 ', str(soon), ' 条在两周内截止</span></div><div class="boot-list">']
            for r in rows:
                dl = '<span class="boot-dl">' + escape(str(r["deadline"])) + ' 截止</span>' if r["deadline"] else ""
                out.append('<a class="boot-note" href="#/n/' + str(r["id"]) + '"><b>' + escape(r["title"] or "") + '</b>' +
                           '<span class="boot-meta">' + escape(r["source_name"] or "") + " · " + escape(str(r["publish_date"] or "")) + dl + '</span></a>')
            out.append('</div><p class="boot-hint">页面脚本加载后会自动换成完整视图。</p></div>')
            return "".join(out)
        def static(self, path):
            if path in ("/", ""):
                path = "/index.html"
            fp = (WEB_DIR / path.lstrip("/")).resolve()
            if not str(fp).startswith(str(WEB_DIR.resolve())) or not fp.is_file():
                return self._send(404, "not found", "text/plain; charset=utf-8")
            ctype = MIME.get(fp.suffix, "application/octet-stream")
            stt = fp.stat()
            etag = chr(34) + ("%d-%d" % (int(stt.st_mtime), stt.st_size)) + chr(34)
            if self.headers.get("If-None-Match") == etag:
                return self._send(304, b"", ctype, cache="no-cache", extra=[("ETag", etag)])
            data = fp.read_bytes()
            if path in ("/index.html", "/"):
                conn = db.init_db()
                try:
                    frag = self.boot_fragment(conn)
                finally:
                    conn.close()
                data = data.replace(b"<!--BOOT-->", frag.encode("utf-8"))
            self._send(200, data, ctype, cache="no-cache", extra=[("ETag", etag)])

        def api(self, path, p):
            conn = db.init_db()
            try:
                if path == "/api/health":
                    return self._json({"ok": True, "time": db.now()})
                if path == "/api/meta":
                    return self._json(self.meta(conn))
                if path == "/api/notices":
                    return self._json(self.list_notices(conn, p))
                if path == "/api/snapshot":
                    return self._json(self.snapshot(conn))
                if path == "/api/digest":
                    return self._json(self.digest(conn, p))
                if path == "/api/todos":
                    return self._json(self.todos(conn, p))
                if path == "/api/refresh":
                    return self._json(REFRESH)
                if path in ("/api/export.csv", "/export.csv"):
                    data, n = self.export_csv(conn, p)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", "attachment; filename=\"xiaoshi-notices.csv\"")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if path in ("/api/export.json", "/export.json"):
                    rows = self.export_rows(conn, p)
                    return self._json({"total": len(rows), "generated": db.now(), "items": rows})
                if path == "/api/weekly":
                    return self._json(self.weekly(conn, p))
                if path in ("/weekly.md", "/api/weekly.md"):
                    w = self.weekly(conn, p)
                    data = w["markdown"].encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Disposition", "attachment; filename=\"xiaoshi-weekly.md\"")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if path == "/api/stats":
                    return self._json(self.stats(conn))
                if path == "/api/ask":
                    return self._json(self.ask(conn, p))
                if path == "/api/ai/status":
                    return self._json(self.ai_config_dict(conn))
                if path == "/api/ai/test":
                    return self._json(self.ai_test(conn))
                if path == "/api/ai/chat":
                    return self._json(self.ai_chat(conn, p))
                if path == "/api/ai/assistant":
                    return self._json(self.ai_assistant(conn, p))
                if path == "/api/calendar.ics":
                    return self.calendar(conn, p)
                m_ics = re.match(r"^/api/notices/(\d+)\.ics$", path)
                if m_ics:
                    return self.notice_ics(conn, int(m_ics.group(1)))
                m = re.match(r"^/api/notices/(\d+)$", path)
                if m:
                    return self._json(self.detail(conn, int(m.group(1))))
            finally:
                conn.close()
            return self._json({"error": "not found"}, 404)

        def meta(self, conn):
            src = [dict(r) for r in conn.execute(
                "SELECT id,name,dept,homepage,category,last_run_at,last_status,notice_count,ok_runs,fail_runs "
                "FROM sources WHERE enabled=1 ORDER BY notice_count DESC")]
            cats = [dict(r) for r in conn.execute(
                "SELECT category, COUNT(*) c FROM notices WHERE status='active' GROUP BY category ORDER BY c DESC")]
            run = conn.execute("SELECT MAX(finished_at) f FROM crawl_runs").fetchone()
            st = db.stats(conn)
            outdated = conn.execute("SELECT COUNT(*) c FROM notices WHERE publish_date < date('now','-180 day')").fetchone()["c"]
            last = run["f"] if run else None
            fresh = None
            if last:
                try:
                    fresh = round((datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S")).total_seconds() / 60)
                except ValueError:
                    fresh = None
            bad = 0
            for s in src:
                runs = conn.execute("SELECT status, fetched, failed, finished_at, note FROM crawl_runs "
                                    "WHERE source_id=? ORDER BY id DESC LIMIT 6", (s["id"],)).fetchall()
                streak, first_note = 0, ""
                for r in runs:
                    if r["status"] == "ok" and (r["fetched"] or 0) > 0:
                        break
                    streak += 1
                    if not first_note:
                        first_note = (r["note"] or "").strip()
                s["fail_streak"] = streak
                days = None
                if s["last_run_at"]:
                    try:
                        days = (datetime.now() - datetime.strptime(s["last_run_at"][:19], "%Y-%m-%d %H:%M:%S")).days
                    except ValueError:
                        days = None
                s["stale_days"] = days
                if streak >= 2:
                    s["state"] = "bad"
                    s["reason"] = "连续 %d 次没抓到内容，页面结构可能变了" % streak
                    bad += 1
                elif runs and (runs[0]["failed"] or 0) > 0 and (runs[0]["status"] or "") == "ok":
                    # 抓到了内容，但有个别详情页打不开：状态仍是正常，把这件事说出来
                    s["state"] = "ok"
                    s["partial"] = True
                    s["reason"] = "本次有 %d 个页面没抓到，其余 %d 条正常" % (runs[0]["failed"], runs[0]["fetched"] or 0)
                elif streak == 1:
                    s["state"] = "warn"
                    s["reason"] = "最近一次抓取异常" + ("（%s）" % first_note[:60] if first_note else "")
                elif days is not None and days >= 3:
                    s["state"] = "warn"
                    s["reason"] = "已 %d 天没有成功抓取" % days
                else:
                    s["state"] = "ok"
                    s["reason"] = ""
            return {"sources": src, "sources_bad": bad, "categories": cats, "stats": st, "last_crawl": last,
                    "fresh_minutes": fresh, "refresh": REFRESH, "today": today().isoformat(),
                    "outdated": outdated, "categories_all": config.CATEGORIES}

        def snapshot(self, conn):
            rows = conn.execute(
                "SELECT id,title,summary,source_name AS source,category,publish_date,deadline,importance,url "
                "FROM notices WHERE status='active' ORDER BY publish_date DESC, id DESC LIMIT 400"
            ).fetchall()
            items = [dict(r) for r in rows]
            return {"generated": db.now(), "total": len(items), "items": items}

        def list_notices(self, conn, p):
            q = (p.get("q") or "").strip()
            where, args = ["n.status='active'"], []
            if not p.get("q") and not p.get("category") and p.get("all") != "1":
                where.append("IFNULL(n.category,'')<>'校内动态'")
            if p.get("category") and p["category"] != "全部":
                where.append("n.category=?")
                args.append(p["category"])
            if p.get("source"):
                where.append("n.source_id=?")
                args.append(p["source"])
            if p.get("campus"):
                where.append("n.campus_json LIKE ?")
                args.append('%' + p["campus"] + '%')
            if p.get("audience"):
                where.append("n.audience_json LIKE ?")
                args.append('%' + p["audience"] + '%')
            if p.get("days"):
                where.append("n.publish_date >= date('now', ?)")
                args.append("-" + str(int(p["days"])) + " day")
            if p.get("deadline") == "1":
                where.append("n.deadline IS NOT NULL")
                if p.get("hist") != "1":
                    where.append("n.deadline >= date('now','-1 day')")
            if p.get("event") == "1":
                where.append("n.event_date IS NOT NULL")
                if p.get("hist") != "1":
                    where.append("n.event_date >= date('now','-1 day')")
            if p.get("importance"):
                where.append("n.importance >= ?")
                args.append(int(p["importance"]))
            where_sql = " AND ".join(where)
            q_terms = []
            if q:
                toks = query_tokens(q)
                q_terms = toks
                if len(toks) >= 1:
                    match = " AND ".join('"' + t.replace('"', '""') + '"' for t in toks[:8])
                    sql = ("SELECT n.*, bm25(notices_fts,10.0,1.0) AS rank FROM notices_fts "
                           "JOIN notices n ON n.id=notices_fts.rowid WHERE notices_fts MATCH ? AND " + where_sql +
                           " ORDER BY rank LIMIT 400")
                    try:
                        rows = conn.execute(sql, [match] + args).fetchall()
                    except sqlite3.OperationalError:
                        rows = conn.execute(
                            "SELECT n.* FROM notices n WHERE " + where_sql +
                            " AND (n.title LIKE ? OR n.body_text LIKE ?) LIMIT 400",
                            args + ['%' + q + '%', '%' + q + '%']).fetchall()
                else:
                    rows = []
            else:
                rows = conn.execute("SELECT n.* FROM notices n WHERE " + where_sql +
                                    " ORDER BY n.publish_date DESC LIMIT 400", args).fetchall()
            unread = p.get("unread") == "1"
            read_set = set()
            all_total = None
            if unread:
                all_total = len(rows)
                for x in (p.get("read_ids") or "").split(","):
                    x = x.strip()
                    if x.isdigit():
                        read_set.add(int(x))
                if read_set:
                    rows = [r for r in rows if r["id"] not in read_set]
            profile = {"role": p.get("role", ""), "grade": p.get("grade", ""),
                       "campus": p.get("campus_ref", ""), "tags": [x for x in (p.get("tags") or "").split(",") if x]}
            fb = self.feedback_counts(conn, [r["id"] for r in rows])
            out = []
            for r in rows:
                sc, why, rel, urg = score(r, profile, fb.get(r["id"], 0))
                item = notice_brief(r, q)
                item.update({"score": sc, "why": why, "relevance": round(rel, 2), "urgency": round(urg, 2)})
                if q_terms:
                    t = (r["title"] or "").lower()
                    b = (r["body_text"] or "").lower()
                    th = sum(1 for x in q_terms if x in t)
                    bh = sum(1 for x in q_terms if x in b)
                    item["match"] = {"title": th, "body": bh, "total": th * 2 + bh,
                                     "terms": [x for x in q_terms if x in t or x in b][:8]}
                out.append(item)
            sort = p.get("sort") or ("relevance" if q_terms else "smart")
            if sort == "relevance":
                out.sort(key=lambda x: ((x.get("match") or {}).get("total", 0), x["score"], x["publish_date"] or ""), reverse=True)
            elif sort == "new":
                out.sort(key=lambda x: (x["publish_date"] or "", x["id"]), reverse=True)
            elif sort == "deadline":
                out.sort(key=lambda x: (x["deadline"] or "9999", -x["score"]))
            elif sort == "important":
                out.sort(key=lambda x: (x["importance"], x["publish_date"] or ""), reverse=True)
            else:
                out.sort(key=lambda x: (x["score"], x["publish_date"] or ""), reverse=True)
            total = len(out)
            page = max(1, int(p.get("page", 1)))
            size = min(50, max(1, int(p.get("size", 20))))
            page_items = out[(page - 1) * size: page * size]
            peers = peers_of(conn)
            for it in page_items:
                ids = peers.get(it["id"]) or []
                it["peers"] = len(ids)
            payload = {"total": total, "page": page, "size": size,
                       "items": page_items, "q": q}
            if unread:
                payload["unread"] = True
                payload["all_total"] = all_total
            if total == 0 and q:
                payload["suggestions"] = {
                    "terms": suggest_terms(conn, q),
                    "categories": suggest_categories(q),
                }
            return payload

        def todos(self, conn, p):
            """把所有“有明确动作”的通知摊成一张待办清单；已完成的默认收起。"""
            want_hidden = p.get("hidden") == "1"
            done = self.done_ids(conn)
            rows = conn.execute(
                "SELECT n.* FROM notices n WHERE n.status='active' AND IFNULL(n.category,'')<>'校内动态' "
                "AND IFNULL(n.actions_json,'') NOT IN ('','[]') "
                "AND (n.deadline IS NULL OR n.deadline >= date('now','-3 day')) "
                "ORDER BY n.deadline IS NULL, n.deadline ASC LIMIT 400").fetchall()
            out, hidden_total = [], 0
            for r in rows:
                acts = loads(r["actions_json"], [])
                if not acts:
                    continue
                finished = r["id"] in done
                if finished:
                    hidden_total += 1
                if finished != want_hidden:
                    continue
                b = notice_brief(r)
                dl = r["deadline"]
                b["days_left"] = (d(dl) - today()).days if dl else None
                b["actions"] = acts[:4]
                b["deadline_text"] = r["deadline_text"]
                out.append(b)
            return {"total": len(out), "items": out, "hidden": hidden_total,
                    "hidden_mode": want_hidden, "today": today().isoformat()}

        def feedback_counts(self, conn, ids):
            """只统计真正表达态度的反馈：有用 +1，日期不对 / 与我无关 -1，浏览不算。"""
            if not ids:
                return {}
            marks = ",".join("?" * len(ids))
            rows = conn.execute(
                "SELECT notice_id, SUM(CASE WHEN kind='useful' THEN 1 "
                "WHEN kind IN ('deadline_wrong','not_mine') THEN -1 ELSE 0 END) c "
                "FROM feedback WHERE notice_id IN (" + marks + ") GROUP BY notice_id", ids).fetchall()
            return {r["notice_id"]: r["c"] for r in rows if r["c"]}

        def done_ids(self, conn):
            """用户点过“整条完成”、且之后没有撤销的通知。"""
            rows = conn.execute(
                "SELECT notice_id FROM feedback f WHERE kind='done' AND id=("
                "SELECT MAX(id) FROM feedback WHERE notice_id=f.notice_id AND kind IN ('done','restore'))").fetchall()
            return {r["notice_id"] for r in rows}

        def detail(self, conn, nid):
            r = conn.execute("SELECT * FROM notices WHERE id=?", (nid,)).fetchone()
            if r is None:
                return {"error": "not found"}
            item = notice_brief(r)
            item.update({
                "body_text": r["body_text"] or "",
                "deadline_text": r["deadline_text"], "deadline_conf": r["deadline_conf"],
                "event_text": r["event_text"],
                "events": loads(r["events_json"], []),
                "actions": loads(r["actions_json"], []), "materials": loads(r["materials_json"], []),
                "attachments": attach_items(loads(r["attachments_json"], [])),
                "versions": [dict(v) for v in conn.execute(
                    "SELECT version,captured_at,title,length(body_text) bl FROM notice_versions WHERE notice_id=? ORDER BY id DESC LIMIT 5",
                    (nid,))],
                "related": related_of(conn, r),
            })
            prev = conn.execute("SELECT version, captured_at, body_text FROM notice_versions "
                                "WHERE notice_id=? ORDER BY id DESC LIMIT 1", (nid,)).fetchone()
            if prev and (prev["body_text"] or "").strip():
                item["diff"] = sentence_diff(prev["body_text"], r["body_text"] or "")
                item["diff"]["from_version"] = prev["version"]
                item["diff"]["captured_at"] = prev["captured_at"]
            else:
                item["diff"] = {"changed": False, "added": [], "removed": [], "reason": "还没有历史版本"}
            peer_ids = (peers_of(conn).get(nid) or [])[:6]
            if peer_ids:
                marks = ",".join("?" * len(peer_ids))
                item["same_event"] = [notice_brief(x) for x in conn.execute(
                    "SELECT * FROM notices WHERE id IN (" + marks + ") ORDER BY publish_date DESC", peer_ids)]
                item["peers"] = len(peer_ids)
            else:
                item["same_event"] = []
                item["peers"] = 0
            tk = topic_key(r["title"] or "")
            fam = []
            if len(tk) >= 8:
                for x in conn.execute("SELECT * FROM notices WHERE status='active' AND id<>? AND category=? ORDER BY publish_date ASC", (nid, r["category"])):
                    if topic_key(x["title"] or "") != tk:
                        continue
                    b = notice_brief(x)
                    b["stage"] = stage_of(x["title"] or "")
                    fam.append(b)
            item["family"] = fam[:8]
            return item

        def week_plan(self, conn, p):
            """把未来 N 天的截止与安排排成一条日程带：哪天空、哪天挤，一眼能看出来。"""
            span = min(14, max(3, int(p.get("days", 7))))
            t0 = today()
            dates = [t0 + timedelta(days=i) for i in range(span)]
            lo, hi = dates[0].isoformat(), dates[-1].isoformat()
            bucket = {d.isoformat(): {"deadline": [], "event": []} for d in dates}
            items = []
            for r in conn.execute(
                "SELECT id, title, deadline FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' "
                "AND deadline BETWEEN ? AND ? ORDER BY deadline ASC", (lo, hi)).fetchall():
                d = r["deadline"]
                if d in bucket:
                    bucket[d]["deadline"].append(r["title"])
                    items.append({"id": r["id"], "title": r["title"], "type": "deadline", "date": d})
            ev_sql = ("SELECT id, title, events_json, event_date, event_kind FROM notices WHERE status='active' "
                      "AND IFNULL(category,'')<>'校内动态' AND (event_date IS NOT NULL OR IFNULL(events_json,'[]') NOT IN ('', '[]'))")
            for r in conn.execute(ev_sql).fetchall():
                evs = loads(r["events_json"], [])
                if not evs and r["event_date"]:
                    evs = [{"date": r["event_date"], "kind": r["event_kind"]}]
                for e in evs:
                    d, end = e.get("date"), e.get("end")
                    if not d:
                        continue
                    live = bool(end and d < lo and end >= lo)
                    if live and lo in bucket:
                        bucket[lo]["event"].append(r["title"])
                        items.append({"id": r["id"], "title": r["title"], "type": "event",
                                      "kind": e.get("kind") or r["event_kind"] or "活动", "date": lo})
                    if d in bucket:
                        bucket[d]["event"].append(r["title"])
                        items.append({"id": r["id"], "title": r["title"], "type": "event",
                                      "kind": e.get("kind") or r["event_kind"] or "活动", "date": d})
            order = {d.isoformat(): i for i, d in enumerate(dates)}
            items.sort(key=lambda x: (x["date"], 0 if x["type"] == "deadline" else 1))
            out_days = []
            for d in dates:
                k = d.isoformat()
                out_days.append({"date": k, "weekday": "一二三四五六日"[d.weekday()],
                                 "deadline": bucket[k]["deadline"], "event": bucket[k]["event"],
                                 "count": len(bucket[k]["deadline"]) + len(bucket[k]["event"])})
            dl_n = sum(len(x["deadline"]) for x in out_days)
            ev_n = sum(len(x["event"]) for x in out_days)
            return {"span": span, "start": lo, "end": hi, "today": t0.isoformat(),
                    "days": out_days, "items": items[:10], "deadlines": dl_n, "events": ev_n,
                    "next": items[0] if items else None, "total": dl_n + ev_n}

        def digest(self, conn, p):
            t = today().isoformat()
            new_today = conn.execute("SELECT COUNT(*) c FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' AND publish_date=?", (t,)).fetchone()["c"]
            week = conn.execute("SELECT COUNT(*) c FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' AND publish_date>=date('now','-7 day')").fetchone()["c"]
            urgent_rows = conn.execute(
                "SELECT * FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' AND deadline IS NOT NULL AND deadline>=date('now') "
                "AND deadline<=date('now','+14 day') ORDER BY deadline ASC LIMIT 8").fetchall()
            imp_rows = conn.execute(
                "SELECT * FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' AND importance>=4 AND publish_date>=date('now','-21 day') "
                "ORDER BY importance DESC, publish_date DESC LIMIT 5").fetchall()
            today_rows = conn.execute(
                "SELECT * FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' AND publish_date=? ORDER BY importance DESC LIMIT 4", (t,)).fetchall()
            profile = {"role": p.get("role", ""), "grade": p.get("grade", ""),
                       "campus": p.get("campus_ref", ""), "tags": [x for x in (p.get("tags") or "").split(",") if x]}
            def pack(rows):
                out = []
                for r in rows:
                    it = notice_brief(r)
                    sc, why, rel, urg = score(r, profile, 0)
                    it.update({"score": sc, "why": why})
                    out.append(it)
                return out
            hour = datetime.now().hour
            greet = "早上好" if hour < 11 else ("中午好" if hour < 14 else ("下午好" if hour < 18 else "晚上好"))
            ev_rows = conn.execute(
                "SELECT * FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' AND event_date BETWEEN date('now') AND date('now','+10 day') "
                "ORDER BY event_date ASC LIMIT 8").fetchall()
            return {
                "date": t, "weekday": "一二三四五六日"[today().weekday()], "greeting": greet,
                "week": self.week_plan(conn, p),
                "events": [notice_brief(r) for r in ev_rows],
                "new_today": new_today, "new_week": week,
                "urgent": pack(urgent_rows), "important": pack(imp_rows), "today": pack(today_rows),
                "upcoming7": conn.execute("SELECT COUNT(*) c FROM notices WHERE status='active' AND IFNULL(category,'')<>'校内动态' AND deadline BETWEEN date('now') AND date('now','+7 day')").fetchone()["c"],
                "total": db.stats(conn)["total"],
            }

        def export_rows(self, conn, p):
            """导出可直接分析的原始数据：默认排除校内动态，all=1 时全量。"""
            base = "status='active'"
            args = []
            if p.get("all") not in ("1", "true"):
                base += " AND IFNULL(category,'')<>'校内动态'"
            if p.get("category"):
                base += " AND category=?"
                args.append(p["category"])
            if p.get("source"):
                base += " AND source_id=?"
                args.append(p["source"])
            rows = conn.execute("SELECT * FROM notices WHERE " + base + " ORDER BY COALESCE(publish_date, '') DESC, id DESC", args).fetchall()
            out = []
            for r in rows:
                out.append({
                    "id": r["id"], "title": r["title"], "source": r["source_name"] or r["source_id"],
                    "category": r["category"] or "其他", "publish_date": r["publish_date"],
                    "deadline": r["deadline"], "importance": r["importance"],
                    "event_date": r["event_date"], "event_kind": r["event_kind"],
                    "audience": "、".join(loads(r["audience_json"], [])),
                    "campus": "、".join(loads(r["campus_json"], [])),
                    "summary": r["summary"] or "",
                    "actions": " | ".join(loads(r["actions_json"], [])),
                    "url": r["url"],
                })
            return out

        def export_csv(self, conn, p):
            import csv
            import io
            rows = self.export_rows(conn, p)
            cols = ["id", "title", "source", "category", "publish_date", "deadline",
                    "importance", "event_date", "event_kind", "audience", "campus", "summary", "actions", "url"]
            buf = io.StringIO()
            buf.write("\ufeff")
            w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)
            return buf.getvalue().encode("utf-8"), len(rows)
        def weekly(self, conn, p):
            """把最近 N 天的新通知、临近截止与安排整理成一页可复制/可打印的简报。"""
            days = min(90, max(1, int(p.get("days", 7))))
            since = (today() - timedelta(days=days - 1)).isoformat()
            span = "%s ~ %s" % (since[5:].replace("-", "/"), today().isoformat()[5:].replace("-", "/"))
            base = "status='active' AND IFNULL(category,'')<>'校内动态'"
            new_rows = conn.execute("SELECT * FROM notices WHERE " + base + " AND publish_date>=? ORDER BY importance DESC, publish_date DESC", (since,)).fetchall()
            cats = [dict(r) for r in conn.execute(
                "SELECT category, COUNT(*) c FROM notices WHERE " + base + " AND publish_date>=? GROUP BY category ORDER BY c DESC", (since,))]
            srcs = [dict(r) for r in conn.execute(
                "SELECT source_name, COUNT(*) c FROM notices WHERE " + base + " AND publish_date>=? GROUP BY source_name ORDER BY c DESC LIMIT 5", (since,))]
            dl_rows = conn.execute("SELECT * FROM notices WHERE " + base + " AND deadline BETWEEN date('now') AND date('now',? ) "
                                   "ORDER BY deadline ASC LIMIT 8", ("+" + str(days) + " day",)).fetchall()
            ev_rows = conn.execute("SELECT * FROM notices WHERE " + base + " AND event_date BETWEEN date('now') AND date('now',?) "
                                   "ORDER BY event_date ASC LIMIT 6", ("+" + str(days) + " day",)).fetchall()
            imp_rows = conn.execute("SELECT * FROM notices WHERE " + base + " AND importance>=4 AND publish_date>=? "
                                    "ORDER BY importance DESC, publish_date DESC LIMIT 5", (since,)).fetchall()
            todo_n = conn.execute("SELECT COUNT(*) c FROM notices WHERE " + base + " AND IFNULL(actions_json,'') NOT IN ('','[]') "
                                  "AND (deadline IS NULL OR deadline>=date('now'))").fetchone()["c"]
            cat_txt = " · ".join("%s %d" % (c["category"], c["c"]) for c in cats[:5]) or "暂无"
            lines = ["# 晓事 SEU 简报 · " + span, "",
                     "这 %d 天新增 **%d 条**通知（%s），另有 %d 条待办仍在进行中。" % (days, len(new_rows), cat_txt, todo_n), ""]
            if dl_rows:
                lines.append("## 临近截止")
                for r in dl_rows:
                    lines.append("- %s %s（%s）%s" % (r["deadline"][5:], r["title"], r["category"] or "其他", r["url"]))
                lines.append("")
            if ev_rows:
                lines.append("## 考试与活动")
                for r in ev_rows:
                    lines.append("- %s [%s] %s" % (r["event_date"][5:], r["event_kind"] or "安排", r["title"]))
                lines.append("")
            if imp_rows:
                lines.append("## 值得关注")
                for r in imp_rows:
                    lines.append("- %s（%s · %s）" % (r["title"], r["source_name"], (r["publish_date"] or "")[5:]))
                lines.append("")
            lines.append("---")
            lines.append("数据来自东南大学各院部官网，仅收录公开通知；生成于 %s。" % datetime.now().strftime("%Y-%m-%d %H:%M"))
            markdown = "\n".join(lines)
            return {"days": days, "span": span, "since": since, "total": len(new_rows),
                    "new": [notice_brief(r) for r in new_rows[:12]], "categories": cats,
                    "sources": srcs,
                    "deadlines": [notice_brief(r) for r in dl_rows],
                    "events": [notice_brief(r) for r in ev_rows],
                    "important": [notice_brief(r) for r in imp_rows],
                    "todos": todo_n, "markdown": markdown}
        def stats(self, conn):
            cats = [dict(r) for r in conn.execute(
                "SELECT category, COUNT(*) c FROM notices WHERE status='active' GROUP BY category ORDER BY c DESC")]
            srcs = [dict(r) for r in conn.execute(
                "SELECT source_name, COUNT(*) c FROM notices WHERE status='active' GROUP BY source_name ORDER BY c DESC")]
            days = [dict(r) for r in conn.execute(
                "SELECT publish_date day, COUNT(*) c FROM notices WHERE status='active' AND publish_date>=date('now','-13 day') "
                "GROUP BY publish_date ORDER BY publish_date")]
            dl = [dict(r) for r in conn.execute(
                "SELECT deadline day, COUNT(*) c FROM notices WHERE status='active' AND deadline BETWEEN date('now') AND date('now','+30 day') "
                "GROUP BY deadline ORDER BY deadline")]
            return {"categories": cats, "sources": srcs, "days": days, "deadlines": dl, "total": db.stats(conn)["total"]}

        def _retrieve(self, conn, q):
            """检索 + 组引文，ask 与 /api/ai/chat 共用；返回 (cites, context, refuse)。"""
            clean = re.sub(r"[？?。！!，,]", " ", q)
            clean = re.sub(r"(请问|我想知道|帮我|查一下|有没有|哪些|什么|怎么|如何|是否|吗|呢)", " ", clean)
            toks = query_tokens(clean)
            rows = []
            if toks:
                match = " AND ".join('"' + t + '"' for t in toks[:6])
                try:
                    rows = conn.execute(
                        "SELECT n.*, bm25(notices_fts,10.0,1.0) rank FROM notices_fts JOIN notices n ON n.id=notices_fts.rowid "
                        "WHERE notices_fts MATCH ? AND n.status='active' ORDER BY rank LIMIT 6", (match,)).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            if not rows and len(toks) > 2:
                or_expr = " OR ".join('"' + t + '"' for t in toks[:8])
                cand = []
                try:
                    cand = conn.execute(
                        "SELECT n.*, bm25(notices_fts,10.0,1.0) rank FROM notices_fts JOIN notices n ON n.id=notices_fts.rowid "
                        "WHERE notices_fts MATCH ? AND n.status='active' ORDER BY rank LIMIT 20", (or_expr,)).fetchall()
                except sqlite3.OperationalError:
                    cand = []
                need = max(3, int(len(toks) * 0.5 + 0.999))
                rows = [r for r in cand
                        if sum(1 for t in toks if t in ((r["title"] or "") + (r["body_text"] or "")).lower()) >= need][:6]
            if not rows:
                return [], [], "no_match"
            rows = [r for r in rows if len(r["body_text"] or "") > 30][:4]
            if not rows:
                return [], [], "no_body"
            ask_deadline = any(w in q for w in ["截止", "什么时候", "几号", "日期", "时间", "ddl"])
            parts, cites = [], []
            for i, r in enumerate(rows, 1):
                dl = r["deadline"]
                sent = ""
                if ask_deadline and dl:
                    sent = "截止时间：" + dl + "。" + (("原文：" + r["deadline_text"]) if r["deadline_text"] else "")
                if not sent:
                    body = (r["body_text"] or "").replace("\n", " ")
                    sent = body[:120] + ("…" if len(body) > 120 else "")
                parts.append("[" + str(i) + "] 《" + r["title"] + "》" + ("（" + r["publish_date"] + "）" if r["publish_date"] else "") + "：" + sent)
                cites.append({"n": i, "id": r["id"], "title": r["title"], "url": r["url"],
                              "source": r["source_name"], "publish_date": r["publish_date"],
                              "deadline": dl, "quote": sent[:220]})
            return cites, "\n\n".join(parts), ""

        def ask(self, conn, p):
            q = (p.get("q") or "").strip()
            if len(q) < 2:
                return {"refused": True, "mode": "too_short", "suggestions": ["期末考试安排", "奖学金申请", "四六级报名"],
                        "answer": "请把问题说得更具体一点，例如“期末考试安排在哪里查？”", "citations": []}
            cites, context, refuse = self._retrieve(conn, q)
            if refuse == "no_match":
                cand_kw = [s for s in question_keywords(q) if s != q]
                sugg = cand_kw or ["期末考试安排", "奖学金申请", "图书馆讲座"]
                return {"refused": True, "mode": "no_match", "suggestions": sugg or ["期末考试", "奖学金", "讲座"],
                        "answer": "已收录的官方通知里没有找到能支撑这个问题的内容。为避免编造，我不做推测——可以换个关键词，或直接去“关于数据”查看已覆盖的来源。",
                        "citations": []}
            if refuse == "no_body":
                return {"refused": True, "mode": "no_body", "suggestions": ["期末考试", "奖学金", "讲座"],
                        "answer": "命中的通知正文为空，暂时无法据此回答。", "citations": []}
            head = "根据已收录的 " + str(len(cites)) + " 条官方通知："
            return {"refused": False, "mode": "answer", "answer": head + "\n\n" + context, "citations": cites,
                    "confidence": "high" if len(cites) >= 2 else "medium"}

        def ai_config_dict(self, conn):
            pv = db.get_setting(conn, "ai_provider") or ""
            cfg = {"configured": False, "provider": pv, "model": "", "base_url": "", "key_set": False,
                   "masked_key": ""}
            if not pv:
                return cfg
            preset = assistant.PROVIDER_PRESETS.get(pv, {})
            model = db.get_setting(conn, "ai_model") or preset.get("model", "")
            base = db.get_setting(conn, "ai_base_url") or preset.get("base_url", "")
            key = db.get_setting(conn, "ai_key") or ("ollama" if pv == "ollama" else "")
            cfg.update({"configured": bool(base and model and key), "model": model, "base_url": base,
                        "key_set": bool(key), "masked_key": (key[:3] + "…" + key[-3:]) if len(key) > 6 else "…"})
            return cfg

        def ai_chat(self, conn, p):
            q = (p.get("q") or "").strip()
            if len(q) < 2:
                return {"refused": True, "mode": "too_short", "citations": [],
                        "answer": "请把问题说得更具体一点，例如“期末考试安排在哪里查？”"}
            cfg = self.ai_config_dict(conn)
            if not cfg["configured"]:
                return {"refused": True, "mode": "not_configured", "citations": [],
                        "answer": "还没有接入模型。到「我的 → 模型接入」填服务商、API Key 并测试连接。"}
            cites, context, refuse = self._retrieve(conn, q)
            if refuse:
                return {"refused": True, "mode": refuse, "citations": [],
                        "answer": ("已收录的官方通知里没有找到能支撑这个问题的内容，AI 不做无出处的推测。可以换个关键词。"
                                   if refuse == "no_match" else "命中的通知正文为空，AI 暂时无法据此回答。")}
            sysm = ("你是晓事 SEU 的问答助手。只根据给定片段回答，答案里引用到的每句话句尾加 [n] 标记（n 为片段编号）。"
                    "片段之外的内容一律不写；若片段不足以回答，就说“片段不足，无法回答”。不要编造。")
            try:
                out = aimod.call_chat([{"role": "system", "content": sysm},
                                       {"role": "user", "content": q + "\n\n官方通知片段：\n" + context}],
                                      base_url=cfg["base_url"], api_key=db.get_setting(conn, "ai_key") or "",
                                      model=cfg["model"], timeout=100)
            except aimod.AIError as e:
                return {"refused": True, "mode": "ai_error", "citations": cites, "answer": "模型调用失败：" + str(e)}
            return {"refused": False, "mode": "ai", "answer": out["text"], "citations": cites,
                    "model": out["model"], "elapsed_ms": out["elapsed_ms"]}

        def ai_test(self, conn):
            cfg = self.ai_config_dict(conn)
            if not cfg["configured"]:
                return {"ok": False, "message": "配置不完整：需要服务商、模型与 API Key。"}
            try:
                out = aimod.call_chat([{"role": "user", "content": "只回复两个字：通了"}],
                                      base_url=cfg["base_url"], api_key=db.get_setting(conn, "ai_key") or "",
                                      model=cfg["model"], max_tokens=16, timeout=80)
                return {"ok": True, "message": "连接成功，模型回复：" + (out["text"][:40] or "(空)"), "elapsed_ms": out["elapsed_ms"]}
            except aimod.AIError as e:
                return {"ok": False, "message": str(e)}

        def ai_assistant(self, conn, p):
            cfg = self.ai_config_dict(conn)
            if not cfg["configured"]:
                return {"refused": True, "answer": "还没有接入模型。到「我的 → 模型接入」配置后即可使用助手。", "steps": []}
            q = (p.get("q") or "").strip()
            if not q:
                return {"refused": True, "answer": "请说一句你想安排的事，例如“帮我安排下周的复习”。", "steps": []}
            try:
                res = assistant.run(conn, q, cfg["base_url"], db.get_setting(conn, "ai_key") or "", cfg["model"])
            except aimod.AIError as e:
                return {"refused": True, "answer": "模型调用失败：" + str(e), "steps": []}
            db.log_chat(conn, q, res["answer"], res["model"], res["rounds"], res["steps"])
            return res

        def html_list(self, conn, p):
            from html import escape as hesc
            cat = (p.get("category") or "").strip()
            src = (p.get("source") or "").strip()
            q = (p.get("q") or "").strip()
            try:
                days = int(p.get("days", 0))
            except Exception:
                days = 0
            where = ["status='active'"]
            args = []
            if cat:
                where.append("category = ?")
                args.append(cat)
            else:
                where.append("IFNULL(category,'') <> '校内动态'")
            if src:
                where.append("source_id = ?")
                args.append(src)
            if q:
                where.append("(title LIKE ? OR IFNULL(summary,'') LIKE ?)")
                args += ["%" + q + "%", "%" + q + "%"]
            if days > 0:
                where.append("COALESCE(publish_date, substr(first_seen_at,1,10)) >= date('now', ?)")
                args.append("-" + str(days) + " day")
            rows = conn.execute(
                "SELECT id,title,url,summary,category,source_name,publish_date,deadline FROM notices WHERE "
                + " AND ".join(where)
                + " ORDER BY COALESCE(publish_date, substr(first_seen_at,1,10)) DESC, id DESC LIMIT 60",
                args).fetchall()
            cats = [r[0] for r in conn.execute(
                "SELECT category FROM notices WHERE status='active' AND IFNULL(category,'')<>'' "
                "GROUP BY category ORDER BY COUNT(*) DESC LIMIT 12")]
            srcs = [r for r in conn.execute(
                "SELECT id,name FROM sources WHERE enabled=1 ORDER BY name")]
            def qs(**kw):
                cur = dict(p)
                cur.update(kw)
                items = [(k, v) for k, v in cur.items() if v not in ("", None)]
                return "/list?" + urllib.parse.urlencode(items)
            nav = [("全部", qs(category=""))] + [(c, qs(category=c)) for c in cats]
            out = ["<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">",
                   "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">",
                   "<title>通知列表 · 晓事 SEU（无脚本版）</title>",
                   "<style>",
                   "body{margin:0;background:#fbfaf6;color:#1d2321;font:15px/1.65 -apple-system,'Segoe UI','Microsoft YaHei',sans-serif}",
                   ".wrap{max-width:820px;margin:0 auto;padding:26px 20px 60px}",
                   "h1{font:600 26px/1.3 Georgia,serif;margin:0 0 6px}",
                   ".muted{color:#6b736e;font-size:13px}",
                   "form{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0 10px}",
                   "input,select{padding:7px 10px;border:1px solid #dcd8cc;border-radius:8px;background:#fff;font-size:14px}",
                   "button{padding:7px 14px;border:0;border-radius:8px;background:#0f5a3c;color:#fff;font-size:14px;cursor:pointer}",
                   ".nav{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 20px}",
                   ".nav a{font-size:13px;padding:4px 10px;border:1px solid #dcd8cc;border-radius:999px;color:#2d4a3d;text-decoration:none}",
                   ".nav a.on{background:#0f5a3c;color:#fff;border-color:#0f5a3c}",
                   "article{padding:14px 0;border-bottom:1px solid #e8e4d8}",
                   "article a.t{color:#12352a;text-decoration:none;font-weight:600}",
                   "article a.t:hover{text-decoration:underline}",
                   "p.sum{margin:6px 0 8px;color:#4a5450;font-size:14px}",
                   ".meta{font-size:12.5px;color:#6b736e;display:flex;gap:10px;flex-wrap:wrap}",
                   ".dl{color:#b3541e;font-weight:600}",
                   "footer{margin-top:26px;font-size:13px;color:#6b736e}",
                   "</style></head><body><div class=\"wrap\">",
                   "<h1>通知列表</h1>",
                   "<p class=\"muted\">晓事 SEU 的无脚本视图：可直接用 wget / curl / 屏幕阅读器读取，共 <b>" + str(len(rows)) + "</b> 条"
                   + ("（当前筛选）" if (cat or q or src or days) else "") + "。</p>",
                   "<form method=\"get\" action=\"/list\"><input type=\"search\" name=\"q\" value=\"" + hesc(q) + "\" placeholder=\"关键词\">",
                   "<select name=\"category\"><option value=\"\">全部分类</option>" + "".join(
                       "<option" + (" selected" if c == cat else "") + " value=\"" + hesc(c) + "\">" + hesc(c) + "</option>" for c in cats) + "</select>",
                   "<select name=\"source\"><option value=\"\">全部来源</option>" + "".join(
                       "<option" + (" selected" if sid == src else "") + " value=\"" + hesc(sid) + "\">" + hesc(name) + "</option>" for sid, name in srcs) + "</select>",
                   "<select name=\"days\"><option value=\"0\">不限时间</option>" + "".join(
                       "<option value=\"" + str(d) + "\"" + (" selected" if days == d else "") + ">近 " + str(d) + " 天</option>" for d in (7, 30, 90, 365)) + "</select>",
                   "<button type=\"submit\">筛选</button></form>",
                   "<div class=\"nav\">" + "".join(
                       "<a class=\"" + ("on" if (c == "全部" and not cat) or c == cat else "") + "\" href=\"" + hesc(href) + "\">" + hesc(c) + "</a>" for c, href in nav) + "</div>"]
            if not rows:
                out.append("<p class=\"muted\">没有匹配的通知，换个条件试试。</p>")
            for r in rows:
                dl = r["deadline"]
                meta = [hesc(r["source_name"] or ""), hesc((r["publish_date"] or "")[:10]), hesc(r["category"] or "")]
                if dl:
                    meta.append("<span class=\"dl\">截止 " + hesc(dl) + "</span>")
                out.append("<article><a class=\"t\" href=\"" + hesc(r["url"]) + "\" target=\"_blank\" rel=\"noopener\">" + hesc(r["title"]) + "</a>"
                           + "<p class=\"sum\">" + hesc((r["summary"] or "")[:110]) + "</p>"
                           + "<div class=\"meta\">" + " · ".join(meta) + "</div></article>")
            out.append("<footer>数据来自东南大学各院部官网 · <a href=\"/\">回到应用</a> · <a href=\"/feed.xml\">Atom 订阅</a> · 本页为课程作品，非官方应用</footer></div></body></html>")
            self._send(200, "\n".join(out), "text/html; charset=utf-8")

        def feed(self, conn, p):
            cat = (p.get("category") or "").strip()
            src = (p.get("source") or "").strip()
            try:
                limit = min(60, max(5, int(p.get("limit", 30))))
            except Exception:
                limit = 30
            where = ["status='active'"]
            args = []
            if cat:
                where.append("category = ?")
                args.append(cat)
            else:
                where.append("IFNULL(category,'') <> '校内动态'")
            if src:
                where.append("source_id = ?")
                args.append(src)
            rows = conn.execute(
                "SELECT id,title,url,summary,category,source_name,publish_date,deadline FROM notices WHERE "
                + " AND ".join(where)
                + " ORDER BY COALESCE(publish_date, substr(first_seen_at,1,10)) DESC, id DESC LIMIT ?",
                args + [limit]).fetchall()
            host = self.headers.get("Host") or "127.0.0.1:8765"
            root = "http://" + host + "/"
            entries = []
            for r in rows:
                updated = (r["publish_date"] or "2026-01-01") + "T00:00:00+08:00"
                desc = (r["summary"] or "").strip()
                if r["deadline"]:
                    desc = (desc + "　截止：" + r["deadline"]).strip()
                desc = (desc + "\n来源：" + (r["source_name"] or "") + "\n原文：" + r["url"]).strip()
                entries.append(
                    "  <entry>\n"
                    "    <title>" + escape("[" + (r["category"] or "通知") + "] " + r["title"]) + "</title>\n"
                    "    <link rel=\"alternate\" href=\"" + escape(r["url"]) + "\"/>\n"
                    "    <id>" + escape(root + "#/n/" + str(r["id"])) + "</id>\n"
                    "    <updated>" + updated + "</updated>\n"
                    "    <summary type=\"text\">" + escape(desc) + "</summary>\n"
                    "  </entry>\n")
            stamp = datetime.now().astimezone().isoformat(timespec="seconds")
            body = ("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
                    "<feed xmlns=\"http://www.w3.org/2005/Atom\">\n"
                    "  <title>晓事 SEU · 东南大学通知" + (" · " + escape(cat) if cat else "") + "</title>\n"
                    "  <subtitle>只收录与同学学习生活有关的官方通知，按发布时间倒序</subtitle>\n"
                    "  <link rel=\"self\" href=\"" + escape(root + "feed.xml" + ("?category=" + urllib.parse.quote(cat) if cat else "")) + "\"/>\n"
                    "  <link rel=\"alternate\" href=\"" + escape(root) + "\"/>\n"
                    "  <id>" + escape(root) + "</id>\n"
                    "  <updated>" + stamp + "</updated>\n"
                    "  <author><name>晓事 SEU</name></author>\n"
                    + "".join(entries) +
                    "</feed>\n")
            self._send(200, body, "application/atom+xml; charset=utf-8")

        def calendar(self, conn, p):
            days = min(180, max(7, int(p.get("days", 60))))
            rows = conn.execute(
                "SELECT * FROM notices WHERE status='active' AND deadline BETWEEN date('now','-1 day') AND date('now', ?) "
                "ORDER BY deadline", ("+" + str(days) + " day",)).fetchall()
            stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
            from datetime import date as _date, timedelta as _td
            lo = _date.today() - _td(days=1)
            hi = _date.today() + _td(days=days)

            def in_range(s):
                try:
                    return lo <= datetime.strptime(str(s)[:10], "%Y-%m-%d").date() <= hi
                except Exception:
                    return False

            lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Xiaoshi SEU//CN", "CALSCALE:GREGORIAN",
                     "X-WR-CALNAME:晓事 SEU 截止与安排"]
            events = []
            for r in rows:
                if r["deadline"] and in_range(r["deadline"]):
                    events.append((r["deadline"], None, r["title"], (r["summary"] or "")[:300], r["url"],
                                   "seu-" + str(r["id"]) + "@xiaoshi", "晓事 SEU：明天截止"))
            ev_rows = conn.execute(
                "SELECT * FROM notices WHERE status='active' AND (event_date IS NOT NULL OR IFNULL(events_json,'[]') NOT IN ('','[]'))").fetchall()
            for r in ev_rows:
                evs = loads(r["events_json"], [])
                if not evs and r["event_date"]:
                    evs = [{"date": r["event_date"], "end": None, "kind": r["event_kind"], "text": r["event_text"]}]
                for i, ev in enumerate(evs):
                    d = ev.get("date")
                    if not d or not in_range(d):
                        continue
                    kind = ev.get("kind") or "活动"
                    events.append((d, ev.get("end"), "[" + kind + "] " + (r["title"] or ""),
                                   (ev.get("text") or r["summary"] or "")[:300], r["url"],
                                   "seu-" + str(r["id"]) + "-e" + str(i) + "@xiaoshi",
                                   "晓事 SEU：" + kind + "提醒"))
            for date_iso, end_iso, summary, desc, url, uid, alarm in sorted(events, key=lambda x: x[0]):
                lines += ics_vevent(uid, date_iso, end_iso, summary, desc, url, alarm)
            lines.append("END:VCALENDAR")
            body = "\r\n".join(ics_fold(l) for l in lines) + "\r\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/calendar; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="xiaoshi-seu.ics"')
            self.send_header("Content-Length", str(len(body.encode("utf-8"))))
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def notice_ics(self, conn, nid):
            r = conn.execute("SELECT * FROM notices WHERE id=?", (nid,)).fetchone()
            if not r:
                return self._send(404, "not found", "text/plain; charset=utf-8")
            acts = loads(r["actions_json"], [])
            desc = re.sub(r"[\r\n]+", " ", (r["summary"] or ""))
            if acts:
                desc += " ｜ 要做的：" + "；".join(acts[:4])
            lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Xiaoshi SEU//CN", "CALSCALE:GREGORIAN"]
            if r["deadline"]:
                lines += ics_vevent("seu-" + str(r["id"]) + "@xiaoshi", r["deadline"], None,
                                    r["title"], desc, r["url"], "晓事 SEU：明天截止")
            for i, ev in enumerate(loads(r["events_json"], [])):
                if not ev.get("date"):
                    continue
                kind = ev.get("kind") or "活动"
                lines += ics_vevent("seu-" + str(r["id"]) + "-e" + str(i) + "@xiaoshi",
                                    ev.get("date"), ev.get("end"), "[" + kind + "] " + (r["title"] or ""),
                                    ev.get("text") or r["summary"] or "", r["url"], "晓事 SEU：" + kind + "提醒")
            if len(lines) <= 5:
                return self._send(404, "no deadline", "text/plain; charset=utf-8")
            lines.append("END:VCALENDAR")
            body = ("\r\n".join(ics_fold(l) for l in lines) + "\r\n").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/calendar; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="xiaoshi-%d.ics"' % nid)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return H


def local_ips():
    ips = []
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("223.5.5.5", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        import socket
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except Exception:
        pass
    return ips


def main():
    port = int(os.environ.get("XIAOSHI_PORT", "8765"))
    host = os.environ.get("XIAOSHI_HOST", "127.0.0.1")
    db.init_db()
    srv = ThreadingHTTPServer((host, port), handler_factory())
    print("晓事 SEU running at http://%s:%d" % (host, port), flush=True)
    if host in ("0.0.0.0", "::"):
        for ip in local_ips():
            print("  局域网访问：http://%s:%d" % (ip, port), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

