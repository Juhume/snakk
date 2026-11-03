// El Tur: el audio de esta noche para el paseo o la carrera. Sigue donde se dejó, también con la pantalla bloqueada.
import { html, useState, useEffect, useRef, api, Icon, Loading, store } from '../lib.js';

const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const REPORT_EVERY = 60;   // segundos oídos entre avisos al servidor

// iOS solo deja arrancar un audio dentro del propio toque: si esperara a pedirle los datos al servidor, no sonaría. La tarjeta de
// Hoy lo arranca aquí y la pantalla lo recoge.
let tapped = null;
export function tapTur(t) {
  const saved = store.get(`tur-pos-${t.date}`) || 0;
  tapped = { url: t.url, p: new Audio(saved ? `${t.url}#t=${saved}` : t.url) };
  tapped.p.play().catch(() => {});
}

export function Tur({ autoplay }) {
  const [t, setT] = useState(undefined);
  const [now, setNow] = useState(0);
  const [on, setOn] = useState(false);
  const a = useRef(null);
  const heard = useRef(0);
  const moved = useRef(false);   // ya ha elegido dónde: la posición guardada no se lo pisa
  useEffect(() => { api.get('tur/latest').then(setT); }, []);

  const report = () => {
    const secs = heard.current;
    if (secs < 1 || !t) return;
    heard.current = 0;
    api.post('tur/heard', { date: t.date, seconds: secs }).catch(() => { heard.current += secs; });
  };

  useEffect(() => {
    if (!t) return undefined;
    if (tapped && tapped.url !== t.url) tapped.p.pause();
    const p = tapped?.url === t.url ? tapped.p : new Audio(t.url);
    tapped = null;
    p.preload = 'metadata';
    a.current = p;
    const key = `tur-pos-${t.date}`;
    const saved = store.get(key) || 0;
    const resume = () => { if (saved && !moved.current && Math.abs(p.currentTime - saved) > 3) { p.currentTime = saved; setNow(saved); } };
    if (p.readyState >= 1) resume(); else p.addEventListener('loadedmetadata', resume, { once: true });
    let last = saved;
    let lastAt = Date.now();
    const seeking = () => { last = p.currentTime; lastAt = Date.now(); };   // un salto no es haberlo oído
    p.addEventListener('seeking', seeking);
    const tick = () => {
      const d = p.currentTime - last;
      const wall = (Date.now() - lastAt) / 1000;
      last = p.currentTime;
      lastAt = Date.now();
      if (d > 0 && d <= wall + 1) {   // con la pantalla bloqueada, iOS avisa de tarde en tarde: vale lo que avanza al ritmo del reloj
        heard.current += d;
        if (heard.current >= REPORT_EVERY) report();
      }
      setNow(p.currentTime);
      store.set(key, p.currentTime);
    };
    const state = () => { setOn(!p.paused); if (p.paused) report(); };
    setOn(!p.paused);
    p.addEventListener('timeupdate', tick);
    p.addEventListener('play', state);
    p.addEventListener('pause', state);
    p.addEventListener('ended', () => store.del(key));
    if ('mediaSession' in navigator) {
      navigator.mediaSession.metadata = new MediaMetadata({ title: t.title, artist: 'Snakk' });
      navigator.mediaSession.setActionHandler('play', () => p.play());
      navigator.mediaSession.setActionHandler('pause', () => p.pause());
      navigator.mediaSession.setActionHandler('seekbackward', () => { p.currentTime = Math.max(0, p.currentTime - 15); });
      navigator.mediaSession.setActionHandler('seekforward', () => { p.currentTime = Math.min(t.dur, p.currentTime + 15); });
    }
    const hide = () => document.visibilityState === 'hidden' && report();
    document.addEventListener('visibilitychange', hide);
    if (autoplay && p.paused) p.play().catch(() => {});   // un enlace directo: si el navegador no lo admite, queda el botón
    return () => { p.removeEventListener('timeupdate', tick); p.pause(); p.src = ''; report(); document.removeEventListener('visibilitychange', hide); };   // sin quitarlo, soltar el audio guarda la posición 0
  }, [t]);

  if (t === undefined) return html`<div class="exam" data-c="tur"><div class="exam-body"><div class="inner"><${Loading} /></div></div></div>`;
  if (t === null) { location.hash = '#/'; return null; }
  const seek = (s) => { moved.current = true; a.current.currentTime = s; setNow(s); };
  const here = t.sections.findIndex((s) => now < s.end);
  return html`<div class="exam tu" data-c="tur">
    <div class="exam-bar">
      <a class="iconbtn" href="#/" aria-label="Salir"><${Icon} name="back" /></a>
      <div class="ttl"><b>${t.title}</b></div>
    </div>
    <div class="exam-body"><div class="inner tu-inner">
      <button class=${'bigplay' + (on ? ' playing' : '')} aria-label=${on ? 'Pausa' : 'Escuchar'}
        onClick=${() => (on ? a.current.pause() : a.current.play())}><${Icon} name=${on ? 'pause' : 'play'} fill /></button>
      <div class="tu-time"><span>${mmss(now)}</span><span>${mmss(t.dur)}</span></div>
      <div class="tu-bar">${t.sections.map((s) => html`<i style=${`flex:${s.end - s.start}`} onClick=${() => seek(s.start)}>
        <b style=${`width:${Math.max(0, Math.min(1, (now - s.start) / (s.end - s.start))) * 100}%`}></b></i>`)}</div>
      <div class="tu-secs">${t.sections.map((s, k) => html`<button class=${k === here ? 'on' : ''} onClick=${() => seek(s.start)}>${s.title}</button>`)}</div>
      ${t.highlights.length > 0 && html`<div class="tu-hi">${t.highlights.map((h) => html`<div>
        <div class="tu-no">${h.no}</div>${h.said && html`<div class="ig-then">${h.said}</div>`}
      </div>`)}</div>`}
    </div></div>
  </div>`;
}
