// Prueba de navegador de Øret contra una COPIA.   node build/e2e_oret.mjs <dir-capturas> [--port 8939]
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium
const [dir] = process.argv.slice(2);
const port = process.argv.includes('--port') ? Number(process.argv[process.argv.indexOf('--port') + 1]) : 8939;
if (port === 8935) { console.error('no: 8935 es el puerto de la app de verdad; usa una copia en otro'); process.exit(1); }
const base = `http://127.0.0.1:${port}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required'] });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
const page = await ctx.newPage();
const logs = [];
page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('response', (r) => r.status() >= 400 && logs.push(`[${r.status()}] ${r.url()}`));
const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: `${dir}/oret-${name}.png` }); console.log('captura', name); };
try {
  await page.goto(`${base}#/oret`, { waitUntil: 'networkidle' });
  await page.waitForSelector('.or-clip');
  await shot('abre');
  for (let i = 0; i < 5; i++) {
    let k = 0;
    while (await page.locator('.or-opt').count()) {
      await page.click(`.or-opt >> nth=${(i + k++) % 3}`);
      await page.waitForTimeout(300);
      if (i === 0) await shot(`hueco-${k}`);
      await page.waitForFunction(() => document.querySelector('.or-opt, .or-dock .btn'), { timeout: 30000 });
    }
    await page.waitForSelector('.or-dock .btn', { timeout: 30000 });
    if (i === 0) await shot('acabado');
    const last = (await page.locator('.or-dock .btn').innerText()) === 'Hecho';
    await page.click('.or-dock .btn');
    await page.waitForTimeout(500);
    if (last) break;
  }
  await page.waitForTimeout(800);
  await shot('hoy');
} catch (e) {
  logs.push('FALLO: ' + e.message.split('\n').slice(0, 4).join(' | '));
  await shot('fallo');
}
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
