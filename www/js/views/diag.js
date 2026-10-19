// Punto de partida (y de control cada mes): ¿conoces estas palabras? → cuatro audios → preséntate.
import { html, useState, useEffect, loadJSON, api, Icon, Loading, play, stopAudio, usePlayer, useRecorder, upload,
  saveAttempt, store, go, toast, useWakeLock } from '../lib.js';
import { useJob, JobWait } from './speak.js';

function Words({ dg, onDone }) {
  const [i, setI] = useState(0);
  const [yes, setYes] = useState({});
  const w = dg.words[i];
  const answer = (v) => {
    const y = { ...yes, [i]: v };
    setYes(y);
    if (i + 1 < dg.words.length) setI(i + 1); else onDone(y);
  };
  return html`<div class="stack">
    <div class="dots3" style="flex-wrap:wrap">${dg.words.map((_, k) => html`<i style="width:6px;height:6px" class=${k < i ? 'ok' : k === i ? 'on' : ''}></i>`)}</div>
    <div class="bigword">${w.w}</div>
    <div class="yn"><button onClick=${() => answer(false)}>No la sé</button><button onClick=${() => answer(true)}>Sé qué es</button></div>
  </div>`;
}

function Clips({ dg, onDone }) {
  const [i, setI] = useState(0);
  const [ans, setAns] = useState([]);
  const [plays, setPlays] = useState(0);
  const pl = usePlayer();
  const c = dg.listening[i];
  const on = pl.playing && pl.src === c.audio;
  useEffect(() => { setPlays(0); }, [i]);
  const pick = (k) => {
    stopAudio();
    const a = [...ans, k];
    setAns(a);
    if (i + 1 < dg.listening.length) setI(i + 1); else onDone(a);
  };
  return html`<div class="stack">
    <div class="dots3">${dg.listening.map((_, k) => html`<i class=${k < i ? 'ok' : k === i ? 'on' : ''}></i>`)}</div>
    <div class="hero-listen" data-c="listen">
      <button class=${'bigplay' + (on ? ' playing' : '')} disabled=${plays >= 2 && !on}
        onClick=${() => { if (on) return stopAudio(); setPlays(plays + 1); play(c.audio); }}><${Icon} name=${on ? 'pause' : 'play'} fill /></button>
      <div class="small faint">${plays >= 2 ? 'ya no se puede repetir' : plays === 1 ? 'puedes oírlo una vez más' : ''}</div>
    </div>
    ${plays > 0 && html`<div class="card"><div style="font-weight:600">${c.q_es}</div>
      <div class="opts">${c.options_es.map((o, k) => html`<button class="opt" onClick=${() => pick(k)}><span class="k">${'ABC'[k]}</span><span>${o}</span></button>`)}
        <button class="opt" onClick=${() => pick(null)}><span class="k">?</span><span class="muted">No lo he entendido</span></button></div></div>`}
  </div>`;
}

function Intro({ dg, onDone }) {
  const rec = useRecorder();
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useState(dg.speaking.limit);
  const on = rec.state === 'rec';
  useEffect(() => { play(dg.speaking.q_audio); api.post('warm').catch(() => {}); }, []);
  useEffect(() => {
    if (!on) return undefined;
    const t0 = Date.now();
    const t = setInterval(() => {
      const l = dg.speaking.limit - (Date.now() - t0) / 1000;
      setLeft(l);
      if (l <= 0) finish();
    }, 250);
    return () => clearInterval(t);
  }, [on]);
  async function finish() {
    const r = await rec.stop();
    if (!r) return;
    setBusy(true);
    try {
      const { id } = await upload(r.blob, { kind: 'diag', ref: dg.id, session: dg.id });
      const { job } = await api.post('speak', { kind: 'diag', ref: dg.id, rec: id });
      onDone(job);
    } catch (e) { toast('No se pudo subir: ' + e.message, 4000); setBusy(false); }
  }
  return html`<div class="stack" data-c="speak">
    <div class="card stack"><div class="question" style="margin:0">${dg.speaking.q_no}</div>
      <div class="small muted">${dg.speaking.q_es}</div><div class="small faint">Lo que sepas, aunque sea poco: nombre, de dónde eres, dónde vives.</div></div>
    ${busy ? html`<${JobWait} />` : html`<div class="stack" style="text-align:center">
      <button class=${'recbtn' + (on ? ' on' : '')} onClick=${() => (on ? finish() : (stopAudio(), rec.start()))}><${Icon} name=${on ? 'stop' : 'mic'} /></button>
      <div class="small faint num">${on ? `${Math.ceil(left)} s` : ''}</div></div>`}
  </div>`;
}

