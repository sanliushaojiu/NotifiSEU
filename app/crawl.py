# -*- coding: utf-8 -*-
"""采集器：列表页 + 详情页 + 规则抽取 + 入库。仅标准库 + lxml。"""
import argparse
import gzip
import json
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from lxml import html as LH

from . import config, db
from .extract import enrich
from .textutil import clean_text, date_from_url, md5, parse_date

HOST_LOCKS = {}
HOST_LAST = {}
LOCK = threading.Lock()


def _throttle(url, gap=0.6):
    host = urllib.parse.urlsplit(url).netloc
    with LOCK:
        lock = HOST_LOCKS.setdefault(host, threading.Lock())
    with lock:
        wait = gap - (time.time() - HOST_LAST.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        HOST_LAST[host] = time.time()


def http_get(url, retries=2, timeout=25):
    _throttle(url)
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": config.USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept-Encoding": "gzip, deflate",
            })
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                ctype = r.headers.get("Content-Type", "")
                enc = "utf-8"
                m = re.search(r"charset=([\w-]+)", ctype, re.I)
                if m:
                    enc = m.group(1)
                try:
                    return raw.decode(enc, "ignore")
                except LookupError:
                    return raw.decode("utf-8", "ignore")
        except Exception as e:
            last = e
            time.sleep(1.2 * (i + 1))
    raise last


def http_get_bytes(url, retries=1, timeout=45, max_bytes=20_000_000):
    _throttle(url)
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT,
                                                       "Accept": "application/pdf,*/*", "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
                raw = r.read(max_bytes + 1)
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw
        except Exception as e:
            last = e
    raise last


def pdf_to_text(url, max_chars=9000, max_pages=6):
    """把通知里内嵌/附件的 PDF 转成正文；扫描件无文字层时返回空串。"""
    try:
        import fitz
    except Exception:
        return ""
    try:
        data = http_get_bytes(url)
        if not data or data[:5] != b"%PDF-":
            return ""
        doc = fitz.open(stream=data, filetype="pdf")
        parts, total = [], 0
        for i, page in enumerate(doc):
            if i >= max_pages:
                break
            t = page.get_text("text")
            parts.append(t)
            total += len(t)
            if total > max_chars:
                break
        doc.close()
        return clean_text("\n".join(parts))[:max_chars]
    except Exception:
        return ""


def abs_url(base, href):
    return urllib.parse.urljoin(base, (href or "").strip())


def text_of(el):
    return clean_text(" ".join(el.text_content().split()) if el is not None else "")


def title_ok(t):
    if not t or len(t) < 6:
        return False
    return not any(b in t for b in ["更多", "首页", "上一页", "下一页", "返回", "登录", "English"])


def parse_webplus_list(html_text, base_url):
    doc = LH.fromstring(html_text)
    items, seen = [], set()
    for a in doc.xpath("//a[@href]"):
        href = abs_url(base_url, a.get("href"))
        if not re.search(r"/\d{4}/\d{4}/c\d+a\d+/page\.htm", href):
            continue
        title = clean_text(a.get("title") or a.text_content())
        if not title_ok(title):
            continue
        li = a
        for _ in range(4):
            li = li.getparent()
            if li is None or li.tag == "li":
                break
        meta = text_of(li) if li is not None else ""
        d, _conf = parse_date(meta)
        if d is None:
            d = date_from_url(href)
        if href in seen:
            continue
        seen.add(href)
        items.append(dict(title=title, url=href, pub_date=d, raw_meta=meta[:200]))
    return items


def parse_jwc_home(html_text, base_url):
    doc = LH.fromstring(html_text)
    items, seen = [], set()
    for li in doc.xpath("//li[contains(@class,'msg-text-item')]"):
        box = li.xpath(".//*[contains(@class,'msg-text-title')]")
        detail_re = re.compile(r"/\d{4}/\d{4}/c\d+a\d+/page\.htm")
        if box:
            cands = [x for x in box[0].xpath(".//a[@href]") if detail_re.search(x.get("href") or "")]
        else:
            cands = [x for x in li.xpath(".//a[@href]") if detail_re.search(x.get("href") or "")]
        a = cands[0] if cands else None
        if a is None:
            continue
        href = abs_url(base_url, a.get("href"))
        if re.search(r"/list\d*\.htm$", href) or href.rstrip("/") == base_url.rstrip("/"):
            continue
        title = clean_text(a.get("title") or a.text_content())
        if not title_ok(title) or href in seen:
            continue
        seen.add(href)
        cat_el = li.xpath(".//*[contains(@class,'msg-text-type')]")
        cat = text_of(cat_el[0]) if cat_el else ""
        date_el = li.xpath(".//*[contains(@class,'msg-text-date')]")
        d, _ = parse_date(text_of(date_el[0]) if date_el else text_of(li))
        if d is None:
            d = date_from_url(href)
        items.append(dict(title=title, url=href, pub_date=d, list_category=cat, raw_meta=text_of(li)[:200]))
    return items


