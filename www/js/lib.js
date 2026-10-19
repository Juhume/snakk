// Utilidades compartidas: Preact+htm (vendorizado, sin build), API, rutas, audio, micro y piezas de UI.
export { html, render, useState, useEffect, useRef, useMemo, useCallback } from '../vendor/preact-htm.mjs';
import { html, useState, useEffect, useRef } from '../vendor/preact-htm.mjs';

// ---------- API ----------
async function req(method, url, body, headers = {}) {
  const opt = { method, headers: { ...headers } };
  if (body !== undefined) {
    if (body instanceof Blob) opt.body = body;
    else { opt.body = JSON.stringify(body); opt.headers['Content-Type'] = 'application/json'; }
  }
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.error || `HTTP ${r.status}`), { status: r.status });
  return j;
}
export const api = {
  get: (u) => req('GET', 'api/' + u),
  post: (u, b, h) => req('POST', 'api/' + u, b, h),
};

const cache = new Map();
export async function loadJSON(path) {
  if (!cache.has(path)) cache.set(path, fetch('data/' + path).then((r) => {
    if (!r.ok) throw new Error(`No encuentro data/${path}`);
    return r.json();
  }).catch((e) => { cache.delete(path); throw e; }));
  return cache.get(path);
}

export const store = {
  get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* */ } },
};

// Lo que no puede perderse: si no llega al servidor, se guarda aquí con la hora de verdad (cuenta para el día en que se hizo)
// y se reintenta al volver a la app. Un 4xx no se arregla reintentando.
let flushing = false;
const rejected = (e) => e.status >= 400 && e.status < 500;
export async function postLater(path, body) {
  try { return await api.post(path, body); } catch (e) {
    if (rejected(e)) { toast(e.message, 4000); return null; }
    store.set('outbox', [...(store.get('outbox') || []), { path, body: { ...body, at: new Date().toISOString() } }]);
    toast('Sin conexión con el servidor: se guarda en cuanto vuelva', 4000);
    return null;
  }
}
export const saveAttempt = (a) => postLater('attempts', a);
export async function flushOutbox() {
  const box = store.get('outbox') || [];
  if (!box.length || flushing) return;
  flushing = true;
  const left = [];
  for (const it of box) {
    try { await (it.path ? api.post(it.path, it.body) : api.post('attempts', it)); } catch (e) { if (!rejected(e)) left.push(it); }
  }
  store.set('outbox', [...left, ...(store.get('outbox') || []).slice(box.length)]);
  flushing = false;
}

