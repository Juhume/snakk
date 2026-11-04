// Lo que solo se ve en un navegador y con el servidor en marcha, contra una COPIA (nunca contra la app de verdad del 8935).
//   node build/e2e_arreglos.mjs <dir-capturas> --port 8939 --db <copia.sqlite> --wav <frase.wav> --larga <wav de 20 s> --falla <fichero>
// Servidor aparte con SNAKK_NOW (mañana: lo guardado sin conexión lleva el reloj de verdad), SNAKK_CLAUDE=<ruta absoluta>/build/stub_claude.py y SNAKK_STUB_FALLA=<fichero>. La copia, con la medida hecha.
// El navegador imita a iOS: un audio solo suena si arrancó dentro de un toque o ya arrancó antes en uno.
import { chromium } from 'playwright';   // npm install --no-save playwright && npx playwright install chromium
import { execSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { readFileSync, writeFileSync, rmSync, existsSync } from 'node:fs';

const [dir] = process.argv.slice(2);
const arg = (k, d) => (process.argv.includes(k) ? process.argv[process.argv.indexOf(k) + 1] : d);
const port = Number(arg('--port', 8939));
if (port === 8935 || port === 8936) { console.error('no: ese puerto no es de pruebas'); process.exit(1); }
const base = `http://127.0.0.1:${port}/`;
const db = arg('--db');
const wav = arg('--wav');
const larga = arg('--larga');
const falla = arg('--falla');
const py = process.env.SNAKK_PY || fileURLToPath(new URL('../venv/bin/python', import.meta.url));
const sql = (q) => execSync(`${py} -c "import sqlite3,sys,json; c=sqlite3.connect(sys.argv[1],timeout=30); r=c.execute(sys.argv[2]).fetchall(); c.commit(); print(json.dumps(r))" ${JSON.stringify(db)} ${JSON.stringify(q)}`, { encoding: 'utf8' });
const q = (s) => JSON.parse(sql(s));
const api = async (path) => (await fetch(base + 'api/' + path)).json();

let fails = 0;
const check = (name, got, want = true) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  fails += !ok;
  console.log(`${ok ? 'ok ' : 'MAL'} ${name}: ${JSON.stringify(got)}${ok ? '' : ` (esperaba ${JSON.stringify(want)})`}`);
};

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required', `--use-file-for-fake-audio-capture=${wav}`] });
const IOS = () => {
  window.__plays = [];
  let inTap = false;
  document.addEventListener('click', () => { inTap = true; setTimeout(() => { inTap = false; }, 0); }, true);
  const unlocked = new WeakSet();
  const real = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function play() {
    if (inTap) unlocked.add(this);
    const entry = { src: this.getAttribute('src') || '', ok: unlocked.has(this), inTap, t: Date.now() };
    window.__plays.push(entry);
    return entry.ok ? real.call(this) : Promise.reject(new DOMException('needs a tap', 'NotAllowedError'));
  };
};
const fresh = async () => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true, permissions: ['microphone'] });
  const page = await ctx.newPage();
  await page.addInitScript(IOS);
  page.on('pageerror', (e) => console.log(`  [pageerror] ${e.message}`));
  return page;
};
const plays = (page) => page.evaluate(() => window.__plays);
const solo = arg('--solo');
const step = async (name, fn) => {
  if (solo && solo !== name) return;
  try { await fn(); } catch (e) { fails += 1; console.log(`MAL ${name}: ${e.message.split('\n')[0]}`); }
};

const st0 = await api('state');
const epId = st0.today.ep.id;
console.log('hoy:', st0.date, 'episodio', epId);

await step('orden', async () => {
  const page = await fresh();
  await page.goto(base, { waitUntil: 'networkidle' });
  const order = await page.locator('.today-list .task').evaluateAll((els) => els.map((e) => e.dataset.c));
  check('Hoy, en el orden de hacerlo', order.filter((k) => ['igjen', 'listen', 'oret', 'speak'].includes(k)), ['igjen', 'listen', 'oret', 'speak']);
  check('lo que toca es lo primero', await page.locator('.task.next').getAttribute('data-c'), 'igjen');
  await page.screenshot({ path: `${dir}/hoy-orden.png` });
  await page.context().close();

  // el Repaso se puede hacer antes que el resto: lo que toca no desaparece
  const p2 = await fresh();
  await p2.route('**/api/state', async (r) => {
    const res = await r.fetch();
    const j = await res.json();
    j.today.items = [...j.today.items.filter((i) => i.k !== 'review'), { k: 'review', title: 'Repaso', href: 'repaso', min: 3, done: true }];
    await r.fulfill({ response: res, json: j });
  });
  await p2.goto(base, { waitUntil: 'networkidle' });
  check('con el Repaso hecho, sigue resaltado lo primero', await p2.locator('.task.next').getAttribute('data-c'), 'igjen');
  await p2.context().close();
});