def parse_lib_list(html_text, base_url):
    doc = LH.fromstring(html_text)
    items, seen = [], set()
    for box in doc.xpath("//*[contains(@class,'list-item')]"):
        a = box.xpath(".//a[@href][contains(@href,'bencandy')]")
        a = a[0] if a else (box.xpath(".//a[@href]") or [None])[0]
        if a is None:
            continue
        href = abs_url(base_url, a.get("href"))
        title = clean_text(a.get("title") or a.text_content())
        if not title_ok(title) or href in seen:
            continue
        seen.add(href)
        t_el = box.xpath(".//*[contains(@class,'item-time')]")
        d, _ = parse_date(text_of(t_el[0]) if t_el else text_of(box))
        items.append(dict(title=title, url=href, pub_date=d, raw_meta=text_of(box)[:200]))
    return items


def parse_nic_list(html_text, base_url):
    doc = LH.fromstring(html_text)
    items, seen = [], set()
    for a in doc.xpath("//a[@href]"):
        href = abs_url(base_url, a.get("href"))
        if not re.search(r"/info/\d+/\d+\.htm", href):
            continue
        title = clean_text(a.get("title") or a.text_content())
        if not title_ok(title) or href in seen:
            continue
        seen.add(href)
        li = a
        for _ in range(5):
            li = li.getparent()
            if li is None or li.tag == "li":
                break
        meta = text_of(li) if li is not None else ""
        d = None
        m = re.search(r"(\d{1,2})\s+(20\d{2})-(\d{1,2})", meta)
        if m:
            try:
                d = date(int(m.group(2)), int(m.group(3)), int(m.group(1)))
            except ValueError:
                d = None
        if d is None:
            d, _ = parse_date(meta)
        items.append(dict(title=title, url=href, pub_date=d, raw_meta=meta[:200]))
    return items


LIST_PARSERS = {
    "webplus": parse_webplus_list,
    "jwc_home": parse_jwc_home,
    "lib": parse_lib_list,
    "nic": parse_nic_list,
}


def page_url(source, page):
    u = source["list_url"]
    if page == 1:
        return u
    if source["kind"] in ("webplus", "jwc_home"):
        if u.endswith("/"):
            return u + f"list{page}.htm"
        return re.sub(r"list\.htm$", f"list{page}.htm", u)
    if source["kind"] == "lib":
        return u + f"&page={page}"
    if source["kind"] == "nic":
        return u.replace("tzgg.htm", f"tzgg/{page}.htm")
    return None


NAV_NOISE = {"旧版入口", "学校首页", "部门概况", "部门简介", "室队职能", "新闻动态", "通知公告",
             "规章制度", "国家法律法规", "学校规章制度", "部门文件制度", "安全知识", "办事指南",
             "消防监管", "动火施工审批", "车辆通行申请", "导航菜单", "当前位置", "首页", "部门动态",
             "网络安全", "日新月异", "常见问题", "正文", "更多", "信息公开"}


def _strip_noise(doc):
    for bad in doc.xpath("//script|//style|//noscript|//nav|//header|//footer"):
        bad.drop_tree()


def _clean_paras(text):
    lines, seen = [], set()
    for ln in text.split("\n"):
        s = " ".join(ln.split())
        if not s or len(s) <= 1 or s in NAV_NOISE or s in seen:
            continue
        if re.fullmatch(r"[\d\s:：\-—|/年月日.]+", s):
            continue
        seen.add(s)
        lines.append(s)
    return clean_text("\n".join(lines))


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
UUID_RE = re.compile(r"^[0-9a-fA-F\-_ ]{8,}$")


def pretty_attachment_name(name, idx):
    """把 UUID 名之类的附件改成“附件N（PDF）”，避免详情页出现一串乱码。"""
    name = (name or "").strip()
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if not CJK_RE.search(stem) and UUID_RE.match(stem or ""):
        return "附件%d（%s）" % (idx, (ext or "文件").upper())
    return name[:80]


