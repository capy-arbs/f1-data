// Live smoke test: connect to the running app (dev server or live server), sample
// the tower a few times and report order changes and page errors.
// Usage: node scripts/live_check.mjs OUT_DIR [URL]
import { chromium } from 'playwright';
const out = process.argv[2];
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
await page.goto(process.argv[3] ?? 'http://localhost:5173/');
await page.waitForSelector('table tbody tr', { timeout: 20000 });
const snap = async () => page.evaluate(() => ({
  lap: document.querySelector('.lap strong')?.textContent,
  order: [...document.querySelectorAll('tbody .tla')].slice(0, 8).map((e) => e.textContent).join(' '),
  flashing: document.querySelectorAll('tr.gained, tr.lost').length,
  source: document.querySelector('.source')?.textContent,
}));
for (let i = 0; i < 6; i++) {
  console.log(JSON.stringify(await snap()));
  if (i === 2) await page.screenshot({ path: `${out}/live-mid.png` });
  await page.waitForTimeout(2500);
}
console.log('errors:', errors.length ? errors : 'none');
await browser.close();