await step('tur', async () => {
  const page = await fresh();
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.locator('a[href^="#/tur"]').click();
  await page.waitForSelector('.bigplay');
  await page.waitForTimeout(3000);
  const tur = (await plays(page)).filter((x) => x.src.includes('api/tur/'));
  check('el Tur arranca dentro del toque (iOS)', tur.some((x) => x.ok && x.inTap), true);
  check('…y suena', await page.locator('.bigplay.playing').count(), 1);
  const secs = await page.locator('.tu-secs button').count();
  await page.context().close();

  // la posición guardada no pisa la sección que ha elegido, aunque el audio tarde en cargar
  const p2 = await fresh();
  const t = st0.tur;
  await p2.goto(base, { waitUntil: 'networkidle' });
  await p2.evaluate((d) => localStorage.setItem(`tur-pos-${d}`, '700'), t.date);
  await p2.route('**/api/tur/*.mp3', async (r) => { await new Promise((res) => setTimeout(res, 2500)); await r.continue(); });
  await p2.goto(base + '#/tur', { waitUntil: 'domcontentloaded' });
  await p2.waitForSelector('.tu-secs button');
  const target = t.sections[1];
  await p2.locator('.tu-secs button').nth(1).click();
  await p2.waitForTimeout(4500);
  const shown = await p2.locator('.tu-time span').first().innerText();
  const [m, s] = shown.split(':').map(Number);
  check(`elegir sección antes de que cargue: se queda ahí (${secs} secciones)`, Math.abs(m * 60 + s - target.start) < 10, true);
  await p2.context().close();

  // con la pantalla bloqueada iOS avisa de tarde en tarde: lo oído sigue contando
  const p3 = await fresh();
  await p3.addInitScript(() => {
    const A = window.Audio;
    window.__tick = false;
    window.Audio = function Audio(u) {
      const x = new A(u);
      x.addEventListener('timeupdate', (e) => { if (!window.__tick) e.stopImmediatePropagation(); });
      return x;
    };
  });
  const posts = [];
  p3.on('request', (r) => r.url().includes('tur/heard') && posts.push(JSON.parse(r.postData()).seconds));
  await p3.goto(base, { waitUntil: 'networkidle' });
  await p3.locator('a[href^="#/tur"]').click();
  await p3.waitForSelector('.bigplay');
  await p3.waitForTimeout(9000);
  await p3.evaluate(() => { window.__tick = true; });
  await p3.waitForTimeout(600);
  await p3.locator('.bigplay').click();
  await p3.waitForTimeout(800);
  check('oído con avisos espaciados: cuenta', posts.reduce((a, b) => a + b, 0) >= 6, true);
  await p3.context().close();
});

await step('tarjeta del Tur', async () => {
  const hs = (await api('tur/latest')).highlights;
  const bad = hs.filter((h) => h.said && /ovenfor/.test(h.said));
  check('la tarjeta no tacha lo que oyó mal el reconocedor', bad.length, 0);
});

await step('nota de voz', async () => {
  const page = await fresh();
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.locator('.task[data-c="speak"]').click();
  await page.waitForSelector('.pp-card', { timeout: 60000 });
  await page.waitForTimeout(1500);
  const mine = (await plays(page)).filter((x) => x.src.includes('escena'));
  check('su primera frase suena sola al entrar (iOS)', mine.length > 0 && mine.every((x) => x.ok), true);
  await page.click('.pp-skip');
  await page.waitForSelector('.ct-bub', { timeout: 60000 });
  await page.waitForTimeout(1500);
  const note = (await plays(page)).filter((x) => /escena\/ep-[0-9]+\/(yesno|either|word|frame|free)\.mp3/.test(x.src));
  check('la nota del personaje suena al saltarlas (iOS)', note.length > 0 && note.every((x) => x.ok), true);
  await page.click('.ct-dunno');
  await page.waitForSelector('.ct-nose', { timeout: 30000 });
  await page.waitForTimeout(800);
  const nose = (await plays(page)).filter((x) => /ans-|nose-/.test(x.src));
  check('«No sé» suena (iOS)', nose.length > 0 && nose.every((x) => x.ok), true);
  await page.context().close();
});