def parse_detail(url, html_text, depth=0):
    doc = LH.fromstring(html_text)
    _strip_noise(doc)
    title = ""
    for xp in ["//h1", "//*[contains(@class,'Article_Title')]", "//*[contains(@class,'arti_title')]"]:
        els = doc.xpath(xp)
        if els:
            title = text_of(els[0])
            if title_ok(title):
                break
    if not title_ok(title):
        t = doc.xpath("//title/text()")
        title = clean_text(t[0]) if t else ""
        title = re.split(r"[-—|_]", title)[0].strip()

    pub = None
    for xp in ["//*[contains(@class,'Article_PublishDate')]", "//*[contains(@class,'publish')]", "//*[contains(@class,'date')]"]:
        els = doc.xpath(xp)
        if els:
            pub, _ = parse_date(text_of(els[0]))
            if pub:
                break
    if pub is None:
        pub = date_from_url(url)

    content = None
    cands = []
    for xp in ["//div[contains(@class,'wp_articlecontent')]", "//div[@id='vsb_content']",
               "//div[contains(@class,'Article_Content')]", "//div[contains(@class,'v_news_content')]",
               "//div[contains(@class,'article-content')]", "//div[contains(@class,'article_con')]",
               "//div[contains(@class,'news_content')]", "//*[@id='content']"]:
        cands.extend(doc.xpath(xp))
    if cands:
        cands.sort(key=lambda e: len(text_of(e)), reverse=True)
        if len(text_of(cands[0])) > 40:
            content = cands[0]
    if content is None:
        divs = [d for d in doc.xpath("//div") if len(text_of(d)) > 120]
        divs.sort(key=lambda d: len(text_of(d)), reverse=True)
        content = divs[0] if divs else None
    if (content is None or len(text_of(content)) < 40) and depth < 1:
        for ifr in doc.xpath("//iframe[@src]"):
            src = abs_url(url, ifr.get("src"))
            if "seu.edu.cn" in src:
                try:
                    return parse_detail(src, http_get(src), depth + 1)
                except Exception:
                    pass

    attachments = []
    if content is not None:
        for a in content.xpath(".//a[@href]"):
            href = abs_url(url, a.get("href"))
            name = clean_text(a.text_content()) or urllib.parse.unquote(href.rsplit("/", 1)[-1])
            if re.search(r"_upload|\.(pdf|docx?|xlsx?|pptx?|zip|rar|7z)$", href, re.I):
                if not any(x["url"] == href for x in attachments):
                    attachments.append({"name": name[:80], "url": href})

    paras = []
    if content is not None:
        for p in content.xpath(".//p|.//div[contains(@class,'para')]|.//td"):
            t = text_of(p)
            if t and len(t) > 1:
                paras.append(t)
        if not paras:
            paras = [x.strip() for x in content.text_content().splitlines() if x.strip()]
    body = _clean_paras("\n".join(paras))
    body = re.sub(r"(上一篇|下一篇)[:：].*", "", body)
    body = re.sub(r"版权所有.*", "", body, flags=re.S)
    body = re.sub(r"关闭窗口|打印本页|分享到.*", "", body)
    body = _clean_paras(body)
    pdfs = []
    for el in doc.xpath("//*[@pdfsrc]"):
        pdfs.append(abs_url(url, el.get("pdfsrc")))
    for a in doc.xpath("//a[contains(@href,'.pdf')]"):
        pdfs.append(abs_url(url, a.get("href")))
    pdfs = [p for i, p in enumerate(pdfs) if p and p not in pdfs[:i]]
    if len(body) < 200:
        for p in pdfs[:2]:
            t = pdf_to_text(p)
            if len(t) > len(body):
                body = t
                break
    for p in pdfs[:3]:
        if not any(x["url"] == p for x in attachments):
            attachments.append({"name": urllib.parse.unquote(p.rsplit("/", 1)[-1])[:80], "url": p})
    body = _clean_paras(body)
    if len(body) < 40:
        body = ""
    attachments = [dict(a, name=pretty_attachment_name(a.get("name", ""), i)) for i, a in enumerate(attachments, 1)]
    return dict(title=title, pub_date=pub, body_text=body, attachments=attachments[:12])


NOISE_TITLES = ("教师教学发展", "机构设置", "部门简介", "联系我们", "下载中心", "服务指南",
                "规章制度", "友情链接", "处长信箱", "家具管理系统", "党建园地", "理论学习")


def is_noise(title, body):
    t = (title or "").strip()
    if not t:
        return True
    if t in NOISE_TITLES:
        return True
    if not re.search(r"[\u4e00-\u9fff]", t):
        return True
    if re.fullmatch(r"[\d\s\-+()（）]{4,}", t):
        return True
    return len(t) < 5 and not body


