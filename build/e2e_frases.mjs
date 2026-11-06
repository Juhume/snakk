// Prueba de navegador de «sus frases» contra una COPIA (nunca contra la app de verdad del 8935): antes de hablar (oírlas y decirlas,
// luego de memoria), la primera nota al acabar, las frases a mano, «No sé» y lo que miró.
//   node build/e2e_frases.mjs <dir-capturas> --wav <frase.wav> [--port 8939] [--ep ep-005] [--secs 2.5]
// El servidor de pruebas se arranca aparte (SNAKK_CLAUDE=build/stub_claude.py para no gastar).
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium
const [dir] = process.argv.slice(2);
const arg = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const port = Number(arg('--port', 8939));
const ep = arg('--ep', 'ep-005');
if (port === 8935) { console.error('no: 8935 es el puerto de la app de verdad; usa una copia en otro'); process.exit(1); }
const base = `http://127.0.0.1:${port}/`;
const wav = arg('--wav', null);
const secs = Number(arg('--secs', 2.5));
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required', ...(wav ? [`--use-file-for-fake-audio-capture=${wav}`] : [])] });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, permissions: ['microphone'] });
const page = await ctx.newPage();
const logs = [];
const checks = [];
const check = (name, ok) => { checks.push(`${ok ? 'ok ' : 'MAL'} ${name}`); };
page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('response', (r) => r.status() >= 400 && logs.push(`[${r.status()}] ${r.url()}`));
const played = [];
await page.exposeFunction('__played', (s) => played.push(s));
await page.addInitScript(() => {
  const orig = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () { window.__played(this.getAttribute('src') || ''); return orig.call(this); };
});
let n = 0;
const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: `${dir}/frases-${String(++n).padStart(2, '0')}-${name}.png` }); console.log('captura', name); };
const rec = async (sel) => { await page.click(sel); await page.waitForSelector(`${sel}.on`); await page.waitForTimeout(secs * 1000); await page.click(sel); };
const waitMore = async () => { await page.waitForTimeout(1500); for (let i = 0; i < 120; i++) { if (!(await page.locator('.ct-wait').count())) return; await page.waitForTimeout(1000); } throw new Error('no llega la respuesta'); };
try {
  await page.goto(`${base}#/conversa/${ep}`, { waitUntil: 'networkidle' });
  await page.waitForSelector('.pp-card', { timeout: 60000 });
  check('abre con sus frases, no con la conversación', !(await page.locator('.ct-dock').count()));
  check('la nota del personaje aún no suena', !played.some((s) => /yesno|either|free|frame|word/.test(s) && !/ans-/.test(s)));
  await shot('frase-1-oir');
  const steps = await page.locator('.pp-dots i').count();
  for (let k = 0; k < steps; k++) {
    const memory = k >= steps / 2;
    if (memory) check(`paso ${k + 1}: de memoria, sin el noruego`, (await page.locator('.pp-card .target').count()) === 0 && (await page.locator('.pp-blank').count()) === 1);
    else check(`paso ${k + 1}: se ve el noruego`, (await page.locator('.pp-card .target').count()) === 1);
    if (k === steps / 2) await shot('frase-1-memoria');
    await rec('.pp-card .recbtn');
    await page.waitForSelector('.pp-card .btn', { timeout: 120000 });
    if (k === 0 || k === steps / 2) await shot(`paso-${k + 1}-oido`);
    await page.click('.pp-card .btn');
    await page.waitForTimeout(300);
  }
  await page.waitForSelector('.ct-dock .recbtn', { timeout: 30000 });
  await page.waitForTimeout(800);
  check('al acabar suena la primera nota', played.some((s) => /api\/escena\/ep-[0-9]+\/(yesno|either|free|frame|word)\.mp3/.test(s)));
  check('sus frases, a mano', (await page.locator('.ct-chip').count()) >= 2);
  await shot('conversa-abre');
  await page.click('.ct-dunno');
  await page.waitForSelector('.ct-nose', { timeout: 20000 });
  check('«No sé» enseña una respuesta', (await page.locator('.ct-nose .ct-better').innerText()).length > 2);
  check('…y la dice', played.some((s) => /ans-|nose-/.test(s)));
  check('…una sola vez por nota', await page.locator('.ct-dunno').isDisabled());
  await shot('no-se');
  await page.locator('.ct-chip').first().click();
  await rec('.ct-dock .recbtn');
  await waitMore();
  check('la conversación sigue', (await page.locator('.ct-them').count()) >= 2);
  check('«No sé» vuelve para la nota nueva', !(await page.locator('.ct-dunno').isDisabled()));
  await shot('turno-1');
  const st = await (await fetch(`${base}api/dialog/${ep}`)).json();
  const me = st.turns.find((t) => t.role === 'me');
  check('lo que miró queda en su turno', JSON.stringify(me?.meta?.peeked) === '[0]');
  check('la preparación queda hecha', st.prep.done === true);
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForSelector('.ct-dock .recbtn', { timeout: 30000 });
  check('volver a entrar no repite la preparación', !(await page.locator('.pp-card').count()));
} catch (e) {
  logs.push('FALLO: ' + e.message.split('\n').slice(0, 4).join(' | '));
  await shot('fallo');
}
console.log(checks.join('\n'));
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
