# -*- coding: utf-8 -*-
"""文本处理：清洗、bigram 分词、日期解析、句子切分。"""
import hashlib
import re
from datetime import date, datetime, timedelta

CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z][A-Za-z0-9.+#\-]*|\d+")
DATE_FULL_RE = re.compile(r"(20\d{2})\s*[年\-/.．]\s*(\d{1,2})\s*[月\-/.．]\s*(\d{1,2})\s*[日号]?(?!\s*月)")
DATE_MD_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日")
DATE_ISO_RE = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")


def clean_text(s: str) -> str:
    if not s:
        return ""
    s = s.replace("\u3000", " ").replace("\xa0", " ").replace("\ufeff", "")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\n(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"(?<=[\d\u4e00-\u9fff]) ?\n(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"(?<=[0-9]) (?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def compact(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def bigrams(text: str) -> list:
    """中文相邻二字 + 英文/数字整词，用于 FTS5 unicode61 分词。"""
    out = []
    for m in TOKEN_RE.finditer(text or ""):
        tok = m.group(0)
        if CJK_RE.fullmatch(tok):
            if len(tok) == 1:
                out.append(tok)
            else:
                out.extend(tok[i:i + 2] for i in range(len(tok) - 1))
        else:
            t = tok.lower()
            if len(t) >= 2:
                out.append(t)
    return out


def index_tokens(text: str, cap: int = 20000) -> str:
    toks = bigrams(text)
    if len(toks) > cap:
        toks = toks[:cap]
    return " ".join(toks)


def query_tokens(q: str) -> list:
    seen, out = set(), []
    for t in bigrams(q):
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def md5(s: str) -> str:
    return hashlib.md5((s or "").encode("utf-8")).hexdigest()


def parse_date(s: str, default_year: int | None = None):
    """从任意文本抽取日期，返回 (date, confidence)。"""
    if not s:
        return None, 0.0
    m = DATE_ISO_RE.search(s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), 0.95
        except ValueError:
            pass
    m = DATE_FULL_RE.search(s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), 0.95
        except ValueError:
            pass
    m = DATE_MD_RE.search(s)
    if m:
        y = default_year or date.today().year
        try:
            d = date(y, int(m.group(1)), int(m.group(2)))
            if d > date.today() + timedelta(days=200):
                d = date(y - 1, d.month, d.day)
            return d, 0.6
        except ValueError:
            return None, 0.0
    return None, 0.0


def date_from_url(url: str):
    m = re.search(r"/(20\d{2})/(\d{2})(\d{2})/", url or "")
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def split_sentences(text: str) -> list:
    parts = re.split(r"(?<=[。！？；!?;])|\n+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def first_sentences(text: str, n: int = 2, max_len: int = 180) -> str:
    sents = split_sentences(text)
    out = ""
    for s in sents:
        if len(out) + len(s) > max_len and out:
            break
        out += s
        if len(sents) > 0 and out.count("。") >= n:
            break
    return out.strip()


def iso(d) -> str | None:
    if isinstance(d, (datetime, date)):
        return d.isoformat()[:10]
    return d


def human_date(d) -> str:
    if not d:
        return ""
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d[:10])
        except ValueError:
            return d
    return f"{d.month}月{d.day}日"