def crawl_source(source, limit=100, pages=None):
    sid = source["id"]
    t0 = time.time()
    run = dict(source_id=sid, fetched=0, inserted=0, updated=0, failed=0, status="ok", note="")
    items = []
    max_pages = pages or source.get("limit_pages", 1)
    seen = set()
    for p in range(1, max_pages + 1):
        u = page_url(source, p)
        if not u:
            break
        try:
            html_text = http_get(u)
        except Exception as e:
            run["note"] += f"list{p}:{type(e).__name__} "
            break
        parsed = LIST_PARSERS[source["kind"]](html_text, u)
        new = [it for it in parsed if it["url"] not in seen]
        for it in new:
            seen.add(it["url"])
        items.extend(new)
        if len(new) < 5:
            break

    items = items[:limit]
    conn = db.init_db()
    for it in items:
        try:
            detail_html = http_get(it["url"])
            run["fetched"] += 1
            detail = parse_detail(it["url"], detail_html)
            dt, lt = (detail["title"] or "").strip(), (it["title"] or "").strip()
            # 详情页有时只拿到栏目名（如“教师教学发展”），此时以列表标题为准
            if lt and (not dt or (len(dt) <= 12 and len(lt) > len(dt))):
                detail["title"] = lt
            if "|" in (detail["title"] or ""):
                parts = [p.strip() for p in detail["title"].split("|") if p.strip()]
                if parts:
                    detail["title"] = max(parts, key=len)
            pub = detail["pub_date"] or it.get("pub_date")
            n = dict(
                source_id=sid,
                source_name=source["name"],
                url=it["url"],
                url_key=db.url_key(it["url"]),
                title=detail["title"] or it["title"],
                pub_date=pub,
                publish_date=pub.isoformat() if pub else None,
                date_estimated=1 if (pub and not detail["pub_date"]) else 0,
                body_text=detail["body_text"],
                attachments=detail["attachments"],
                content_hash=md5(detail["body_text"] + "|" + (detail["title"] or it["title"])),
            )
            if it.get("list_category"):
                n["_list_category"] = it["list_category"]
            if is_noise(n["title"], detail["body_text"]):
                continue
            n = enrich(n, source)
            if it.get("list_category") and it["list_category"] in config.CATEGORIES:
                n["category"] = it["list_category"]
            result = db.upsert_notice(conn, n)
            run[result] = run.get(result, 0) + 1
        except Exception as e:
            run["failed"] += 1
            run["note"] += f"{type(e).__name__}@{(it['url'] or '')[-18:]} "
        if run["fetched"] % 10 == 0:
            conn.commit()
    conn.commit()
    conn.execute("UPDATE sources SET last_run_at=?, last_status=?, last_error=?, ok_runs=ok_runs+1,"
                 "notice_count=(SELECT COUNT(*) FROM notices WHERE source_id=?) WHERE id=?",
                 (db.now(), run["status"], run["note"][:300], sid, sid))
    conn.execute("INSERT INTO crawl_runs(started_at,finished_at,source_id,fetched,inserted,updated,failed,status,note)"
                 " VALUES(?,?,?,?,?,?,?,?,?)",
                 (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)), db.now(), sid,
                  run["fetched"], run["inserted"], run["updated"], run["failed"], run["status"], run["note"][:500]))
    conn.commit()
    conn.close()
    run["seconds"] = round(time.time() - t0, 1)
    print(json.dumps(run, ensure_ascii=False), flush=True)
    return run


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default="")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--pages", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args(argv)
    ids = [s for s in args.sources.split(",") if s]
    todo = [s for s in config.SOURCES if not ids or s["id"] in ids]
    db.init_db()
    results = []
    if args.workers <= 1:
        for s in todo:
            results.append(crawl_source(s, args.limit, args.pages or None))
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(crawl_source, s, args.limit, args.pages or None): s for s in todo}
            for f, s in futs.items():
                try:
                    results.append(f.result())
                except Exception as e:
                    print(json.dumps({"source_id": s["id"], "status": "error", "note": str(e)[:200]}, ensure_ascii=False))
    conn = db.init_db()
    dup = db.dedupe(conn)
    cl = db.cleanup(conn)
    st = db.stats(conn)
    st.update(cl)
    st["duplicates"] = dup
    print(json.dumps(st, ensure_ascii=False))
    conn.close()


if __name__ == "__main__":
    main()
