const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: true });
  const p = await b.newPage({ viewport: { width: 390, height: 844 } });
  const pages = ['#/', '#/todo', '#/calendar', '#/me', '#/about', '#/weekly', '#/ask', '#/n/570'];
  for (const h of pages) {
    await p.goto('http://127.0.0.1:8765/' + h, { waitUntil: 'domcontentloaded' });
    await p.waitForTimeout(900);
    const r = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    console.log(h, r.sw > r.iw + 2 ? 'OVERFLOW ' + r.sw + '>' + r.iw : 'ok');
  }
  await p.screenshot({ path: 'C:/Users/wenho/m_home.png', fullPage: false });
  await b.close();
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
