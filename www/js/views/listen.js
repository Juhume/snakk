// Escucha: el episodio sin texto → tres preguntas → el texto (toca una palabra que no sepas: va a Repaso) → otra vez sin
// texto: oír lo mismo sabiendo ya qué dice es lo que afina el oído (la exposición sola no enseña; con práctica del mismo material, sí).
import { html, useState, useEffect, useRef, loadJSON, Icon, Loading, play, stopAudio, usePlayer, saveAttempt,
  go, WORD, norm, useWakeLock } from '../lib.js';

const RATES = [[0.85, 'más lento'], [1, 'normal']];

function Bar({ title, sub, step, n }) {
  return html`<div class="exam-bar">
    <a class="iconbtn" href="#/" aria-label="Salir" onClick=${() => stopAudio()}><${Icon} name="close" /></a>
    <div class="ttl"><b>${title}</b><span>${sub}</span></div>
  </div><div class="exam-progress"><i style=${`width:${(100 * (step + 1)) / n}%`}></i></div>`;
}

function Wave({ p }) {
  const n = 28;
  return html`<div class="wave">${Array.from({ length: n }, (_, i) => {
    const h = 10 + ((i * 47) % 29);
    return html`<i class=${i / n <= p ? 'on' : ''} style=${`height:${h}px`}></i>`;
  })}</div>`;
}

// paso 1: escuchar sin texto
function FirstListen({ ep, plays, onPlay, rate, setRate, onNext }) {
  const pl = usePlayer();
  const src = ep.audio.full;
  const playing = pl.playing && pl.src === src;
  // «Preguntas» solo tras haber oído algo: al arrancar, el reproductor pasa unas décimas en pausa y el botón parpadeaba
  const [heard, setHeard] = useState(false);
  useEffect(() => { if (pl.src === src && pl.t > 2) setHeard(true); }, [pl.t]);
  const p = pl.src === src ? pl.t / ep.audio.dur : (plays ? 1 : 0);
  const toggle = () => {
    if (playing) return stopAudio();
    onPlay();
    play(src, { rate });
  };
  return html`<div class="hero-listen tall">
    <button class=${'bigplay' + (playing ? ' playing' : '')} onClick=${toggle} aria-label=${playing ? 'Pausa' : 'Escuchar'}>
      <${Icon} name=${playing ? 'pause' : 'play'} fill /></button>
    <${Wave} p=${p} />
    <div class="speed">${RATES.map(([r, l]) => html`<button class=${rate === r ? 'on' : ''} onClick=${() => setRate(r)}>${l}</button>`)}</div>
    ${heard && !playing && html`<button class="btn tint block" onClick=${onNext}>Preguntas</button>`}
  </div>`;
}

// paso 2: tres preguntas (cuenta la primera respuesta)
function Questions({ ep, answers, setAnswers, onPlay, rate, onNext }) {
  const pl = usePlayer();
  const playing = pl.playing && pl.src === ep.audio.full;
  const all = ep.questions.every((_, i) => answers[i] != null);
  return html`<div class="stack">
    ${ep.questions.map((q, i) => html`<div class="card">
      <div style="font-weight:600">${q.q_es}</div>
      <div class="opts">${q.options_es.map((o, k) => {
        let cls = 'opt';
        if (answers[i] != null) { if (k === q.answer) cls += ' right'; else if (k === answers[i]) cls += ' wrong'; }
        return html`<button class=${cls} disabled=${answers[i] != null} onClick=${() => setAnswers({ ...answers, [i]: k })}>
          <span class="k">${'ABC'[k]}</span><span>${o}</span></button>`;
      })}</div>
      ${answers[i] != null && answers[i] !== q.answer && html`<div class="explain">${q.why_es}</div>`}
    </div>`)}
    <div class="row">
      <button class="btn soft" onClick=${() => { if (playing) stopAudio(); else { onPlay(); play(ep.audio.full, { rate }); } }}>
        <${Icon} name=${playing ? 'pause' : 'replay'} /> ${playing ? 'Pausa' : 'Otra vez'}</button>
      <span class="spacer"></span>
      <button class="btn tint" disabled=${!all} onClick=${onNext}>Ver el texto</button>
    </div>
  </div>`;
}

