// Øret: gente de verdad, un trozo cada vez, con un hueco en lo que se funde. Se puede oír las veces que haga falta.
import { html, useState, useEffect, api, Icon, Loading, play, stopAudio, usePlayer, postLater, go, useWakeLock } from '../lib.js';

function Clip({ it, onNext, last }) {
  const pl = usePlayer();
  const playing = pl.playing && pl.src === it.audio;
  const [plays, setPlays] = useState(0);
  const [chosen, setChosen] = useState({});
  const [es, setEs] = useState(false);
  const listen = (rate = 1) => { setPlays((x) => x + 1); return play(it.audio, { rate }); };
  useEffect(() => { listen(); }, []);
  const at = it.gaps.findIndex((_, k) => chosen[k] == null);
  const finished = at === -1;
  const pick = async (word) => {
    const next = { ...chosen, [at]: word };
    setChosen(next);
    const done = it.gaps.every((_, k) => next[k] != null);
    if (word !== it.gaps[at].word.toLowerCase()) await listen(0.8);   // si no era, vuelve a oírlo más despacio: ahora se oye
    else if (done) await listen();
    if (done) {
      const score = it.gaps.filter((g, k) => next[k] === g.word.toLowerCase()).length;
      postLater(`oret/${it.id}/done`, { score, max: it.gaps.length, plays: plays + 1, chose: it.gaps.map((_, k) => next[k]) });
    }
  };
  return html`<div class="or-clip">
    <button class=${'bigplay' + (playing ? ' playing' : '')} onClick=${() => (playing ? stopAudio() : listen())} aria-label="Escuchar"><${Icon} name=${playing ? 'pause' : 'play'} fill /></button>
    <div class="or-text">${it.parts.map((p) => {
      if (typeof p === 'string') return p;
      const g = it.gaps[p.gap];
      const c = chosen[p.gap];
      if (c == null) return html`<span class=${'or-gap' + (p.gap === at ? ' now' : '')}></span>`;
      return html`<b class=${c === g.word.toLowerCase() ? 'or-ok' : 'or-bad'}>${g.word}</b>`;
    })}</div>
    ${finished && it.es && html`<div class=${'or-es' + (es ? '' : ' veil')} onClick=${() => setEs(true)}>${it.es}</div>`}
    <div class="or-dock">
      ${finished ? html`<button class="btn block tint" data-c="oret" onClick=${onNext}>${last ? 'Hecho' : 'Siguiente'}</button>`
        : html`<div class="or-opts">${it.gaps[at].options.map((o) => html`<button class="or-opt" onClick=${() => pick(o)}>${o}</button>`)}</div>`}
    </div>
  </div>`;
}

export function Oret() {
  const [items, setItems] = useState(null);
  const [i, setI] = useState(0);
  useWakeLock(true);
  useEffect(() => { api.get('oret').then((d) => setItems(d.items)); return () => stopAudio(); }, []);
  if (!items) return html`<div class="exam" data-c="oret"><div class="exam-body"><div class="inner"><${Loading} /></div></div></div>`;
  if (!items.length) { go(''); return null; }
  const next = () => { stopAudio(); if (i + 1 < items.length) setI(i + 1); else go(''); };
  return html`<div class="exam or" data-c="oret">
    <div class="exam-bar">
      <a class="iconbtn" href="#/" aria-label="Salir" onClick=${() => stopAudio()}><${Icon} name="back" /></a>
      <div class="ttl"><b>Øret</b></div>
      <div class="dots3">${items.map((_, k) => html`<i class=${k === i ? 'on' : k < i ? 'ok' : ''}></i>`)}</div>
    </div>
    <div class="exam-body"><div class="inner">
      <${Clip} key=${items[i].id} it=${items[i]} onNext=${next} last=${i + 1 === items.length} />
    </div></div>
  </div>`;
}
