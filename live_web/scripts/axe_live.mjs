// axe (WCAG 2 A/AA) against the running live page. Usage: node scripts/axe_live.mjs [URL]
import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';

const browser = await chromium.launch();
let bad = 0;
for (const viewport of [{ width: 1440, height: 1000 }, { width: 390, height: 844 }]) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  await page.goto(process.argv[2] ?? 'http://localhost:5173/');
  await page.waitForSelector('table tbody tr', { timeout: 20000 });
  await page.waitForSelector('.replay', { timeout: 10000 });
  await page.click('button.pick');  // audit with the driver picker open
  await page.locator('.chip').first().click();
  await page.locator('.card button.details').first().click();  // and the strike panel filled
  await page.waitForSelector('#strike .eta');
  const res = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
  for (const v of res.violations) {
    bad++;
    console.log(`[${viewport.width}px] ${v.id} (${v.impact}) ${v.help}`);
    for (const n of v.nodes.slice(0, 3)) console.log(`    ${n.target.join(' ')} :: ${n.failureSummary?.split('\n')[1] ?? ''}`);
  }
  // SHOT_DIR=... also saves a screenshot per viewport.
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/live-${viewport.width}.png` });
  await context.close();
}
await browser.close();
console.log(bad ? `${bad} violation group(s)` : 'axe: no WCAG A/AA violations (live mode)');