function Result({ dg, res, job, again }) {
  const r = job?.result;
  return html`<div class="stack">
    <h1>Tu punto de partida</h1>
    <div class="tiles">
      <div class="tile" data-c="diag"><div class="v">~${res.vocab.toLocaleString('es-ES')}</div><div class="l">palabras que conoces</div></div>
      <div class="tile" data-c="listen"><div class="v">${res.listening.right}<small> / ${res.listening.n}</small></div><div class="l">audios entendidos</div>
        <div class="from">${res.listening.by_level.map((x) => (x.ok ? '✓' : '·') + ' ' + x.level).join('  ')}</div></div>
      <div class="tile" data-c="speak"><div class="v">${r ? (r._silent ? '—' : r.cefr) : '…'}</div><div class="l">al hablar</div></div>
    </div>
    ${!r && html`<${JobWait} job=${job} />`}
    ${r?._silent && html`<div class="card stack" data-c="speak"><b>No se oyó nada.</b>
      <button class="btn tint" onClick=${again}><${Icon} name="mic" /> Grabar otra vez</button></div>`}
    ${r && !r._silent && html`<div class="card stack" data-c="speak"><div class="caps">mejor así</div>
      <div class="better"><div class="t">${r.better_no}</div>${r.better_audio && html`<button class="mini" onClick=${() => play(r.better_audio)}><${Icon} name="play" fill /></button>`}</div>
      <div class="small muted">${r.better_es}</div>
      ${r.next_es && html`<div class="focus"><b>Mañana</b><span>${r.next_es}</span></div>`}</div>`}
    <button class="btn tint block" onClick=${() => go('')}>Hecho</button>
  </div>`;
}

export function Diag({ id }) {
  const [dg, setDg] = useState(null);
  const key = `diag:${id}`;
  const [saved, setSaved] = useState(() => store.get(key) || {});
  const [job, , startJob] = useJob(key + ':job');
  useWakeLock(true);
  useEffect(() => { loadJSON(`diag/${id}.json`).then(setDg); return () => stopAudio(); }, []);
  const upd = (x) => { const s = { ...saved, ...x }; setSaved(s); store.set(key, s); return s; };
  if (!dg) return html`<${Loading} />`;
  const step = saved.res ? 3 : saved.listening ? 2 : saved.words ? 1 : 0;
  const finish = async (jid) => {
    startJob(jid);
    const r = await saveAttempt({ kind: 'diag', ref: dg.id, job: jid, answers: { words: saved.words, listening: saved.listening } });
    upd({ res: r?.detail || { vocab: 0, listening: { right: 0, n: 4, by_level: [] } } });
  };
  const subs = ['¿Las conoces?', 'Escucha', 'Preséntate', 'Resultado'];
  return html`<div class="exam" data-c="diag">
    <div class="exam-bar">
      <a class="iconbtn" href="#/" aria-label="Salir" onClick=${() => stopAudio()}><${Icon} name="close" /></a>
      <div class="ttl"><b>${dg.n === 1 ? 'Punto de partida' : 'Punto de control'}</b><span>${subs[step]}</span></div>
    </div>
    <div class="exam-progress"><i style=${`width:${(100 * (step + 1)) / 4}%`}></i></div>
    <div class="exam-body"><div class="inner">
      ${step === 0 && html`<${Words} dg=${dg} onDone=${(w) => upd({ words: w })} />`}
      ${step === 1 && html`<${Clips} dg=${dg} onDone=${(a) => upd({ listening: a })} />`}
      ${step === 2 && html`<${Intro} dg=${dg} onDone=${finish} />`}
      ${step === 3 && html`<${Result} dg=${dg} res=${saved.res} job=${job} again=${() => upd({ res: null })} />`}
    </div></div>
  </div>`;
}