await step('sandwich', async () => {
  // al pulsar grabar en «volver a decir» no puede arrancar su toma
  const page = await fresh();
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.locator('.task[data-c="speak"]').click();
  await page.waitForSelector('.ct-dock .recbtn, .pp-card', { timeout: 60000 });
  if (await page.locator('.pp-skip').count()) await page.click('.pp-skip');
  await page.waitForSelector('.ct-dock .recbtn', { timeout: 60000 });
  await page.click('.ct-ctl button');   // «igjen»: un audio tocado deja el reproductor desbloqueado, como en el iPhone
  for (let i = 0; i < 4 && !(await page.locator('.ct-redo').count()); i++) {
    await page.click('.ct-dock .recbtn');
    await page.waitForSelector('.ct-dock .recbtn.on');
    await page.waitForTimeout(3500);
    await page.click('.ct-dock .recbtn');
    await page.waitForSelector('.ct-wait');   // sin esto, el botón aún está ahí y parecería que ya ha contestado
    await page.waitForFunction(() => document.querySelector('.ct-redo') || (document.querySelector('.ct-dock .recbtn') && !document.querySelector('.ct-wait')), null, { timeout: 150000 });
    await page.waitForTimeout(1500);
  }
  await page.waitForSelector('.ct-redo .recbtn');
  await page.waitForTimeout(300);   // que el modelo esté sonando: parar es lo que hacía avanzar la cadena
  const before = (await plays(page)).length;
  await page.click('.ct-redo .recbtn');
  await page.waitForSelector('.ct-redo .recbtn.on');
  await page.waitForTimeout(4000);
  check('al grabar no suena nada (ni su toma)', (await plays(page)).slice(before).map((x) => x.src), []);
  await page.context().close();
});

await step('sin conexión', async () => {
  // un día guardado sin conexión cuenta para el día en que se hizo, y va antes de pedir el estado
  const page = await fresh();
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.route('**/api/attempts', (r) => r.abort());
  const ayer = new Date(Date.now() - 4 * 3600e3).toLocaleDateString('sv', { timeZone: 'Europe/Madrid' });   // el reloj del navegador, no SNAKK_NOW
  await page.evaluate(async () => {
    const { saveAttempt } = await import('/js/lib.js');
    await saveAttempt({ kind: 'shadow', mode: 'main', ref: 'prueba-sin-red', score: 1, max: 1 });
  });
  const box = await page.evaluate(() => JSON.parse(localStorage.getItem('outbox') || '[]'));
  check('queda guardado con su hora', !!(box[0]?.body?.at || box[0]?.at), true);
  await page.unroute('**/api/attempts');
  await page.reload({ waitUntil: 'networkidle' });
  const row = q("SELECT day FROM attempts WHERE ref='prueba-sin-red'");
  check('cuenta para el día en que se hizo', row[0]?.[0], ayer);
  await page.context().close();

  // el episodio de hoy no se congela antes de saber lo que se oyó sin conexión
  const p2 = await fresh();
  await p2.addInitScript(({ ep }) => {
    if (!localStorage.getItem('sembrado')) {
      localStorage.setItem('sembrado', '1');
      localStorage.setItem('outbox', JSON.stringify([{ path: 'attempts', body: { kind: 'listen', mode: 'main', ref: ep, score: 3, max: 3, at: new Date().toISOString() } }]));
    }
  }, { ep: epId });
  q(`DELETE FROM kv WHERE k='plan:${st0.date}'`);
  await p2.goto(base, { waitUntil: 'networkidle' });
  const st = await api('state');
  check('hoy no repite el episodio oído sin conexión', st.today.ep.id !== epId, true);
  await p2.context().close();
  q(`DELETE FROM attempts WHERE ref='${epId}' AND kind='listen'`);
  q(`DELETE FROM kv WHERE k='plan:${st0.date}'`);
  await api('state');
});

