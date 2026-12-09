# -*- coding: utf-8 -*-
"""规则抽取：分类、截止日期、受众、校区、待办、重要度、摘要。"""
import re
from datetime import date, timedelta

from . import config
from .textutil import DATE_FULL_RE, DATE_MD_RE, clean_text, first_sentences, parse_date, split_sentences

VERB_WORDS = ["提交", "填写", "报名", "参加", "携带", "登录", "办理", "领取", "申请", "确认", "缴费",
              "打印", "上传", "报送", "完成", "关注", "查看", "下载", "注册", "预约", "核对", "签署"]


CATALOG_RE = re.compile(r"(汇总表|一览表|目录|清单)\s*(（[^）]{0,20}）)?\s*$")


def classify(title, body, default):
    if any(w in title for w in config.CAMPUS_NEWS_WORDS):
        return "校内动态"
    text = title + " " + body[:800]
    scores = {}
    for cat, words in config.CATEGORY_KEYWORDS.items():
        s = 0
        for w in words:
            if w in title:
                s += 3
            elif w in text:
                s += 1
        if s:
            scores[cat] = s
    if not scores:
        return default
    best = max(scores.items(), key=lambda kv: kv[1])
    if best[1] < 3 and default in config.CATEGORIES:
        return default
    return best[0]


def audience_of(text):
    # 「新生学院」是书院名，不是「新生」这个对象
    text = (text or "").replace("新生学院", "")
    out = []
    for label, words in config.AUDIENCE_RULES:
        if any(w in text for w in words):
            out.append(label)
    years = sorted(set(re.findall(r"(20\d{2})\s*级", text)))
    out.extend(y + "级" for y in years)
    return out


def campus_of(text):
    return [c for c, words in config.CAMPUS_WORDS.items() if any(w in text for w in words)]


LABEL_RE = re.compile(r"^\s*(?:[（(]?[0-9一二三四五六七八九十]{1,2}[）)]?[.、．)）\s]+)")


def _trim_label(sent):
    """去掉句首的“1.”“（2）”“一、”等编号，让截止说明读起来是一句话。"""
    return LABEL_RE.sub("", sent or "").strip()


