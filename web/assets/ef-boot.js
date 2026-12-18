// 晓事 SEU · 终末地风格接入层：让新出现的读数做一次“落定”动效。
// 所有动效都尊重 prefers-reduced-motion（fx.js 内部直接跳过）。
import { scramble } from './fx.js';

const seen = new WeakSet();
function settle() {
  const app = document.getElementById('app');
  if (!app) return;
  app.querySelectorAll('[data-fx-load]').forEach((el) => {
    if (seen.has(el)) return;
    seen.add(el);
    setTimeout(() => scramble(el, 600), 140);
  });
}
if (window.MutationObserver) {
  const app = document.getElementById('app');
  if (app) new MutationObserver(settle).observe(app, { childList: true, subtree: true });
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', settle);
else settle();
