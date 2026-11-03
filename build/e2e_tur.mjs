// Prueba de navegador del Tur contra una COPIA con un Tur en <carpeta de SNAKK_DB>/tur/.   node build/e2e_tur.mjs <dir-capturas> [--port 8939]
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
const posts = [];
page.on('request', (r) => r.url().includes('tur/heard') && posts.push(r.postData()));
const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: `${dir}/tur-${name}.png`, fullPage: true }); console.log('captura', name); };
try {
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.locator('a[href^="#/tur"]').scrollIntoViewIfNeeded();
  await shot('hoy');
  await page.click('a[href^="#/tur"]');   // desde la tarjeta arranca solo
  await page.waitForSelector('.bigplay');
  await page.waitForTimeout(6000);
  await shot('sonando');
  console.log('tiempo:', await page.locator('.tu-time span').first().innerText());
  await page.click('.tu-secs button >> nth=4');
  await page.waitForTimeout(3000);
  await shot('saltado');
  console.log('tiempo tras saltar:', await page.locator('.tu-time span').first().innerText());
  await page.click('.bigplay');
  await page.waitForTimeout(800);
  await page.click('.iconbtn');
  await page.waitForTimeout(500);
  await page.click('a[href^="#/tur"]');
  await page.waitForTimeout(1500);
  console.log('al volver:', await page.locator('.tu-time span').first().innerText());
  console.log('avisos:', posts.join(' '));
} catch (e) {
  logs.push('FALLO: ' + e.message.split('\n').slice(0, 4).join(' | '));
  await shot('fallo');
}
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
