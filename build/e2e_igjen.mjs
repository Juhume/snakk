// Prueba de navegador de Hei igjen contra una COPIA (nunca contra la app de verdad del 8935).
//   node build/e2e_igjen.mjs <dir-capturas> --wav <frase.wav> [--port 8939] [--secs 4]
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium
const [dir] = process.argv.slice(2);
const arg = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const port = Number(arg('--port', 8939));
if (port === 8935) { console.error('no: 8935 es el puerto de la app de verdad; usa una copia en otro'); process.exit(1); }
const secs = Number(arg('--secs', 4));
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required', `--use-file-for-fake-audio-capture=${arg('--wav')}`] });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, permissions: ['microphone'] });
const page = await ctx.newPage();
const logs = [];
page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('response', (r) => r.status() >= 400 && logs.push(`[${r.status()}] ${r.url()}`));
let n = 0;
const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: `${dir}/igjen-${String(++n).padStart(2, '0')}-${name}.png` }); console.log('captura', name); };
try {
  await page.goto(`http://127.0.0.1:${port}/#/`, { waitUntil: 'networkidle' });
  await shot('hoy-antes');
  await page.click('a.task[data-c="igjen"]');
  await page.waitForSelector('.ig-es');
  await shot('frase-1');
  for (let i = 0; i < 6; i++) {
    await page.click('.ig .recbtn');
    await page.waitForSelector('.ig .recbtn.on');
    await page.waitForTimeout(secs * 1000);
    await page.click('.ig .recbtn');
    await page.waitForSelector('.ig .btn', { timeout: 150000 });
    await shot(`resultado-${i + 1}`);
    const last = (await page.locator('.ig .btn').innerText()) === 'Hecho';
    await page.click('.ig .btn');
    if (last) break;
    await page.waitForSelector('.ig-es');
  }
  await page.waitForTimeout(800);
  await shot('hoy-despues');
} catch (e) { logs.push('FALLO: ' + e.message.split('\n').slice(0, 4).join(' | ')); await shot('fallo'); }
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
