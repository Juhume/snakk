// Prueba de navegador de la conversación contra una COPIA (nunca contra la app de verdad del 8935).
//   node build/e2e_chat.mjs <dir-capturas> --wav <frase.wav> [--port 8939] [--ep ep-004] [--secs 4]
// El servidor de pruebas se arranca aparte, con SNAKK_CLAUDE=build/stub_claude.py. El micro de Chromium lee <frase.wav> en
// bucle (sin él da un pitido, nb-whisper no saca palabras y cada turno es «No te he oído»).
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium
const [dir] = process.argv.slice(2);
const arg = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const port = Number(arg('--port', 8939));
const ep = arg('--ep', 'ep-004');
if (port === 8935) { console.error('no: 8935 es el puerto de la app de verdad; usa una copia en otro'); process.exit(1); }
const base = `http://127.0.0.1:${port}/`;
const wav = arg('--wav', null);
const secs = Number(arg('--secs', 4));
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required', ...(wav ? [`--use-file-for-fake-audio-capture=${wav}`] : [])] });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, permissions: ['microphone'] });
const page = await ctx.newPage();
const logs = [];
page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('response', (r) => r.status() >= 400 && logs.push(`[${r.status()}] ${r.url()}`));
let n = 0;
const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: `${dir}/chat-${String(++n).padStart(2, '0')}-${name}.png` }); console.log('captura', name); };
const rec = async (secs) => { await page.click('.recbtn'); await page.waitForSelector('.recbtn.on'); await page.waitForTimeout(secs * 1000); await page.click('.recbtn'); };
const turns = () => page.locator('.ct-bub, .ct-note').count();
// un «no te he oído» sustituye al anterior: basta con que acabe la espera
const waitMore = async () => { await page.waitForTimeout(1500); for (let i = 0; i < 120; i++) { if (!(await page.locator('.ct-wait').count())) return; await page.waitForTimeout(1000); } throw new Error('no llega la respuesta'); };
try {
  await page.goto(`${base}#/conversa/${ep}`, { waitUntil: 'networkidle' });
  await page.waitForSelector('.ct-bub, .pp-card', { timeout: 120000 });
  if (await page.locator('.pp-skip').count()) await page.click('.pp-skip');   // sus frases: las prueba e2e_frases.mjs
  await page.waitForSelector('.ct-bub', { timeout: 120000 });
  await shot('abre');
  await page.click('.ct-how');
  await page.fill('.qsheet input', 'un café con leche');
  await shot('como-se-dice');
  await page.click('.qsheet button');
  await waitMore();
  await shot('dicho');
  for (let i = 0; i < 6 && (await page.locator('.ct-dock .recbtn').count()); i++) {
    await rec(secs);
    await page.waitForTimeout(300);
    if (i === 0) await shot('esperando');
    await waitMore();
    await shot(`turno-${i + 1}`);
  }
  if (await page.locator('.ct-redo').count()) {
    await page.waitForTimeout(500);
    await shot('volver-a-decir');
    for (let i = 0; i < 2; i++) {
      await rec(secs);
      await page.waitForSelector('.ct-redo .btn', { timeout: 120000 });
      await shot(`redo-${i + 1}`);
      const last = (await page.locator('.ct-redo .btn').innerText()) === 'Hecho';
      await page.click('.ct-redo .btn');
      if (last) break;
    }
  }
  await page.waitForTimeout(1000);
  await shot('hoy');
} catch (e) {
  logs.push('FALLO: ' + e.message.split('\n').slice(0, 4).join(' | '));
  await shot('fallo');
}
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
