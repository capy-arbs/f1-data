// Design review: screenshot every fixture (desktop + mobile) and run axe
// (WCAG 2 A/AA) against each. Usage: npm run build && node scripts/review.mjs OUT_DIR
import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';
import { preview } from 'vite';
import fs from 'node:fs';

const out = process.argv[2] ?? 'review-out';
fs.mkdirSync(out, { recursive: true });

const server = await preview({ preview: { port: 4183, strictPort: true } });
const base = 'http://localhost:4183/';
const fixtures = JSON.parse(fs.readFileSync('public/fixtures/index.json', 'utf8'));

const browser = await chromium.launch();
let violations = 0;
for (const [label, viewport] of [['desktop', { width: 1440, height: 1100 }], ['mobile', { width: 390, height: 844 }]]) {
  const context = await browser.newContext({ viewport, reducedMotion: 'reduce' });
  const page = await context.newPage();
  for (const f of fixtures) {
    await page.goto(`${base}?fixture=${f.name}`);
    await page.waitForSelector('table tbody tr');
    await page.screenshot({ path: `${out}/${f.name}-${label}.png`, fullPage: true });
    const res = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
    for (const v of res.violations) {
      violations++;
      console.log(`[${label}] ${f.name}: ${v.id} (${v.impact}) ${v.help} x${v.nodes.length}`);
      for (const n of v.nodes.slice(0, 2)) console.log(`    ${n.target.join(' ')} :: ${n.failureSummary?.split('\n')[1] ?? ''}`);
    }
  }
  await context.close();
}
await browser.close();
await server.close();
console.log(violations ? `${violations} axe violation group(s)` : 'axe: no WCAG A/AA violations');