def deadline_of(text, pub):
    """在关键词窗口内找日期，返回 (date, 原句, 置信度)。"""
    best = None
    pub = pub or date.today()
    for sent in split_sentences(text):
        if len(sent) > 300:
            continue
        if not any(h in sent for h in config.DEADLINE_HINTS):
            continue
        hits = []
        for m in re.finditer(r"(20\d{2})\s*[年\-/.．]\s*(\d{1,2})\s*[月\-/.．]\s*(\d{1,2})\s*[日号]?(?!\s*月)", sent):
            try:
                hits.append((m.start(), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
            except ValueError:
                pass
        for m in re.finditer(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日", sent):
            # 已经是「2025年4月14日」这种带年份的，不要再被无年份规则抓一次并按“跨年顺延”改成未来
            if re.search(r"20\d{2}\s*[年\-/.．]\s*$", sent[max(0, m.start() - 8):m.start()]):
                continue
            try:
                mm, dd = int(m.group(1)), int(m.group(2))
                # 同一句里已有「2025年10月20日至10月22日」这种带年份的写法时，
                # 后半段的 10月22日 属于同一年，不要按发布年份猜
                yr = pub.year
                ys = [(int(y), int(mo)) for y, mo in re.findall(r"(20\d{2})\s*[年\-/.．]\s*(\d{1,2})\s*月", sent)]
                pinned = bool(ys) and mm >= ys[0][1] and ys[0][0] != pub.year
                if pinned:
                    yr = ys[0][0]
                d0 = date(yr, mm, dd)
                if not pinned and d0 < pub - timedelta(days=90):
                    d0 = date(yr + 1, mm, dd)
                hits.append((m.start(), d0))
            except ValueError:
                pass
        if not hits:
            continue
        hits.sort(key=lambda h: h[0])
        if "截止" in sent:
            k = sent.index("截止")
            before = [h for h in hits if h[0] < k]
            after = [h for h in hits if h[0] >= k]
            # 「12月13日截止，12月14日至27日考试」——截止日是被“截止”二字吞掉的那个日期，
            # 不是它后面那段考试时间的起点
            chosen = before[-1] if before else (after[0] if after else hits[-1])
        elif re.search(r"至|到|—|~|～", sent):
            chosen = hits[-1]  # 时间段取结束日
        else:
            chosen = hits[0]
        pick = chosen[1]
        pos = chosen[0]
        if pick < pub - timedelta(days=2) or pick > pub + timedelta(days=400):
            continue
        conf = 0.55
        if "截止" in sent:
            conf = 0.85
        elif "前" in sent:
            conf = 0.75
        if "报名" in sent or "申请" in sent:
            conf = max(conf, 0.7)
        if len(sent) > 90:
            s0 = max(0, pos - 34)
            s1 = min(len(sent), s0 + 90)
            s0 = max(0, s1 - 90)
            core = sent[s0:s1]
            prefix = ""
            if s0 > 0:
                cuts = [core.find(ch) for ch in "，。；：、）"]
                cuts = [c for c in cuts if 0 <= c < 14]
                if cuts:
                    core = core[min(cuts) + 1:].lstrip("，。；：、 ）")
                    prefix = "…"
                else:
                    prefix = "…"
            snippet = prefix + core + ("…" if s1 < len(sent) else "")
        else:
            snippet = sent
        cand = (pick, _trim_label(snippet)[:110], conf)
        if best is None or pick < best[0]:
            best = cand
    return best or (None, None, 0.0)


ACTION_VERBS = ("报名", "提交", "申请", "填写", "上传", "打印", "登录", "携带", "完成", "缴纳",
                "缴费", "确认", "核对", "领取", "参加", "预约", "注册", "下载", "查看", "办理",
                "联系", "反馈", "签署", "安装", "关注", "选课", "退课", "缴费", "报到")
ACTION_LABEL = re.compile(r"^(特别提醒|友情提醒|温馨提示|注意事项|注|另|其中|同时|此外|另外|报名时|申请时|考试时|届时)[：:，,、\s]*")
GENERIC_ACTIONS = ["提前做好", "做好准备", "按时参加", "严格遵守", "如实填写", "如有疑问", "保持联系",
                   "注意安全", "认真学习", "合理安排", "密切关注", "及时关注", "自行下载", "妥善保管"]

ACTION_BAD = ("上一篇", "下一篇", "版权所有", "点击次数", "详情见附件", "详见附件",
              "取消其", "取消资格", "取消应聘", "视为放弃", "后果自负", "弄虚作假", "有权取消",
              "追究责任", "不予受理", "不再受理", "记入诚信", "后果由", "本人承担", "责任自负")


EVENT_HINTS = {
    "考试": ["考试时间", "考试安排", "笔试时间", "面试时间", "考试于", "考试将", "考试定于", "考试日期", "考试在", "机考", "统考"],
    "讲座": ["讲座时间", "报告时间", "学术报告", "讲座于", "讲座将", "报告会", "论坛"],
    "会议": ["会议时间", "会议于", "会议将", "开会时间"],
    "活动": ["活动时间", "活动于", "比赛时间", "决赛", "举行", "定于", "将于", "开赛", "演出", "培训时间", "开课时间"],
}
EVENT_BAD = ["截止", "报名", "申请", "提交", "上传", "缴费", "前完成", "截止日期"]

LABEL_KIND = {"考试": "考试", "笔试": "考试", "面试": "考试", "讲座": "讲座", "会议": "会议"}


def events_of(text, pub, deadline=None, limit=8):
    """从正文里找“考试/讲座/会议/活动”的发生时间，返回 [{date,kind,text}]，按日期升序。"""
    if not text:
        return []
    cands = []
    for sent in split_sentences(text):
        if len(sent) < 6:
            continue
        kinds = [k for k, ws in EVENT_HINTS.items() if any(w in sent for w in ws)]
        if "考试" in sent and "考试" not in kinds:
            kinds.insert(0, "考试")
        if not kinds:
            continue
        if any(w in sent for w in EVENT_BAD) and not any(w in sent for w in ("考试", "讲座", "会议")):
            continue
        if any(w in sent for w in ("打印", "领取", "下载", "登录", "查询", "缴费")) and not any(
                w in sent for w in ("考试时间", "考试安排", "考试于", "考试定", "考试将", "考试在", "笔试时间",
                                     "面试时间", "讲座时间", "讲座于", "会议时间", "会议于", "活动时间", "活动于",
                                     "定于", "将于", "举行", "开赛", "演出", "开课时间", "培训时间")):
            continue
        labels = [(m.end(), LABEL_KIND.get(m.group(1), "活动"))
                  for m in re.finditer(r"(考试|讲座|会议|活动|视频学习|学习|报名|打印|培训|开课|笔试|面试)时间[：:]", sent)]
        cut = sent.find("截止")
        hits = []
        for rx in (DATE_FULL_RE, DATE_MD_RE):
            for m in rx.finditer(sent):
                dt, _ = parse_date(m.group(0), pub.year if pub else None)
                if not dt:
                    continue
                if pub and not (pub - timedelta(days=2) <= dt <= pub + timedelta(days=400)):
                    continue
                if deadline and dt == deadline:
                    continue
                if cut >= 0 and m.start() < cut:
                    continue
                hits.append((m.start(), m.end(), dt))
        hits.sort()
        uniq, last_end = [], -1
        for h in hits:
            if h[0] < last_end:
                continue
            uniq.append(h)
            last_end = h[1]
        i = 0
        while i < len(uniq):
            s0, e0, d0 = uniq[i]
            end_dt = None
            if i + 1 < len(uniq):
                gap = sent[e0:uniq[i + 1][0]]
                nxt = uniq[i + 1][2]
                if (len(gap) <= 24 and re.search(r"[至到\-—~～－]", gap) and "时间：" not in gap
                        and "时间:" not in gap and not re.search(r"\d{4}\s*年", gap) and nxt > d0):
                    end_dt = nxt
                    e0 = uniq[i + 1][1]
                    i += 1
            if end_dt is None:
                m2 = re.match(r"\s*[至到\-—~～－]\s*(\d{1,2})\s*[日号]", sent[e0:])
                if m2:
                    try:
                        end_dt = date(d0.year, d0.month, int(m2.group(1)))
                    except ValueError:
                        end_dt = None
            if end_dt and end_dt <= d0:
                end_dt = None
            kind = kinds[0]
            for lpos, lkind in labels:
                if lpos <= s0:
                    kind = lkind
            cands.append((d0, end_dt, s0, e0, sent, kind))
            i += 1
    out, at = [], {}
    for dt, end_dt, pos, end, sent, kind in sorted(cands, key=lambda c: (c[0], c[1] or c[0])):
        if dt in at:
            prev = out[at[dt]]
            if end_dt and not prev.get("end"):
                out[at[dt]] = None
            else:
                continue
        elif len(out) >= limit:
            continue
        s0 = max(0, pos - 30)
        s1 = min(len(sent), max(end + 40, s0 + 90))
        core = _trim_label(sent[s0:s1])
        if s0 > 0:
            core = "…" + core
        if s1 < len(sent):
            core = core + "…"
        ev = {"date": dt.isoformat(), "kind": kind, "text": core[:130],
              "end": end_dt.isoformat() if end_dt else None}
        if dt in at:
            out[at[dt]] = ev
        else:
            at[dt] = len(out)
            out.append(ev)
    out = [x for x in out if x]
    return out[:limit]


def event_of(text, pub, deadline=None):
    """最早一条安排（兼容旧调用）。"""
    evs = events_of(text, pub, deadline, limit=8)
    if not evs:
        return None, "", ""
    ahead = [e for e in evs if e["date"] >= date.today().isoformat()]
    e0 = ahead[0] if ahead else evs[0]
    return date.fromisoformat(e0["date"]), e0["text"], e0["kind"]

def _clean_action(s):
    s = re.sub(r"^[一二三四五六七八九十\d]+[、.．)）]\s*", "", s)
    s = re.sub(r"^[^：:，。]{0,10}时间[：:]", "", s)
    for _ in range(2):
        s = ACTION_LABEL.sub("", s)
    s = re.sub(r"\s+", " ", s).strip("　 ，,。；;")
    return s


def actions_of(text):
    """从正文里挑出真正“要做的事”，按可执行程度排序。"""
    scored = []
    for i, sent in enumerate(split_sentences(text)):
        s = _clean_action(sent)
        if len(s) > 120:
            m = re.search(r"(?:20\d{2}\s*年)?\d{1,2}\s*月\s*\d{1,2}\s*日", s)
            if m:
                a = max(0, m.start() - 36)
                b = min(len(s), m.end() + 36)
                s = ("…" if a else "") + s[a:b] + ("…" if b < len(s) else "")
            else:
                s = s[:110] + "…"
        if len(s) < 8:
            continue
        if not any(t in s for t in config.ACTION_TRIGGERS):
            continue
        if not any(v in s for v in ACTION_VERBS):
            continue
        if any(bad in s for bad in ACTION_BAD):
            continue
        if s[0] in "和且并及或、，。；" or s.startswith(("以及", "同时", "另外", "需要", "如需", "若需", "否则", "以免")):
            continue
        score = 0
        if any(w in s for w in ("截止", "之前", "前完成", "前提交", "前报名", "前上传", "前打印")):
            score += 3
        if s[:1] in ("请", "须", "应", "需", "务必", "各"):
            score += 2
        if any(v in s for v in ACTION_VERBS):
            score += 1
        has_date = bool(re.search(r"\d{1,2}\s*月\s*\d{1,2}\s*日|20\d{2}\s*年|\d{1,2}[:：]\d{2}", s))
        if has_date:
            score += 1
        else:
            score -= 1
        if any(w in s for w in GENERIC_ACTIONS):
            score -= 3
        if len(re.findall(r"《[^》]{4,40}》", s)) >= 1 and "办法" in s and not has_date:
            score -= 3
        if len(re.findall(r"(?:20\d{2}\s*年)?\d{1,2}\s*月\s*\d{1,2}\s*日", s)) >= 3:
            score -= 3
        if s[:2] in ("根据", "按照", "为了", "由于", "经学", "现将"):
            score -= 4
        if "如下" in s or "详见" in s and "附件" in s:
            score -= 2
        if len(s) > 60:
            score -= 1
        if len(s) > 40 and not re.search(r"[，。；：,;]", s) and re.search(r"\d", s):
            score -= 4
        if len(s) > 40 and "。" not in s and len(re.findall(r"\d", s)) >= 6:
            score -= 4
        if score >= 2:
            scored.append((score, i, s))
    scored.sort(key=lambda x: (-x[0], x[1]))
    out, seen = [], set()
    for _sc, _i, s in scored:
        key = re.sub(r"\W", "", s)[:14]
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= 4:
            break
    return out


MATERIAL_WORDS = ["材料", "证件", "复印件", "申请表", "申请表格", "报名表", "申报书",
                  "证明", "推荐信", "成绩单", "照片", "简历", "盖章", "签字", "审批表"]


def materials_of(text):
    """只取含材料名词的短分句，避免把整句“特别提醒……”当成清单。"""
    out = []
    for sent in split_sentences(text):
        if not any(w in sent for w in MATERIAL_WORDS):
            continue
        for part in re.split(r"[，,；;。]", sent):
            part = part.strip("　 ：:、")
            if not (2 <= len(part) <= 34):
                continue
            if not any(w in part for w in MATERIAL_WORDS):
                continue
            if part.startswith(("请", "务必", "特此", "各", "现将", "详见")):
                continue
            if re.match(r"^[一二三四五六七八九十\d]+[、.．]", part):
                continue
            if part.count("（") != part.count("）") or part.count("(") != part.count(")"):
                continue
            if part.endswith(("要求", "如下", "方面", "等")):
                continue
            if part not in out:
                out.append(part)
        if len(out) >= 4:
            break
    return out[:4]


def importance_of(title, body, category, deadline):
    score = 2
    hot = ["考试", "选课", "毕业", "学位", "缴费", "评教", "体测", "保研", "推免", "奖学金", "停水", "停电"]
    if any(w in title for w in hot):
        score += 1
    if category in ("考试", "教务", "奖助", "安全"):
        score += 1
    if deadline:
        left = (deadline - date.today()).days
        if 0 <= left <= 7:
            score += 1
        elif left < 0:
            score -= 1
    return max(1, min(5, score))


def _with_deadline(acts, dl, dl_text):
    """把“截止时间”本身也变成一条待办，避免清单里看不到最关键的那句。"""
    if not dl or not dl_text:
        return acts
    line = re.sub(r"\s+", " ", dl_text).strip("　 ，,。；;")
    line = re.sub(r"^[^：:，。]{0,10}时间[：:]", "", line)
    if len(line) > 60:
        line = line[:58] + "…"
    if not acts:
        return [line] if any(v in line for v in ACTION_VERBS) else []
    mark = "%d月%d日" % (dl.month, dl.day)
    if any(mark in a or dl.isoformat() in a for a in acts):
        return acts
    return [line] + acts[:3]


def _filter_actions(acts, title):
    """公示/名单类通知不生成待办；与标题重复的句子也不是“要做的事”。"""
    if any(w in (title or "") for w in ("公示", "名单", "评选结果", "认定结果")):
        return []
    out = []
    for a in acts:
        key = re.sub(r"\W", "", a)
        if title and key and key in re.sub(r"\W", "", title):
            continue
        out.append(a)
    return out





SALUTE_RE = re.compile(r"^(各位同学|各相关同学|各位老师|各学院|各院系|各院|各部门|各单位|学校各院（系）|全校各单位|各校区|院系|学生会|学生科协)[^：:，。；]{0,20}[：:，。；]\s*")
ADDR_WORDS = ("同学", "老师", "学院", "院系", "各单位", "校区", "部门", "学生会", "科协", "中心",
              "全体", "各位", "亲爱的", "尊敬的", "各院", "教职工", "有关单位")


def _strip_salute(s):
    s = SALUTE_RE.sub("", s).strip()
    m = re.match(r"^([^：:。；\n]{2,40})[：:]\s*", s)
    if m and any(w in m.group(1) for w in ADDR_WORDS):
        s = s[m.end():].strip()
    return s
BOILER_RE = re.compile(r"(坐落于|始建于|前身是|985工程|211工程|双一流建设|世界一流大学|一流大学建设|入选世界|享誉海内外|教育部直属|六朝古都|未经.{0,6}书面同意|专供用户|本公司许可|本公司|本手册)")
# PDF 抽出来的页眉页脚、软件手册标题，不是内容
PAGE_HEAD_RE = re.compile(r"(第\s*\d+\s*页\s*共\s*\d+\s*页|用户手册|操作手册|Verizon|Copyright|版权所有|V\d+\.\d+\.\d+)")
DIGIT_ROW_RE = re.compile(r"^(?:[\d:：.\-\s、]+[\u4e00-\u9fa5]{0,8}){3,}$")


def _is_table_row(s):
    if len(s) < 24:
        return False
    if s.count("。") or s.count("，") > 2:
        return False
    digits = sum(ch.isdigit() for ch in s)
    return digits / max(len(s), 1) > 0.25
HEAD_NOTICE_RE = re.compile(r"^关于.{0,50}的(通知|公告|公示|意见|办法)")


def _strip_title_prefix(text, title):
    tn = re.sub(r"\s+", "", title or "")
    if not tn or len(tn) < 6:
        return text
    flat = text.replace(" ", "")
    head = tn[:10]
    pos = flat.find(head)
    if pos < 0 or pos > 40:
        return text
    target = pos + len(tn)
    seen = 0
    cut = 0
    for i, ch in enumerate(text):
        if ch != " ":
            seen += 1
        if seen >= target:
            cut = i + 1
            break
    if not cut:
        return text
    return text[cut:].lstrip(" ：:，,。、；;")


def summarize(title, body, limit=150):
    text = re.sub(r"\s+", " ", body or "").strip()
    if not text:
        return ""
    text = _strip_title_prefix(text, title)
    keep = []
    for s in split_sentences(text):
        s = _strip_salute(s)
        if len(s) < 8:
            continue
        if BOILER_RE.search(s) or PAGE_HEAD_RE.search(s) or _is_table_row(s):
            continue
        if not keep and HEAD_NOTICE_RE.match(s) and len(s) <= 70:
            continue
        keep.append(s)
        if sum(len(x) for x in keep) >= limit + 40:
            break
    out = ""
    for s in keep:
        if out and len(out) + len(s) > limit:
            break
        out += s
    if len(out) > limit:
        cut = out.rfind("。", 0, limit)
        out = out[:cut + 1] if cut >= 60 else out[:limit - 1] + "…"
    return out.strip()


def enrich(n, source):
    title = n["title"]
    body = clean_text(n.get("body_text", ""))
    text = title + "\n" + body
    cat = classify(title, body, source.get("category", "其他"))
    dl, dl_text, dl_conf = deadline_of(body, n.get("pub_date"))
    evs = events_of(body, n.get("pub_date"), dl)
    ev, ev_text, ev_kind = event_of(body, n.get("pub_date"), dl)
    is_catalog = bool(CATALOG_RE.search(title))
    if is_catalog:
        dl, dl_text, dl_conf = None, "", 0.0
        evs, ev, ev_text, ev_kind = [], None, None, None
    n.update(events=evs)
    n.update(
        event_date=ev.isoformat() if ev else None,
        event_text=ev_text,
        event_kind=ev_kind,
        category=cat,
        deadline=dl.isoformat() if dl else None,
        deadline_text=dl_text,
        deadline_conf=dl_conf,
        audience=audience_of(text),
        campus=campus_of(text),
        actions=[] if is_catalog else _with_deadline(_filter_actions(actions_of(body), title), dl, dl_text),
        materials=[] if is_catalog else materials_of(body),
        importance=importance_of(title, body, cat, dl),
        summary=summarize(title, body),
    )
    return n
