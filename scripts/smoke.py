# -*- coding: utf-8 -*-
import json, urllib.request, urllib.error
B = 'http://127.0.0.1:8765'
paths = ['/', '/index.html', '/style.css', '/app.js', '/manifest.webmanifest', '/sw.js',
         '/icon-192.png', '/icon-512.png', '/feed.xml', '/list', '/weekly.md', '/export.csv',
         '/api/health', '/api/meta', '/api/notices?size=3', '/api/notices/4', '/api/digest',
         '/api/todos', '/api/todos?hidden=1', '/api/stats', '/api/weekly', '/api/export.json',
         '/api/refresh', '/api/calendar.ics?days=30', '/api/notices/4.ics',
         '/api/ask?q=%E6%9C%9F%E6%9C%AB', '/api/snapshot']
bad = []
for p in paths:
    try:
        req = urllib.request.Request(B + p)
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read()
            code = r.status
            ct = r.headers.get('Content-Type', '')
        if code != 200 or not body:
            bad.append((p, code, len(body)))
        print(code, len(body), ct.split(';')[0], p)
    except urllib.error.HTTPError as e:
        bad.append((p, e.code, 0))
        print('ERR', e.code, p)
    except Exception as e:
        bad.append((p, 'EXC', str(e)[:40]))
        print('EXC', p, str(e)[:60])
# 分类兜底自检：active 里出现“其他”或无名类目，说明关键词覆盖退化了
meta = json.loads(urllib.request.urlopen(B + '/api/meta', timeout=15).read().decode('utf-8'))
cats = {c['category']: c['c'] for c in (meta.get('categories') or [])}
vocab = meta.get('categories_all') or []
if cats.get('其他'):
    bad.append(('category-other', cats['其他']))
unknown = [k for k in cats if k not in vocab]
if unknown:
    bad.append(('category-unknown', unknown))
print('CATS', cats)
# 离线索引自检：快照应覆盖全部在架通知（当前 300+ 条），而不是首页那 40 条
snap = json.loads(urllib.request.urlopen(B + '/api/snapshot', timeout=20).read().decode('utf-8'))
items = snap.get('items') or []
if len(items) < 200:
    bad.append(('snapshot-items', len(items)))
if snap.get('total') != len(items):
    bad.append(('snapshot-total', snap.get('total'), len(items)))
print('SNAP', len(items), snap.get('total'))
# 未读下推自检：服务端应按 read_ids 排除，并给出未排除前的总数
base = json.loads(urllib.request.urlopen(B + '/api/notices?size=1', timeout=15).read().decode('utf-8'))
first = int(base['items'][0]['id'])
un = json.loads(urllib.request.urlopen(B + '/api/notices?size=1&unread=1&read_ids=%d' % first, timeout=15).read().decode('utf-8'))
if un.get('total') != base['total'] - 1 or un.get('all_total') != base['total'] or not un.get('unread'):
    bad.append(('unread', un.get('total'), un.get('all_total'), base['total']))
print('UNREAD', un.get('total'), un.get('all_total'))
print('BAD', bad)
# 静态资源引用完整性
html = urllib.request.urlopen(B + '/index.html', timeout=10).read().decode('utf-8')
import re
refs = re.findall(r'(?:src|href)="([^"#]+)"', html)
print('refs', [x for x in refs if not x.startswith('http') and not x.startswith('/api')])