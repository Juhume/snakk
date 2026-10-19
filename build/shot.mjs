// Capturas de verificación con Chromium headless (tamaño iPhone). Uso:
//   node build/shot.mjs <ruta-hash> <salida.png> [--port 8935] [--dark] [--wait ms] [--click "selector"]... [--eval "js"]... [--full]
//   node build/shot.mjs --icons      genera www/icon-{180,192,512}.png desde www/icon.svg
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium
import { readFileSync } from 'node:fs';
const args = process.argv.slice(2);
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
if (args[0] === '--icons') {
  const svg = readFileSync(new URL('../www/icon.svg', import.meta.url), 'utf8');
  for (const s of [180, 192, 512]) {
    const p = await browser.newPage({ viewport: { width: s, height: s } });
    await p.setContent(`<style>html,body{margin:0}</style>${svg.replace('<svg ', `<svg width="${s}" height="${s}" `)}`);
    await p.screenshot({ path: new URL(`../www/icon-${s}.png`, import.meta.url).pathname, omitBackground: true });
  }
  await browser.close();
  process.exit(0);
}
const [route, out] = args;
const port = Number(args[args.indexOf('--port') + 1]) || 8935;
const dark = args.includes('--dark');
const wait = Number(args[args.indexOf('--wait') + 1]) || 1200;
const clicks = args.flatMap((a, i) => (a === '--click' ? [args[i + 1]] : []));
const evals = args.flatMap((a, i) => (a === '--eval' ? [args[i + 1]] : []));
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: dark ? 'dark' : 'light', isMobile: true, hasTouch: true, permissions: ['microphone'] });
const page = await ctx.newPage();
const logs = [];
page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('dialog', (d) => d.accept());
await page.goto(`http://127.0.0.1:${port}/#/` + (route || ''), { waitUntil: 'networkidle' });
await page.waitForTimeout(wait);
for (const c of clicks) { await page.click(c, { timeout: 5000 }).catch((e) => logs.push('click ' + c + ': ' + e.message)); await page.waitForTimeout(900); }
for (const e of evals) { await page.evaluate(e).catch((x) => logs.push('eval: ' + x.message)); await page.waitForTimeout(900); }
await page.screenshot({ path: out, fullPage: args.includes('--full') });
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
