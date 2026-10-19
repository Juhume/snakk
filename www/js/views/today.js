// Hoy: el episodio del día (escucha, habla, repaso), lo que has avanzado y el camino.
import { html, dayName, Icon, Spinner, play, stopAudio, usePlayer, toast, hashStr } from '../lib.js';
import { tapTur } from './tur.js';

const ICON = { listen: 'listen', speak: 'speak', review: 'review', diag: 'diag', medida: 'medida', igjen: 'speak', oret: 'ear' };
const ORDER = ['diag', 'medida', 'igjen', 'listen', 'oret', 'speak', 'review'];

// oírte el primer día y oírte ahora
export function Voz({ v }) {
  const pl = usePlayer();
  const day = (d) => new Date(d + 'T12:00').toLocaleDateString('es-ES', { day: 'numeric', month: 'short' });
  const side = (x) => {
    const src = `api/rec/${x.rec}/audio`;
    const on = pl.playing && pl.src === src;
    return html`<button class="voz-side" onClick=${() => (on ? stopAudio() : play(src))}>
      <span class="voz-p"><${Icon} name=${on ? 'pause' : 'play'} fill /></span><span>${day(x.date)}</span></button>`;
  };
  return html`<div class="section"><h2>Tu voz</h2></div><div class="voz">${side(v.first)}${side(v.last)}</div>`;
}

export function Road({ road }) {
  return html`<div class="road">${road.map((d) => {
    const cls = ['d', d.status === 'part' ? 'half' : d.status, d.today && 'today'].filter(Boolean).join(' ');
    return html`<div class=${cls} title=${d.date}>${Number(d.date.slice(8))}</div>`;
  })}</div>`;
}

// la última semana, y si aún no hay una entera, lo que viene
function week(road) {
  const out = road.slice(-7);
  for (let last = new Date(out[out.length - 1].date + 'T12:00'); out.length < 7;) {
    last = new Date(last.getTime() + 864e5);
    out.push({ date: last.toISOString().slice(0, 10), status: 'none' });
  }
  return out;
}

function Count({ st }) {
  const { left, max } = st.reservas;
  const say = () => toast(left === 0 ? 'Sin reservas: un día sin hacer corta la racha. Seis seguidos reponen una.'
    : `${left === 1 ? 'Te queda 1 reserva' : `Te quedan ${left} reservas`}: un día sin hacer no corta la racha. Seis seguidos reponen una.`, 4500);
  return html`<button class="hoy-count" onClick=${say} aria-label=${`${st.streak} días, ${left} reservas`}>
    <span class="hoy-n"><span class="hoy-res">${Array.from({ length: max }, (_, i) => html`<i class=${i < left ? 'on' : ''}></i>`)}</span><b class="num">${st.streak}</b></span>
    <small>días · ${st.here} aquí</small>
  </button>`;
}

function Bars({ seed, n = 26 }) {
  let x = seed || 5;
  return html`<span class="hoy-bars">${Array.from({ length: n }, () => {
    x = (x * 1103515245 + 12345) % 2147483648;
    return html`<i style=${`height:${5 + ((x >> 16) % 16)}px`}></i>`;
  })}</span>`;
}

// una nota de voz que espera, no una tarea más
function Row({ it, next, ep }) {
  const person = it.k === 'speak' && it.note;
  const sub = it.k === 'listen' && ep ? `episodio ${ep.n} · tres veces` : it.sub;
  return html`<a class=${'task' + (it.done ? ' done' : '') + (next ? ' next' : '')} href=${'#/' + it.href} data-c=${it.k}>
    ${it.done ? html`<span class="check"></span>` : person ? html`<span class="ico who">${it.title[0]}</span>` : html`<span class="ico"><${Icon} name=${ICON[it.k]} /></span>`}
    <div class="t-main"><div class="t-title">${it.k === 'listen' ? 'Lytt' : it.title}</div>
      ${person && !it.done ? html`<${Bars} seed=${hashStr(it.note)} />` : sub && html`<div class="t-sub">${sub}</div>`}</div>
    ${person && !it.done ? html`<span class="hoy-dot"></span>` : html`<span class="t-min">${it.min}′</span>`}
  </a>`;
}

