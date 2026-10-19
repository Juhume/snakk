// Repaso: lo que dijiste mal, frases del episodio para entender de oído y las palabras que tocaste.
// Las palabras: primero noruego → español; cuando ya la reconoces (2 repasos bien), al revés.
import { html, useState, useEffect, useRef, api, Icon, Loading, play, stopAudio, usePlayer } from '../lib.js';

function PlayBtn({ src, big }) {
  const pl = usePlayer();
  const on = pl.playing && pl.src === src;
  return html`<button class=${big ? 'bigplay' + (on ? ' playing' : '') : 'mini'} data-c="listen"
    onClick=${(e) => { e.stopPropagation(); if (on) stopAudio(); else play(src); }} aria-label="Escuchar"><${Icon} name=${on ? 'pause' : 'play'} fill /></button>`;
}

function Grades({ onDone }) {
  return html`<div class="grades">
    <button onClick=${() => onDone(0)}>Otra vez</button><button onClick=${() => onDone(1)}>Difícil</button>
    <button onClick=${() => onDone(2)}>Bien</button><button onClick=${() => onDone(3)}>Fácil</button></div>`;
}

function Card({ c, onDone }) {
  const [open, setOpen] = useState(false);
  const p = c.payload;
  const reverse = c.kind === 'word' && c.reps >= 2;
  useEffect(() => { if (c.kind === 'phrase') play(p.audio); }, [c.card]);
  let front, back;
  if (c.kind === 'phrase') {
    front = html`<div style="padding:10px 0"><${PlayBtn} src=${p.audio} big /></div>`;
    back = html`<div class="front">${p.no}</div><div class="back">${p.es}</div>`;
  } else if (c.kind === 'fix') {
    front = html`<div class="caps">dijiste</div><div class="front" style="color:var(--ink-2);text-decoration:line-through;text-decoration-color:var(--bad)">${p.said}</div>`;
    back = html`<div class="row" style="justify-content:center"><div class="front" style="color:var(--ok)">${p.term}</div>${p.audio && html`<${PlayBtn} src=${p.audio} />`}</div>
      <div class="back small">${p.why}</div>`;
  } else if (reverse) {
    front = html`<div class="front">${p.es}</div><div class="back small">${p.pos}</div>`;
    back = html`<div class="front" style="color:var(--listening)">${p.lemma}</div><div class="row" style="justify-content:center">
      <div class="back small">${p.no}</div>${p.audio && html`<${PlayBtn} src=${p.audio} />`}</div>`;
  } else {
    front = html`<div class="front">${p.w}</div><div class="row" style="justify-content:center"><div class="back small">${p.no}</div>
      ${p.audio && html`<${PlayBtn} src=${p.audio} />`}</div>`;
    back = html`<div class="front" style="color:var(--listening)">${p.es}</div><div class="back small">${p.lemma !== p.w ? p.lemma + ' · ' : ''}${p.line_es}</div>`;
  }
  return html`<div class="stack">
    <div class="card flash" style="cursor:pointer" onClick=${() => setOpen(true)}>
      ${front}
      ${open ? html`<div style="border-top:1px solid var(--line);margin-top:10px;padding-top:12px">${back}</div>`
        : html`<div style="margin-top:10px"><button class="reveal" onClick=${(e) => { e.stopPropagation(); setOpen(true); }}><${Icon} name="eye" /> Ver</button></div>`}
    </div>
    ${open && html`<${Grades} onDone=${onDone} />`}
  </div>`;
}

export function Review({ refresh }) {
  const [data, setData] = useState(null);
  const [i, setI] = useState(0);
  const [n, setN] = useState(0);
  const busy = useRef(false);
  const load = () => api.get('srs/due?n=40').then((d) => { setData(d); setI(0); });
  useEffect(() => { load(); return () => stopAudio(); }, []);
  if (!data) return html`<${Loading} />`;
  const card = data.cards[i];
  const done = async (grade) => {
    if (busy.current) return;   // un doble toque no puntúa dos veces la misma tarjeta
    busy.current = true;
    stopAudio();
    await api.post('srs/review', { card: card.card, grade }).catch(() => {});
    setN(n + 1);
    if (i + 1 < data.cards.length) setI(i + 1);
    else await load();
    refresh && refresh();
    busy.current = false;
  };
  const left = Math.max(0, data.due - i);
  return html`<div>
    <div class="section" style="margin-top:8px"><h1>Repaso</h1>
      <span class="num faint">${n > 0 ? `${n} ${n === 1 ? 'hecha' : 'hechas'} · ` : ''}${left} ${left === 1 ? 'pendiente' : 'pendientes'}</span></div>
    ${!card ? html`<div class="card flash"><div class="front">✓</div><div class="back">Nada pendiente por hoy.</div></div>`
      : html`<${Card} key=${card.card} c=${card} onDone=${done} />`}
  </div>`;
}
