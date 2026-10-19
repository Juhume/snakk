// Prueba de navegador de un día entero contra una COPIA (nunca contra la app de verdad del 8935: deja intentos).
//   node build/e2e.mjs dia1 <dir-capturas> [--port 8939]   punto de partida
//   node build/e2e.mjs dia2 <dir-capturas> --wav <frase.wav> [--port 8939]   hei igjen + escucha + conversación + repaso + progreso
// El servidor de pruebas se arranca aparte con SNAKK_NOW (fecha del día que se prueba) y SNAKK_CLAUDE=build/stub_claude.py.
// Sin --wav el micro es un pitido y cada turno sale «No te he oído».
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium
const [day, dir] = process.argv.slice(2);
const port = Number(process.argv[process.argv.indexOf('--port') + 1]) || 8939;
if (port === 8935) { console.error('no: 8935 es el puerto de la app de verdad; usa una copia en otro'); process.exit(1); }
const base = `http://127.0.0.1:${port}/`;
const wav = process.argv.includes('--wav') ? process.argv[process.argv.indexOf('--wav') + 1] : null;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required', ...(wav ? [`--use-file-for-fake-audio-capture=${wav}`] : [])] });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, permissions: ['microphone'] });
const page = await ctx.newPage();
const logs = [];
page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('response', (r) => r.status() >= 400 && logs.push(`[${r.status()}] ${r.url()}`));
let n = 0;
const shot = async (name) => { await page.waitForTimeout(500); await page.screenshot({ path: `${dir}/${day}-${String(++n).padStart(2, '0')}-${name}.png` }); console.log('captura', name); };
const click = (sel, opt) => page.click(sel, { timeout: 15000, ...opt });
const rec = async (secs) => { await click('.recbtn'); await page.waitForSelector('.recbtn.on'); await page.waitForTimeout(secs * 1000); await click('.recbtn'); };

try {
  await page.goto(base + '#/', { waitUntil: 'networkidle' });
  await shot('hoy');
  if (day === 'dia1') {
    await click('.task.next');
    for (let i = 0; i < 40; i++) { await click(`.yn button:nth-child(${i % 3 ? 2 : 1})`); await page.waitForTimeout(60); }
    await shot('palabras-hechas');
    for (let i = 0; i < 4; i++) {
      await click('.bigplay');
      await page.waitForTimeout(1500);
      if (i === 0) await shot('audio');
      await click('.opts .opt >> nth=0');
    }
    await page.waitForSelector('.recbtn');
    await shot('presentate');
    await rec(4);
    await page.waitForSelector('.tiles', { timeout: 120000 });
    await page.waitForSelector('text=Hecho', { timeout: 120000 });
    await page.waitForTimeout(8000);
    await shot('resultado');
    await click('button:has-text("Hecho")');
    await page.waitForTimeout(1000);
    await shot('hoy-hecho');
  } else {
    await shot('hoy-dia2');
    if (await page.locator('a[href="#/igjen"], .task[href*="igjen"]').count()) {
      await page.goto(base + '#/igjen', { waitUntil: 'networkidle' });
      for (let i = 0; i < 6 && (await page.locator('.ig-dock .recbtn').count()); i++) {
        await rec(3);
        await page.waitForSelector('.ig-card .btn', { timeout: 180000 });
        if (i === 0) await shot('igjen');
        const last = (await page.locator('.ig-card .btn').innerText()) === 'Hecho';
        await click('.ig-card .btn');
        if (last) break;
      }
      await page.goto(base, { waitUntil: 'networkidle' });
    }
    await click('.task[data-c="listen"]');
    await click('.bigplay');
    await page.waitForSelector('button:has-text("Preguntas")', { timeout: 120000 });
    await click('button:has-text("Preguntas")');
    for (let i = 0; i < 3; i++) await click(`.card >> nth=${i} >> .opt >> nth=${i % 2}`);
    await shot('preguntas');
    await click('button:has-text("Ver el texto")');
    await click('.line >> nth=2 >> .w >> nth=1');
    await shot('texto-glosa');
    await click('.line >> nth=1 >> .es.veil');
    await click('button:has-text("Otra vez, sin texto")');
    await click('button:has-text("A hablar")');
    await page.waitForSelector('.ct-dock .recbtn, .pp-card', { timeout: 120000 });
    if (await page.locator('.pp-skip').count()) { await shot('sus-frases'); await click('.pp-skip'); }   // las prueba e2e_frases.mjs
    await page.waitForSelector('.ct-dock .recbtn', { timeout: 120000 });
    await shot('contesta');
    for (let i = 0; i < 8 && (await page.locator('.ct-dock .recbtn').count()); i++) {
      await rec(4);
      await page.waitForTimeout(1500);
      for (let k = 0; k < 120 && (await page.locator('.ct-wait').count()); k++) await page.waitForTimeout(1000);
      if (i === 0) await shot('turno');
    }
    await shot('conversacion-fin');
    while (await page.locator('.ct-redo .btn').count()) {
      await rec(3);
      await page.waitForSelector('.ct-redo .btn', { timeout: 180000 });
      await click('.ct-redo .btn');
      await page.waitForTimeout(500);
    }
    await page.goto(base, { waitUntil: 'networkidle' });
    await page.waitForTimeout(1000);
    await shot('hoy-hecho');
    await page.goto(base + '#/repaso', { waitUntil: 'networkidle' });
    await shot('repaso');
    await click('button.reveal');
    await shot('repaso-vuelta');
    await click('.grades button >> nth=2');
    await page.goto(base + '#/progreso', { waitUntil: 'networkidle' });
    await shot('progreso');
    await page.goto(base + '#/episodios', { waitUntil: 'networkidle' });
    await shot('episodios');
  }
} catch (e) {
  logs.push('FALLO: ' + e.message.split('\n').slice(0, 4).join(' | '));
  await shot('fallo');
}
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