function TurCard({ t, today }) {
  const heard = t.heard_s >= t.dur * 0.8;
  const fresh = (new Date(today + 'T12:00') - new Date(t.date + 'T12:00')) / 864e5 <= 1;
  return html`<a class="hoy-tur" href="#/tur?play=1" onClick=${() => tapTur(t)}>
    <div class="head"><span class="pl"><${Icon} name="play" fill /></span>
      <div><b>${fresh ? 'Dagens tur' : t.title}</b><small>${Math.round(t.dur / 60)} min · ${heard ? 'ya oído' : 'para el rodaje o la cocina'}</small></div></div>
    ${t.highlights.length > 0 && html`<ul>${t.highlights.map((h) => html`<li>${h.said && html`<s>${h.said}</s><span>→</span>`}<em>${h.no}</em></li>`)}</ul>`}
  </a>`;
}

function Gate({ st }) {
  const days = Math.round((new Date(st.start + 'T00:00:00') - new Date(st.date + 'T00:00:00')) / 864e5);
  return html`<div class="card stack" style="text-align:center;padding:28px 18px">
    <div class="caps">${new Date(st.start + 'T12:00').toLocaleDateString('es-ES', { weekday: 'long', day: 'numeric', month: 'long' })}</div>
    <h1>Empieza en ${days} ${days === 1 ? 'día' : 'días'}</h1>
    <p class="muted">Hasta entonces, nada que hacer.</p>
  </div>`;
}

export function Today({ st }) {
  if (!st.open) return html`<${Gate} st=${st} />`;
  const t = st.today;
  const ep = t.ep;
  const items = [...t.items].sort((a, b) => ORDER.indexOf(a.k) - ORDER.indexOf(b.k));
  // lo que toca: lo primero sin hacer después de lo último hecho (lo opcional que se salte no se queda esperando);
  // el Repaso no cuenta como «lo último hecho»: se puede hacer antes que el resto
  const lastDone = items.map((i) => i.done && i.k !== 'review').lastIndexOf(true);
  const firstOpen = items.findIndex((i, k) => k > lastDone && !i.done);
  const date = new Date(st.date + 'T12:00:00');
  const diagOnly = items.length && items[0].k === 'diag' && !ep;
  return html`<div class="hoy">
    <div class="hoy-head"><h1>${ep ? ep.title_no : 'Punto de partida'}</h1><${Count} st=${st} /></div>
    ${st.road.length > 0 && html`<${Road} road=${week(st.road)} />`}
    <div class="hoy-date">${dayName(date)}${st.world?.oslo ? ` · ${st.world.oslo.temp}° y ${st.world.oslo.es} en Oslo` : ''}</div>

    ${!items.length && html`<div class="card waiting"><${Spinner} /> Preparando el episodio de hoy…</div>`}
    <div class="today-list">${items.map((it, i) => html`<${Row} key=${it.k} it=${it} ep=${ep} next=${i === firstOpen} />`)}</div>

    ${t.done && st.extra_ep && html`<div class="today-list" style="margin-top:10px">
      <a class="task extra" href=${'#/escucha/' + st.extra_ep.id} data-c="listen">
        <span class="ico"><${Icon} name="listen" /></span>
        <div class="t-main"><div class="t-title">Uno más</div><div class="t-sub">${st.extra_ep.n} · ${st.extra_ep.title_no}</div></div>
      </a></div>`}

    ${st.tur && html`<${TurCard} t=${st.tur} today=${st.date} />`}

    ${st.voz && !diagOnly && html`<${Voz} v=${st.voz} />`}
  </div>`;
}
