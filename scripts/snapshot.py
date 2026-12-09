# -*- coding: utf-8 -*-
"""把当前数据库导出为离线演示快照（干净副本，去掉原始正文过长冗余）。"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config  # noqa: E402

src = config.DB_PATH
dst = config.SNAPSHOT_PATH
if dst.exists():
    dst.unlink()
conn = sqlite3.connect(str(src))
out = sqlite3.connect(str(dst))
conn.backup(out)
for table in ("crawl_runs", "feedback"):
    out.execute("DELETE FROM %s" % table)
out.commit()
out.execute("VACUUM")
n = out.execute("SELECT COUNT(*) FROM notices").fetchone()[0]
print("snapshot ->", dst, "notices", n)