// paso 3: el texto, frase a frase; tocar una palabra = no la sabías
function Text({ ep, taps, setTaps, rate, onDone }) {
  const pl = usePlayer();
  const [gloss, setGloss] = useState(null);
  const [shown, setShown] = useState({});
  const gl = useRef(Object.fromEntries(ep.glossary.map((g) => [g.w.toLowerCase(), g])));
  const full = pl.src === ep.audio.full && pl.playing;
  const now = full ? ep.lines.reduce((a, l, i) => (pl.t >= l.t - 0.05 ? i : a), -1) : -1;
  const tap = (w, i) => {
    const g = gl.current[norm(w)];
    if (!g) return;
    setGloss({ ...g, w });
    if (g.pos !== 'nombre' && !taps[g.lemma]) setTaps({ ...taps, [g.lemma]: { ...g, line: i } });
  };
  useEffect(() => { if (!gloss) return undefined; const t = setTimeout(() => setGloss(null), 3500); return () => clearTimeout(t); }, [gloss]);
  return html`<div class="stack">
    <div class="focus" data-c="listen"><b>Fíjate</b><span>${ep.focus}</span></div>
    <div class="row"><button class="btn soft sm" onClick=${() => (full ? stopAudio() : play(ep.audio.full, { rate }))}>
      <${Icon} name=${full ? 'pause' : 'play'} /> ${full ? 'Pausa' : 'Todo con el texto'}</button></div>
    <div class="card lines" data-c="listen">${ep.lines.map((l, i) => {
      const playingLine = pl.playing && pl.src === l.audio;
      const parts = [];
      let last = 0;
      for (const m of l.no.matchAll(WORD)) {
        if (m.index > last) parts.push(l.no.slice(last, m.index));
        const g = gl.current[norm(m[0])];
        parts.push(html`<span class=${'w' + (g && taps[g.lemma] ? ' tapped' : '')} onClick=${() => tap(m[0], i)}>${m[0]}</span>`);
        last = m.index + m[0].length;
      }
      parts.push(l.no.slice(last));
      return html`<div class=${'line' + (i === now || playingLine ? ' now' : '')}>
        <button class="lp" aria-label="Escuchar la frase" onClick=${() => play(l.audio, { rate })}><${Icon} name="play" fill /></button>
        <div><div class="who">${l.who === 'forteller' ? '' : l.who.startsWith('andre') ? '' : l.who}</div>
          <div class="no">${parts}</div>
          <div class=${'es' + (shown[i] ? '' : ' veil')} onClick=${() => setShown({ ...shown, [i]: true })}>${l.es}</div></div>
      </div>`;
    })}</div>
    <button class="btn tint block" onClick=${onDone}>Otra vez, sin texto</button>
    ${gloss && html`<div class="gloss" onClick=${() => setGloss(null)}>
      <div style="flex:1"><div class="gw">${gloss.w}</div><div class="gl">${gloss.lemma !== gloss.w ? gloss.lemma + ' · ' : ''}${gloss.pos}</div></div>
      <div class="ge">${gloss.es}</div></div>`}
  </div>`;
}

