// Episodios: la serie entera; los ya escuchados se pueden volver a oír (no cuentan para el nivel).
import { html, useState, useEffect, api, loadJSON, Loading } from '../lib.js';

export function Episodes() {
  const [idx, setIdx] = useState(null);
  const [done, setDone] = useState({});
  useEffect(() => {
    loadJSON('index.json').then(setIdx);
    api.get('attempts?kind=listen&limit=1000').then((a) => {
      const d = {};
      for (const x of a) if (x.mode === 'main') d[x.ref] = x;
      setDone(d);
    }).catch(() => {});
  }, []);
  if (!idx) return html`<${Loading} />`;
  const eps = idx.episodes.filter((e) => done[e.id]);
  return html`<div>
    <div class="section" style="margin-top:8px"><h1>Episodios</h1><span class="num faint">${eps.length}</span></div>
    ${!eps.length ? html`<div class="card muted">Aquí irán los que escuches.</div>`
      : html`<div class="card">${eps.slice().reverse().map((e) => {
        const a = done[e.id];
        return html`<a class="eprow done" href=${`#/escucha/${e.id}?extra=1`}>
          <span class="n">${e.n}</span>
          <div class="m"><b>${e.title_no}</b><span>${e.title_es} · ${Math.round(e.dur)} s</span></div>
          <span class="small faint num">${a.score}/${a.max}</span><span class="chev"></span></a>`;
      })}</div>`}
  </div>`;
}
