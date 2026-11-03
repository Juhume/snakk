// La medida sellada de punta a punta en navegador, contra una COPIA de la BD (nunca la app de verdad del 8935).
//   node build/e2e_medida.mjs <dir-capturas> [--port 8940]
// El servidor de pruebas se arranca aparte (ver README o el informe). El micro es el falso de Chromium: con
// --use-file-for-fake-audio-capture habla de verdad (un fichero de voz), sin él solo pita y la frase queda «sin voz».
// Corta a mitad de la imitación y comprueba que sigue por donde iba. Vigila que no llegue NUNCA texto sellado al navegador.
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium

const dir = process.argv[2];
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const port = Number(arg('--port', 8940));
const wav = arg('--wav', null);
if ([8935, 8936, 8939].includes(port)) { console.error('ese puerto no es de pruebas'); process.exit(1); }
const base = `http://127.0.0.1:${port}/`;
const sealed = readFileSync(new URL('../content/medida/sealed.txt', import.meta.url), 'utf8').split('\n').map((x) => x.trim().toLowerCase()).filter(Boolean);
const args = ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'];
if (wav) args.push(`--use-file-for-fake-audio-capture=${wav}`);
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args });
const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, permissions: ['microphone'] });
const page = await ctx.newPage();
const logs = [];
let fugas = 0;
let recPedidas = 0;
const pendientes = [];
page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && logs.push(`[${m.type()}] ${m.text()}`));
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('response', (r) => {
  const u = r.url();
  if (!u.startsWith(base)) return;
  if (/\/api\/rec\/[0-9a-f]{16}$/.test(u)) { recPedidas++; logs.push(`[pregunta por la grabación] ${u}`); }
  if (/\.mp3|audio\//.test(u)) return;
  pendientes.push(r.text().then((t) => {
    const low = t.toLowerCase();
    for (const s of sealed) if (low.includes(s)) { fugas++; logs.push(`[FUGA] ${u}: ${s}`); }
  }).catch(() => {}));
});
let n = 0;
const shot = async (name) => { await page.waitForTimeout(350); await page.screenshot({ path: `${dir}/${String(++n).padStart(2, '0')}-${name}.png` }); console.log('captura', name); };
const faseEs = (f, t = 20000) => page.waitForSelector(`[data-fase="${f}"]`, { timeout: t });
const anchoOk = async (donde) => {
  const w = await page.evaluate(() => document.documentElement.scrollWidth);
  if (w > 390) logs.push(`[ancho] ${donde}: ${w}`);
};
const hechas = () => page.locator('.dots3 i.ok').count();
// un toque por frase: espera a que la frase conste antes de ir a por la siguiente (un toque recién abierta no vale nada)
async function repite(segs = 1.2) {
  const antes = await hechas();
  await faseEs('rec', 30000);
  await page.waitForTimeout(segs * 1000);
  await page.click('.md-rec');
  await page.waitForFunction((n) => document.querySelector('.md-dict') || document.querySelectorAll('.dots3 i.ok').length > n, antes, { timeout: 8000 });
}

let fallo = false;
try {
  await page.goto(base + '#/', { waitUntil: 'networkidle' });
  await shot('hoy');
  await page.click('.task.next[data-c="medida"]');
  await page.waitForSelector('text=Empezar');
  await shot('intro');
  await page.click('text=Empezar');

  // la prueba: oye, espera, graba, y solo enseña «grabando» cuando lo está
  await faseEs('idle');
  await shot('prueba');
  await page.click('.bigplay');
  await faseEs('hear', 5000);
  await shot('prueba-oye');
  await faseEs('wait', 10000);
  const t0 = Date.now();
  await shot('prueba-espera');
  await faseEs('rec', 8000);
  const retardo = Date.now() - t0;
  if (retardo < 1200 || retardo > 4000) logs.push(`[retardo raro] ${retardo} ms`);
  console.log('retardo oír→grabar', retardo, 'ms (con la captura de por medio)');
  await shot('prueba-graba');
  await page.waitForTimeout(1000);
  await page.click('.md-rec');
  await page.waitForSelector('text=Otra prueba', { timeout: 8000 });
  await shot('prueba-lista');
  await page.click('.bigplay');

  // imitación: un toque por frase; a la 4.ª se corta todo
  for (let i = 0; i < 4; i++) await repite();
  await page.waitForFunction(() => document.querySelectorAll('.dots3 i.ok').length === 4, null, { timeout: 8000 });
  await faseEs('hear', 8000);
  await shot('ei-oye');
  await faseEs('rec', 15000);
  await shot('ei-graba');
  console.log('corte a media frase (la 5.ª ya oída y sin grabar)');
  await page.goto('about:blank');
  await page.waitForTimeout(800);
  await page.goto(base + '#/', { waitUntil: 'networkidle' });
  await page.waitForSelector('.task[data-c="medida"]');
  await shot('hoy-a-medias');
  await page.click('.task[data-c="medida"]');
  await faseEs('idle');
  await page.click('.bigplay');
  await faseEs('rec', 15000);
  await page.waitForTimeout(800);
  await page.click('.md-rec');
  await page.waitForSelector('text=Otra prueba', { timeout: 8000 });
  await page.click('.bigplay');
  await page.waitForTimeout(600);
  const tras = await hechas();
  console.log('al volver, frases ya hechas:', tras);
  if (tras !== 4) logs.push(`[reanudar] esperaba 4 frases hechas y hay ${tras}`);
  for (let i = 4; i < 12; i++) await repite(1);

  // dictado
  await page.waitForSelector('.md-dict', { timeout: 15000 });
  await anchoOk('dictado');
  await shot('dictado');
  // las 6 frases y, si la forma los trae, los fragmentos de habla real
  const nDict = await page.locator('.dots3 i').count();
  console.log('frases al dictado:', nDict);
  for (let i = 0; i < nDict; i++) {
    await page.waitForFunction((k) => document.querySelectorAll('.dots3 i.ok').length === k && !document.querySelector('.md-plays i.used'), i, { timeout: 8000 });
    await page.click('.bigplay');
    await page.waitForFunction(() => document.querySelectorAll('.md-plays i.used').length === 1, null, { timeout: 8000 });
    await page.waitForFunction(() => !document.querySelector('.bigplay.playing'), null, { timeout: 15000 });
    if (i === 0) {
      await page.click('.bigplay');
      await page.waitForFunction(() => document.querySelectorAll('.md-plays i.used').length === 2, null, { timeout: 8000 });
      await page.waitForFunction(() => !document.querySelector('.bigplay.playing'), null, { timeout: 15000 });
      if (!(await page.locator('.bigplay').isDisabled())) logs.push('[dictado] tras dos escuchas se puede oír otra vez');
      await page.fill('.md-dict', 'jeg ');
      await page.click('.md-key >> nth=0');
      await page.click('.md-key >> nth=1');
      await page.click('.md-key >> nth=2');
      const v = await page.inputValue('.md-dict');
      if (v !== 'jeg æøå') logs.push(`[dictado] teclas: «${v}»`);
      await shot('dictado-escrito');
    } else {
      await page.fill('.md-dict', 'jeg vet ikke');
    }
    await page.click('.md-next');
    await page.waitForFunction((k) => !document.querySelector('.md-dict') || document.querySelectorAll('.dots3 i.ok').length > k, i, { timeout: 8000 });
  }

  // clip
  await page.waitForSelector('.bigplay');
  await shot('clip');
  await page.click('.bigplay');
  await page.waitForFunction(() => document.querySelector('.bigplay.playing'), null, { timeout: 8000 });
  await page.waitForTimeout(1500);
  await shot('clip-oye');
  if (await page.locator('.opt').count()) logs.push('[clip] las preguntas salen antes de acabar la primera escucha');
  await page.waitForSelector('.opt', { timeout: 70000 });
  await anchoOk('clip');
  await shot('clip-pregunta');
  for (let i = 0; i < 4; i++) {
    await page.click(i === 3 ? '.opt >> nth=3' : `.opt >> nth=${i}`);
    await page.waitForTimeout(250);
  }

  // monólogo
  await page.waitForSelector('.md-guion', { timeout: 8000 });
  await shot('monologo');
  await page.click('.recbtn');
  await faseEs('rec', 8000);
  await page.waitForTimeout(7000);
  await shot('monologo-graba');
  await page.click('.md-rec');

  // sellada
  await page.waitForSelector('text=Sellada', { timeout: 30000 });
  await shot('sellada');
  await page.click('text=Ver cifras');
  await page.waitForSelector('.tile', { timeout: 240000 });
  await anchoOk('cifras');
  await shot('cifras');
  await page.goto(base + '#/', { waitUntil: 'networkidle' });
  await page.waitForSelector('.task.done[data-c="medida"]');
  await shot('hoy-hecho');
  const st = await page.evaluate(() => fetch('api/state').then((r) => r.json()));
  if (!st.today.done) logs.push('[día] la medida no ha contado el día');
  console.log('día hecho:', st.today.done, '· próxima:', st.medida.next, '· racha:', st.streak);
} catch (e) {
  fallo = true;
  logs.push('FALLO: ' + e.message.split('\n').slice(0, 4).join(' | '));
  await shot('fallo');
}
await Promise.all(pendientes);
console.log(`fugas de texto sellado: ${fugas} · GET /api/rec: ${recPedidas}`);
console.log(logs.join('\n') || 'sin errores de consola');
await browser.close();
process.exit(fallo || fugas || recPedidas ? 1 : 0);