await step('oret', async () => {
  const page = await fresh();
  await page.route('**/api/oret/*/done', (r) => r.abort());
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.locator('.task[data-c="oret"]').click();
  await page.waitForSelector('.or-opt');
  const before = q("SELECT COUNT(*) FROM attempts WHERE kind='oret'")[0][0];
  for (let i = 0; i < 6 && (await page.locator('.or-opt').count()); i++) { await page.locator('.or-opt').first().click(); await page.waitForTimeout(400); }
  await page.waitForSelector('.or-dock .btn', { timeout: 60000 });
  await page.waitForTimeout(25000);   // hasta que acaba de sonar y manda el resultado
  const box = await page.evaluate(() => JSON.parse(localStorage.getItem('outbox') || '[]'));
  check('Øret sin conexión: el resultado no se pierde', box.some((x) => x.path?.startsWith('oret/')), true);
  await page.unroute('**/api/oret/*/done');
  await page.goto(base + '#/', { waitUntil: 'networkidle' });
  await page.reload({ waitUntil: 'networkidle' });
  check('…y llega al volver', q("SELECT COUNT(*) FROM attempts WHERE kind='oret'")[0][0], before + 1);
  await page.context().close();
});

await step('hei igjen', async () => {
  const page = await fresh();
  const posts = [];
  page.on('request', (r) => /igjen\/\d+\/done/.test(r.url()) && posts.push(r.url()));
  await page.route(/\/api\/rec\/[0-9a-f]{16}$/, (r) => r.fulfill({ json: { id: 'x', status: 'error', transcript: 'ERROR Boom', result: null } }));
  await page.goto(base + '#/igjen', { waitUntil: 'networkidle' });
  await page.waitForSelector('.ig .recbtn', { timeout: 60000 });
  await page.click('.ig .recbtn');
  await page.waitForSelector('.ig .recbtn.on');
  await page.waitForTimeout(1500);
  await page.click('.ig .recbtn');
  await page.waitForTimeout(3000);
  check('si no se ha podido oír, no cuenta como fallo', posts.length, 0);
  await page.context().close();
});

await step('grabación colgada', async () => {
  const before = await (await fetch(`${base}api/igjen`)).json();
  const id = before.items[0]?.id;
  const r = await fetch(`${base}api/rec/upload?kind=igjen&ref=igjen&idx=${id}`, { method: 'POST', body: readFileSync(larga), headers: { 'Content-Type': 'audio/wav' } });
  const { id: rid } = await r.json();
  let killed = false;
  for (let i = 0; i < 900 && !killed; i++) {
    const s = await api('rec/' + rid);
    if (s.status === 'running') {
      const pid = execSync(`ss -ltnpH 'sport = :${port}' | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2`, { encoding: 'utf8' }).trim();
      const kids = execSync(`ps --ppid ${pid} -o pid=`, { encoding: 'utf8' }).trim().split('\n').map((x) => x.trim()).filter(Boolean);
      for (const k of kids) execSync(`kill -9 ${k}`);
      killed = kids.length > 0;
    } else if (s.status !== 'queued') break;
    await new Promise((res) => setTimeout(res, 100));
  }
  check('el reconocedor muere a mitad', killed, true);
  let last = null;
  for (let i = 0; i < 90; i++) {
    last = (await api('rec/' + rid)).status;
    if (last === 'done' || last === 'error') break;
    await new Promise((res) => setTimeout(res, 1000));
  }
  check('…y la grabación no se queda esperando para siempre', last, 'done');
});

await step('escena que falla', async () => {
  const target = `ep-${String(st0.today.ep.n + 1).padStart(3, '0')}`;
  const f = db.replace(/[^/]+$/, `escenas/${target}.json`);
  const had = existsSync(f);
  const keep = had ? readFileSync(f) : null;
  if (had) rmSync(f);
  writeFileSync(falla, '1');
  q(`DELETE FROM jobs WHERE kind='scene' AND ref='${target}'`);
  const seen = [];
  for (let i = 0; i < 8; i++) {
    const r = await fetch(`${base}api/dialog/${target}`);
    seen.push(r.status);
    const j = await r.json();
    if (j.job) { for (let k = 0; k < 60; k++) { const s = await api('jobs/' + j.job); if (s.status === 'error' || s.status === 'done') break; await new Promise((res) => setTimeout(res, 300)); } }
  }
  const jobs = q(`SELECT COUNT(*) FROM jobs WHERE kind='scene' AND ref='${target}'`)[0][0];
  check('una escena que falla no se pide en bucle a Claude', jobs, 1);
  check('…y la pantalla lo dice', seen[seen.length - 1], 503);
  rmSync(falla);
  if (had) writeFileSync(f, keep);
});

console.log('FALLOS:', fails);
await browser.close();
process.exit(fails ? 1 : 0);
