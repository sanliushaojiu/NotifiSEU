# -*- coding: utf-8 -*-
"""SQLite 存取层：建表、写入、检索、统计。"""
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from . import config
from .textutil import index_tokens, md5

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS sources(
  id TEXT PRIMARY KEY, name TEXT, dept TEXT, homepage TEXT, category TEXT,
  enabled INTEGER DEFAULT 1, last_run_at TEXT, last_status TEXT, last_error TEXT,
  notice_count INTEGER DEFAULT 0, ok_runs INTEGER DEFAULT 0, fail_runs INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notices(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id TEXT NOT NULL,
  source_name TEXT,
  url TEXT NOT NULL UNIQUE,
  url_key TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  publish_date TEXT,
  date_estimated INTEGER DEFAULT 0,
  category TEXT,
  audience_json TEXT DEFAULT '[]',
  campus_json TEXT DEFAULT '[]',
  deadline TEXT,
  deadline_text TEXT,
  deadline_conf REAL DEFAULT 0,
  importance INTEGER DEFAULT 3,
  summary TEXT,
  actions_json TEXT DEFAULT '[]',
  materials_json TEXT DEFAULT '[]',
  attachments_json TEXT DEFAULT '[]',
  body_text TEXT,
  content_hash TEXT,
  version INTEGER DEFAULT 1,
  status TEXT DEFAULT 'active',
  llm_status TEXT DEFAULT 'rules',
  first_seen_at TEXT,
  last_checked_at TEXT,
  event_date TEXT,
  event_text TEXT,
  event_kind TEXT,
  events_json TEXT DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS notice_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  notice_id INTEGER NOT NULL,
  version INTEGER,
  content_hash TEXT,
  title TEXT,
  body_text TEXT,
  captured_at TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS notices_fts USING fts5(title_tok, body_tok, tokenize='unicode61');
CREATE TABLE IF NOT EXISTS enrichment(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  notice_id INTEGER NOT NULL,
  prompt_version TEXT,
  payload_json TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  notice_id INTEGER,
  kind TEXT,
  value TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY,
  value TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS chat_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT,
  q TEXT,
  answer TEXT,
  model TEXT,
  rounds INTEGER,
  steps_json TEXT
);
CREATE TABLE IF NOT EXISTS crawl_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT, finished_at TEXT, source_id TEXT,
  fetched INTEGER DEFAULT 0, inserted INTEGER DEFAULT 0, updated INTEGER DEFAULT 0,
  failed INTEGER DEFAULT 0, status TEXT, note TEXT
);
CREATE INDEX IF NOT EXISTS idx_notices_pub ON notices(publish_date DESC);
CREATE INDEX IF NOT EXISTS idx_notices_deadline ON notices(deadline);
CREATE INDEX IF NOT EXISTS idx_notices_cat ON notices(category);
CREATE INDEX IF NOT EXISTS idx_notices_source ON notices(source_id);
"""


def connect(path=None):
    p = Path(path or config.DB_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=60000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path=None):
    conn = connect(path)
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(notices)")}
    for col, ctype in (("event_date", "TEXT"), ("event_text", "TEXT"), ("event_kind", "TEXT"), ("events_json", "TEXT")):
        if col not in cols:
            conn.execute("ALTER TABLE notices ADD COLUMN %s %s" % (col, ctype))
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notices_event ON notices(event_date)")
    ids = []
    for s in config.SOURCES:
        conn.execute(
            "INSERT OR IGNORE INTO sources(id,name,dept,homepage,category) VALUES(?,?,?,?,?)",
            (s["id"], s["name"], s["dept"], s["homepage"], s["category"]),
        )
        conn.execute(
            "UPDATE sources SET name=?,dept=?,homepage=?,category=?,enabled=1 WHERE id=?",
            (s["name"], s["dept"], s["homepage"], s["category"], s["id"]),
        )
        ids.append(s["id"])
    conn.execute(
        "UPDATE sources SET enabled=0 WHERE id NOT IN (%s)" % ",".join("?" * len(ids)), ids
    )
    conn.commit()
    return conn


def url_key(url: str) -> str:
    from urllib.parse import urlsplit
    sp = urlsplit(url)
    q = ("?" + sp.query) if sp.query else ""
    return (sp.netloc + sp.path + q).lower()


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def upsert_notice(conn, n: dict) -> str:
    """返回 inserted / updated / unchanged。"""
    old = conn.execute("SELECT * FROM notices WHERE url_key=?", (n["url_key"],)).fetchone()
    ts = now()
    if old is None:
        cur = conn.execute(
            """INSERT INTO notices(source_id,source_name,url,url_key,title,publish_date,date_estimated,
               category,audience_json,campus_json,deadline,deadline_text,deadline_conf,importance,summary,
               actions_json,materials_json,attachments_json,event_date,event_text,event_kind,events_json,
               body_text,content_hash,version,status,llm_status,
               first_seen_at,last_checked_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,'active',?,?,?)""",
            (n["source_id"], n.get("source_name"), n["url"], n["url_key"], n["title"], n.get("publish_date"),
             1 if n.get("date_estimated") else 0, n.get("category"), json.dumps(n.get("audience", []), ensure_ascii=False),
             json.dumps(n.get("campus", []), ensure_ascii=False), n.get("deadline"), n.get("deadline_text"),
             n.get("deadline_conf", 0), n.get("importance", 3), n.get("summary"),
             json.dumps(n.get("actions", []), ensure_ascii=False), json.dumps(n.get("materials", []), ensure_ascii=False),
             json.dumps(n.get("attachments", []), ensure_ascii=False), n.get("event_date"), n.get("event_text"),
             n.get("event_kind"), json.dumps(n.get("events", []), ensure_ascii=False),
             n.get("body_text"), n.get("content_hash"),
             n.get("llm_status", "rules"), ts, ts),
        )
        nid = cur.lastrowid
        conn.execute("INSERT INTO notices_fts(rowid,title_tok,body_tok) VALUES(?,?,?)",
                     (nid, index_tokens(n["title"]), index_tokens(n.get("body_text", ""))))
        conn.execute("UPDATE sources SET notice_count=(SELECT COUNT(*) FROM notices WHERE source_id=?) WHERE id=?",
                     (n["source_id"], n["source_id"]))
        conn.commit()
        return "inserted"
    if old["content_hash"] == n.get("content_hash"):
        conn.execute("UPDATE notices SET last_checked_at=? WHERE id=?", (ts, old["id"]))
        conn.commit()
        return "unchanged"
    conn.execute(
        """UPDATE notices SET title=?,publish_date=?,date_estimated=?,category=?,audience_json=?,campus_json=?,
           deadline=?,deadline_text=?,deadline_conf=?,importance=?,summary=?,actions_json=?,materials_json=?,
           attachments_json=?,event_date=?,event_text=?,event_kind=?,events_json=?,
           body_text=?,content_hash=?,version=version+1,last_checked_at=?,status='active'
           WHERE id=?""",
        (n["title"], n.get("publish_date"), 1 if n.get("date_estimated") else 0, n.get("category"),
         json.dumps(n.get("audience", []), ensure_ascii=False), json.dumps(n.get("campus", []), ensure_ascii=False),
         n.get("deadline"), n.get("deadline_text"), n.get("deadline_conf", 0), n.get("importance", 3),
         n.get("summary"), json.dumps(n.get("actions", []), ensure_ascii=False),
         json.dumps(n.get("materials", []), ensure_ascii=False), json.dumps(n.get("attachments", []), ensure_ascii=False),
         n.get("event_date"), n.get("event_text"), n.get("event_kind"), json.dumps(n.get("events", []), ensure_ascii=False),
         n.get("body_text"), n.get("content_hash"), ts, old["id"]),
    )
    conn.execute("UPDATE notices_fts SET title_tok=?,body_tok=? WHERE rowid=?",
                 (index_tokens(n["title"]), index_tokens(n.get("body_text", "")), old["id"]))
    conn.execute(
        "INSERT INTO notice_versions(notice_id,version,content_hash,title,body_text,captured_at) VALUES(?,?,?,?,?,?)",
        (old["id"], old["version"], old["content_hash"], old["title"], old["body_text"], ts),
    )
    conn.commit()
    return "updated"




def dedupe(conn):
    """同标题（去标点）视为重复，保留正文更完整的一条，其余标记 duplicate。"""
    import re as _re
    rows = conn.execute(
        "SELECT id,title,length(body_text) bl FROM notices WHERE status='active' ORDER BY bl DESC, id"
    ).fetchall()
    seen, dup = {}, 0
    for r in rows:
        key = _re.sub(r"[\W_]+", "", r["title"] or "")
        if len(key) < 8:
            continue
        if key in seen:
            conn.execute("UPDATE notices SET status='duplicate' WHERE id=?", (r["id"],))
            dup += 1
        else:
            seen[key] = r["id"]
    conn.commit()
    return dup


def cleanup(conn):
    """把导航噪声与过旧通知移出主列表（保留记录，可恢复）。"""
    noise = 0
    for t in ("教师教学发展", "机构设置", "部门简介", "联系我们", "下载中心", "服务指南",
              "规章制度", "友情链接", "处长信箱", "家具管理系统", "党建园地", "理论学习"):
        cur = conn.execute("UPDATE notices SET status='noise' WHERE status='active' AND title=? AND length(body_text)<40", (t,))
        noise += cur.rowcount
    cur = conn.execute("UPDATE notices SET status='noise' WHERE status='active' AND length(body_text)<20 AND length(title)<6")
    noise += cur.rowcount
    # 标题本身就是电话号码/纯符号（栏目页把联系方式当条目抓进来）
    import re as _re
    for r in conn.execute("SELECT id, title FROM notices WHERE status='active'").fetchall():
        key = _re.sub(r"[^0-9A-Za-z\u4e00-\u9fa5]", "", r["title"] or "")
        if len(key) < 5 or _re.fullmatch(r"[0-9]+", key or ""):
            conn.execute("UPDATE notices SET status='noise' WHERE id=?", (r["id"],))
            noise += 1
    noise += cur.rowcount
    archived = conn.execute("UPDATE notices SET status='archived' WHERE status='active' AND publish_date < date('now','-730 day')").rowcount
    conn.commit()
    return {"noise": noise, "archived": archived}


def get_setting(conn, key):
    r = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else None


def set_setting(conn, key, value):
    conn.execute("INSERT INTO settings(key,value,updated_at) VALUES(?,?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                 (key, value, now()))
    conn.commit()


def log_chat(conn, q, answer, model, rounds, steps):
    conn.execute("INSERT INTO chat_log(created_at,q,answer,model,rounds,steps_json) VALUES(?,?,?,?,?,?)",
                 (now(), q[:500], (answer or "")[:2000], model or "", int(rounds or 0),
                  json.dumps(steps or [], ensure_ascii=False)[:4000]))
    conn.commit()


def stats(conn):
    row = conn.execute("SELECT COUNT(*) c FROM notices").fetchone()
    src = conn.execute("SELECT COUNT(*) c FROM sources WHERE enabled=1").fetchone()
    today = date.today().isoformat()
    upcoming = conn.execute(
        "SELECT COUNT(*) c FROM notices WHERE deadline IS NOT NULL AND deadline>=? AND deadline<=date(?, '+14 day')",
        (today, today)).fetchone()
    return {"total": row["c"], "sources": src["c"], "upcoming14": upcoming["c"]}