// paso 4: lo mismo sin texto, que ahora se entiende
function LastListen({ ep, onPlay, rate, onDone, saving, extra }) {
  const pl = usePlayer();
  const src = ep.audio.full;
  const playing = pl.playing && pl.src === src;
  const [ended, setEnded] = useState(false);
  const toggle = async () => {
    if (playing) return stopAudio();
    onPlay();
    await play(src, { rate });
    setEnded(true);
  };
  useEffect(() => { toggle(); }, []);
  const p = pl.src === src ? pl.t / ep.audio.dur : (ended ? 1 : 0);
  return html`<div class="hero-listen tall">
    <button class=${'bigplay' + (playing ? ' playing' : '')} onClick=${toggle} aria-label=${playing ? 'Pausa' : 'Escuchar'}>
      <${Icon} name=${playing ? 'pause' : 'play'} fill /></button>
    <${Wave} p=${p} />
    <button class="btn tint block" disabled=${saving} onClick=${onDone}>${extra ? 'Hecho' : 'A hablar'}</button>
  </div>`;
}

export function Listen({ id, extra }) {
  const [ep, setEp] = useState(null);
  const [step, setStep] = useState(0);
  const [plays, setPlays] = useState(0);
  const [answers, setAnswers] = useState({});
  const [taps, setTaps] = useState({});
  const [rate, setRate] = useState(1);
  const [saving, setSaving] = useState(false);
  const t0 = useRef(Date.now());
  useWakeLock(true);
  useEffect(() => { loadJSON(`episodes/${id}.json`).then(setEp); return () => stopAudio(); }, []);
  if (!ep) return html`<${Loading} />`;
  const n = ep.questions.length;
  const score = ep.questions.filter((q, i) => answers[i] === q.answer).length;
  const words = ep.lines.reduce((a, l) => a + (l.no.match(WORD) || []).length, 0);
  async function done() {
    setSaving(true);
    stopAudio();
    const cards = Object.values(taps).map((g) => ({
      card: `w:${g.lemma}`, kind: 'word', relapse: true,
      payload: { w: g.w, lemma: g.lemma, es: g.es, pos: g.pos, no: ep.lines[g.line].no, line_es: ep.lines[g.line].es, audio: ep.lines[g.line].audio } }));
    if (!extra) {
      for (const i of ep.phrases) {
        const l = ep.lines[i];
        cards.push({ card: `p:${ep.id}:${i}`, kind: 'phrase', payload: { no: l.no, es: l.es, audio: l.audio } });
      }
    }
    await saveAttempt({ kind: 'listen', mode: extra ? 'extra' : 'main', ref: ep.id, score, max: n, srs: cards,
      detail: { answers, plays, taps: Object.keys(taps), tap_rate: +(Object.keys(taps).length / Math.max(1, words)).toFixed(3),
        secs: Math.round((Date.now() - t0.current) / 1000), heard_s: Math.round((plays * ep.audio.dur) / rate), level: ep.level, rate } });
    go(extra ? 'episodios' : `conversa/${ep.id}`);
  }
  const titles = ['Escucha sin texto', 'Qué has entendido', 'Con el texto', 'Sin texto, otra vez'];
  return html`<div class="exam" data-c="listen">
    <${Bar} title=${`${ep.n} · ${ep.title_no}`} sub=${titles[step]} step=${step} n=${4} />
    <div class="exam-body"><div class="inner">
      ${step === 0 && html`<${FirstListen} ep=${ep} plays=${plays} onPlay=${() => setPlays(plays + 1)} rate=${rate} setRate=${setRate}
        onNext=${() => { stopAudio(); setStep(1); }} />`}
      ${step === 1 && html`<${Questions} ep=${ep} answers=${answers} setAnswers=${setAnswers} onPlay=${() => setPlays(plays + 1)} rate=${rate}
        onNext=${() => { stopAudio(); setStep(2); }} />`}
      ${step === 2 && html`<${Text} ep=${ep} taps=${taps} setTaps=${setTaps} rate=${rate} onDone=${() => { stopAudio(); setStep(3); }} />`}
      ${step === 3 && html`<${LastListen} ep=${ep} onPlay=${() => setPlays((x) => x + 1)} rate=${rate} onDone=${done} saving=${saving} extra=${extra} />`}
    </div></div>
  </div>`;
}
