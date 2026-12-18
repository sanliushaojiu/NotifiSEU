/* 晓事 SEU 前端：hash 路由 + 原生 DOM */
(function () {
  'use strict';
  var API = '/api';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  function load(k, d) { try { var v = JSON.parse(localStorage.getItem('xs_' + k)); return v == null ? d : v; } catch (e) { return d; } }
  function save(k, v) { try { localStorage.setItem('xs_' + k, JSON.stringify(v)); } catch (e) {} }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]; }); }
  function toast(msg) { var t = $('#toast'); t.textContent = msg; t.hidden = false; t.classList.add('show'); clearTimeout(t._tm); t._tm = setTimeout(function () { t.classList.remove('show'); }, 1900); }

  function copyText(text) {
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); } catch (e) {}
      document.body.removeChild(ta);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(fallback);
    } else { fallback(); }
    toast('已复制到剪贴板');
  }

  function digestText() {
    var d = window.__digest || {};
    var out = ['晓事 SEU · ' + (d.date ? d.date.replace(/-/g, '/') : '') + ' 今日简报'];
    if (d.urgent && d.urgent.length) {
      out.push('近期截止：');
      d.urgent.slice(0, 5).forEach(function (n, i) {
        var left = n.days_left;
        out.push((i + 1) + '. ' + n.title + '（' + (left < 0 ? '已截止' : (left === 0 ? '今天截止' : left + ' 天后截止')) +
          ' · ' + n.deadline + '）');
      });
    } else { out.push('近期没有识别到明确截止的事项。'); }
    out.push('本周新增 ' + (d.new_today || d.new_week || 0) + ' 条通知，累计收录 ' + (d.total || 0) + ' 条。');
    out.push('—— 来自晓事 SEU（本地运行）');
    return out.join('\n');
  }
  function fmtDate(s) { if (!s) return '日期未知'; return String(s).slice(0, 10).replace(/-/g, '/'); }
  function tagClass(c) { return 't-' + ({ '考试': '考试', '奖助': '奖助', '安全': '安全', '后勤': '后勤', '讲座': '讲座', '网络': '网络' }[c] || 'x'); }

  /* 关注方向必须与真实分类同名：旧版本里的「国际」「活动」「招生」匹配不到任何类目 */
  var TAGS_ALL = ['教务', '考试', '学工', '奖助', '后勤', '安全', '健康', '网络', '图书馆', '讲座', '就业', '竞赛', '国际交流', '人事', '其他'];
  var TAG_ALIAS = { '国际': '国际交流' };
  function normalizeTags(list) {
    var out = [];
    (list || []).forEach(function (t) {
      var v = TAG_ALIAS[t] || t;
      if (TAGS_ALL.indexOf(v) >= 0 && out.indexOf(v) < 0) out.push(v);
    });
    return out;
  }

  var state = {
    askMode: 'local',
    profile: (function () {
      var pr = load('profile', { role: '本科生', grade: '', campus: '', tags: [] });
      var old = (pr.tags || []).join(',');
      pr.tags = normalizeTags(pr.tags);
      if (old !== pr.tags.join(',')) save('profile', pr);
      return pr;
    })(),
    saved: load('saved', []),
    read: load('read', []),
    readIds: load('read_ids', []),
    done: load('done', {}),
    askHistory: load('askHistory', []),
    watch: load('watch', []),
    hist: load('hist', []),
    notify: load('notify', 0),
    onboarded: load('onboarded', 0),
    installed: load('installed', 0),
    theme: load('theme', 'auto'),
    watchSeen: load('watchSeen', {}),
    todoMine: load('todoMine', 0),
    filter: { category: '全部', q: '', sort: 'smart', page: 1, size: 12, deadline: false },
    calMonth: null,
    lastList: null
  };

  var mqDark = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function applyTheme() {
    var t = state.theme || 'auto';
    var dark = t === 'dark' || (t === 'auto' && !!mqDark && mqDark.matches);
    var resolved = dark ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', resolved);
    var m = document.querySelector('meta[name="theme-color"]');
    if (m) m.setAttribute('content', resolved === 'dark' ? '#191919' : '#f4f4f2');
    return resolved;
  }
  applyTheme();
  if (mqDark && mqDark.addEventListener) {
    mqDark.addEventListener('change', function () { if ((state.theme || 'auto') === 'auto') applyTheme(); });
  }

  function fmtAgo(min) {
    if (min == null) return "未知";
    if (min < 1) return "刚刚";
    if (min < 60) return min + " 分钟前";
    var h = Math.round(min / 60);
    if (h < 24) return h + " 小时前";
    return Math.round(h / 24) + " 天前";
  }

  function apiPost(path, body) {
    return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  function fetchJson(path, obj) {
    return fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj || {}) }).then(function (res) {
      return res.json().then(function (j) { return { ok: res.ok, status: res.status, j: j }; });
    }).then(function (r) {
      if (r.ok) return r.j;
      throw { offline: r.status === 0 || !navigator.onLine, status: r.status, data: r.j || {} };
    });
  }
  function api(path, params) {
    var qs = [];
    var p = params || {};
    Object.keys(p).forEach(function (k) { if (p[k] !== '' && p[k] != null && p[k] !== false) qs.push(encodeURIComponent(k) + '=' + encodeURIComponent(p[k])); });
    if (path.indexOf('/api/') === 0) {
      var pr = state.profile;
      if (pr.role) qs.push('role=' + encodeURIComponent(pr.role));
      if (pr.grade) qs.push('grade=' + encodeURIComponent(pr.grade));
      if (pr.campus) qs.push('campus_ref=' + encodeURIComponent(pr.campus));
      if (pr.tags && pr.tags.length) qs.push('tags=' + encodeURIComponent(pr.tags.join(',')));
    }
    var url = path + (qs.length ? '?' + qs.join('&') : '');
    var pr = fetch(url).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
    return pr;
  }

  /* ---------- shared fragments ---------- */
  function dlPill(n) {
    if (!n.deadline || n.days_left == null) return '';
    var left = n.days_left, cls = '', txt;
    if (left < 0) { cls = ' gray'; txt = '已截止'; }
    else if (left === 0) { txt = '今天截止'; }
    else if (left === 1) { txt = '明天截止'; }
    else if (left <= 3) { txt = left + ' 天后截止'; }
    else if (left <= 7) { cls = ' amber'; txt = left + ' 天后截止'; }
    else { cls = ' gray'; txt = left + ' 天后截止'; }
    return '<span class="dl' + cls + '" title="截止日期 ' + esc(n.deadline) + '">' + txt + ' · ' + esc(String(n.deadline).slice(5).replace('-', '/')) + '</span>';
  }

  function hlText(s, q) {
    q = (q || "").trim();
    var out = esc(s || "");
    if (!q) return out;
    var toks = [q];
    for (var i = 0; i < q.length - 1; i++) toks.push(q.slice(i, i + 2));
    toks.sort(function (a, b) { return b.length - a.length; });
    toks.forEach(function (t) {
      if (!t) return;
      out = out.split(esc(t)).join("\u0001" + esc(t) + "\u0002");
    });
    return out.split("\u0001").join("<mark>").split("\u0002").join("</mark>");
  }

  function hl(s) { return hlText(s, state.filter.q); }

  function watchHTML() {
    if (!state.watch.length) return "";
    return '<div class="panel watch"><div class="panel-head"><h2>你关注的关键词 <span class="muted" id="watchCount" style="font-weight:400;font-size:12px"></span></h2><span class="watch-tools"><button class="link-btn" data-act="watch-read">标为已读</button><a class="muted" href="#/me">管理</a></span></div><div id="watchHits"><div class="skel" style="height:44px"></div></div></div>';
  }

  function loadWatchHits() {
    var box = $("#watchHits");
    if (!box) return;
    var ws = state.watch.slice(0, 4);
    Promise.all(ws.map(function (w) { return api("/api/notices", { q: w, size: 3, sort: "new" }); })).then(function (rs) {
      var seen = {}, rows = [], maxId = {}, unread = {};
      var prev = state.watchSeen || {};
      rs.forEach(function (r, i) {
        var w = ws[i], top = 0;
        (r.items || []).forEach(function (n) {
          if (n.id > top) top = n.id;
          if (n.id > (prev[w] || 0)) unread[w] = (unread[w] || 0) + 1;
          if (!seen[n.id]) { seen[n.id] = 1; rows.push({ n: n, w: w, fresh: n.id > (prev[w] || 0) }); }
        });
        if (top) maxId[w] = top;
      });
      var totalUnread = Object.keys(unread).reduce(function (a, k) { return a + unread[k]; }, 0);
      state.watchUnread = unread;
      var wc = $('#watchCount');
      if (wc) {
        wc.textContent = totalUnread ? '新 ' + totalUnread + ' 条' : (rows.length ? '命中 ' + rows.length + ' 条' : '');
        if (totalUnread) wc.classList.add('is-new');
      }
      var tme = document.querySelector('#tabbar a[data-nav="me"]');
      if (tme) tme.classList.toggle('has-new', !!totalUnread);
      maybeNotify(rows.filter(function (x) { return x.fresh; }), totalUnread);
      if (!rows.length) { box.innerHTML = '<p class="muted" style="margin:6px 0">关注词暂时没有新通知。<a href="#/">看看全部通知 →</a></p>'; return; }
      box.innerHTML = '<ul class="watch-list">' + rows.slice(0, 5).map(function (x) {
        return '<li>' + (x.fresh ? '<span class="dot-new">新</span>' : '') + '<a href="#/n/' + x.n.id + '">' + esc(x.n.title) + '</a>' +
          '<span class="watch-tag">' + esc(x.w) + '</span>' +
          '<span class="muted">' + esc(x.n.source) + " · " + fmtDate(x.n.publish_date) + '</span></li>';
      }).join("") + "</ul>";
      var merged = {};
      Object.keys(prev).forEach(function (k) { merged[k] = prev[k]; });
      ws.forEach(function (w) { if (maxId[w]) merged[w] = maxId[w]; });
      state.watchMax = merged;
    }).catch(function () { box.innerHTML = '<p class="muted" style="margin:6px 0">暂时取不到关注结果。</p>'; });
  }
  function maybeNotify(freshRows, totalUnread) {
    if (!state.notify || !totalUnread || !freshRows.length) return;
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    var last = +(localStorage.getItem('xs_notifyLast') || 0);
    var top = freshRows[0];
    if (top.n.id <= last) return;
    localStorage.setItem('xs_notifyLast', String(top.n.id));
    if (!('serviceWorker' in navigator)) return;
    var body = freshRows.slice(0, 3).map(function (x) { return x.n.title; }).join(' / ');
    navigator.serviceWorker.ready.then(function (reg) {
      reg.showNotification('关注词「' + top.w + '」有新通知', {
        body: body.slice(0, 140),
        tag: 'xiaoshi-watch-' + top.n.id,
        icon: '/icon-192.png',
        badge: '/icon-192.png',
        data: { url: '/#/n/' + top.n.id }
      });
    }).catch(function () {});
  }

  function readFlag(id) { return (state.readIds || []).some(function (x) { return String(x) === String(id); }) || state.read.some(function (x) { return String(x.id) === String(id); }); }
  function savedFlag(id) { return state.saved.some(function (x) { return String(x.id) === String(id); }); }
  function cardHTML(n) {
    var isRead = readFlag(n.id);
    var isSaved = savedFlag(n.id);
    var why = (n.why || []).slice(0, 3).map(function (w) { return '<span>' + esc(w) + '</span>'; }).join('');
    var flags = (isSaved ? '<span class="flag flag-saved" title="已收藏"><span aria-hidden="true">★</span>已收藏</span>' : '') +
      (isRead ? '<span class="flag flag-read">已读</span>' : '');
    var metaBits = flags + dlPill(n) + evPill(n) + peerPill(n) + matchPill(n) +
      (n.has_body === false ? '<span class="nbt" title="来源页面正文没抓到，摘要与日期只按标题推断">仅标题</span>' : '');
    return '<article class="note fade' + (isRead ? ' read' : '') + '" data-id="' + n.id + '" tabindex="0" role="link">' +
      '<div class="note-top"><span class="tag ' + tagClass(n.category) + '">' + esc(n.category) + '</span>' +
      '<span>' + esc(n.source) + '</span><span class="dot">·</span><span>' + esc(fmtDate(n.publish_date)) + '</span>' +
      (n.has_actions ? '<span class="dot">·</span><span>含待办</span>' : '') +
      (n.attachments ? '<span class="dot">·</span><span' + (n.attach_forms ? ' class="att-forms"' : '') + '>' + (n.attach_forms ? n.attach_forms + ' 份待填材料' : n.attachments + ' 个附件') + '</span>' : '') +
      '</div><h3>' + hl(n.title) + '</h3>' +
      (n.summary ? '<p class="sum">' + hl(n.summary) + '</p>' : '') +
      (metaBits ? '<div class="note-meta">' + metaBits + '</div>' : '') +
      (why ? '<div class="why">' + why + '</div>' : '') + '</article>';
  }

  function evSpan(a, b) {
    var s = String(a || '').slice(5);
    if (b && b !== a) s += '–' + String(b).slice(5);
    return s;
  }

  function evPill(n) {
    if (!n.event_date) return '';
    var c = n.event_kind === '考试' ? ' k-exam' : (n.event_kind === '讲座' ? ' k-talk' : '');
    return '<span class="ev-pill' + c + '">' + esc(n.event_kind || '活动') + ' ' + esc(evSpan(n.event_date, n.event_end)) + '</span>';
  }

  function peerPill(n) {
    if (!n.peers) return '';
    return '<span class="peer-pill">另有 ' + n.peers + ' 处发布</span>';
  }

  function matchPill(n) {
    if (!n.match) return '';
    var m = n.match;
    if (!m.total) return '';
    var t = m.terms && m.terms.length ? m.terms.slice(0, 3).join('、') : '';
    return '<span class="match-pill" title="' + esc(t) + '">命中 ' + m.total + ' 处</span>';
  }

  function urgentHTML(d) {
    if (!d.urgent || !d.urgent.length) return '';
    var cards = d.urgent.map(function (n) {
      var left = n.days_left, cls = left <= 3 ? '' : ' amber';
      var big = left < 0 ? ('<span style="font-size:15px">已过</span> ' + (-left)) : (left === 0 ? '今天' : left);
      return '<a class="urgent-card ' + cls + '" href="#/n/' + n.id + '">' +
        '<div class="days">' + big + (left > 0 ? '<small>天后</small>' : (left < 0 ? '<small>天</small>' : '')) + '</div>' +
        '<div class="t">' + esc(n.title) + '</div>' +
        '<div class="m">' + esc(n.source) + ' · ' + esc(String(n.deadline || '').slice(5)) + '</div></a>';
    }).join('');
    return '<section class="strip"><div class="strip-head"><h2>近期截止</h2><a href="#/calendar">在日历里看全部 →</a></div>' +
      '<div class="urgent-row">' + cards + '</div></section>';
  }

  function dayDiff(iso, base) {
    try {
      var a = Date.parse(iso + "T00:00:00Z"), b = Date.parse(base + "T00:00:00Z");
      return Math.round((a - b) / 86400000);
    } catch (e) { return 0; }
  }

  function weekHTML(w) {
    if (!w || !w.days || !w.days.length) return "";
    var cells = w.days.map(function (x) {
      var isToday = x.date === w.today;
      var dots = "";
      var i;
      for (i = 0; i < Math.min(x.deadline.length, 3); i++) dots += '<i class="wdot dl"></i>';
      for (i = 0; i < Math.min(x.event.length, 3); i++) dots += '<i class="wdot ev"></i>';
      var tip = x.date + " 周" + x.weekday + "：" +
        (x.deadline.length ? "截止 " + x.deadline.length + " 条" : "") +
        (x.deadline.length && x.event.length ? "，" : "") +
        (x.event.length ? "安排 " + x.event.length + " 项" : "") ;
      if (!x.count) tip = x.date + " 周" + x.weekday + "：空闲";
      return '<a class="wd' + (isToday ? " is-today" : "") + (x.count ? "" : " is-empty") + '" href="#/calendar" title="' + esc(tip) + '">' +
        '<span class="wd-w">' + (isToday ? "今天" : "周" + x.weekday) + "</span>" +
        '<b class="wd-d">' + x.date.slice(5).replace("-", "/") + "</b>" +
        '<span class="wd-dots">' + (dots || '<i class="wdot none"></i>') + "</span>" +
        '<span class="wd-n">' + (x.count || "") + "</span></a>";
    }).join("");
    var items = (w.items || []).slice(0, 4).map(function (it) {
      var diff = dayDiff(it.date, w.today);
      var when = it.date.slice(5).replace("-", "/");
      if (diff === 0) when += " · 今天";
      else if (diff === 1) when += " · 明天";
      else if (diff > 1) when += " · " + diff + " 天后";
      var tag = it.type === "deadline" ? '<span class="wk-tag dl">截止</span>' :
        '<span class="wk-tag ev">' + esc(it.kind || "安排") + "</span>";
      return '<a class="wk-item" href="#/n/' + it.id + '">' + tag +
        "<b>" + esc(it.title) + "</b>" + '<span class="wk-date">' + esc(when) + "</span></a>";
    }).join("");
    var head = w.total ? (w.deadlines + " 个截止 · " + w.events + " 项安排") : "这七天没有截止，也没有考试安排";
    return '<section class="panel week"><div class="week-head"><h2>接下来七天</h2>' +
      '<span class="muted">' + esc(head) + "</span>" +
      '<a href="#/calendar">日历 →</a></div>' +
      '<div class="week-days">' + cells + "</div>" +
      (items ? '<div class="week-items">' + items + "</div>" : "") +
      '<p class="week-foot muted">实心方点为截止，空心方点为考试与活动；点任意一天到日历看全部。</p></section>';
  }

  function chipsHTML(meta) {
    var PRIORITY = ['考试', '竞赛', '国际交流', '奖助', '就业', '讲座', '后勤'];
    var avail = (meta.categories || []).filter(function (c) { return c.category !== '校内动态'; });
    var picked = [];
    PRIORITY.forEach(function (c) {
      for (var i = 0; i < avail.length; i++) {
        if (avail[i].category === c && picked.length < 7) picked.push(c);
      }
    });
    avail.forEach(function (c) {
      if (picked.length < 7 && picked.indexOf(c.category) < 0) picked.push(c.category);
    });
    var cats = ['全部'].concat(picked);
    var out = cats.map(function (c) {
      return '<button class="chip' + (state.filter.category === c ? ' active' : '') + '" data-cat="' + esc(c) + '" aria-pressed="' + (state.filter.category === c ? 'true' : 'false') + '">' + esc(c) + '</button>';
    }).join('');
    out += '<span class="sep"></span>';
    out += '<button class="chip' + (state.filter.deadline ? ' active' : '') + '" data-act="toggle-dl" aria-pressed="' + (state.filter.deadline ? 'true' : 'false') + '">只看有截止日期</button>';
    out += '<button class="chip' + (state.filter.unread ? ' active' : '') + '" data-act="toggle-unread" aria-pressed="' + (state.filter.unread ? 'true' : 'false') + '">只看未读</button>';
    if (!state.filter.q) out += '<select class="select" id="sortSel" aria-label="排序方式">' +
      ['smart:智能排序', 'new:最新发布', 'deadline:截止优先', 'important:重要优先'].map(function (o) {
        var kv = o.split(':');
        return '<option value="' + kv[0] + '"' + (state.filter.sort === kv[0] ? ' selected' : '') + '>' + kv[1] + '</option>';
      }).join('') + '</select>';
    return '<div class="chips" id="chips">' + out + '</div>';
  }

  function freshnessHTML(meta) {
    var running = !!(meta.refresh && meta.refresh.running);
    var mins = meta.fresh_minutes;
    var stale = !running && mins != null && mins >= 360;
    var bad = meta.sources_bad ? ' · <a href="#/about" class="warn-link">' + meta.sources_bad + " 个来源抓取异常</a>" : "";
    if (running) {
      return '<p class="fresh is-running"><span class="pulse"></span>后台正在抓取，页面可继续浏览</p>';
    }
    var txt = stale ? ("距上次更新已有 " + fmtAgo(mins).replace(/前$/, "") + "，建议现在更新") : ("数据更新于 " + fmtAgo(mins));
    return '<p class="fresh' + (stale ? " is-stale" : "") + '">' + txt +
      ' · <a href="#/about">来源与更新</a>' +
      ' <button class="link-btn fresh-up" data-act="refresh">立即更新</button>' + bad + "</p>";
  }

  function heroHTML(d, meta) {
    var dateStr = d.date.replace(/-/g, ' / ');
    var lead = d.new_today > 0 ? ('今天新增 <b>' + d.new_today + '</b> 条通知')
      : ('今天暂无新发布，本周新增 <b>' + (d.new_week || 0) + '</b> 条');
    if (d.upcoming7) lead += '，<b>' + d.upcoming7 + '</b> 项将在 7 天内截止';
    lead += '。';
    return '<section class="hero"><div class="hero-grid"><div>' +
      '<div class="date">' + esc(dateStr) + ' · 星期' + esc(d.weekday) + '</div>' +
      '<h1>' + esc(d.greeting) + '，<span class="accent">今天有 ' + (d.urgent ? d.urgent.length : 0) + ' 件事</span>值得先看。</h1>' +
      '<p class="lede">' + lead + ' 已从 ' + (meta.sources ? meta.sources.length : 0) + ' 个官方来源为你收好，按相关度和紧急度排好序。</p>' +
      '<div class="hero-actions"><button class="btn sm" data-act="copy-digest">复制今日简报</button>' +
      '<a class="btn sm" href="#/todo">看待办清单 →</a></div>' +
      freshnessHTML(meta) +
      '</div><div class="hero-stats">' +
      '<div class="stat"><b>' + (d.new_today || d.new_week || 0) + '</b><span>' + (d.new_today ? '今日新增' : '本周新增') + '</span></div>' +
      '<a class="stat warn" href="#/todo"><b>' + d.upcoming7 + '</b><span>7 天内截止</span></a>' +
      '<a class="stat" href="#/about"><b>' + (d.total || 0) + '</b><span>累计收录</span></a>' +
      '</div></div></section>';
  }

  function sidebarHTML(d, meta) {
    var cats = (meta.categories || []).slice(0, 6);
    var max = cats.length ? cats[0].c : 1;
    var catList = cats.map(function (c) {
      return '<li><span>' + esc(c.category) + '</span><b>' + c.c + '</b></li>';
    }).join('');
    var srcs = (meta.sources || []).slice(0, 9).map(function (s) {
      var st = s.state || (s.last_status === 'ok' ? 'ok' : 'warn');
      var cls = st === 'bad' ? ' bad' : (st === 'warn' ? ' warn' : (s.partial ? ' part' : ''));
      return '<div class="health" title="' + esc(s.reason || '') + '"><span class="dot-s' + cls + '"></span><span>' + esc(s.name) + '</span><span class="n">' + (s.notice_count || 0) + '</span></div>';
    }).join('');
    return '<aside class="side-stack">' +
      '<div class="panel"><div class="panel-head"><h2>收录分布</h2><a href="#/about" style="font-size:12px;color:var(--ink-3)">全部</a></div><ul class="side-list">' + catList + '</ul></div>' +
      '<div class="panel"><div class="panel-head"><h2>来源健康度</h2><a href="#/about" style="font-size:12px;color:var(--ink-3)">明细</a></div><div style="padding:6px 0">' + srcs + '</div></div>' +
      '<div class="panel"><div class="panel-head"><h2>关于排序</h2></div><div style="padding:12px 18px;font-size:12.5px;color:var(--ink-3);line-height:1.8">相关度 40% · 紧急度 25% · 重要度 15% · 新鲜度 12% · 你的反馈 8%。在“我的”里填写身份与关注方向，排序会更贴合你。</div></div>' +
      '</aside>';
  }

  /* ---------- shared empty / error state ---------- */
  function stateHTML(o) {
    var acts = (o.actions || []).map(function (a) {
      var cls = 'btn sm' + (a.primary ? ' primary' : '');
      return a.href ? '<a class="' + cls + '" href="' + esc(a.href) + '">' + esc(a.label) + '</a>'
                    : '<button class="' + cls + '" data-act="' + esc(a.act) + '">' + esc(a.label) + '</button>';
    }).join('');
    return '<div class="panel state-panel ' + (o.kind || 'empty') + '">' +
      '<div class="state-body"><span class="state-ico" aria-hidden="true">' + (o.kind === 'error' ? '!' : '·') + '</span>' +
      '<div class="state-tx"><b>' + esc(o.title) + '</b>' +
      (o.text ? '<p>' + o.text + '</p>' : '') +
      (o.hint ? '<p class="state-hint">' + o.hint + '</p>' : '') + '</div></div>' +
      (o.extra ? '<div class="state-extra">' + o.extra + '</div>' : '') +
      (acts ? '<div class="state-act">' + acts + '</div>' : '') + '</div>';
  }
  function listPanelHTML(items, total) {
    if (state.filter.unread && !items.length) {
      return stateHTML({ kind: 'empty', title: '这一栏都读过了', text: '当前筛选范围内没有未读通知；换个分类，或者关掉“只看未读”看全部。', hint: '已读记录只存在本机，换一台设备就是全新状态。', actions: [{ label: '看全部', act: 'toggle-unread', primary: true }, { label: '关于数据', href: '#/about' }] });
    }
    if (!items.length) {
      var hot = ['教务', '考试', '奖助', '竞赛'];
      var sg = state.sugg || {};
      var sgTerms = (sg.terms || []).filter(function (t) { return t !== state.filter.q; });
      var sgCats = (sg.categories || []);
      var extra = '';
      if (state.filter.q && sgTerms.length) {
        extra += '<div class="sugg-row"><span class="sugg-label">是不是想搜</span>' + sgTerms.map(function (t) {
          return '<button class="chip" data-hist="' + esc(t) + '">' + esc(t) + '</button>';
        }).join('') + '</div>';
      }
      if (state.filter.q && sgCats.length) {
        extra += '<div class="sugg-row"><span class="sugg-label">按分类找</span>' + sgCats.map(function (c) {
          return '<button class="chip" data-cat="' + esc(c) + '">' + esc(c) + '</button>';
        }).join('') + '</div>';
      }
      if (!extra) {
        extra = '<div class="sugg-row"><span class="sugg-label">热门分类</span>' + hot.map(function (c) {
          return '<button class="chip" data-cat="' + esc(c) + '">' + esc(c) + '</button>';
        }).join('') + '</div>';
      }
      return stateHTML({ kind: 'empty', title: '没有找到匹配的通知',
        text: state.filter.q ? ('“' + esc(state.filter.q) + '” 可能太具体，试试更短的词，或换个分类。') : '这个分类下暂时没有通知，换个分类看看。',
        hint: '也可以直接 <a href="#/ask?q=' + encodeURIComponent(state.filter.q || '') + '">问一句</a>，或到 <a href="#/about">关于数据</a> 看抓取状态。',
        extra: extra + '<div class="tag-picker" style="margin-top:10px">' + (state.watch.length ? '<button class="chip" data-act="go-me">设置关注词 →</button>' : '') + '</div>' });
    }
    return '<div class="panel"><div class="list" id="noteList">' + items.map(cardHTML).join('') + '</div>' +
      (total > items.length ? '<div class="loadmore"><button class="btn" data-act="more">加载更多（还有 ' + (total - items.length) + ' 条）</button></div>' : '') +
      '</div>';
  }

  function onboardHTML() {
    if (state.onboarded) return '';
    var p = state.profile || {};
    var s1 = !!(p.grade || p.campus || (p.tags && p.tags.length));
    var s2 = state.watch.length > 0;
    var s3 = !!state.installed;
    if (s1 && s2) return '';
    function step(n, done, title, text, act, label) {
      return '<div class="ob-step' + (done ? ' is-done' : '') + '"><span class="ob-n">' + (done ? '✓' : n) + '</span>' +
        '<div class="ob-tx"><b>' + title + '</b><span>' + text + '</span></div>' +
        (done ? '' : '<button class="btn sm" data-act="' + act + '">' + label + '</button>') + '</div>';
    }
    return '<div class="panel onboard"><div class="ob-head"><h2>三步把它变成你的</h2>' +
      '<button class="link-btn" data-act="ob-dismiss">不用了</button></div>' +
      step(1, s1, '告诉它你是谁', '年级、校区、关注方向决定推荐次序；只存在本机浏览器。', 'ob-profile', '去设置') +
      step(2, s2, '加 1–2 个关注词', '比如“四六级”“奖学金”，首页会替你盯着并标出新条目。', 'ob-watch', '去添加') +
      step(3, s3, '装到桌面或手机', '装好后像 App 一样打开，断网也能看已收录内容。', 'ob-install', '安装') +
      '</div>';
  }
  window.addEventListener('online', function () { toast('已恢复联网'); if ((location.hash || '#/') === '#/') route(); });
  window.addEventListener('offline', function () { toast('已断网，正在使用本地快照'); });

  window.addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); window.__installPrompt = e; });
  window.addEventListener('appinstalled', function () { state.installed = 1; save('installed', 1); toast('已装到桌面，下次可以像 App 一样打开'); });

  /* ---------- routes ---------- */
  function setNav(name) {
    $$('#nav a, #tabbar a').forEach(function (a) {
      var on = a.getAttribute('data-nav') === name;
      a.classList.toggle('active', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
  }

  var TITLES = { '': '今日', todo: '待办', ask: '问一句', calendar: '日历', weekly: '简报', me: '我的', about: '关于数据' };
  function setTitle(seg, extra) {
    if (extra) { document.title = extra + ' · 晓事 SEU'; }
    else {
      var base = TITLES[seg] || '';
      document.title = base ? base + ' · 晓事 SEU' : '晓事 SEU · 东南大学通知聚合';
    }
    var an = $('#announcer');
    if (an) an.textContent = document.title;
  }

  function parseHash() {
    var h = location.hash.replace(/^#/, '') || '/';
    var parts = h.split('?');
    var seg = parts[0].split('/').filter(Boolean);
    return { seg: seg, qs: new URLSearchParams(parts[1] || '') };
  }

  var firstRoute = true;
/* 装饰性分隔符「·」不进读屏队列 */
function hideDots() {
  var nodes = document.querySelectorAll('.dot:not([aria-hidden])');
  for (var i = 0; i < nodes.length; i++) nodes[i].setAttribute('aria-hidden', 'true');
}
if (window.MutationObserver && $('#app')) {
  new MutationObserver(hideDots).observe($('#app'), { childList: true, subtree: true });
  hideDots();
}
  var routeToken = 0;
  /* 用户已经点进输入框在打字时，延迟聚焦不能把焦点抢走 */
  function movedIntoField(act0) {
    var a = document.activeElement;
    if (!a || a === act0) return false;
    return /^(input|textarea|select)$/i.test(a.tagName || '') || !!a.isContentEditable;
  }
  function focusRoute(token, prevH1, act0) {
    var tries = 0;
    (function wait() {
      if (token !== routeToken) return;
      if (movedIntoField(act0)) return;
      var h1 = $('#app h1');
      var txt = h1 ? (h1.textContent || '').trim() : '';
      if (h1 && txt && txt !== prevH1) {
        h1.setAttribute('tabindex', '-1');
        h1.focus({ preventScroll: true });
        var an = $('#announcer');
        var head = document.title.replace(' · 晓事 SEU', '');
        var dup = !head || txt.indexOf(head) === 0 || head.indexOf(txt) === 0;
        if (an) an.textContent = (dup ? '' : head + '。') + txt;
        return;
      }
      if (++tries < 40) { setTimeout(wait, 50); return; }
      if (!movedIntoField(act0)) $('#app').focus({ preventScroll: true });
    })();
  }
  /* 重绘同一个视图时保住正在输入的框：值、焦点与光标位置都不动 */
  function withFocusKeep(fn) {
    var a = document.activeElement;
    var id = a && a.id ? a.id : '';
    var val = a && ('value' in a) ? a.value : null;
    var ss = a && a.selectionStart, se = a && a.selectionEnd;
    fn();
    if (!id) return;
    var el = document.getElementById(id);
    if (!el) return;
    if (val != null && 'value' in el && el.value !== val) el.value = val;
    try { el.focus({ preventScroll: true }); if (ss != null && el.setSelectionRange) el.setSelectionRange(ss, se); } catch (e) {}
  }

  function route() {
    var r = parseHash();
    var app = $('#app');
    var token = ++routeToken;
    var prevH1 = (($('#app h1') || {}).textContent || '').trim();
    window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
    setTitle(r.seg[0] || '');
    if (!firstRoute) focusRoute(token, prevH1, document.activeElement);
    firstRoute = false;
    if (!r.seg.length) { setNav('home'); state.filter.q = ''; state.filter.sort = 'smart'; return viewHome(app); }
    switch (r.seg[0]) {
      case 'n': setNav('home'); return viewDetail(app, r.seg[1], r.qs.get('q') || '');
      case 'ask': setNav('ask'); return viewAsk(app, r.qs.get('q') || '');
      case 'todo': setNav('todo'); return viewTodo(app, r);
      case 'calendar': setNav('calendar'); return viewCalendar(app);
      case 'weekly': setNav('weekly'); return viewWeekly(app, r);
      case 'me': setNav('me'); return viewMe(app);
      case 'about': setNav('about'); return viewAbout(app);
      case 'search':
        setNav('home');
        var q0 = r.qs.get('q') || '';
        state.filter.q = q0;
        state.filter.sort = r.qs.get('sort') || 'relevance';
        if (q0) {
          state.hist = [q0].concat(state.hist.filter(function (x) { return x !== q0; })).slice(0, 8);
          save('hist', state.hist);
        }
        return viewHome(app, true);
      default: location.hash = '#/';
    }
  }

  /* ---------- home ---------- */
  function withUnread(params) {
    if (!state.filter.unread) return params;
    params.unread = 1;
    var ids = (state.readIds || []).filter(function (x) { return /^[0-9]+$/.test(String(x)); }).slice(0, 800);
    if (ids.length) params.read_ids = ids.join(',');
    return params;
  }
  function listRequest(params) {
    if (!state.filter.unread) return api('/api/notices', params);
    return api('/api/notices', withUnread(params)).then(function (r) {
      r.unread = true;
      r.allTotal = r.all_total || r.total;
      return r;
    });
  }

  function viewHome(app, isSearch) {
    if (!navigator.onLine) {
      var offIdx = offlineIndex();
      if (offIdx) { viewOfflineList(app, offIdx, isSearch); return; }
    }
    app.innerHTML = '<section class="hero"><div class="skel" style="height:26px;width:180px;margin:0 0 16px"></div><div class="skel" style="height:44px;width:70%"></div></section>' +
      '<div class="layout"><div class="panel"><div class="skel"></div><div class="skel"></div><div class="skel"></div></div><div></div></div>';
    var params = { size: state.filter.size, page: 1, sort: state.filter.sort };
    if (state.filter.category !== '全部') params.category = state.filter.category;
    if (state.filter.deadline) params.deadline = 1;
    if (state.filter.q) params.q = state.filter.q;
    var listP = listRequest(params);
    Promise.all([api('/api/digest'), listP, api('/api/meta')]).then(function (res) {
      var d = res[0], l = res[1], meta = res[2];
      state.lastList = l;
      state.sugg = l.suggestions || null;
      window.__digest = d; window.__meta = meta;
      if (isSearch) setTitle('search', '搜索「' + state.filter.q + '」');
      var head = isSearch
        ? '<section class="hero"><div class="date">搜索结果</div><h1>“' + esc(state.filter.q) + '” 找到 <span class="accent">' + l.total + '</span> 条</h1><p class="lede">' + (l.total ? '标题里出现关键词的排在前面，其次看发布时间与你的画像。' : '换个说法试试，或者去“关于数据”看看覆盖了哪些来源。') + ' <span class="sort-tabs"><button class="chip' + (state.filter.sort === 'new' ? '' : ' active') + '" data-sort="relevance">相关度</button><button class="chip' + (state.filter.sort === 'new' ? ' active' : '') + '" data-sort="new">最新</button></span></p></section>'
        : heroHTML(d, meta);
      var histHTML = '';
      if (isSearch) {
        var others = state.hist.filter(function (x) { return x !== state.filter.q; }).slice(0, 6);
        if (others.length) histHTML = '<div class="hist"><span>最近搜过</span>' + others.map(function (w) {
          return '<button class="chip" data-hist="' + esc(w) + '">' + esc(w) + '</button>';
        }).join('') + '</div>';
      }
      app.innerHTML = head + histHTML + (isSearch ? '' : (onboardHTML() + weekHTML(d.week) + urgentHTML(d) + watchHTML())) + chipsHTML(meta) +
        (l.unread ? '<div class="unread-bar" id="unreadBar">只看未读：' + l.allTotal + ' 条里还有 <b>' + l.total + '</b> 条没读过 <button class="link-btn" data-act="toggle-unread">看全部</button></div>' : '') +
        '<div class="layout"><div id="listWrap">' + listPanelHTML(l.unread ? l.items.slice(0, state.filter.size) : l.items, l.total) + '</div>' + sidebarHTML(d, meta) + '</div>';
      bindList();
      bindChips();
      if (!isSearch && !l.unread && state.filter.page === 1 && !state.filter.q && state.filter.category === '全部') {
        saveSnap(l.items, l.total);
        setTimeout(function () {
          api('/api/notices', { size: 40 }).then(function (l2) { saveSnap(l2.items, l2.total); }).catch(function () {});
          api('/api/snapshot').then(function (idx) {
            if (idx && idx.items && idx.items.length) save('snap_idx', { t: Date.now(), total: idx.total || idx.items.length, items: idx.items });
          }).catch(function () {});
        }, 1200);
      }
      if (!isSearch) {
        loadWatchHits();
        try {
          var sv = sessionStorage.getItem('xs_homeScroll');
          if (sv) { sessionStorage.removeItem('xs_homeScroll'); window.scrollTo(0, parseInt(sv, 10) || 0); }
        } catch (e) {}
      }
    }).catch(function (e) {
      var snap = null;
      try { snap = load('snap', null); } catch (x) {}
      var hasSnap = !!(snap && snap.items && snap.items.length);
      if (hasSnap) { viewSnapshot(app, snap); return; }
      app.innerHTML = stateHTML({ kind: 'error', title: '连不上本地服务',
        text: '页面没能读到数据：' + esc(e.message || '请求失败') + '',
        hint: '本地服务可能没启动。重新运行 start.bat，或 python -m app.server 后再点重试。',
        actions: [{ label: '重试', act: 'retry', primary: true }].concat(hasSnap ? [{ label: '看离线快照', act: 'snapshot' }] : []).concat([{ label: '关于数据', href: '#/about' }]) });
    });
  }

  function saveSnap(items, total) {
    try {
      var slim = (items || []).slice(0, 40).map(function (n) {
        return { id: n.id, title: n.title, summary: n.summary, source: n.source, category: n.category,
                 publish_date: n.publish_date, deadline: n.deadline, deadline_conf: n.deadline_conf,
                 importance: n.importance, peers: n.peers, url: n.url };
      });
      if (slim.length) save('snap', { t: Date.now(), total: total || slim.length, items: slim });
    } catch (e) {}
  }

  function viewSnapshot(app, snap) {
    var mins = Math.max(0, Math.round((Date.now() - (snap.t || 0)) / 60000));
    var ago = mins < 60 ? (mins + ' 分钟前') : (mins < 1440 ? (Math.round(mins / 60) + ' 小时前') : (Math.round(mins / 1440) + ' 天前'));
    document.title = '离线快照 · 晓事 SEU';
    var items = snap.items || [];
    app.innerHTML =
      '<div class="offline-bar"><b>离线快照</b><span>数据生成于 ' + ago + '，共 ' + (snap.total || items.length) + ' 条。联网后会恢复实时数据；问答与详情需要联网。</span><button class="link-btn" data-act="retry">重试联网</button></div>' +
      '<section class="hero"><div class="date">' + new Date().toLocaleDateString('zh-CN') + '</div><h1>现在没有网，先看' + items.length + '条。</h1><p class="lede">这是一份只读快照：标题、来源、截止日期都来自上次成功加载。收藏、已读仍会保存在本机。</p></section>' +
      '<div class="layout"><div id="listWrap">' + items.map(cardHTML).join('') + '</div>' +
      '<aside class="side-stack"><div class="panel rail-card"><h3>离线能做什么</h3><ul class="plain"><li>翻看快照里的通知标题与截止日期</li><li>收藏、标记已读（只存在本机）</li><li>联网后点“重试联网”恢复</li></ul></div></aside></div>';
  }
  function offlineIndex() {
    var o = null;
    try { o = load('snap_idx', null); } catch (e) {}
    return (o && o.items && o.items.length) ? o : null;
  }

  function offlineChipsHTML(items) {
    var PRIORITY = ['考试', '竞赛', '国际交流', '奖助', '就业', '讲座', '后勤'];
    var counts = {};
    items.forEach(function (n) { if (n.category) counts[n.category] = (counts[n.category] || 0) + 1; });
    var avail = Object.keys(counts).filter(function (c) { return c !== '校内动态'; }).sort(function (a, b) { return counts[b] - counts[a]; });
    var picked = [];
    PRIORITY.forEach(function (c) { if (counts[c] && picked.length < 7) picked.push(c); });
    avail.forEach(function (c) { if (picked.length < 7 && picked.indexOf(c) < 0) picked.push(c); });
    var cats = ['全部'].concat(picked);
    var out = cats.map(function (c) {
      return '<button class="chip' + (state.filter.category === c ? ' active' : '') + '" data-cat="' + esc(c) + '" aria-pressed="' + (state.filter.category === c ? 'true' : 'false') + '">' + esc(c) + '</button>';
    }).join('');
    out += '<span class="sep"></span>';
    out += '<button class="chip' + (state.filter.deadline ? ' active' : '') + '" data-act="toggle-dl" aria-pressed="' + (state.filter.deadline ? 'true' : 'false') + '">只看有截止日期</button>';
    out += '<button class="chip' + (state.filter.unread ? ' active' : '') + '" data-act="toggle-unread" aria-pressed="' + (state.filter.unread ? 'true' : 'false') + '">只看未读</button>';
    return '<div class="chips" id="chips">' + out + '</div>';
  }

  function viewOfflineList(app, idx, isSearch) {
    var q = (state.filter.q || '').trim();
    var cat = state.filter.category || '全部';
    var all = idx.items || [];
    var items = all.filter(function (n) {
      if (cat !== '全部' && n.category !== cat) return false;
      if (state.filter.deadline && !n.deadline) return false;
      if (state.filter.unread && readFlag(n.id)) return false;
      if (!q) return true;
      var hay = [n.title, n.summary, n.source].join(' ').toLowerCase();
      var words = q.toLowerCase().split(/\s+/).filter(Boolean);
      for (var i = 0; i < words.length; i++) { if (hay.indexOf(words[i]) < 0) return false; }
      return true;
    });
    if (q) {
      var ql = q.toLowerCase();
      items.sort(function (a, b) {
        var ah = (a.title || '').toLowerCase().indexOf(ql) >= 0 ? 1 : 0;
        var bh = (b.title || '').toLowerCase().indexOf(ql) >= 0 ? 1 : 0;
        if (ah !== bh) return bh - ah;
        return String(b.publish_date || '').localeCompare(String(a.publish_date || ''));
      });
    }
    var total = idx.total || all.length;
    var mins = Math.max(0, Math.round((Date.now() - (idx.t || 0)) / 60000));
    var ago = mins < 60 ? (mins + ' 分钟前') : (mins < 1440 ? (Math.round(mins / 60) + ' 小时前') : (Math.round(mins / 1440) + ' 天前'));
    var bar = '<div class="offline-bar"><b>' + (q ? '离线搜索' : '离线浏览') + '</b><span>本机索引 ' + total + ' 条，存于 ' + ago + '；可搜标题、摘要与来源' + (q ? '，正文与问答需要联网' : '') + '。</span><button class="link-btn" data-act="retry">重试联网</button></div>';
    var head = q
      ? '<section class="hero"><div class="date">离线搜索</div><h1>“' + esc(q) + '” 找到 <span class="accent">' + items.length + '</span> 条</h1><p class="lede">只在本机索引里匹配标题、摘要与来源；正文里的词搜不到。</p></section>'
      : '<section class="hero"><div class="date">' + new Date().toLocaleDateString('zh-CN') + '</div><h1>现在没有网，也能按栏目翻。</h1><p class="lede">标题、来源、栏目与截止日期都在本机；点开任意一条可看离线详情。</p></section>';
    var shown = q ? items : items.slice(0, 60);
    var more = (!q && items.length > shown.length) ? '<p class="fresh">先显示最近 60 条，用搜索或上面的栏目缩小范围。</p>' : '';
    var body;
    if (shown.length) {
      body = '<div class="layout"><div class="panel"><div class="list" id="noteList">' + shown.map(cardHTML).join('') + '</div></div></div>';
    } else {
      body = stateHTML({ kind: 'empty', title: '本地索引里没有匹配的通知',
        text: q ? ('“' + esc(q) + '” 没在本机索引里找到。离线只匹配标题、摘要与来源，正文里的词搜不到。') : '这个分类下暂时没有已保存的通知。',
        hint: '联网后可以搜索全文，也可以直接问一句。',
        actions: [{ label: '看全部', href: '#/' }, { label: '关于数据', href: '#/about' }] });
    }
    app.innerHTML = bar + head + offlineChipsHTML(all) + more + body;
    document.title = (q ? '离线搜索「' + q + '」' : '离线浏览') + ' · 晓事 SEU';
    var box = app.querySelector('#chips');
    if (box) box.addEventListener('click', function (ev) {
      var c = ev.target.closest('[data-cat]');
      if (c) { state.filter.category = c.getAttribute('data-cat'); viewOfflineList(app, idx, isSearch); return; }
      if (ev.target.closest('[data-act="toggle-dl"]')) { state.filter.deadline = !state.filter.deadline; viewOfflineList(app, idx, isSearch); }
    });
  }
  function bindList() {
    var wrap = $('#listWrap');
    if (!wrap) return;
    wrap.addEventListener('click', function (ev) {
      var sortBtn = ev.target.closest('[data-sort]');
      if (sortBtn) { state.filter.sort = sortBtn.getAttribute('data-sort'); state.filter.page = 1; location.hash = '#/search?q=' + encodeURIComponent(state.filter.q) + '&sort=' + state.filter.sort; return; }
      var emptyCat = ev.target.closest('#listWrap [data-cat]');
      if (emptyCat) { state.filter.category = emptyCat.getAttribute('data-cat'); state.filter.page = 1; route(); return; }
      if (ev.target.closest('#listWrap [data-act="go-me"]')) { location.hash = '#/me'; return; }
      var more = ev.target.closest('[data-act="more"]');
      if (more) {
        var l = state.lastList;
        state.filter.page += 1;
        var params = { size: state.filter.size, page: state.filter.page, sort: state.filter.sort };
        if (state.filter.category !== '全部') params.category = state.filter.category;
        if (state.filter.deadline) params.deadline = 1;
        if (state.filter.q) params.q = state.filter.q;
        api('/api/notices', withUnread(params)).then(function (res) {
          var list = $('#noteList');
          list.insertAdjacentHTML('beforeend', res.items.map(cardHTML).join(''));
          var btn = more.parentNode;
          if (state.filter.page * state.filter.size >= res.total) btn.remove();
          else btn.innerHTML = '<button class="btn" data-act="more">加载更多（还有 ' + Math.max(0, res.total - state.filter.page * state.filter.size) + ' 条）</button>';
        });
      }
    });
  }

  function bindChips() {
    var box = $('#chips');
    if (!box || box.dataset.bound === '1') return;
    box.dataset.bound = '1';
    box.addEventListener('click', function (ev) {
      var c = ev.target.closest('[data-cat]');
      if (c) {
        state.filter.category = c.getAttribute('data-cat');
        state.filter.page = 1;
        rerenderHome();
        return;
      }
      if (ev.target.closest('[data-act="toggle-dl"]')) {
        state.filter.deadline = !state.filter.deadline;
        state.filter.page = 1;
        rerenderHome();
      }
    });
    box.addEventListener('change', function (ev) {
      if (ev.target.id === 'sortSel') {
        state.filter.sort = ev.target.value;
        state.filter.page = 1;
        rerenderHome();
      }
    });
  }

  function rerenderHome() {
    var params = { size: state.filter.size, page: 1, sort: state.filter.sort };
    if (state.filter.category !== '全部') params.category = state.filter.category;
    if (state.filter.deadline) params.deadline = 1;
    if (state.filter.q) params.q = state.filter.q;
    listRequest(params).then(function (l) {
      state.lastList = l;
      state.sugg = l.suggestions || null;
      $('#listWrap').innerHTML = listPanelHTML(l.unread ? l.items.slice(0, state.filter.size) : l.items, l.total);
      bindList();
      $$('#chips .chip').forEach(function (c) {
        if (c.hasAttribute('data-cat')) {
          var on = c.getAttribute('data-cat') === state.filter.category;
          c.classList.toggle('active', on); c.setAttribute('aria-pressed', on ? 'true' : 'false');
        }
        if (c.getAttribute('data-act') === 'toggle-dl') {
          c.classList.toggle('active', state.filter.deadline); c.setAttribute('aria-pressed', state.filter.deadline ? 'true' : 'false');
        }
      });
      bindChips();
      window.scrollTo({ top: 320, behavior: 'smooth' });
    });
  }

  /* ---------- detail ---------- */
  function markRead(n) {
    state.read = state.read.filter(function (x) { return x.id !== n.id; });
    state.read.unshift({ id: n.id, title: n.title, at: new Date().toISOString() });
    state.read = state.read.slice(0, 60);
    save('read', state.read);
    if ((state.readIds || []).indexOf(n.id) < 0) {
      state.readIds = state.readIds || [];
      state.readIds.unshift(n.id);
      state.readIds = state.readIds.slice(0, 800);
      save('read_ids', state.readIds);
    }
  }

  function viewDetail(app, id, q) {
    var hlq = (q || '').trim();
    app.innerHTML = '<div class="detail"><div class="skel" style="height:30px;width:60%"></div><div class="skel"></div><div class="skel"></div></div>';
    if (!navigator.onLine) {
      var off = snapLookup(id);
      if (off.hit) { viewOfflineDetail(app, off.hit, off.from); return; }
      detailFallback(app, id, new Error('offline')); return;
    }
    api('/api/notices/' + id).then(function (n) {
      if (n.error) {
        app.innerHTML = stateHTML({ kind: 'error', title: '找不到这条通知',
          text: '它可能已经被合并、归档，或者链接里的编号不对。',
          actions: [{ label: '回到今日', href: '#/', primary: true }, { label: '再试一次', act: 'retry' }] });
        return;
      }
      markRead(n);
      fetch('/api/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ notice_id: n.id, kind: 'view' }) }).catch(function () {});
      var bodyHTML = hlq ? hlText((n.body_text || '').slice(0, 12000), hlq) : esc((n.body_text || '').slice(0, 6000));
      var noBody = !(n.body_text || '').trim();
      var hitCount = (bodyHTML.match(/<mark>/g) || []).length;
      var isSaved = state.saved.some(function (x) { return x.id === n.id; });
      var facts = [];
      var dlFact = n.deadline ? esc(n.deadline) + (n.deadline_conf && n.deadline_conf < 0.7 ? ' <span class="unc">待确认</span>' : '') : '未识别到明确截止日期';
      facts.push(['截止日期', dlFact]);
      if (n.event_date) facts.push(['考试 / 活动时间', esc(evSpan(n.event_date, n.event_end)) + (n.event_kind ? ' <span class="kind">' + esc(n.event_kind) + '</span>' : '')]);
      facts.push(['对象', (n.audience && n.audience.length) ? esc(n.audience.join('、')) : '全校师生']);
      facts.push(['校区', (n.campus && n.campus.length) ? esc(n.campus.join('、')) : '不限']);
      facts.push(['重要度', (n.importance || 3) + ' / 5']);
      var actionsHTML = (n.actions && n.actions.length) ? '<div class="h-row"><h2>要做的事</h2><button class="link-btn" data-act="copy-actions">复制这份清单</button></div><ul class="actions">' + n.actions.map(function (a, i) {
        var key = n.id + ':' + i;
        var done = !!state.done[key];
        return '<li class="' + (done ? 'done' : '') + '"><input type="checkbox" data-done="' + esc(key) + '"' + (done ? ' checked' : '') + '><span>' + esc(a) + '</span></li>';
      }).join('') + '</ul>' : '';
      var schedHTML = '';
      if (n.events && n.events.length > 1) {
        schedHTML = '<h2>全部安排（' + n.events.length + ' 项）</h2><ul class="sched">' + n.events.map(function (e) {
          return '<li><b>' + esc(evSpan(e.date, e.end)) + '</b><span class="kind">' + esc(e.kind || '活动') + '</span><span class="t">' + esc(e.text || '') + '</span></li>';
        }).join('') + '</ul>';
      }
      var matsHTML = (n.materials && n.materials.length) ? '<h2>需要准备</h2><p>' + n.materials.map(esc).join(' · ') + '</p>' : '';
      var attachHTML = '';
      if (n.attachments && n.attachments.length) {
        var rank = { excel: 0, word: 1, pdf: 2, slide: 3, zip: 4, image: 5, video: 6, other: 7 };
        var list = n.attachments.slice().sort(function (a, b) {
          if (typeof a === 'string' || typeof b === 'string') return 0;
          var ra = (a.need_fill ? -9 : 0) + (rank[a.kind] != null ? rank[a.kind] : 7);
          var rb = (b.need_fill ? -9 : 0) + (rank[b.kind] != null ? rank[b.kind] : 7);
          return ra - rb;
        });
        var forms = list.filter(function (a) { return typeof a === 'object' && a.need_fill; }).length;
        attachHTML = '<h2>附件（' + list.length + '）</h2>' +
          (forms ? '<p class="muted" style="font-size:12.5px">带「需填写」的附件，是要你下载填好再提交的材料。</p>' : '') +
          '<div class="attach-list">' + list.map(function (a) {
            var name = typeof a === 'string' ? a : (a.name || a.url || '附件');
            var url = typeof a === 'string' ? a : (a.url || '#');
            var kind = typeof a === 'string' ? 'other' : (a.kind || 'other');
            var ext = typeof a === 'string' ? 'FILE' : (a.ext || 'FILE');
            var need = (typeof a === 'object' && a.need_fill) ? '<span class="att-need">需填写</span>' : '';
            return '<a class="attach" href="' + esc(url) + '" target="_blank" rel="noopener"><span class="ext p-' + esc(kind) + '">' + esc(ext) + '</span><span class="att-name">' + esc(name) + '</span>' + need + '</a>';
          }).join('') + '</div>';
      }
      var ds = []; (n.versions || []).forEach(function (v) { var d = esc(v.captured_at || "").slice(0, 10); if (d && ds.indexOf(d) < 0) ds.push(d); });
      var verHTML = (n.versions && n.versions.length) ? '<h2>版本记录</h2><p class="muted" style="font-size:13px">这条通知被更新过 ' + n.versions.length + ' 次' + (ds.length ? '（' + ds.join("、") + '）' : "") + '</p>' : '';
      var diffHTML = '';
      if (n.diff && n.diff.changed) {
        var add = (n.diff.added || []).map(function (s) { return '<li class="dv-add">+ ' + esc(s) + '</li>'; }).join('');
        var rem = (n.diff.removed || []).map(function (s) { return '<li class="dv-del">− ' + esc(s) + '</li>'; }).join('');
        diffHTML = '<h2>这次更新改了什么</h2>' +
          '<p class="muted" style="font-size:12.5px">对比上一版：新增 ' + (n.diff.added_count || 0) + ' 句，删除 ' + (n.diff.removed_count || 0) + ' 句' + (n.diff.captured_at ? '（上一版抓取于 ' + esc(String(n.diff.captured_at).slice(0, 16)) + '）' : '') + '</p>' +
          '<ul class="diff-list">' + add + rem + '</ul>';
      }
      var relHTML = (n.related && n.related.length) ? '<h2>相关通知</h2><div class="rel-list">' + n.related.map(function (r) {
        return '<a class="attach" href="#/n/' + r.id + '"><span>↗</span><span>' + esc(r.title) + '</span>' +
          ((r.why && r.why.length) ? '<span class="why-rel">' + esc(r.why.join(' · ')) + '</span>' : '') + '</a>';
      }).join('') + '</div>' : '';
      var dlCard = '';
      var icsN = (n.events && n.events.length) || 0;
      var icsLabel = '加入日历（' + (icsN > 1 ? icsN + ' 项' : '.ics') + '）';
      if (n.deadline) {
        var left = n.days_left;
        dlCard = '<div class="panel rail-card"><h3>距离截止</h3><div class="count" style="color:' + (left <= 3 ? 'var(--red)' : 'var(--amber)') + '">' + (left < 0 ? '已截止' : left) + (left >= 0 ? '<small>天</small>' : '') + '</div>' +
          '<div style="font-size:12.5px;color:var(--ink-3);margin-top:6px">' + esc(n.deadline) + (n.deadline_text ? ' · ' + esc(n.deadline_text) : '') + '</div>' +
          '<button class="btn block" data-act="ics" style="margin-top:12px">' + icsLabel + '</button></div>';
      } else if (icsN) {
        dlCard = '<div class="panel rail-card"><h3>安排时间</h3><div style="font-size:13px;color:var(--ink-2)">这条通知有 ' + icsN + ' 个时间安排</div>' +
          '<button class="btn block" data-act="ics" style="margin-top:12px">' + icsLabel + '</button></div>';
      }
      var famHTML = '';
    if (n.family && n.family.length) {
      var famRows = n.family.map(function (f) { return { id: f.id, title: f.title, d: f.publish_date || '', stage: f.stage || '通知' }; });
      famRows.push({ id: n.id, title: n.title, d: n.publish_date || '', stage: '本条' });
      famRows.sort(function (a, b) { return (a.d || '0') < (b.d || '0') ? -1 : 1; });
      famHTML = '<h2>这一系列的通知（' + famRows.length + '）</h2><div class="family">' + famRows.map(function (f) {
        var cur = f.id === n.id;
        return '<div class="fam-item' + (cur ? ' cur' : '') + '"><span class="fam-stage">' + esc(f.stage) + '</span>' +
          (cur ? '<span class="fam-title">' + esc(f.title) + '</span>' : '<a class="fam-title" href="#/n/' + f.id + '">' + esc(f.title) + '</a>') +
          '<span class="muted fam-date">' + esc(fmtDate(f.d)) + '</span></div>';
      }).join('') + '</div><p class="muted" style="margin:8px 0 0;font-size:12px">同一件事的报名、公示、结果会按时间串在这里，点开可对比。</p>';
    }
    var sameHTML = '';
      if (n.same_event && n.same_event.length) {
        sameHTML = '<h2>同一件事，这些栏目也发了</h2><div class="same-ev">' + n.same_event.map(function (r) {
          return '<a class="attach" href="#/n/' + r.id + '"><span>↗</span><span>' + esc(r.title) + '</span><span class="muted">' + esc(r.source) + ' · ' + fmtDate(r.publish_date) + '</span></a>';
        }).join('') + '</div>';
      }
      app.innerHTML = '<div class="detail"><a class="back" href="#/">← 返回列表</a>' +
        '<div class="detail-meta"><span class="tag ' + tagClass(n.category) + '">' + esc(n.category) + '</span>' +
        '<span>' + esc(n.source) + '</span><span class="dot">·</span><span>发布于 ' + esc(fmtDate(n.publish_date)) + '</span>' +
        (n.version > 1 ? '<span class="dot">·</span><span>已更新</span>' : '') + '</div>' +
        '<h1>' + esc(n.title) + '</h1>' +
        '<div class="print-head"><b>' + esc(n.title) + '</b><span>' + esc(n.source) + ' · ' + esc(fmtDate(n.publish_date)) + ' · ' + esc(n.url) + '</span></div>' +
        '<div class="detail-grid"><div>' +
        '<div class="panel article"><h2>AI 摘要</h2><p>' + esc(n.summary || '（暂无摘要）') + '</p>' +
        '<div class="facts">' + facts.map(function (f) { return '<div class="fact"><span>' + f[0] + '</span><b>' + f[1] + '</b></div>'; }).join('') + '</div>' +
        schedHTML +
        (n.deadline_text ? '<p class="evid">原文依据：“' + esc(n.deadline_text) + '”</p>' : '') +
        (n.event_text ? '<p class="evid">安排依据：“' + esc(n.event_text) + '”</p>' : '') +
        '<div class="fb-row"><span class="muted">这条通知对你有用吗？</span>' +
        '<button class="link-btn" data-act="fb" data-kind="useful" data-nid="' + n.id + '">有用</button>' +
        '<button class="link-btn" data-act="fb" data-kind="deadline_wrong" data-nid="' + n.id + '">截止日期不对</button>' +
        '<button class="link-btn" data-act="fb" data-kind="not_mine" data-nid="' + n.id + '">与我无关</button></div>' +
        actionsHTML + matsHTML + attachHTML + diffHTML + verHTML +
        '<h2>原文' + (hlq ? ' <span class="hit-n">命中 ' + hitCount + ' 处</span>' : '') + '</h2>' +
        (noBody
          ? '<div class="no-body"><b>这篇的正文没抓到</b><p>来源页面可能是扫描件、图片，或需要登录才能看到内容。上面的摘要、截止日期和对象，是只凭标题与栏目推断出来的，可能不准。</p></div>'
          : '<div class="' + (hlq ? '' : 'collapse ') + '" id="bodyBox"><div class="body-text">' + bodyHTML + '</div></div>' +
            '<button class="link-btn" data-act="expand" style="margin-top:10px">' + (hlq ? '收起' : '展开全文') + '</button>') +
        '<p style="margin-top:16px"><a class="link-btn" href="' + esc(n.url) + '" target="_blank" rel="noopener">查看官方原文 ↗</a></p>' +
        famHTML + sameHTML + relHTML + '</div></div>' +
        '<aside class="side-stack">' + dlCard +
        '<div class="panel rail-card"><h3>这条通知</h3>' +
        '<button class="link-btn print-btn" data-act="print-notice">打印这份通知</button>' +
        '<button class="btn block ' + (isSaved ? 'saved' : 'primary') + '" data-act="save" aria-pressed="' + (isSaved ? 'true' : 'false') + '"><span aria-hidden="true">' + (isSaved ? '★' : '☆') + '</span> ' + (isSaved ? '已收藏' : '收藏到我的') + '</button>' +
        '<div style="font-size:12px;color:var(--ink-3);margin-top:10px;line-height:1.7">摘要与待办由规则模型自动抽取，可能有误；涉及时间、金额、资格请以官方原文为准。</div></div>' +
        '</aside></div></div>';
      window.scrollTo(0, 0);
      if (hlq) {
        var mk = document.querySelector('.body-text mark');
        if (mk) setTimeout(function () { mk.scrollIntoView({ block: 'center' }); }, 80);
      }
    }).catch(function (e) { detailFallback(app, id, e); });
  }

  function snapLookup(id) {
      var snap = null;
      try { snap = load('snap', null); } catch (x) {}
      var idx = null;
      try { idx = load('snap_idx', null); } catch (x) {}
      var hit = null, from = snap;
      if (snap && snap.items) {
        for (var i = 0; i < snap.items.length; i++) {
          if (String(snap.items[i].id) === String(id)) { hit = snap.items[i]; break; }
        }
      }
      if (!hit && idx && idx.items) {
        for (var j = 0; j < idx.items.length; j++) {
          if (String(idx.items[j].id) === String(id)) { hit = idx.items[j]; from = idx; break; }
        }
      }
      return { hit: hit, from: from };
  }

  function detailFallback(app, id, e) {
    var r = snapLookup(id);
    if (r.hit) { viewOfflineDetail(app, r.hit, r.from); return; }
      var offline = !navigator.onLine;
      app.innerHTML = stateHTML({ kind: 'error', title: offline ? '现在没有网络' : '这条通知没打开',
        text: offline ? '这条通知不在离线快照里，联网后再点重试。' : '读取失败：' + esc(e.message || '未知错误'),
        hint: offline ? '看过首页的通知会存一份只读快照；快照里没有的条目需要联网。' : '本地服务可能中断了。确认 start.bat 在运行后再试。',
        actions: [{ label: '重试', act: 'retry', primary: true }, { label: '回到今日', href: '#/' }] });
  }

  function viewOfflineDetail(app, n, snap) {
    window.__lastDetail = n;
    markRead(n);
    var mins = Math.max(0, Math.round((Date.now() - (snap.t || 0)) / 60000));
    var ago = mins < 60 ? (mins + ' 分钟前') : (mins < 1440 ? (Math.round(mins / 60) + ' 小时前') : (Math.round(mins / 1440) + ' 天前'));
    var isSaved = state.saved.some(function (x) { return x.id === n.id; });
    var facts = [
      ['截止日期', n.deadline ? esc(n.deadline) : '未识别到明确截止日期'],
      ['来源', esc(n.source || '')],
      ['发布', esc(fmtDate(n.publish_date))],
      ['栏目', esc(n.category || '')]
    ];
    document.title = n.title + ' · 离线快照 · 晓事 SEU';
    app.innerHTML = '<div class="detail"><div class="offline-bar"><b>离线快照</b><span>快照生成于 ' + ago + '。正文、附件与相关通知需要联网；下列字段来自上次联网时保存的本地索引。</span><button class="link-btn" data-act="retry">重试联网</button></div>' +
      '<h1>' + esc(n.title) + '</h1>' +
      '<div class="detail-grid"><div><div class="panel article"><h2>AI 摘要</h2><p>' + esc(n.summary || '（快照里没有这条的摘要）') + '</p>' +
      '<div class="facts">' + facts.map(function (f) { return '<div class="fact"><span>' + f[0] + '</span><b>' + f[1] + '</b></div>'; }).join('') + '</div>' +
      '<div class="no-body"><b>正文暂不可用</b><p>原文没有随快照保存在本机。恢复联网后点“重试联网”，就能看到全文、附件与相关通知。</p></div>' +
      (n.url ? '<p style="margin-top:16px"><a class="link-btn" href="' + esc(n.url) + '" target="_blank" rel="noopener">查看官方原文 ↗</a></p>' : '') +
      '</div></div><aside class="side-stack"><div class="panel rail-card"><h3>这条通知</h3>' +
      '<button class="btn block ' + (isSaved ? 'saved' : 'primary') + '" data-act="save" aria-pressed="' + (isSaved ? 'true' : 'false') + '"><span aria-hidden="true">' + (isSaved ? '★' : '☆') + '</span> ' + (isSaved ? '已收藏' : '收藏到我的') + '</button>' +
      '<div style="font-size:12px;color:var(--ink-3);margin-top:10px;line-height:1.7">离线期间的收藏只存在本机，联网后不会丢。</div></div></aside></div></div>';
    window.scrollTo(0, 0);
  }

  /* ---------- ask ---------- */
  function viewAsk(app, q) {
    var sugg = ['期末考试怎么安排？', '奖学金申请截止时间', '四六级报名什么时候截止？', '图书馆讲座有哪些？', '九龙湖校区最近有什么通知？'];
    var aiReady = state.aiStatus && state.aiStatus.configured;
    if (!state.aiStatus) {
      fetch('/api/ai/status').then(function (res) { return res.json(); }).then(function (s) {
        state.aiStatus = s;
        if (location.hash.indexOf('#/ask') === 0) withFocusKeep(function () { viewAsk($('#app'), q); });
      }).catch(function () { state.aiStatus = { configured: false }; });
    }
    if ((state.askMode === 'ai' || state.askMode === 'assistant') && !aiReady) state.askMode = 'local';
    var on = state.askMode;
    var modebar = '<div class="mode-chips" role="group" aria-label="回答方式">' +
      '<button class="chip' + (on === 'local' ? ' active' : '') + '" data-mode="local" aria-pressed="' + (on === 'local' ? 'true' : 'false') + '">本地检索</button>' +
      (aiReady ? '<button class="chip' + (on === 'ai' ? ' active' : '') + '" data-mode="ai" aria-pressed="' + (on === 'ai' ? 'true' : 'false') + '">AI 模式 · ' + esc(state.aiStatus.model || '') + '</button>' : '') +
      (aiReady ? '<button class="chip' + (on === 'assistant' ? ' active' : '') + '" data-mode="assistant" aria-pressed="' + (on === 'assistant' ? 'true' : 'false') + '">日程助手</button>' : '') +
      '</div>';
    app.innerHTML = '<section class="ask-hero"><h1>问一句，只答有出处的话。</h1>' +
      '<p class="lede">从已收录的官方通知里找答案，每句都带原文链接；找不到就说找不到。</p>' + modebar +
      '<form class="ask-box" id="askForm"><input id="askInput" type="search" aria-label="输入你的问题" placeholder="例如：转专业的申请截止到几号？" value="' + esc(q) + '" autocomplete="off"><button class="btn primary" type="submit">查一下</button></form>' +
      '<div class="sugg">' + sugg.map(function (s) { return '<button class="chip" data-ask="' + esc(s) + '">' + esc(s) + '</button>'; }).join('') + '</div>' +
      '<div id="answerBox"></div>' +
      (state.askHistory.length ? '<div class="panel" style="margin-top:22px"><div class="panel-head"><h2>最近问过</h2></div><ul class="side-list">' + state.askHistory.slice(0, 6).map(function (h) { return '<li><a href="#/ask?q=' + encodeURIComponent(h) + '">' + esc(h) + '</a></li>'; }).join('') + '</ul></div>' : '') +
      '</section>';
    $('#askForm').addEventListener('submit', function (ev) { ev.preventDefault(); doAsk($('#askInput').value); });
    $$('[data-ask]').forEach(function (b) { b.addEventListener('click', function () { $('#askInput').value = b.getAttribute('data-ask'); doAsk(b.getAttribute('data-ask')); }); });
    if (q) doAsk(q);
  }

  /* 助手的每步工具结果可能是数组（待办/通知），也可能是单个对象（某条正文），统一成列表 */
  function stepItems(res) {
    if (Array.isArray(res)) return res;
    if (res && typeof res === 'object') {
      if (Array.isArray(res.items)) return res.items;
      if (Array.isArray(res.todos)) return res.todos;
      if (res.title) return [res];
    }
    return [];
  }
  function stepHtml(s) {
    s = s || {};
    var items = stepItems(s.result).slice(0, 5);
    var lines = items.map(function (t) {
      var meta = t.deadline ? ' · 截止 ' + esc(t.deadline) : '';
      var cut = t.body ? ' · 正文 ' + String(t.body).length + ' 字' : '';
      return '<li>' + esc(t.title || '') + meta + cut + '</li>';
    }).join('');
    var note = '';
    if (!items.length && s.result && typeof s.result === 'object') {
      note = s.result.count != null ? '<span class="muted"> 共 ' + s.result.count + ' 条</span>'
        : '<span class="muted"> ' + esc(s.result.error || '已查询') + '</span>';
    }
    return '<li><b>' + esc(s.tool || '') + '</b>' + note + (lines ? '<ul>' + lines + '</ul>' : '') + '</li>';
  }

  /* 模型常回 Markdown：把标题/加粗/列表渲染出来，别让用户看「#」和「**」 */
  function mdLite(text) {
    var lines = String(text || '').split(/\r?\n/);
    var out = [], list = null;
    function inline(s) { return esc(s).replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>'); }
    function closeList() { if (list) { out.push('</' + list + '>'); list = null; } }
    lines.forEach(function (ln) {
      var t = ln.trim();
      if (!t) { closeList(); return; }
      var h = /^(#{1,4})\s+(.*)$/.exec(t);
      if (h) { closeList(); out.push(h[1].length <= 2 ? '<h3>' + inline(h[2]) + '</h3>' : '<h4>' + inline(h[2]) + '</h4>'); return; }
      var b = /^[-*]\s+(.*)$/.exec(t);
      if (b) { if (list !== 'ul') { closeList(); out.push('<ul>'); list = 'ul'; } out.push('<li>' + inline(b[1]) + '</li>'); return; }
      var o = /^(\d+)[.)]\s+(.*)$/.exec(t);
      if (o) { if (list !== 'ol') { closeList(); out.push('<ol>'); list = 'ol'; } out.push('<li>' + inline(o[2]) + '</li>'); return; }
      closeList();
      out.push('<p>' + inline(t) + '</p>');
    });
    closeList();
    return out.join('');
  }

  function doAsk(q) {
    q = (q || '').trim();
    var box0 = $('#answerBox');
    if (q.length < 2) {
      if (box0) box0.innerHTML = '<div class="panel answer refused"><div class="q">问题还不够具体</div><div class="a">至少写两个字的实词，比如「四六级」「奖学金截止」。也可以点上面的示例，或直接去 <a href="#/list">通知列表</a> 按分类翻。</div></div>';
      return;
    }
    if (q.length > 120) {
      if (box0) box0.innerHTML = '<div class="panel answer refused"><div class="q">问题有点长</div><div class="a">把最想问的那件事写成一句话（120 字以内）更容易命中原文。比如只问「转专业什么时候截止」，不必把整段背景都写进来。</div></div>';
      return;
    }
    window.__lastAsk = q;
    state.askHistory = [q].concat(state.askHistory.filter(function (x) { return x !== q; })).slice(0, 10);
    save('askHistory', state.askHistory);
    var box = $('#answerBox');
    var loadText = state.askMode === 'ai' ? '正在检索原文并让模型组织答案…' : (state.askMode === 'assistant' ? '日程助手正在查你的待办和截止…' : '正在检索已收录的通知…');
    box.innerHTML = '<div class="panel answer"><div class="q">' + loadText + '</div><div class="skel" style="margin:0"></div></div>';
    // 慢模型也要有交代：每秒更新已等待时长；结果面板替换掉骨架后计时器自动停
    var t0 = Date.now();
    var timer = null;
    if (state.askMode !== 'local') {
      timer = setInterval(function () {
        var qel = box.querySelector('.q');
        if (!qel || !box.querySelector('.skel')) { clearInterval(timer); return; }
        var s = Math.round((Date.now() - t0) / 1000);
        if (s < 5) return;
        qel.innerHTML = loadText + '<span class="muted" style="display:block;font-size:12px;margin-top:6px">已等待 ' + s + ' 秒' +
          (s >= 20 ? '。外部模型响应慢时会往返几轮，最多约 100 秒；也可以先切回本地检索。' : '…') + '</span>';
      }, 1000);
    }
    if (state.askMode === 'assistant') {
      fetchJson('/api/ai/assistant', { q: q }).then(function (r) {
        var st = '';
        try { st = (Array.isArray(r.steps) ? r.steps : []).map(stepHtml).join(''); } catch (e) { st = ''; }
        box.innerHTML = '<div class="panel answer"><div class="ai-banner">' + (r.budget_exhausted ? '模型这次超时，以下是本地数据 · ' : '') + esc(r.model || '外部模型') + ' · ' + (r.rounds || 0) + ' 轮工具调用 · 外部模型生成，以系统内数据为准</div>' +
          '<div class="q">你问：' + esc(q) + '</div><div class="a md">' + mdLite(r.answer || '（模型没有给出回答）') + '</div>' +
          (st ? '<div class="cites"><div class="cites-h">助手查了这些（本机只读数据）</div><ul class="steps">' + st + '</ul></div>' : '') +
          '<div class="muted" style="font-size:12px;margin-top:12px">助手只读你的待办与已收录通知，不会改动任何数据。</div></div>';
      }).catch(function (e) {
        var d = (e && e.data) || {};
        if (d.mode === 'ai_error') {
          box.innerHTML = '<div class="panel answer refused"><div class="q">模型没连上</div><div class="a">' + esc(d.error || '调用外部模型失败') + '</div><div class="refuse-help"><b>先这样处理</b><p>去「我的 → 模型接入」点「测试连接」，确认密钥和地址有效。</p><p class="muted" style="margin:10px 0 0;font-size:12px"><a href="#/me">去检查模型设置</a> · <button class="link-btn" data-act="ask-retry">重试一次</button> · <button class="link-btn" data-mode="local">先用本地检索</button></p></div></div>';
        } else if (d.mode === 'not_configured') {
          state.askMode = 'local';
          box.innerHTML = '<div class="panel answer refused"><div class="q">还没接入模型</div><div class="a">在「我的 → 模型接入」里填好服务商和密钥后，这里会出现 AI 模式与日程助手。</div><div class="refuse-help"><p class="muted" style="margin:10px 0 0;font-size:12px"><a href="#/me">去接入模型</a> · <button class="link-btn" data-mode="local">先用本地检索</button></p></div></div>';
        } else {
          var off = !navigator.onLine || (e && e.offline);
          box.innerHTML = '<div class="panel answer refused"><div class="q">你问：' + esc(q) + '</div><div class="a">' + (off ? '现在没有网络，助手需要调用外部模型。' : '助手这次没能完成，稍后再试。') + '</div><div class="refuse-help"><p class="muted" style="margin:10px 0 0;font-size:12px"><button class="link-btn" data-act="ask-retry">重试一次</button> · <button class="link-btn" data-mode="local">先用本地检索</button></p></div></div>';
        }
      });
      return;
    }
    if (state.askMode === 'ai') {
      fetchJson('/api/ai/chat', { q: q }).then(function (r) {
        var cites = {};
        (r.citations || []).forEach(function (c) { cites[c.n] = c; });
        var html = esc(r.answer).replace(/\[(\d+)\]/g, function (m, n) {
          var c = cites[n];
          return c ? '<a class="cite" href="#/n/' + c.id + '" title="' + esc(c.title) + '">' + n + '</a>' : m;
        });
        var citeList = (r.citations || []).length ? '<div class="cites"><div class="cites-h">答案基于这几段原文</div>' + r.citations.map(function (c) {
          return '<div class="cite-item"><a href="#/n/' + c.id + '"><span class="n">[' + c.n + ']</span>' + esc(c.title) + ' <span class="muted">— ' + esc(c.source || '') + (c.publish_date ? ' · ' + esc(c.publish_date) : '') + '</span></a>' +
            (c.quote ? '<p class="quote">“' + esc(c.quote) + '”</p>' : '') + '</div>';
        }).join('') + '</div>' : '';
        var aib = '<div class="ai-banner">' + esc(r.model || '外部模型') + ' · ' + ((r.elapsed_ms || 0) / 1000).toFixed(1) + 's · 外部模型生成，请以下方原文为准</div>';
        var err = '';
        if (r.mode === 'ai_error') {
          err = '<div class="refuse-help"><b>模型没连上</b><p>' + esc(r.error || '调用外部模型失败') + '</p><p class="muted" style="margin:10px 0 0;font-size:12px"><a href="#/me">去检查模型设置</a> · <button class="link-btn" data-act="ask-retry">重试一次</button> · <button class="link-btn" data-mode="local">先用本地检索</button></p></div>';
        }
        box.innerHTML = '<div class="panel answer">' + aib +
          '<div class="q">你问：' + esc(q) + '</div><div class="a">' + html + '</div>' + citeList + err +
          '<div class="muted" style="font-size:12px;margin-top:12px">AI 只改写组织，不虚构引用；每一句都对应上面的原文。</div></div>';
        var boxSugg = box.querySelectorAll('[data-ask]');
        for (var bi = 0; bi < boxSugg.length; bi++) {
          boxSugg[bi].addEventListener('click', function (ev2) {
            var w = ev2.currentTarget.getAttribute('data-ask');
            $('#askInput').value = w;
            doAsk(w);
          });
        }
      }).catch(function (e) {
        var d = (e && e.data) || {};
        if (d.mode === 'not_configured') {
          state.askMode = 'local';
          box.innerHTML = '<div class="panel answer refused"><div class="q">还没接入模型</div><div class="a">在「我的 → 模型接入」里填好服务商和密钥后，这里会出现 AI 模式与日程助手。</div><div class="refuse-help"><p class="muted" style="margin:10px 0 0;font-size:12px"><a href="#/me">去接入模型</a> · <button class="link-btn" data-mode="local">先用本地检索</button></p></div></div>';
        } else if (d.mode === 'ai_error') {
          box.innerHTML = '<div class="panel answer refused"><div class="q">模型没连上</div><div class="a">' + esc(d.error || '调用外部模型失败') + '</div><div class="refuse-help"><b>先这样处理</b><p>去「我的 → 模型接入」点「测试连接」，确认密钥和地址有效。</p><p class="muted" style="margin:10px 0 0;font-size:12px"><a href="#/me">去检查模型设置</a> · <button class="link-btn" data-act="ask-retry">重试一次</button> · <button class="link-btn" data-mode="local">先用本地检索</button></p></div></div>';
        } else {
          var off = !navigator.onLine || (e && e.offline);
          box.innerHTML = '<div class="panel answer refused"><div class="q">你问：' + esc(q) + '</div><div class="a">' + (off ? '现在没有网络，AI 模式需要调用外部模型。' : '暂时连不上本地服务。') + '</div><div class="refuse-help"><p class="muted" style="margin:10px 0 0;font-size:12px"><button class="link-btn" data-act="ask-retry">重试一次</button> · <button class="link-btn" data-mode="local">先用本地检索</button></p></div></div>';
        }
      });
      return;
    }
    api('/api/ask', { q: q }).then(function (r) {
      var cites = {};
      (r.citations || []).forEach(function (c) { cites[c.n] = c; });
      var html = esc(r.answer).replace(/\[(\d+)\]/g, function (m, n) {
        var c = cites[n];
        return c ? '<a class="cite" href="#/n/' + c.id + '" title="' + esc(c.title) + '">' + n + '</a>' : m;
      });
      var citeList = (r.citations || []).length ? '<div class="cites"><div class="cites-h">答案来自这几段原文</div>' + r.citations.map(function (c) {
        return '<div class="cite-item"><a href="#/n/' + c.id + '"><span class="n">[' + c.n + ']</span>' + esc(c.title) + ' <span class="muted">— ' + esc(c.source || '') + (c.publish_date ? ' · ' + esc(c.publish_date) : '') + (c.deadline ? ' · 截止 ' + esc(c.deadline) : '') + '</span></a>' +
          (c.quote ? '<p class="quote">“' + esc(c.quote) + '”</p>' : '') + '</div>';
      }).join('') + '</div>' : '';
      var help = '';
      if (r.refused) {
        var sugg = r.suggestions || [];
        help = '<div class="refuse-help"><b>' + (r.mode === 'no_body' ? '找到了通知，但正文是空的' : (r.mode === 'too_short' ? '问题还不够具体' : '没有找到能支撑答案的原文')) + '</b>' +
          '<p>拒答不是出错：没有原文依据时，编一个答案比说“不知道”更糟。</p>' +
          (sugg.length ? '<div class="sugg" style="margin-top:6px">' + sugg.map(function (s) { return '<button class="chip" data-ask="' + esc(s) + '">' + esc(s) + '</button>'; }).join('') + '</div>' : '') +
          '<p class="muted" style="margin:10px 0 0;font-size:12px">也可以 <a href="#/list?q=' + encodeURIComponent(q) + '">去列表页直接搜</a> 或看看 <a href="#/about">已覆盖哪些来源</a>。</p></div>';
      }
      var aib = r.mode === 'ai' ? '<div class="ai-banner">' + esc(r.model || '外部模型') + ' · ' + ((r.elapsed_ms || 0) / 1000).toFixed(1) + 's · 外部模型生成，请以引用原文为准</div>' : '';
      box.innerHTML = '<div class="panel answer' + (r.refused ? ' refused' : '') + '">' + aib +
        '<div class="q">你问：' + esc(q) + '</div><div class="a">' + html + '</div>' + citeList + help +
        (r.refused ? '' : '<div class="muted" style="font-size:12px;margin-top:12px">以上内容为原文摘录，未作改写。</div>') + '</div>';
      var boxSugg = box.querySelectorAll('[data-ask]');
      for (var bi = 0; bi < boxSugg.length; bi++) {
        boxSugg[bi].addEventListener('click', function (ev2) {
          var w = ev2.currentTarget.getAttribute('data-ask');
          $('#askInput').value = w;
          doAsk(w);
        });
      }
    }).catch(function (e) {
      var off = !navigator.onLine || (e && e.offline);
      box.innerHTML = '<div class="panel answer refused"><div class="q">你问：' + esc(q) + '</div>' +
        '<div class="a">' + (off ? '现在没有网络，问答要联网检索原文。' : '连不上本地服务，暂时没法检索原文。') + '</div>' +
        '<div class="refuse-help"><b>先这样处理</b>' +
        '<p>' + (off ? '恢复联网后再点重试；首页的离线快照仍能翻。' : '服务没启动时页面仍能打开，但问答需要服务端检索。确认窗口里运行着 <code>start.bat</code>，或在首页看离线快照。') + '</p>' +
        '<p class="muted" style="margin:10px 0 0;font-size:12px"><button class="link-btn" data-act="ask-retry">重试一次</button> · <a href="#/list">去列表页</a> · <a href="#/about">看抓取状态</a></p></div></div>';
    });
  }

  /* ---------- weekly ---------- */
  function weekList(items, empty, more) {
    if (!items || !items.length) return '<p class="muted" style="margin:6px 0">' + empty + (more ? ' <a href="' + more + '">去看看 →</a>' : '') + '</p>';
    return '<ul class="week-list">' + items.map(function (n) {
      return '<li><a href="#/n/' + n.id + '">' + esc(n.title) + '</a><span class="muted">' +
        (n.deadline ? fmtDate(n.deadline) + ' · ' : (n.event_date ? fmtDate(n.event_date) + ' · ' : '')) +
        esc(n.source) + (n.category ? ' · ' + esc(n.category) : '') + '</span></li>';
    }).join('') + '</ul>';
  }

  function viewWeekly(app, r) {
    var days = parseInt(r.qs.get('days') || '7', 10);
    app.innerHTML = '<div class="skel" style="height:140px"></div>';
    api('/api/weekly', { days: days }).then(function (w) {
      window.__weekly = w;
      var cats = (w.categories || []).slice(0, 8);
      var maxC = cats.length ? cats[0].c : 1;
      var bars = cats.map(function (c) {
        return '<div class="bar-row"><span class="bar-label">' + esc(c.category) + '</span>' +
          '<span class="bar-track"><span class="bar-fill" style="width:' + Math.round(c.c * 100 / maxC) + '%"></span></span>' +
          '<b class="bar-n">' + c.c + '</b></div>';
      }).join('');
      var srcs = (w.sources || []).map(function (s) { return esc(s.source_name) + ' ' + s.c; }).join(' · ');
      app.innerHTML =
        '<section class="hero"><div><p class="eyebrow">简报</p><h1>这一周，学校发了什么。</h1>' +
        '<p class="lede">把最近 ' + w.days + ' 天的新通知、临近截止和考试安排整理成一页，可以复制、下载或打印。</p>' +
        '<div class="hero-actions"><button class="btn sm" data-act="copy-weekly">复制简报</button>' +
        '<a class="btn sm" href="/weekly.md">下载 .md</a>' +
        '<button class="btn sm" data-act="print-weekly">打印</button>' +
        '<span class="sort-tabs"><button class="chip' + (days === 7 ? ' active' : '') + '" data-weekly-days="7" aria-pressed="' + (days === 7 ? 'true' : 'false') + '">7 天</button>' +
        '<button class="chip' + (days === 30 ? ' active' : '') + '" data-weekly-days="30" aria-pressed="' + (days === 30 ? 'true' : 'false') + '">30 天</button></span></div></div>' +
        '<div class="hero-stats"><div class="stat"><b>' + w.span + '</b><span>时间范围</span></div>' +
        '<div class="stat"><b>' + w.total + '</b><span>新增通知</span></div>' +
        '<div class="stat warn"><b>' + w.deadlines.length + '</b><span>临近截止</span></div>' +
        '<div class="stat"><b>' + w.todos + '</b><span>在办待办</span></div></div></section>' +
        '<div class="layout"><div>' +
        '<div class="panel"><div class="panel-head"><h2>谁在发</h2><span class="muted">' + srcs + '</span></div>' + bars + '</div>' +
        '<div class="panel"><div class="panel-head"><h2>临近截止</h2><a class="muted" href="#/todo">全部待办 →</a></div>' + weekList(w.deadlines, '这段时间没有临近的截止日期。', '#/todo') + '</div>' +
        '<div class="panel"><div class="panel-head"><h2>考试与活动</h2><a class="muted" href="#/calendar">日历 →</a></div>' + weekList(w.events, '这段时间没有排期。', '#/calendar') + '</div>' +
        '</div><aside class="side-stack">' +
        '<div class="panel"><div class="panel-head"><h2>值得关注</h2></div>' + weekList(w.important, '暂无高优先级通知。', '#/') + '</div>' +
        '<div class="panel"><div class="panel-head"><h2>本期新增</h2></div>' + weekList(w.new.slice(0, 8), '这段时间没有新通知。', '#/') + '</div>' +
        '</aside></div>';
      var picks = app.querySelectorAll('[data-weekly-days]');
      for (var i = 0; i < picks.length; i++) {
        picks[i].addEventListener('click', function (ev) {
          location.hash = '#/weekly?days=' + ev.currentTarget.getAttribute('data-weekly-days');
        });
      }
    }).catch(function (e) {
      app.innerHTML = stateHTML({ kind: 'error', title: '简报没生成出来',
        text: '请求失败：' + esc(e.message || '未知错误'),
        hint: '简报由本地服务按数据库现算，服务没起来时会失败。',
        actions: [{ label: '重试', act: 'retry', primary: true }, { label: '回到今日', href: '#/' }] });
    });
  }
  /* ---------- calendar ---------- */
  function viewCalendar(app) {
    if (!state.calMonth) { var n = new Date(); state.calMonth = new Date(n.getFullYear(), n.getMonth(), 1); }
    app.innerHTML = '<section class="hero" style="padding-bottom:0"><div class="date">截止与安排</div><h1>什么时候要交，什么时候要考。</h1><p class="lede">截止日期与考试/讲座/活动的发生时间同框显示；导出 .ics 可导入手机日历——每个事件都带“前一天”提醒，多天安排会覆盖完整区间。</p></section>' +
      '<div class="cal-head"><div style="display:flex;gap:8px;align-items:center"><button class="btn" data-act="prev" aria-label="上一个月">←</button><h2 id="calTitle"></h2><button class="btn" data-act="next" aria-label="下一个月">→</button></div>' +
      '<a class="btn primary" href="/api/calendar.ics?days=90" download>导出未来 90 天 .ics</a></div>' +
      '<div id="calHint" class="cal-hint" hidden></div><div class="panel cal-grid-panel" style="padding:14px"><div class="cal" id="calGrid"></div></div>' +
      '<div class="panel cal-agenda-panel"><div class="panel-head"><h2 id="calAgendaTitle">本月安排</h2></div><div class="cal-agenda" id="calAgenda"></div></div>' +
      '<div id="calList" style="margin-top:18px"></div>';
    renderCalendar();
    $$('[data-act="prev"],[data-act="next"]').forEach(function (b) {
      b.addEventListener('click', function () {
        var m = state.calMonth;
        state.calMonth = new Date(m.getFullYear(), m.getMonth() + (b.getAttribute('data-act') === 'next' ? 1 : -1), 1);
        renderCalendar();
      });
    });
  }

  /* 日历要看到“全部”截止与排期；接口单页最多 50 条，所以按页取完。 */
  function loadAll(params) {
    var out = [], page = 1;
    function step() {
      var q = Object.assign({}, params, { size: 50, page: page });
      return api('/api/notices', q).then(function (r) {
        var its = r.items || [];
        out = out.concat(its);
        if (its.length === 50 && page < 8) { page += 1; return step(); }
        return out;
      });
    }
    return step();
  }

  function renderCalendar() {
    Promise.all([
      loadAll({ deadline: 1, hist: 1, all: 1, sort: 'deadline' }),
      loadAll({ event: 1, hist: 1, all: 1, sort: 'deadline' })
    ]).then(function (res) {
      var items = res[0] || [];
      var eventItems = res[1] || [];
      var m = state.calMonth, y = m.getFullYear(), mo = m.getMonth();
      var ym = y + '-' + String(mo + 1).padStart(2, '0');
      $('#calTitle').textContent = y + ' 年 ' + (mo + 1) + ' 月';
      var byDay = {};
      items.forEach(function (n) { if (n.deadline) (byDay[n.deadline] = byDay[n.deadline] || []).push({ n: n, t: 'dl' }); });
      eventItems.forEach(function (n) { if (n.event_date) (byDay[n.event_date] = byDay[n.event_date] || []).push({ n: n, t: 'ev' }); });
      var first = new Date(y, mo, 1).getDay(), days = new Date(y, mo + 1, 0).getDate();
      var cells = [];
      ['日', '一', '二', '三', '四', '五', '六'].forEach(function (d) { cells.push('<div class="dow">' + d + '</div>'); });
      for (var i = 0; i < first; i++) cells.push('<div class="cell blank"></div>');
      var todayStr = new Date().toISOString().slice(0, 10);
      var inMonth = 0;
      for (var d = 1; d <= days; d++) {
        var ds = y + '-' + String(mo + 1).padStart(2, '0') + '-' + String(d).padStart(2, '0');
        var dayEvs = byDay[ds] || [];
        inMonth += dayEvs.length;
        var evHTML = dayEvs.slice(0, 2).map(function (x) {
          var n = x.n;
          return '<div class="ev' + (x.t === 'ev' ? ' ev-ev' : '') + '" title="' + esc(n.title) + '"><a href="#/n/' + n.id + '">' + (x.t === 'ev' ? '[' + esc(n.event_kind || '活动') + '] ' : '') + esc(n.title) + '</a></div>';
        }).join('');
        if (dayEvs.length > 2) evHTML += '<div class="ev g">还有 ' + (dayEvs.length - 2) + ' 项</div>';
        cells.push('<div class="cell' + (ds === todayStr ? ' today' : '') + '"><div class="dnum">' + d + '</div>' + evHTML + '</div>');
      }
      $('#calGrid').innerHTML = cells.join('');
      var ag = Object.keys(byDay).filter(function (k) { return k.slice(0, 7) === ym; }).sort();
      var agN = ag.reduce(function (s, k) { return s + byDay[k].length; }, 0);
      $('#calAgendaTitle').textContent = y + ' 年 ' + (mo + 1) + ' 月 · 本月安排（' + agN + ' 项）· 数据截至 ' + todayStr;
      $('#calAgenda').innerHTML = agN ? ag.map(function (k) {
        return byDay[k].map(function (x) {
          return '<div class="ag-row"><span class="ag-d">' + esc(String(k).slice(5)) + '</span><span class="ag-k">' + (x.t === 'ev' ? esc(x.n.event_kind || '活动') : '截止') + '</span><span class="ag-t">' + esc(x.n.title) + '</span></div>';
        }).join('');
      }).join('') : '<div class="ag-row"><span class="ag-t">这个月没有截止日期或安排。</span></div>';

      var hint = $('#calHint');
      if (hint) {
        if (inMonth === 0) {
          var months = {};
          Object.keys(byDay).forEach(function (k) { months[k.slice(0, 7)] = 1; });
          var others = Object.keys(months).filter(function (k) { return k !== ym; }).sort();
          var nearest = others.filter(function (k) { return k > ym; })[0] || others.filter(function (k) { return k < ym; }).pop();
          var jump = nearest ? ' <a class="link-btn" data-ym="' + nearest + '" href="javascript:void 0">跳到 ' + nearest.replace('-', ' 年 ') + ' 月 →</a>' : '';
          hint.innerHTML = '<span>这个月没有截止日期，也没有考试或活动安排。</span>' + jump;
          hint.hidden = false;
          hint.querySelectorAll('a[data-ym]').forEach(function (a) {
            a.addEventListener('click', function () {
              var q = a.getAttribute('data-ym').split('-');
              state.calMonth = new Date(parseInt(q[0], 10), parseInt(q[1], 10) - 1, 1);
              renderCalendar();
            });
          });
        } else {
          hint.hidden = true;
          hint.innerHTML = '';
        }
      }

      var upcoming = items.filter(function (n) { return n.days_left >= 0; }).slice(0, 12);
      var upEv = eventItems.filter(function (n) { return String(n.event_date) >= todayStr; }).sort(function (a, b) { return String(a.event_date).localeCompare(String(b.event_date)); }).slice(0, 8);
      var evPanel = upEv.length ? '<div class="panel" style="margin-bottom:16px"><div class="panel-head"><h2>排期：考试与活动</h2><span class="muted" style="font-size:12px">' + upEv.length + ' 项</span></div><div class="list">' + upEv.map(function (n) {
        return '<a class="attach" href="#/n/' + n.id + '"><span>' + esc(n.event_kind || '活动') + '</span><span>' + esc(n.title) + '</span><span class="ext">' + esc(String(n.event_date).slice(5)) + '</span></a>';
      }).join('') + '</div></div>' : '';
      var dlBody = upcoming.length ? '<div class="list">' + upcoming.map(cardHTML).join('') + '</div>'
        : '<div class="empty"><b>接下来没有已识别的截止日期</b>已识别的截止都在今天之前，或原文没有写清日期。<br><a class="link-btn" href="#/">看全部通知 →</a></div>';
      if (upcoming.length) dlBody += '<div class="cal-more"><a class="link-btn" href="#/todo">在待办里看可勾选的全部 →</a></div>';
      $('#calList').innerHTML = evPanel + '<div class="panel"><div class="panel-head"><h2>接下来 ' + upcoming.length + ' 项截止</h2><span class="muted" style="font-size:12px">共识别 ' + items.length + ' 条</span></div>' + dlBody + '</div>';
    });
  }

  /* ---------- me ---------- */
  function viewMe(app) {
    var p = state.profile;
    var grades = ['', '2022', '2023', '2024', '2025', '2026', '2027', '2028'];
    var campuses = ['', '九龙湖', '四牌楼', '丁家桥', '无锡', '苏州'];
    var cats = TAGS_ALL;
    if (!state.aiStatus) {
      fetch('/api/ai/status').then(function (res) { return res.json(); }).then(function (s) {
        state.aiStatus = s;
        if (location.hash.indexOf('#/me') === 0) viewMe($('#app'));
      }).catch(function () { state.aiStatus = { configured: false }; });
      return;
    }
    var aiReady = !!state.aiStatus.configured;
    app.innerHTML = '<section class="hero" style="padding-bottom:0"><div class="date">我的</div><h1>让排序认识你，但数据只留在本机。</h1><p class="lede">画像保存在浏览器 localStorage，不会上传；服务端只按参数排序，不落库。</p></section>' +
      '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>关注词</h2><span class="muted">有新通知时，首页先告诉你</span></div>' +
      '<div class="watch-add"><input id="watchInput" type="search" aria-label="添加关注词" placeholder="如：转专业、四六级、奖学金" maxlength="12"><button class="btn primary" data-act="watch-add">加入关注</button></div>' +
      '<div class="notify-row">' + (state.notify ? '<span class="muted">桌面提醒已开启：关注词有新通知时会弹一条。</span><button class="link-btn" data-act="notify-off">关闭</button>' : '<span class="muted">想在桌面收到关注词提醒？</span><button class="link-btn" data-act="notify-on">开启桌面提醒</button>') + '</div>' +
      (state.watch.length
        ? '<div class="tag-picker" style="margin-top:10px">' + state.watch.map(function (w) { var u = (state.watchUnread || {})[w]; return '<button class="chip active" data-act="watch-del" data-word="' + esc(w) + '">' + esc(w) + (u ? ' · 新 ' + u : '') + " ×</button>"; }).join("") + "</div>"
        : '<p class="muted" style="margin:10px 0 0">还没有关注词。加一个，首页会替你盯着。</p>') +
      "</div>" +
      '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>外观</h2></div>' +
      '<p class="muted" style="margin:0 0 12px;font-size:13px">深色模式在晚上更省眼；选「跟随系统」会随系统深浅色自动切换。设置只存在本机。</p>' +
      '<div class="seg" role="group" aria-label="外观">' + [['auto', '跟随系统'], ['light', '浅色'], ['dark', '深色']].map(function (o) {
        return '<button class="chip' + ((state.theme || 'auto') === o[0] ? ' active' : '') + '" data-act="theme-set" data-theme="' + o[0] + '" aria-pressed="' + ((state.theme || 'auto') === o[0] ? 'true' : 'false') + '">' + o[1] + '</button>';
      }).join('') + '</div></div>' +
      '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>身份画像</h2><button class="btn" id="saveProfile">保存</button></div>' +
      '<div class="profile">' +
      '<div class="field"><label>身份</label><select id="pRole">' + ['本科生', '研究生'].map(function (r) { return '<option' + (p.role === r ? ' selected' : '') + '>' + r + '</option>'; }).join('') + '</select></div>' +
      '<div class="field"><label>年级（入学年）</label><select id="pGrade">' + grades.map(function (g) { return '<option value="' + g + '"' + (p.grade === g ? ' selected' : '') + '>' + (g ? g + ' 级' : '不填写') + '</option>'; }).join('') + '</select></div>' +
      '<div class="field"><label>主要校区</label><select id="pCampus">' + campuses.map(function (c) { return '<option value="' + c + '"' + (p.campus === c ? ' selected' : '') + '>' + (c || '不填写') + '</option>'; }).join('') + '</select></div>' +
      '<div class="field"><label>关注方向（可多选）</label><div class="tag-picker" id="pTags">' + cats.map(function (c) { return '<button class="chip' + (p.tags.indexOf(c) >= 0 ? ' active' : '') + '" data-tag="' + c + '" aria-pressed="' + (p.tags.indexOf(c) >= 0 ? 'true' : 'false') + '">' + c + '</button>'; }).join('') + '</div></div>' +
      '</div></div>' +
      '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>阅读进度</h2><button class="link-btn" data-act="unread-only">只看未读 →</button></div>' +
      '<div class="kpi-row" style="margin:6px 0 0"><div class="kpi"><b id="statUnread">–</b><span>还没读</span></div>' +
      '<div class="kpi"><b>' + state.readIds.length + '</b><span>本机记下已读</span></div>' +
      '<div class="kpi"><b>' + state.saved.length + '</b><span>收藏</span></div></div>' +
      '<p class="muted" id="statNote" style="margin:8px 0 0;font-size:12.5px">已读与收藏只存在这台设备，最多记 800 条已读；清空浏览记录会让它们重新变回未读。</p></div>' +
      '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>模型接入</h2><span class="muted">自带密钥，OpenAI 兼容接口；Key 只存本机数据库</span></div>' +
      '<div class="profile">' +
      '<div class="field"><label>服务商</label><select id="aiProvider">' + Object.keys(window.__AI_PRESETS || {}).map(function (k) { return '<option value="' + k + '">' + k + '</option>'; }).join('') + '</select></div>' +
      '<div class="field"><label>模型名</label><input id="aiModel" type="text" placeholder="留空用该服务商默认模型"></div>' +
      '<div class="field"><label>接口地址（一般不用改）</label><input id="aiBase" type="text" placeholder="留空用默认地址"></div>' +
      '<div class="field"><label>API Key</label><input id="aiKey" type="password" autocomplete="off" placeholder="粘贴服务商给的 API Key，只存本机"></div>' +
      '<div class="ai-actions"><button class="btn primary" id="aiSave">保存并测试</button> <button class="btn" id="aiTestBtn">测试连接</button><span id="aiTestStatus" class="ai-status" role="status"></span></div>' +
      '<p class="muted" style="margin:8px 0 0;font-size:12.5px">配置后「问一句」页多出两种模式：AI 模式（仍只基于站内原文作答）与日程助手（只读你的待办和截止，帮你排先后）。不配置就一切照旧。</p></div></div>' +
      '<div class="layout" style="margin-top:18px"><div class="panel"><div class="panel-head"><h2>我收藏的（' + state.saved.length + '）</h2>' + (state.saved.length ? '<button class="btn" data-act="clear-save" style="font-size:12px">清空</button>' : '') + '</div>' +
      (state.saved.length ? '<div class="list">' + state.saved.map(function (n) { return cardHTML(n); }).join('') + '</div>' : '<div class="empty"><b>还没有收藏</b>在通知详情页点“收藏到我的”，重要的事就不会沉底。<a href="#/">去首页看看 →</a></div>') + '</div>' +
      '<aside class="side-stack"><div class="panel"><div class="panel-head"><h2>最近看过</h2>' + (state.read.length ? '<button class="btn" data-act="clear-read" style="font-size:12px">清空</button>' : '') + '</div><ul class="side-list">' +
      (state.read.length ? state.read.slice(0, 8).map(function (r) { return '<li><a href="#/n/' + r.id + '">' + esc(r.title) + '</a></li>'; }).join('') : '<li class="muted" style="padding:14px 18px">还没有浏览记录。<a href="#/">去首页 →</a></li>') + '</ul></div></aside></div>' +
      '<p class="muted" style="margin:16px 0 0;font-size:12.5px">第一次打开时的上手提示：<button class="link-btn" data-act="ob-reset">重新显示</button></p>';
    state.meRefresh = function () { viewMe($('#app')); };
    api('/api/notices', { size: 1, unread: 1, read_ids: (state.readIds || []).join(',') }).then(function (r) {
      var u = $('#statUnread'); if (u) u.textContent = r.total;
      var n = $('#statNote');
      if (n && r.all_total) n.textContent = '首页可见 ' + r.all_total + ' 条，其中 ' + r.total + ' 条还没读；已读与收藏只存在这台设备，最多记 800 条。';
    }).catch(function () { var u = $('#statUnread'); if (u) u.textContent = '—'; });
    $('#pTags').addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-tag]');
      if (b) { b.classList.toggle('active'); b.setAttribute('aria-pressed', b.classList.contains('active') ? 'true' : 'false'); }
    });
    $('#saveProfile').addEventListener('click', function () {
      state.profile = {
        role: $('#pRole').value,
        grade: $('#pGrade').value,
        campus: $('#pCampus').value,
        tags: $$('#pTags .chip.active').map(function (b) { return b.getAttribute('data-tag'); })
      };
      save('profile', state.profile);
      toast('已保存，排序已更新');
      setTimeout(function () { location.hash = '#/'; }, 500);
    });
    function bindAiCfg() {
      var sv = $('#aiSave'), tt = $('#aiTestBtn'), stx = $('#aiTestStatus');
      if (!sv) return;
      sv.addEventListener('click', function () {
        var pv = $('#aiProvider').value;
        sv.disabled = true; sv.textContent = '保存中…';
        fetchJson('/api/ai/config', { provider: pv, model: $('#aiModel').value.trim(), base_url: $('#aiBase').value.trim(), api_key: $('#aiKey').value.trim() }).then(function (r) {
          sv.disabled = false; sv.textContent = '保存并测试';
          if (r.ok) {
            stx.textContent = r.test && r.test.ok ? '✓ 已连通（' + (r.model || '') + '，' + ((r.test.elapsed_ms || 0) / 1000).toFixed(1) + 's）' : '已保存，但测试没通过：' + (r.test && r.test.error ? r.test.error : '原因未知');
            state.aiStatus = r;
            stx.className = 'ai-status' + (r.test && r.test.ok ? ' ok' : ' bad');
          } else {
            stx.textContent = '保存失败：' + (r.error || '未知原因');
            stx.className = 'ai-status bad';
          }
        }).catch(function () {
          sv.disabled = false; sv.textContent = '保存并测试';
          stx.textContent = '连不上本地服务，配置没有保存。';
          stx.className = 'ai-status bad';
        });
      });
      tt.addEventListener('click', function () {
        tt.disabled = true; tt.textContent = '测试中…';
        fetchJson('/api/ai/test', {}).then(function (r) {
          tt.disabled = false; tt.textContent = '测试连接';
          if (r.ok) { stx.textContent = '✓ 已连通（' + (r.model || '') + '，' + ((r.elapsed_ms || 0) / 1000).toFixed(1) + 's）'; stx.className = 'ai-status ok'; }
          else { stx.textContent = '测试没通过：' + (r.error || '原因未知'); stx.className = 'ai-status bad'; }
        }).catch(function () {
          tt.disabled = false; tt.textContent = '测试连接';
          stx.textContent = '连不上本地服务，测试没有执行。';
          stx.className = 'ai-status bad';
        });
      });
    }
    function loadAiCfg() {
      fetch('/api/ai/status').then(function (res) { return res.json(); }).then(function (s) {
        state.aiStatus = s;
        if (location.hash.indexOf('#/me') !== 0) return;
        var pv = $('#aiProvider');
        if (!pv) return;
        var preset = (window.__AI_PRESETS || {})[s.provider] || {};
        pv.value = s.provider || 'deepseek';
        $('#aiModel').value = s.model || preset.model || '';
        $('#aiBase').value = s.base_url || preset.base_url || '';
        $('#aiKey').placeholder = s.key_set ? '已保存（' + (s.masked_key || '') + '）·留空则不修改' : '粘贴服务商给的 API Key，只存本机';
        var stx = $('#aiTestStatus');
        stx.textContent = s.configured ? (s.key_set ? '已配置：' + (s.masked_key || '') + '，可点「测试连接」' : '密钥未保存，先填 Key 再保存') : '还没配置过模型。选服务商，填 Key，保存后「问一句」页会出现 AI 模式与日程助手。';
        stx.className = 'ai-status' + (s.configured ? ' ok' : '');
      }).catch(function () {});
    }
    loadAiCfg();
    bindAiCfg();
  }

  /* ---------- about ---------- */
  function viewAbout(app) {
    app.innerHTML = '<section class="hero" style="padding-bottom:0"><div class="date">关于数据</div><h1>每一条都写得清楚：从哪来、什么时候抓的、可能错在哪。</h1></section><div class="skel" style="height:120px;margin-top:20px"></div>';
    Promise.all([api('/api/meta'), api('/api/stats')]).then(function (res) {
      var m = res[0], s = res[1];
      var ok = m.sources.filter(function (x) { return (x.state || 'ok') === 'ok'; }).length;
      var rows = m.sources.map(function (x) {
        var st = x.state || (x.last_status === 'ok' ? 'ok' : 'warn');
        var cls = st === 'ok' ? '' : (st === 'warn' ? ' warn' : ' bad');
        var label = st === 'ok' ? '正常' : (st === 'warn' ? '注意' : '异常');
        return '<tr><td><a href="' + esc(x.homepage) + '" target="_blank" rel="noopener">' + esc(x.name) + '</a></td><td>' + esc(x.dept || '') + '</td><td>' + (x.notice_count || 0) + '</td><td>' + esc((x.last_run_at || '').slice(0, 16).replace('T', ' ')) + '</td><td><span class="badge ' + cls + '">' + label + '</span>' + (x.reason ? ' <span class="muted" style="font-size:12px">' + esc(x.reason) + '</span>' : '') + '</td></tr>';
      }).join('');
      var badNames = m.sources.filter(function (x) { return x.state === 'bad'; }).map(function (x) { return x.name; });
      var banner = badNames.length ? '<div class="alert"><b>' + badNames.length + ' 个来源连续抓取失败</b><span>' + esc(badNames.join('、')) + '。这些栏目的新通知可能没有收进来，点“立即更新”重试；如果一直失败，通常是对方网站改了页面结构。</span></div>' : '';
      app.innerHTML = '<section class="hero" style="padding-bottom:0"><div class="date">关于数据</div><h1>每一条都写得清楚：从哪来、什么时候抓的、可能错在哪。</h1><p class="lede">本站只读取各院部官网的公开列表与详情页，不登录、不抓取任何需要身份认证的内容。</p></section>' +
        '<div class="about-grid"><div class="kpi"><b>' + s.total + '</b><span>累计通知</span></div><div class="kpi"><b>' + m.sources.length + '</b><span>接入来源</span></div><div class="kpi"><b>' + ok + '</b><span>来源正常</span></div><div class="kpi"><b>' + (m.last_crawl || '').slice(0, 10) + '</b><span>最近抓取</span></div></div>' +
        '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>数据新鲜度</h2><span class="muted" style="font-size:12px" id="freshLine">最近一次抓取：' + esc((m.last_crawl || '尚未抓取').replace('T', ' ')) + '</span></div>' +
        '<div class="fresh-row"><p class="muted" style="margin:0">点“立即更新”会在后台重新抓取全部 ' + m.sources.length + ' 个来源，抓取期间页面仍可正常浏览。</p>' +
        '<button class="btn primary" data-act="refresh"' + (m.refresh && m.refresh.running ? ' disabled' : '') + '>' + (m.refresh && m.refresh.running ? '正在更新…' : '立即更新') + '</button></div></div>' +
        '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>订阅</h2><span class="muted" style="font-size:12px">用任意 RSS 阅读器订阅，新通知自己找上来</span></div>' +
        '<div class="fresh-row"><p class="muted" style="margin:0">Atom 源：<a href="/feed.xml" target="_blank" rel="noopener">全部通知</a> · <a href="/feed.xml?category=%E8%80%83%E8%AF%95" target="_blank" rel="noopener">考试</a> · <a href="/feed.xml?category=%E7%AB%9E%E8%B5%9B" target="_blank" rel="noopener">竞赛</a> · <a href="/feed.xml?category=%E5%A5%96%E5%8A%A9" target="_blank" rel="noopener">奖助</a></p>' +
        '<button class="btn" data-act="copy-feed">复制订阅地址</button></div>' +
        '<p class="muted" style="margin:10px 0 0;font-size:12.5px">不需要 JavaScript？用 <a href="/list" target="_blank" rel="noopener">无脚本列表页 /list</a> 也能读、能筛、能分享。</p></div>' +
        '<div class="panel" style="margin-top:18px"><div class="panel-head"><h2>数据出口</h2><span class="muted" style="font-size:12px">想自己分析？原始数据直接拿走</span></div>' +
        '<div class="fresh-row"><p class="muted" style="margin:0">全站通知（不含校内动态，共 ' + s.categories.reduce(function (a, c) { return a + c.c; }, 0) + ' 条）可导出为 <a href="/export.csv" target="_blank" rel="noopener">CSV</a> 或 <a href="/api/export.json" target="_blank" rel="noopener">JSON</a>；加 <code>?all=1</code> 含校内动态，加 <code>?category=竞赛</code> 只导某一类。</p>' +
        '<a class="btn" href="/export.csv">下载 CSV</a></div>' +
        '<p class="muted" style="margin:10px 0 0;font-size:12.5px">字段：id / title / source / category / publish_date / deadline / importance / event_date / event_kind / audience / campus / summary / actions / url。CSV 带 BOM，Excel 直接打开不乱码；不含任何个人数据。</p></div>' +
        banner +
        '<div class="panel"><div class="panel-head"><h2>来源清单</h2><span class="muted" style="font-size:12px">最近一次抓取状态</span></div>' +
        '<table class="table"><thead><tr><th>来源</th><th>部门</th><th>收录</th><th>最近抓取</th><th>状态</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
        '<div class="prose" style="margin-top:26px">' +
        '<h2>怎么工作的</h2><p>采集器按来源分别解析列表页与详情页，抽取标题、发布时间、正文、附件；随后用规则模型识别分类、适用对象、校区、截止时间与“要做的事”，并生成摘要。入库时按标题去重、按内容哈希判断更新，旧版本会留档。</p>' +
        '<h2>排序怎么算</h2><p>score = 40% 相关度 + 25% 紧急度 + 15% 重要度 + 12% 新鲜度 + 8% 你的反馈。相关度由身份、年级、校区、关注方向共同决定；紧急度按剩余天数线性衰减。</p>' +
        '<h2>会错在哪</h2><p>截止时间靠正则 + 关键词窗口识别，遇到“另行通知”“以系统为准”会留空而不是猜；分类与对象也可能误判。所有结论都附原文链接，涉及时间、金额、资格时请点开原文核对。</p>' +
        '<h2>隐私</h2><p>没有账号体系。身份画像、收藏、已读、待办勾选全部存在浏览器本地；服务端不写这些数据，也不记录访问日志。</p><p style="margin:10px 0 0"><button class="link-btn" data-act="ob-reset">重新显示上手引导</button></p>' +
        '<h2>课程说明</h2><p>本作品为《人工智能通识导论》“人工智能 +”创意作业，非东南大学官方应用；数据版权归各发布单位所有。</p></div>';
    });
  }

  var refreshTimer = null;
  function startRefresh() {
    var btn = document.querySelector('[data-act="refresh"]');
    if (btn) { btn.disabled = true; btn.textContent = '正在更新…'; }
    apiPost('/api/refresh', {}).then(function (r) {
      toast(r.started ? '已开始更新，可继续浏览' : '已经在更新中');
      if (refreshTimer) clearTimeout(refreshTimer);
      pollRefresh(0);
    }).catch(function (e) {
      toast('更新失败：' + e.message);
      if (btn) { btn.disabled = false; btn.textContent = '立即更新'; }
    });
  }
  function pollRefresh(n) {
    api('/api/refresh').then(function (st) {
      var btn = document.querySelector('[data-act="refresh"]');
      var line = $('#freshLine');
      var homeUp = document.querySelector('.fresh [data-act="refresh"]');
      if (homeUp) { homeUp.textContent = st.running ? '正在更新…' : '立即更新'; homeUp.disabled = !!st.running; }
      if (st.running) {
        if (btn) btn.textContent = '正在更新…';
        if (line) line.textContent = '抓取中，开始于 ' + (st.started_at || '');
        if (n < 160) refreshTimer = setTimeout(function () { pollRefresh(n + 1); }, 2500);
        return;
      }
      if (btn) { btn.disabled = false; btn.textContent = '立即更新'; }
      if (line) line.textContent = '最近一次抓取：' + (st.finished_at || '') + ' · 新增 ' + (st.inserted || 0) + ' 条，更新 ' + (st.updated || 0) + ' 条';
      toast('更新完成：新增 ' + (st.inserted || 0) + ' 条，更新 ' + (st.updated || 0) + ' 条');
      refreshTimer = setTimeout(function () { route(); }, 700);
    }).catch(function () {});
  }

  /* ---------- todo ---------- */
  function todoItemHTML(x, hiddenMode) {
    var acts = (x.actions || []).map(function (a, i) {
      var k = 't' + x.id + ':' + i;
      return '<li class="' + (state.done[k] ? 'done' : '') + '"><label class="todo-line">' +
        '<input type="checkbox" data-done="' + esc(k) + '"' + (state.done[k] ? ' checked' : '') + '>' +
        '<span>' + esc(a) + '</span></label></li>';
    }).join('');
    var last = hiddenMode ?
      '<button class="link-btn" data-act="todo-restore" data-nid="' + x.id + '">恢复</button>' :
      '<button class="link-btn" data-act="todo-done" data-nid="' + x.id + '">整条完成</button>';
    return '<div class="todo-item' + (hiddenMode ? ' is-done' : '') + '" data-id="' + x.id + '"><div class="todo-head">' +
      '<a class="todo-title" href="#/n/' + x.id + '">' + esc(x.title) + '</a>' +
      dlPill(x) + last + '</div><ul class="todo-list">' + acts + '</ul>' +
      '<div class="todo-meta">' + esc(x.source) + ' · ' + fmtDate(x.publish_date) + '</div></div>';
  }

  function todoFits(x, p) {
    var au = x.audience || [];
    if (p.role && au.length && au.indexOf(p.role) < 0) return false;
    var gi = au.filter(function (v) { return /^20\d{2}级$/.test(v); });
    if (p.grade && gi.length && gi.indexOf(p.grade + '级') < 0) return false;
    var cp = x.campus || [];
    if (p.campus && cp.length && cp.indexOf(p.campus) < 0) return false;
    return true;
  }

  function viewTodo(app, r) {
    if (!navigator.onLine && offlineIndex()) { viewOfflineTodo(app); return; }
    var hiddenMode = !!(r && r.qs.get('hidden') === '1');
    var eyebrow = hiddenMode ? '已完成' : '待办清单';
    var h1 = hiddenMode ? '这些是你已经做完的。' : '通知读不完，但事情可以一件件勾掉。';
    var lede = hiddenMode ? '整条完成的通知会收在这里，随时可以恢复。' : '从通知里抽出“请于 X 日前提交”这类句子，按截止时间排好。勾完一条就移出清单。';
    app.innerHTML = '<section class="hero" style="padding-bottom:0"><div class="date">' + eyebrow + '</div>' +
      '<h1>' + h1 + '</h1><p class="lede">' + lede + '</p></section>' +
      '<div class="skel" style="height:220px;margin-top:20px"></div>';
    api('/api/todos', hiddenMode ? { hidden: 1 } : {}).then(function (res) {
      var all = res.items || [];
      var p = state.profile || {};
      var mine = !!(state.todoMine && p.role);
      var items = mine ? all.filter(function (x) { return todoFits(x, p); }) : all;
      var hid = all.length - items.length;
      window.__todos = items;
      var back = hiddenMode ? '<a class="btn sm" href="#/todo">← 回到待办</a>' :
        (res.hidden ? '<a class="btn sm" href="#/todo?hidden=1">已完成 ' + res.hidden + ' 条 →</a>' : '');
      if (!items.length) {
        app.innerHTML = '<section class="hero" style="padding-bottom:0"><div class="date">' + eyebrow + '</div><h1>' + h1 + '</h1><p class="lede">' + lede + '</p><div class="hero-actions">' + back + '</div></section>' +
          stateHTML({ kind: 'empty',
            title: hiddenMode ? '还没有完成的通知' : '暂时没有可执行待办',
            text: hiddenMode ? '在待办里点「整条完成」，就会收进这里。' : '通知里还没识别出明确动作。等有新通知时，这里会自动多起来。',
            actions: hiddenMode ? [{ label: '回到待办', href: '#/todo', primary: true }] : [{ label: '看看今日', href: '#/', primary: true }, { label: '去读一条通知', href: '#/search?q=' }] });
        return;
      }
      function bucket(x) { var v = x.days_left; if (v == null) return 'none'; if (v < 0) return 'overdue'; if (v <= 7) return 'week'; if (v <= 30) return 'month'; return 'later'; }
      var order = [['overdue', '已过期'], ['week', '7 天内截止'], ['month', '30 天内截止'], ['later', '更远'], ['none', '没写截止时间']];
      var byK = {};
      items.forEach(function (x) { var k = bucket(x); (byK[k] = byK[k] || []).push(x); });
      var pending = items.filter(function (x) { return x.days_left == null || x.days_left >= 0; }).length;
      var groups = order.filter(function (o) { return byK[o[0]]; }).map(function (o) {
        return '<section class="todo-group"><h2>' + o[1] + ' <b>' + byK[o[0]].length + '</b></h2>' +
          byK[o[0]].map(function (x) { return todoItemHTML(x, hiddenMode); }).join('') + '</section>';
      }).join('');
      var head = hiddenMode ?
        '<div class="kpi-row"><div class="kpi"><b>' + items.length + '</b><span>条已完成</span></div></div>' :
        '<div class="kpi-row"><div class="kpi"><b>' + items.length + '</b><span>识别出的待办通知</span></div>' +
        '<div class="kpi"><b>' + pending + '</b><span>尚未截止</span></div>' +
        '<div class="kpi"><b>' + (byK.week ? byK.week.length : 0) + '</b><span>7 天内</span></div></div>';
      var mineBtn = (hiddenMode || !p.role) ? '' :
        '<button class="link-btn' + (mine ? ' on' : '') + '" data-act="todo-mine">' + (mine ? '✓ 只看符合我身份的' : '只看符合我身份的') + '</button>';
      var bar = hiddenMode ? '' :
        '<div class="todo-bar"><span class="muted">勾完一条就移出清单；' + (res.hidden ? '已完成 ' + res.hidden + ' 条' : '还没有完成的') + '</span>' +
        '<span class="todo-filter">' + (mine && hid ? '<span class="muted">已隐藏 ' + hid + ' 条</span>' : '') + mineBtn +
        '<a class="link-btn" href="#/todo?hidden=1">查看已完成</a></span></div>';
      app.innerHTML = '<section class="hero" style="padding-bottom:0"><div class="date">' + eyebrow + '</div>' +
        '<h1>' + h1 + '</h1><p class="lede">' + lede + '</p>' +
        '<div class="hero-actions">' + (hiddenMode ? back :
          '<button class="btn sm" data-act="copy-todos">复制全部待办</button><button class="btn sm" data-act="print-todo">打印清单</button><a class="btn sm" href="/api/calendar.ics?days=60">导出日历 .ics</a>') + '</div></section>' +
        head + bar + '<div class="todo-wrap">' + groups + '</div>';
    }).catch(function (e) {
      var offline = !navigator.onLine;
      app.innerHTML = stateHTML({ kind: 'error', title: offline ? '现在没有网络' : '待办清单没读到',
        text: offline ? '待办要联网才能按截止日期排出来。' : '读取失败：' + esc(e.message || '未知错误'),
        hint: offline ? '先去首页看离线快照，或联网后点重试。' : '',
        actions: [{ label: '重试', act: 'retry', primary: true }, { label: '回到今日', href: '#/' }] });
    });
  }

  function daysUntil(ds) {
    if (!ds) return null;
    var d = new Date(String(ds).slice(0, 10) + 'T00:00:00');
    if (isNaN(d.getTime())) return null;
    var t = new Date(); t.setHours(0, 0, 0, 0);
    return Math.round((d.getTime() - t.getTime()) / 86400000);
  }

  function viewOfflineTodo(app) {
    var idx = offlineIndex();
    var all = (idx && idx.items) || [];
    var items = all.filter(function (n) { return n.deadline; }).map(function (n) {
      var x = {}; for (var k in n) { x[k] = n[k]; } x.days_left = daysUntil(n.deadline); return x;
    }).filter(function (x) { return x.days_left != null && x.days_left >= -3; });
    items.sort(function (a, b) { return String(a.deadline).localeCompare(String(b.deadline)); });
    function bucket(x) { var v = x.days_left; if (v < 0) return 'overdue'; if (v <= 7) return 'week'; if (v <= 30) return 'month'; return 'later'; }
    var byK = {};
    items.forEach(function (x) { var k = bucket(x); (byK[k] = byK[k] || []).push(x); });
    var order = [['overdue', '已过期'], ['week', '7 天内截止'], ['month', '30 天内截止'], ['later', '更远']];
    var groups = order.filter(function (o) { return byK[o[0]]; }).map(function (o) {
      return '<section class="todo-group"><h2>' + o[1] + ' <b>' + byK[o[0]].length + '</b></h2>' +
        byK[o[0]].map(function (x) {
          return '<div class="todo-item" data-id="' + x.id + '"><div class="todo-head">' +
            '<a class="todo-title" href="#/n/' + x.id + '">' + esc(x.title) + '</a>' + dlPill(x) + '</div>' +
            '<div class="todo-meta">' + esc(x.source || '') + ' · 截止 ' + esc(x.deadline) + '</div></div>';
        }).join('') + '</section>';
    }).join('');
    var pending = items.filter(function (x) { return x.days_left >= 0; }).length;
    var body = items.length ? '<div class="kpi-row"><div class="kpi"><b>' + items.length + '</b><span>条带截止日期</span></div>' +
      '<div class="kpi"><b>' + pending + '</b><span>尚未截止</span></div>' +
      '<div class="kpi"><b>' + (byK.week ? byK.week.length : 0) + '</b><span>7 天内</span></div></div>' +
      '<div class="todo-wrap">' + groups + '</div>'
      : stateHTML({ kind: 'empty', title: '本地索引里没有带截止日期的通知', text: '等下次联网打开首页，索引会补上截止日期。', actions: [{ label: '回到今日', href: '#/' }] });
    app.innerHTML = '<div class="offline-bar"><b>离线待办</b><span>只按本机索引里的截止日期排，近 3 天内过期到更远共 ' + items.length + ' 条；含只有截止日期、没有动作句的通知，勾选与已完成需要联网。</span><button class="link-btn" data-act="retry">重试联网</button></div>' +
      '<section class="hero" style="padding-bottom:0"><div class="date">待办清单 · 离线</div><h1>断网了，先把截止日期看清。</h1><p class="lede">哪些快到了、哪些已经过了，本机就能算；要做的事还得联网看原文。</p></section>' + body;
    document.title = '待办 · 晓事 SEU';
  }

  /* ---------- global events ---------- */
  document.addEventListener('click', function (ev) {
    var modeChip = ev.target.closest('[data-mode]');
    if (modeChip) {
      state.askMode = modeChip.getAttribute('data-mode');
      var hadQ = /[?&]q=/.test(location.hash);
      route();
      if (!hadQ && window.__lastAsk && location.hash.indexOf('#/ask') === 0) doAsk(window.__lastAsk);
      return;
    }
    if (ev.target.closest('[data-act="toggle-unread"]')) { state.filter.unread = !state.filter.unread; state.filter.page = 1; route(); return; }
    if (ev.target.closest('[data-act="retry"]')) { if (!navigator.onLine) toast('还是离线的，稍后再试'); route(); return; }
    if (ev.target.closest('[data-act="snapshot"]')) {
      var sn = null;
      try { sn = load('snap', null); } catch (x) {}
      if (sn && sn.items && sn.items.length) viewSnapshot($('#app'), sn);
      else toast('还没有离线快照：先联网打开一次首页，之后断网也能看');
      return;
    }
    var themeBtn = ev.target.closest('[data-act="theme-set"]');
    if (themeBtn) {
      state.theme = themeBtn.getAttribute('data-theme') || 'auto';
      save('theme', state.theme);
      applyTheme();
      route();
      toast(state.theme === 'auto' ? '已跟随系统深浅色' : (state.theme === 'dark' ? '已切换到深色' : '已切换到浅色'));
      return;
    }
    var askRetry = ev.target.closest('[data-act="ask-retry"]');
    if (askRetry) { if (window.__lastAsk) { doAsk(window.__lastAsk); } return; }
    var globalSort = ev.target.closest('[data-sort]');
    if (globalSort) {
      state.filter.sort = globalSort.getAttribute('data-sort');
      state.filter.page = 1;
      if (state.filter.q) location.hash = '#/search?q=' + encodeURIComponent(state.filter.q) + '&sort=' + state.filter.sort;
      else route();
      return;
    }
    var note = ev.target.closest('.note');
    if (note && note.getAttribute('data-id')) { try { sessionStorage.setItem('xs_homeScroll', String(window.scrollY)); } catch (e) {} location.hash = '#/n/' + note.getAttribute('data-id') + (state.filter.q ? '?q=' + encodeURIComponent(state.filter.q) : ''); return; }
    var saveBtn = ev.target.closest('[data-act="save"]');
    if (saveBtn) {
      var id = parseInt((location.hash.split('/')[2] || '0'), 10);
      var n = window.__lastDetail;
      if (n) {
        var i = state.saved.findIndex(function (x) { return x.id === n.id; });
        if (i >= 0) { state.saved.splice(i, 1); saveBtn.innerHTML = '<span aria-hidden="true">☆</span> 收藏到我的'; saveBtn.setAttribute('aria-pressed', 'false'); saveBtn.className = 'btn block primary'; toast('已取消收藏'); }
        else {
          state.saved.unshift({ id: n.id, title: n.title, source: n.source, publish_date: n.publish_date, deadline: n.deadline, days_left: n.days_left, category: n.category, summary: n.summary, why: [], has_actions: (n.actions || []).length > 0, attachments: (n.attachments || []).length });
          state.saved = state.saved.slice(0, 80); saveBtn.innerHTML = '<span aria-hidden="true">★</span> 已收藏'; saveBtn.setAttribute('aria-pressed', 'true'); saveBtn.className = 'btn block saved'; toast('已收藏');
        }
        save('saved', state.saved);
      }
      return;
    }
    var icsBtn = ev.target.closest('[data-act="ics"]');
    if (icsBtn) {
      var nid = (location.hash.split('/')[2] || '').replace(/\D/g, '');
      if (nid) window.open('/api/notices/' + nid + '.ics', '_blank');
      return;
    }
    if (ev.target.closest('[data-act="copy-digest"]')) { copyText(digestText()); return; }
    if (ev.target.closest('[data-act="copy-actions"]')) {
      var nd = window.__lastDetail;
      if (nd) {
        var lines = [nd.title, '截止：' + (nd.deadline || '未识别') + (nd.deadline_text ? '（' + nd.deadline_text + '）' : ''), ''];
        (nd.actions || []).forEach(function (a, i) { lines.push((i + 1) + '. ' + a); });
        lines.push('', '原文：' + nd.url);
        copyText(lines.join('\n'));
      }
      return;
    }
    if (ev.target.closest('[data-act="copy-weekly"]')) {
      if (window.__weekly) copyText(window.__weekly.markdown);
      return;
    }
    if (ev.target.closest('[data-act="print-weekly"]')) { window.print(); return; }
    if (ev.target.closest('[data-act="copy-todos"]')) {
      var ts = window.__todos || [];
      var tl = ['晓事 SEU · 待办清单（共 ' + ts.length + ' 条）', ''];
      ts.forEach(function (x) {
        tl.push('· ' + x.title);
        if (x.deadline) tl.push('  截止 ' + x.deadline + (x.days_left != null ? '（剩 ' + x.days_left + ' 天）' : ''));
        (x.actions || []).slice(0, 3).forEach(function (a) { tl.push('  - ' + a); });
      });
      copyText(tl.join('\n'));
      return;
    }
    var wadd = ev.target.closest('[data-act="watch-add"]');
    if (wadd) {
      var wi = $("#watchInput");
      var wv = ((wi && wi.value) || "").trim();
      if (wv.length < 2) { toast("至少输入两个字"); return; }
      if (state.watch.indexOf(wv) < 0) state.watch = [wv].concat(state.watch).slice(0, 8);
      save("watch", state.watch); toast("已关注「" + wv + "」"); route(); return;
    }
    var wdel = ev.target.closest('[data-act="watch-del"]');
    if (wdel) {
      var ww = wdel.getAttribute("data-word");
      state.watch = state.watch.filter(function (x) { return x !== ww; });
      save("watch", state.watch); toast("已取消关注"); route(); return;
    }
    if (ev.target.closest('[data-act="refresh"]')) { startRefresh(); return; }
    var exp = ev.target.closest('[data-act="expand"]');
    if (exp) {
      var box = $('#bodyBox');
      if (!box) return;
      if (box.classList.contains('collapse')) { box.classList.remove('collapse'); exp.textContent = '收起'; }
      else { box.classList.add('collapse'); exp.textContent = '展开全文'; }
      return;
    }
    if (ev.target.closest('[data-act="print-notice"]')) {
      var pb = $('#bodyBox');
      if (pb) pb.classList.remove('collapse');
      var exb = document.querySelector('[data-act="expand"]');
      if (exb) exb.textContent = '收起';
      document.body.classList.add('printing');
      window.print();
      setTimeout(function () { document.body.classList.remove('printing'); }, 400);
      return;
    }
    if (ev.target.closest('[data-act="print-todo"]')) { window.print(); return; }
    if (ev.target.closest('[data-act="clear-save"]')) { state.saved = []; save('saved', []); viewMe($('#app')); return; }
    if (ev.target.closest('[data-act="copy-feed"]')) { copyText(location.origin + '/feed.xml'); return; }
    var fbBtn = ev.target.closest('[data-act="fb"]');
    if (fbBtn) {
      var fbNid = fbBtn.getAttribute('data-nid'), fbKind = fbBtn.getAttribute('data-kind');
      state.fbSent = state.fbSent || {};
      if (state.fbSent[fbNid + ':' + fbKind]) { toast('已经反馈过了'); return; }
      apiPost('/api/feedback', { notice_id: +fbNid, kind: fbKind, value: '' }).then(function () {
        state.fbSent[fbNid + ':' + fbKind] = 1;
        fbBtn.textContent = fbKind === 'useful' ? '已记录，谢谢' : '已记录';
        fbBtn.classList.add('done');
        toast(fbKind === 'useful' ? '谢谢，我们会据此调整排序' : (fbKind === 'not_mine' ? '好的，这类会排得更靠后' : '谢谢，这条会被人工复核'));
      }).catch(function () { toast('反馈失败，请稍后再试'); });
      return;
    }
    if (ev.target.closest('[data-act="watch-read"]')) {
      var merged = {};
      var old = state.watchSeen || {};
      Object.keys(old).forEach(function (k) { merged[k] = old[k]; });
      Object.keys(state.watchMax || {}).forEach(function (k) { if ((state.watchMax[k] || 0) > (merged[k] || 0)) merged[k] = state.watchMax[k]; });
      state.watchSeen = merged; save('watchSeen', merged);
      state.watchUnread = {};
      toast('已全部标为已读'); route(); return;
    }
    if (ev.target.closest('[data-act="notify-on"]')) {
      if (!('Notification' in window)) { toast('这个浏览器不支持桌面通知'); return; }
      Notification.requestPermission().then(function (perm) {
        if (perm === 'granted') { state.notify = 1; save('notify', 1); toast('已开启，关注词有新通知会提醒你'); }
        else { toast('未授权浏览器通知，随时可以在地址栏左侧改回来'); }
        if (state.meRefresh) state.meRefresh();
      });
      return;
    }
    if (ev.target.closest('[data-act="notify-off"]')) { state.notify = 0; save('notify', 0); toast('已关闭桌面提醒'); if (state.meRefresh) state.meRefresh(); return; }
    if (ev.target.closest('[data-act="ob-dismiss"]')) { state.onboarded = 1; save('onboarded', 1); var ob = ev.target.closest('.onboard'); if (ob) ob.parentNode.removeChild(ob); toast('已收起，随时可在“我的”里改设置'); return; }
    if (ev.target.closest('[data-act="ob-profile"]')) { location.hash = '#/me'; return; }
    if (ev.target.closest('[data-act="ob-watch"]')) { location.hash = '#/me'; setTimeout(function () { var wi = $('#watchInput'); if (wi) wi.focus(); }, 400); return; }
    if (ev.target.closest('[data-act="ob-install"]')) {
      if (window.__installPrompt) { window.__installPrompt.prompt(); window.__installPrompt = null; }
      else { toast('Chrome/Edge：地址栏右侧“安装”；iPhone：分享 → 添加到主屏幕'); }
      return;
    }
    if (ev.target.closest('[data-act="ob-reset"]')) { state.onboarded = 0; save('onboarded', 0); toast('已重新显示上手引导'); location.hash = '#/'; if (location.hash === '#/') route(); return; }
    if (ev.target.closest('[data-act="clear-read"]')) { state.read = []; save('read', []); state.readIds = []; save('read_ids', []); viewMe($('#app')); return; }
    if (ev.target.closest('[data-act="unread-only"]')) { state.filter.unread = true; state.filter.page = 1; state.filter.category = '全部'; state.filter.q = ''; if (location.hash === '#/' || location.hash === '') route(); else location.hash = '#/'; return; }
    var tmine = ev.target.closest('[data-act="todo-mine"]');
    if (tmine) { state.todoMine = state.todoMine ? 0 : 1; save('todoMine', state.todoMine); route(); return; }
    var tdone = ev.target.closest('[data-act="todo-done"]');
    if (tdone) {
      ev.preventDefault();
      var dnid = +tdone.getAttribute('data-nid');
      tdone.disabled = true;
      apiPost('/api/feedback', { notice_id: dnid, kind: 'done' }).then(function () {
        var box = tdone.closest('.todo-item'); if (box) box.parentNode.removeChild(box);
        toast('已移出清单，可在“查看已完成”里恢复');
        if (state.done) { Object.keys(state.done).forEach(function (k) { if (k.indexOf('t' + dnid + ':') === 0) delete state.done[k]; }); save('done', state.done); }
        setTimeout(route, 600);
      }).catch(function () { tdone.disabled = false; toast('操作失败，请稍后再试'); });
      return;
    }
    var trest = ev.target.closest('[data-act="todo-restore"]');
    if (trest) {
      ev.preventDefault();
      var rnid = +trest.getAttribute('data-nid');
      trest.disabled = true;
      apiPost('/api/feedback', { notice_id: rnid, kind: 'restore' }).then(function () {
        var box2 = trest.closest('.todo-item'); if (box2) box2.parentNode.removeChild(box2);
        toast('已恢复到待办清单');
        setTimeout(route, 600);
      }).catch(function () { trest.disabled = false; toast('恢复失败，请稍后再试'); });
      return;
    }
    var done = ev.target.closest('[data-done]');
    if (done) {
      var key = done.getAttribute('data-done');
      state.done[key] = done.checked; save('done', state.done);
      var li = done.closest('li'); if (li) li.classList.toggle('done', done.checked);
    }
  });
  document.addEventListener('keydown', function (ev) {
    var act = document.activeElement;
    if (ev.key === '/' && !/input|textarea|select/i.test(act.tagName)) { ev.preventDefault(); $('#globalSearch').focus(); }
    if (ev.key === 'Escape' && act && act.id === 'globalSearch') { act.blur(); return; }
    if (ev.key === 'Escape' && state.filter.q) { state.filter.q = ''; location.hash = '#/'; }
    if ((ev.key === 'Enter' || ev.key === ' ') && act.classList.contains('note')) { ev.preventDefault(); act.click(); }
  });
  $('#globalSearch').addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') {
      var q = this.value.trim();
      if (q) { state.filter.q = q; state.filter.page = 1; location.hash = '#/search?q=' + encodeURIComponent(q); }
    }
  });

  document.addEventListener('click', function (ev) {
    var h = ev.target.closest('[data-hist]');
    if (!h) return;
    var w = h.getAttribute('data-hist');
    state.filter.q = w;
    state.filter.page = 1;
    location.hash = '#/search?q=' + encodeURIComponent(w);
  });

  // keep last detail for save button
  var origViewDetail = viewDetail;
  viewDetail = function (app, id, q) {
    origViewDetail(app, id, q);
    var t = setInterval(function () { if (window.__lastDetail) { clearInterval(t); } }, 100);
  };
  var origApi = api;
  api = function (path, params) {
    var p = origApi(path, params);
    if (/^\/api\/notices\/\d+$/.test(path)) p.then(function (n) { window.__lastDetail = n; if (n && n.title) document.title = n.title + ' · 晓事 SEU'; });
    return p;
  };

  if ('serviceWorker' in navigator && location.protocol === 'http:') {
    window.addEventListener('load', function () { navigator.serviceWorker.register('/sw.js').catch(function () {}); });
  }

  window.addEventListener('hashchange', route);
  route();
  bindChips();
})();
