// Progreso: tu voz, los minutos de noruego y lo que has escuchado. Sin palabras conocidas ni niveles: con tan pocos datos,
// esas cifras no se sostienen (el «~3.500 palabras» del sí/no puede ser el doble de lo real).
import { html, useState, useEffect, api } from '../lib.js';
import { Voz, Road } from './today.js';

function Bars({ list }) {
  // un palito por episodio: lo que entendiste (0-3 preguntas)
  return html`<div style="display:flex;gap:4px;align-items:flex-end;height:64px">${list.map((a) => html`
    <i title=${a.ref} style=${`flex:1;max-width:18px;border-radius:3px;background:var(--listening);height:${12 + 52 * (a.score / Math.max(1, a.max))}px;opacity:${0.35 + 0.65 * (a.score / Math.max(1, a.max))}`}></i>`)}</div>`;
}

export function Progress({ st }) {
  const [listens, setListens] = useState([]);
  useEffect(() => { api.get('attempts?kind=listen&limit=60').then((a) => setListens(a.filter((x) => x.mode === 'main').reverse())).catch(() => {}); }, []);
  const s = st.stats;
  return html`<div>
    <div class="section" style="margin-top:8px"><h1>Progreso</h1></div>
    ${st.voz && html`<${Voz} v=${st.voz} />`}
    <div class="tiles" style="margin-top:10px">
      <div class="tile"><div class="v">${s.min_spoken.toLocaleString('es-ES')}<small> min</small></div><div class="l">hablando tú</div></div>
      <div class="tile"><div class="v">${s.min_listened}<small> min</small></div><div class="l">de noruego oído</div></div>
      ${st.tur && st.tur.heard_total_s >= 60 && html`<div class="tile"><div class="v">${Math.round(st.tur.heard_total_s / 60)}<small> min</small></div><div class="l">de Tur</div></div>`}
    </div>
    ${listens.length > 1 && html`<div class="section"><h2>Lo que entiendes</h2><span class="small faint">por episodio</span></div>
      <div class="card"><${Bars} list=${listens} /></div>`}
    ${st.road.length > 0 && html`<div class="section"><h2>Camino</h2></div><div class="card"><${Road} road=${st.road} /></div>`}
    ${s.diag_days.length > 0 && html`<div class="section"><h2>Pruebas</h2></div>
      <div class="card small muted">${s.diag_days.map((d, i) => html`<div>${i === 0 ? 'Punto de partida' : 'Punto de control'} · ${new Date(d + 'T12:00').toLocaleDateString('es-ES', { day: 'numeric', month: 'long' })}</div>`)}</div>`}
  </div>`;
}
