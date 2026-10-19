// Snakk — raíz: cabecera con la racha, rutas y barra de pestañas.
import { html, render, useState, useEffect, useRef, useRoute, api, Icon, Loading, flushOutbox } from './lib.js';
import { Today } from './views/today.js';
import { Listen } from './views/listen.js';
import { Speak } from './views/speak.js';
import { Chat } from './views/chat.js';
import { Igjen } from './views/igjen.js';
import { Oret } from './views/oret.js';
import { Tur } from './views/tur.js';
import { Review } from './views/review.js';
import { Progress } from './views/progress.js';
import { Episodes } from './views/episodes.js';
import { Diag } from './views/diag.js';
import { Medida } from './views/medida.js';

const TABS = [['', 'today', 'Hoy'], ['episodios', 'episodes', 'Episodios'], ['repaso', 'review', 'Repaso'], ['progreso', 'progress', 'Progreso']];

function App() {
  const route = useRoute();
  const [p0, p1] = route.parts;
  const [st, setSt] = useState(null);
  const [err, setErr] = useState(null);
  // lo guardado sin conexión va primero: el servidor congela el episodio de hoy al pedir el estado, y sin saber que ayer se oyó, repetiría el de ayer
  const outbox = useRef(null);
  if (!outbox.current) outbox.current = flushOutbox().catch(() => {});
  const asked = useRef(0);
  const refresh = () => {
    const n = ++asked.current;
    return outbox.current.then(() => api.get('state'))
      .then((s) => { if (n === asked.current) { setSt(s); setErr(null); } })
      .catch((e) => { if (n === asked.current) setErr(e.message); });
  };
  useEffect(() => { refresh(); }, [route.parts.join('/')]);
  useEffect(() => {
    const flush = () => { outbox.current = flushOutbox().catch(() => {}); return refresh(); };
    const f = () => document.visibilityState === 'visible' && flush();
    document.addEventListener('visibilitychange', f);
    addEventListener('online', flush);
    return () => { document.removeEventListener('visibilitychange', f); removeEventListener('online', flush); };
  }, []);

  // ejercicios a pantalla completa (sin pestañas): key = ruta, cada uno se monta de cero
  if (p0 === 'escucha') return html`<${Listen} key=${location.hash} id=${p1} extra=${route.q.extra === '1'} />`;
  if (p0 === 'habla') return html`<${Speak} key=${location.hash} id=${p1} extra=${route.q.extra === '1'} />`;
  if (p0 === 'diag') return html`<${Diag} key=${location.hash} id=${p1} />`;
  if (p0 === 'medida') return html`<${Medida} key=${location.hash} sub=${p1} />`;
  if (p0 === 'oret') return html`<${Oret} key=${location.hash} />`;
  if (p0 === 'tur') return html`<${Tur} key=${location.hash} autoplay=${route.q.play === '1'} />`;
  if (p0 === 'igjen') return html`<${Igjen} key=${location.hash} />`;
  if (p0 === 'conversa') return html`<${Chat} key=${location.hash} id=${p1} />`;

  let view;
  if (!st && !err) view = html`<${Loading} />`;
  else if (err && !st) view = html`<div class="card"><b>No llego al servidor.</b><p class="small muted">${err}</p></div>`;
  else if (!p0) view = html`<${Today} st=${st} />`;
  else if (p0 === 'repaso') view = html`<${Review} refresh=${refresh} />`;
  else if (p0 === 'progreso') view = html`<${Progress} st=${st} />`;
  else if (p0 === 'episodios') view = html`<${Episodes} />`;
  else view = html`<p>No existe esta página. <a href="#/">Volver</a></p>`;

  return html`
    ${p0 && html`<header class="top">
      <a class="brand" href="#/"><b><span class="flag"></span> Snakk</b><span>noruego · 15 min</span></a>
      ${st && st.streak > 0 && html`<div class="streak"><div class="big num">${st.streak}</div><div class="sub">${st.streak === 1 ? 'día' : 'días seguidos'}</div></div>`}
    </header>`}
    <main>${view}</main>
    <div class="tabbar"><nav>${TABS.map(([path, icon, label]) => html`
      <a href=${'#/' + path} class=${(p0 || '') === path ? 'on' : ''}>
        <${Icon} name=${icon} />${label}
        ${icon === 'review' && st?.srs_due > 0 && html`<span class="badge">${st.srs_due > 99 ? '99+' : st.srs_due}</span>`}
      </a>`)}</nav></div>`;
}

render(html`<${App} />`, document.getElementById('app'));