// ---------- rutas (hash) ----------
export function parseHash() {
  const h = location.hash.replace(/^#\/?/, '');
  const [p, qs] = h.split('?');
  return { parts: p.split('/').filter(Boolean), q: Object.fromEntries(new URLSearchParams(qs || '')) };
}
export function go(path) { location.hash = '#/' + path.replace(/^\//, ''); }
export function useRoute() {
  const [r, setR] = useState(parseHash());
  useEffect(() => {
    const f = () => { setR(parseHash()); window.scrollTo(0, 0); };
    addEventListener('hashchange', f);
    return () => removeEventListener('hashchange', f);
  }, []);
  return r;
}

// ---------- audio: un solo reproductor ----------
const player = typeof Audio !== 'undefined' ? new Audio() : null;
if (player) { player.playsInline = true; player.preload = 'auto'; }
// iOS solo deja sonar lo que arranca dentro de un toque, pero el elemento se queda desbloqueado: el primer toque lo arranca con
// un silencio, y así pueden sonar solas la nota que llega del servidor o el modelo después de grabar.
if (player && typeof document !== 'undefined') {
  const unlock = () => {
    document.removeEventListener('click', unlock, true);
    player.src = 'data:audio/wav;base64,UklGRuwAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YcgAAACAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgA==';
    player.play().catch(() => {});
  };
  document.addEventListener('click', unlock, true);
}
const listeners = new Set();
let current = null;   // { src, until }
function emit() { listeners.forEach((f) => f(current, player)); }
if (player) {
  player.addEventListener('timeupdate', () => {
    if (current?.until && player.currentTime >= current.until) { player.pause(); }
    emit();
  });
  for (const ev of ['play', 'pause', 'ended']) player.addEventListener(ev, () => { if (ev !== 'play') current = ev === 'ended' ? null : current; emit(); });
}
// play(src) entero; play(src, {from, until}) un trozo; rate = velocidad (0.85 / 1). Acaba al terminar o pararse; false si no llegó a sonar.
export function play(src, { from = 0, until = null, rate = 1 } = {}) {
  if (!player) return Promise.resolve(false);
  if (player.getAttribute('src') !== src) { player.src = src; }
  current = { src, until };
  player.playbackRate = rate;
  try { player.currentTime = from; } catch { /* */ }
  return new Promise((resolve) => {
    const done = (ok) => { player.removeEventListener('ended', done); player.removeEventListener('pause', done); resolve(ok !== false); };
    player.addEventListener('ended', done);
    player.addEventListener('pause', done);
    player.play().catch(() => done(false));
  });
}
export function stopAudio() { if (player) { player.pause(); current = null; emit(); } }
export function usePlayer() {
  const [st, set] = useState({ src: null, t: 0, playing: false });
  useEffect(() => {
    const f = (cur, p) => set({ src: cur?.src || null, t: p.currentTime, playing: !p.paused && !!cur });
    listeners.add(f);
    return () => listeners.delete(f);
  }, []);
  return st;
}

// ---------- micro ----------
function pickMime() {
  const c = ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus'];
  return c.find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || '';
}
// rec.start() / rec.stop() → Blob. level = nivel del micro (0-1) para el vúmetro.
export function useRecorder() {
  const [state, setState] = useState('idle'); // idle | ready | rec
  const [level, setLevel] = useState(0);
  const r = useRef({});
  useEffect(() => () => {
    const x = r.current;
    try { x.rec && x.rec.state !== 'inactive' && x.rec.stop(); } catch { /* */ }
    x.stream && x.stream.getTracks().forEach((t) => t.stop());
    x.ctx && x.ctx.close();
    cancelAnimationFrame(x.raf);
  }, []);
  async function open() {
    const x = r.current;
    if (x.stream) return true;
    try {
      x.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      x.ctx = new (window.AudioContext || window.webkitAudioContext)();
      await x.ctx.resume();
      const an = x.ctx.createAnalyser();
      an.fftSize = 512;
      x.ctx.createMediaStreamSource(x.stream).connect(an);
      const d = new Uint8Array(an.fftSize);
      const loop = () => {
        an.getByteTimeDomainData(d);
        let s = 0;
        for (const v of d) s += ((v - 128) / 128) ** 2;
        setLevel(Math.min(1, Math.sqrt(s / d.length) * 4));
        x.raf = requestAnimationFrame(loop);
      };
      loop();
      setState('ready');
      return true;
    } catch (e) {
      toast('Sin acceso al micrófono: ' + e.message, 6000);
      return false;
    }
  }
  function start() {
    const x = r.current;
    // un segundo toque mientras el micro arranca no abre otra grabación (se quedaba grabando sin poder pararla)
    x.starting = x.starting || (async () => {
      if (!(await open())) return false;
      const mime = pickMime();
      x.chunks = [];
      x.rec = new MediaRecorder(x.stream, mime ? { mimeType: mime } : undefined);
      x.rec.ondataavailable = (e) => e.data.size && x.chunks.push(e.data);
      x.t0 = Date.now();
      x.rec.start(250);
      setState('rec');
      return true;
    })().finally(() => { x.starting = null; });
    return x.starting;
  }
  function stop() {
    const x = r.current;
    return new Promise((resolve) => {
      if (!x.rec || x.rec.state === 'inactive') return resolve(null);
      x.rec.onstop = () => {
        const out = { blob: new Blob(x.chunks, { type: x.rec.mimeType || 'audio/mp4' }), secs: (Date.now() - x.t0) / 1000 };
        // soltar el micro: con él abierto, Safari en iPhone saca el audio por el auricular de llamadas (muy bajo)
        x.stream.getTracks().forEach((t) => t.stop());
        x.ctx && x.ctx.close();
        cancelAnimationFrame(x.raf);
        x.stream = null;
        x.ctx = null;
        setLevel(0);
        setState('idle');
        resolve(out);
      };
      x.rec.stop();
    });
  }
  return { state, level, open, start, stop };
}
export async function upload(blob, q) {
  const qs = new URLSearchParams(q).toString();
  return api.post('rec/upload?' + qs, blob, { 'Content-Type': (blob.type || 'audio/mp4').split(';')[0] });
}
// espera a que el servidor transcriba una grabación
export async function waitRec(id, ms = 90000) {
  const t0 = Date.now();
  for (;;) {
    const r = await api.get('rec/' + id);
    if (r.status === 'done' || r.status === 'error') return r;
    if (Date.now() - t0 > ms) return r;
    await new Promise((res) => setTimeout(res, 900));
  }
}

// ---------- pequeñas piezas ----------
export const ICONS = {
  today: 'M4 10h16M8 3v4M16 3v4M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Zm4 9 2 2 4-4',
  episodes: 'M4 6h16M4 12h16M4 18h10',
  review: 'M4 12a8 8 0 0 1 14-5.3M20 4v4h-4M20 12a8 8 0 0 1-14 5.3M4 20v-4h4',
  progress: 'M4 20V10M10 20V4M16 20v-7M22 20H2',
  listen: 'M4 14v-2a8 8 0 0 1 16 0v2M4 14a2 2 0 0 1 2-2h1v7H6a2 2 0 0 1-2-2v-3Zm16 0a2 2 0 0 0-2-2h-1v7h1a2 2 0 0 0 2-2v-3Z',
  speak: 'M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3Zm-7 9a7 7 0 0 0 14 0M12 19v3',
  diag: 'M12 3l2.5 5 5.5.8-4 3.9.9 5.5-4.9-2.6-4.9 2.6.9-5.5-4-3.9 5.5-.8z',
  back: 'M15 5l-7 7 7 7',
  close: 'M6 6l12 12M18 6 6 18',
  play: 'M7 4.5v15l13-7.5z',
  pause: 'M7 4h3.5v16H7zM13.5 4H17v16h-3.5z',
  stop: 'M6 6h12v12H6z',
  mic: 'M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3Zm-7 9a7 7 0 0 0 14 0M12 19v3',
  replay: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5',
  ear: 'M6 9a6 6 0 1 1 11 3.3c-1.2 1.7-3 2.5-3 4.7a3 3 0 0 1-5.6 1.5M10 10a2.5 2.5 0 0 1 4.5-1.5',
  tur: 'M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15M6 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM18 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z',
  eye: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Zm10 3a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z',
};
export const Icon = ({ name, fill }) => html`<svg viewBox="0 0 24 24" aria-hidden="true"
  style=${fill ? 'fill:currentColor;stroke:none' : 'fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round'}><path d=${ICONS[name]} /></svg>`;
export const Spinner = () => html`<div class="spinner"></div>`;
export const Loading = () => html`<div style="padding:60px 0;display:grid;place-items:center"><${Spinner} /></div>`;

export function toast(msg, ms = 2600) {
  const el = document.createElement('div');
  el.className = 'toast';
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), ms);
}
export function shuffle(a, seed) {
  let x = seed || 1;
  const rnd = () => ((x = (x * 1103515245 + 12345) % 2147483648) / 2147483648);
  const b = a.slice();
  for (let i = b.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [b[i], b[j]] = [b[j], b[i]]; }
  return b;
}
export function hashStr(s) { let h = 7; for (const c of s) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h || 1; }
export const dayName = (d) => d.toLocaleDateString('es-ES', { weekday: 'long', day: 'numeric', month: 'long' });
export const WORD = /[\p{L}]+(?:[-'][\p{L}]+)*/gu;
export const norm = (w) => w.toLowerCase().replace(/^[-']+|[-']+$/g, '');

export function Back({ to = '' }) {
  return html`<a class="iconbtn" href=${'#/' + to} aria-label="Volver"><${Icon} name="back" /></a>`;
}
export function Steps({ n, at }) {
  return html`<div class="steps">${Array.from({ length: n }, (_, i) => html`<i class=${i <= at ? 'on' : ''}></i>`)}</div>`;
}
// Pantalla encendida mientras `on` (sin tocarla, el iPhone se bloquea a los 30-60 s)
export function useWakeLock(on) {
  useEffect(() => {
    if (!on || !navigator.wakeLock) return undefined;
    let lock = null;
    let dead = false;
    const get = () => navigator.wakeLock.request('screen')
      .then((l) => { if (dead) l.release().catch(() => {}); else lock = l; }).catch(() => {});
    const vis = () => document.visibilityState === 'visible' && get();
    get();
    document.addEventListener('visibilitychange', vis);
    return () => { dead = true; document.removeEventListener('visibilitychange', vis); if (lock) lock.release().catch(() => {}); };
  }, [on]);
}
