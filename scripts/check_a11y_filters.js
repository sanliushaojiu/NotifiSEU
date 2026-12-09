const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch({ channel: 'msedge' });
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
  const p = await ctx.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  const R = {};
  await p.goto('http://127.0.0.1:8765/#/'); await p.waitForSelector('#chips .chip');
  R.home = await p.evaluate(() => {
    const chips = [...document.querySelectorAll('#chips .chip')];
    const sel = document.querySelector('#sortSel');
    const act = document.querySelector('#chips .chip.active');
    return {
      chips: chips.length,
      pressed: chips.filter(c => c.getAttribute('aria-pressed')).length,
      selLabel: sel ? sel.getAttribute('aria-label') : null,
      minH: Math.min(...chips.map(c => Math.round(c.getBoundingClientRect().height))),
      activePressed: act ? act.getAttribute('aria-pressed') : null,
      sw: document.documentElement.scrollWidth
    };
  });
  await p.click('#chips .chip[data-act="toggle-dl"]'); await p.waitForTimeout(600);
  R.dlOn = await p.evaluate(() => {
    const c = document.querySelector('#chips .chip[data-act="toggle-dl"]');
    return { pressed: c.getAttribute('aria-pressed'), active: c.classList.contains('active') };
  });
  await p.click('#chips .chip[data-cat="考试"]'); await p.waitForTimeout(600);
  R.catOn = await p.evaluate(() => ({
    exam: document.querySelector('#chips .chip[data-cat="考试"]').getAttribute('aria-pressed'),
    all: document.querySelector('#chips .chip[data-cat="全部"]').getAttribute('aria-pressed')
  }));
  await p.goto('http://127.0.0.1:8765/#/me'); await p.waitForSelector('#pTags .chip');
  R.me = await p.evaluate(() => {
    const tags = [...document.querySelectorAll('#pTags .chip')];
    const seg = document.querySelector('.seg');
    const theme = [...document.querySelectorAll('[data-act="theme-set"]')];
    return { tags: tags.length, tagPressed: tags.filter(t => t.getAttribute('aria-pressed')).length,
      segRole: seg.getAttribute('role'), segLabel: seg.getAttribute('aria-label'),
      themePressed: theme.map(t => t.getAttribute('aria-pressed')).join(','),
      tagH: Math.round(tags[0].getBoundingClientRect().height) };
  });
  R.tagFlip = await p.evaluate(async () => {
    const t = [...document.querySelectorAll('#pTags .chip')].find(x => !x.classList.contains('active'));
    if (!t) return 'no-inactive';
    const before = t.getAttribute('aria-pressed');
    t.click(); await new Promise(r => setTimeout(r, 120));
    return before + '->' + t.getAttribute('aria-pressed') + '/' + t.classList.contains('active');
  });
  await p.goto('http://127.0.0.1:8765/#/weekly'); await p.waitForSelector('.sort-tabs .chip');
  R.weekly = await p.evaluate(() => [...document.querySelectorAll('.sort-tabs .chip')].map(c => c.getAttribute('aria-pressed')).join(','));
  await ctx.setOffline(true);
  await p.goto('http://127.0.0.1:8765/#/'); await p.waitForTimeout(900);
  R.off = await p.evaluate(() => {
    const chips = [...document.querySelectorAll('#chips .chip')];
    return { chips: chips.length, pressed: chips.filter(c => c.getAttribute('aria-pressed')).length };
  });
  await ctx.setOffline(false);
  R.errs = errs;
  console.log(JSON.stringify(R, null, 1));
  await b.close();
})();
