/* check_ai.js — AI 接入端到端自检：配置→模式 chips→AI 模式带引用→助手步骤→错误回退→清理。用法：node scripts/check_ai.js */
const { chromium } = require('playwright');
const { spawnSync } = require('child_process');
function cleanCfg() { const r = spawnSync('python', ['-X', 'utf8', '-c', "import sqlite3;c=sqlite3.connect('data/seu_notices.sqlite');c.execute(\"DELETE FROM settings WHERE key LIKE 'ai_%'\");c.commit();c.close()"], { cwd: process.cwd() }); if (r.status !== 0) console.log('cleanCfg warn', r.stderr && r.stderr.toString().slice(0, 120)); }

const BASE = 'http://127.0.0.1:8765';
const STUB = 'http://127.0.0.1:18765/v1';
let bad = [];
function ok(name, cond, extra) { console.log((cond ? 'PASS ' : 'BAD  ') + name + (cond ? '' : ' :: ' + (extra || ''))); if (!cond) bad.push(name); }
(async () => {
  const post = async (p, body) => (await fetch(BASE + p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json();
  cleanCfg();
  const browser = await chromium.launch({ channel: 'msedge' });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  // 1. 未配置：问答页只有「本地检索」一个模式
  await page.goto(BASE + '/#/ask'); await page.waitForTimeout(600);
  ok('未配置只有1个模式chip', await page.locator('.mode-chips [data-mode]').count() === 1, String(await page.locator('.mode-chips [data-mode]').count()));
  // 2. 配置 stub（OpenAI 兼容）
  const cfg = await post('/api/ai/config', { provider: 'openai', base_url: STUB, api_key: 'stub-key-1234' });
  ok('config 保存+测试 ok', cfg && cfg.ok === true && cfg.test && cfg.test.ok === true, JSON.stringify(cfg).slice(0, 200));
  // 3. 配置后出现 3 个模式；我的页出现模型接入面板
  await page.reload(); await page.waitForTimeout(600);
  ok('配置后3个模式chip', await page.locator('.mode-chips [data-mode]').count() === 3, String(await page.locator('.mode-chips [data-mode]').count()));
  await page.goto(BASE + '/#/me'); await page.waitForTimeout(800);
  ok('我的页有模型接入面板', await page.locator('#aiProvider').count() === 1);
  ok('服务商下拉5项', await page.locator('#aiProvider option').count() === 5, String(await page.locator('#aiProvider option').count()));
  ok('状态行显示已配置', (await page.locator('#aiTestStatus').textContent() || '').indexOf('已配置') >= 0, await page.locator('#aiTestStatus').textContent());
  // 4. AI 模式问答：走 stub，答案带 [1] 引用与横幅
  await page.goto(BASE + '/#/ask'); await page.waitForTimeout(600);
  await page.click('[data-mode="ai"]'); await page.waitForTimeout(300);
  await page.fill('#askInput', '期末考试什么时候截止？');
  await page.click('#askForm button[type=submit]');
  await page.waitForSelector('.ai-banner', { timeout: 8000 });
  const banner = await page.locator('.ai-banner').first().textContent();
  ok('AI 横幅含模型名', (banner || '').indexOf('stub') >= 0, banner);
  ok('AI 答案带[n]引用链接', await page.locator('#answerBox a.cite').count() >= 1, String(await page.locator('#answerBox a.cite').count()));
  ok('AI 答案列出引用原文', await page.locator('#answerBox .cite-item').count() >= 1);
  // 5. 助手模式：走 stub 工具循环，展示 steps
  await page.click('[data-mode="assistant"]'); await page.waitForTimeout(300);
  await page.fill('#askInput', '这周我要做哪些事？');
  await page.click('#askForm button[type=submit]');
  await page.waitForSelector('.steps', { timeout: 8000 });
  const stepsText = await page.locator('.steps').textContent();
  ok('助手步骤含工具名', (stepsText || '').indexOf('get_todos') >= 0, (stepsText || '').slice(0, 80));
  // 6. 错误密钥 → ai_error 渲染 + 回退入口
  await post('/api/ai/config', { provider: 'openai', base_url: STUB, api_key: 'wrong-key' });
  await page.goto(BASE + '/#/ask'); await page.waitForTimeout(500);
  await page.click('[data-mode="ai"]'); await page.waitForTimeout(200);
  await page.fill('#askInput', '奖学金申请什么时候截止？');
  await page.click('#askForm button[type=submit]');
  await page.waitForSelector('.refuse-help', { timeout: 8000 });
  const errText = await page.locator('#answerBox').textContent();
  ok('401 显示人话错误', (errText || '').indexOf('密钥被服务商拒绝') >= 0, (errText || '').slice(0, 120));
  ok('错误页有本地检索回退', await page.locator('#answerBox [data-mode="local"]').count() >= 1);
  // 7. 清理配置 → 回到未配置态
  cleanCfg();
  await page.reload(); await page.waitForTimeout(600);
  ok('清理后回到1个模式', await page.locator('.mode-chips [data-mode]').count() === 1, String(await page.locator('.mode-chips [data-mode]').count()));
  ok('页面零报错', errors.length === 0, errors.slice(0, 3).join(' | ').slice(0, 300));
  await browser.close();
  console.log(bad.length ? 'BAD ' + bad.length : 'ALL PASS');
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('FATAL', e); process.exit(2); });