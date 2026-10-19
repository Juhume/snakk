// Habla: primero contesta una pregunta sobre tu vida, de oído (el servidor te transcribe y Claude te devuelve cómo lo
// diría un noruego) y luego repite tres frases del episodio (verde se te entiende, ámbar casi, rojo no). Antes iba al
// revés y, tras tres «repite», se acababa repitiendo también la pregunta.
import { html, useState, useEffect, useRef, loadJSON, api, Icon, Loading, Spinner, play, stopAudio, usePlayer,
  useRecorder, upload, waitRec, saveAttempt, store, go, toast, useWakeLock } from '../lib.js';

const SHADOW_MAX = 9;    // s por frase
const ANSWER_MAX = 60;   // s para contestar

function Vu({ level }) {
  return html`<div class="vu" style="justify-content:center">${Array.from({ length: 16 }, (_, i) => {
    const h = 4 + Math.max(0, level * 30 - Math.abs(i - 7.5) * 2.2) * (0.6 + ((i * 37) % 10) / 25);
    return html`<i style=${`height:${Math.min(30, h)}px`}></i>`;
  })}</div>`;
}

// grabar con tope: toca para empezar y para terminar
function RecButton({ rec, max, onBlob, disabled }) {
  const [left, setLeft] = useState(max);
  const t = useRef(null);
  const on = rec.state === 'rec';
  const stop = async () => {
    clearInterval(t.current);
    const r = await rec.stop();
    if (r) onBlob(r);
  };
  const start = async () => {
    stopAudio();
    if (!(await rec.start())) return;
    const t0 = Date.now();
    setLeft(max);
    t.current = setInterval(() => {
      const l = max - (Date.now() - t0) / 1000;
      setLeft(l);
      if (l <= 0) stop();
    }, 200);
  };
  useEffect(() => () => clearInterval(t.current), []);
  return html`<div class="stack" style="text-align:center">
    <button class=${'recbtn' + (on ? ' on' : '')} disabled=${disabled} onClick=${on ? stop : start} aria-label=${on ? 'Parar' : 'Grabar'}>
      <${Icon} name=${on ? 'stop' : 'mic'} /></button>
    ${on ? html`<div><${Vu} level=${rec.level} /><div class="small faint num">${Math.ceil(left)} s</div></div>` : html`<div style="height:46px"></div>`}
  </div>`;
}

function PlayBtn({ src, big }) {
  const pl = usePlayer();
  const on = pl.playing && pl.src === src;
  return html`<button class=${big ? 'bigplay' + (on ? ' playing' : '') : 'mini'} onClick=${() => (on ? stopAudio() : play(src))} aria-label="Escuchar">
    <${Icon} name=${on ? 'pause' : 'play'} fill /></button>`;
}

function Shadow({ ep, k, idx, rec, onResult, result, onNext, last }) {
  const line = ep.lines[idx];
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!result) play(line.audio); }, [idx]);
  const got = async ({ blob, secs }) => {
    if (secs < 0.7) return toast('Muy corto: graba un poco más');
    setBusy(true);
    try {
      const { id } = await upload(blob, { kind: 'shadow', ref: ep.id, idx, session: ep.id });
      const r = await waitRec(id);
      onResult(r.result || { words: [], score: 0, error: r.status !== 'done' });
    } catch (e) { toast('No se pudo subir: ' + e.message, 4000); }
    setBusy(false);
  };
  return html`<div class="stack">
    <div class="dots3">${[0, 1, 2].map((i) => html`<i class=${i === k ? 'on' : ''}></i>`)}</div>
    <div style="text-align:center;padding-top:8px"><${PlayBtn} src=${line.audio} big /></div>
    ${result?.words?.length ? html`<div class="heard">${result.words.map((w) => html`<span class=${w.s}>${w.w}</span>`)}</div>`
      : html`<div class="target">${line.no}</div>`}
    ${result && !result.words?.length && html`<div class="small" style="text-align:center;color:var(--bad)">No te he oído</div>`}
    <div class="small muted" style="text-align:center">${line.es}</div>
    ${busy ? html`<div class="waiting" style="justify-content:center;padding:20px 0"><${Spinner} /></div>`
      : html`<${RecButton} rec=${rec} max=${SHADOW_MAX} onBlob=${got} />`}
    ${result && !busy && html`<button class="btn tint block" onClick=${onNext}>${last ? 'Hecho' : 'Siguiente'}</button>`}
  </div>`;
}

function Feedback({ job, ep, again }) {
  const r = job.result;
  return html`<div class="stack">
    ${job.rec?.transcript && html`<div class="card"><div class="caps">has dicho</div><div class="said">«${job.rec.transcript}»</div></div>`}
    ${!r._silent && !r.answered && html`<div class="card stack" data-c="speak">
      <b>${r.echo ? 'Esa es mi pregunta. ¿Qué quieres tú?' : 'Aún no me has contestado.'}</b>
      ${ep && html`<div class="small faint">${ep.speak.hint_es}</div>`}
      <button class="btn tint" onClick=${again}><${Icon} name="mic" /> Contestar otra vez</button></div>`}
    ${r._silent ? html`<div class="card stack"><b>No se oyó nada.</b>
      <button class="btn tint" onClick=${again}><${Icon} name="mic" /> Grabar otra vez</button></div>` : html`<div class="card stack">
      <div class="caps">mejor así</div>
      <div class="better" data-c="speak"><div class="t">${r.better_no}</div>${r.better_audio && html`<${PlayBtn} src=${r.better_audio} />`}</div>
      <div class="small muted">${r.better_es}</div>
      ${(r.corrections || []).map((c) => html`<div class="fb-item bad"><div class="fix"><del>${c.original}</del> → <ins>${c.corrected}</ins></div>
        <div class="explain">${c.why_es}</div></div>`)}
      ${r.pron_es && html`<div class="fb-item"><div class="explain">${r.pron_es}</div></div>`}
      ${r.good_es && html`<div class="fb-item ok"><div class="explain">${r.good_es}</div></div>`}
      ${r.next_es && html`<div class="focus" data-c="speak"><b>Mañana</b><span>${r.next_es}</span></div>`}
    </div>`}
    ${ep && html`<details class="more card"><summary>Una respuesta modelo</summary>
      <div class="better" style="margin-top:10px" data-c="speak"><div class="t">${ep.speak.model_no}</div><${PlayBtn} src=${ep.speak.model_audio} /></div>
      <div class="small muted" style="margin-top:6px">${ep.speak.model_es}</div></details>`}
  </div>`;
}

export function useJob(key) {
  const [job, setJob] = useState(null);
  const [jid, setJid] = useState(() => store.get(key));
  useEffect(() => {
    if (!jid) return undefined;
    let dead = false;
    const tick = async () => {
      try {
        const j = await api.get('jobs/' + jid);
        if (dead) return;
        setJob(j);
        if (j.status !== 'done' && j.status !== 'error') setTimeout(tick, 2000);
      } catch { if (!dead) setTimeout(tick, 4000); }
    };
    tick();
    return () => { dead = true; };
  }, [jid]);
  const start = (id) => { store.set(key, id); setJob(null); setJid(id); };
  const clear = () => { store.del(key); setJob(null); setJid(null); };
  return [job, jid, start, clear];
}

export function JobWait({ job }) {
  const msg = !job || job.status === 'queued' || job.status === 'waiting' ? 'Escuchándote…' : 'Corrigiendo…';
  return html`<div class="card waiting" style="justify-content:center;padding:28px"><${Spinner} /> ${msg}</div>`;
}

function Answer({ ep, rec, onSent }) {
  const [busy, setBusy] = useState(false);
  const [showEs, setShowEs] = useState(false);
  const [showNo, setShowNo] = useState(false);
  useEffect(() => { play(ep.speak.q_audio); }, []);
  const got = async ({ blob, secs }) => {
    if (secs < 1.5) return toast('Muy corto: graba un poco más');
    setBusy(true);
    try {
      const { id } = await upload(blob, { kind: 'speak', ref: ep.id, session: ep.id });
      const { job } = await api.post('speak', { kind: 'speak', ref: ep.id, rec: id });
      onSent(job);
    } catch (e) { toast('No se pudo subir: ' + e.message, 4000); setBusy(false); }
  };
  return html`<div class="stack">
    <div class="card stack" data-c="speak">
      <div class="row"><div class=${'question' + (showNo ? '' : ' veil')} style="flex:1;margin:0" onClick=${() => setShowNo(true)}>${ep.speak.q_no}</div><${PlayBtn} src=${ep.speak.q_audio} /></div>
      <div class=${'small muted' + (showEs ? '' : ' veil')} onClick=${() => setShowEs(true)}>${ep.speak.q_es}</div>
      <div class="small faint">${ep.speak.hint_es}</div>
    </div>
    ${busy ? html`<${JobWait} />` : html`<${RecButton} rec=${rec} max=${ANSWER_MAX} onBlob=${got} />`}
  </div>`;
}

export function Speak({ id, extra }) {
  const [ep, setEp] = useState(null);
  const [step, setStep] = useState(0);   // 0 contesta, 1 corrección, 2-4 repite
  const [results, setResults] = useState({});
  const rec = useRecorder();
  const [job, jid, startJob, clearJob] = useJob(`speak:${id}`);
  useWakeLock(true);
  useEffect(() => { loadJSON(`episodes/${id}.json`).then(setEp); api.post('warm').catch(() => {}); return () => stopAudio(); }, []);
  useEffect(() => { if (jid) setStep(1); }, [jid]);
  if (!ep) return html`<${Loading} />`;
  const sh = ep.shadow;
  const nextShadow = async () => {
    stopAudio();
    if (step < 4) return setStep(step + 1);
    const scores = sh.map((_, k) => results[k]?.score).filter((s) => s != null);   // «no te he oído» no puntúa
    if (scores.length) {
      await saveAttempt({ kind: 'shadow', mode: extra ? 'extra' : 'main', ref: ep.id, score: +(scores.reduce((a, b) => a + b, 0) / scores.length).toFixed(2), max: 1,
        detail: { lines: sh, scores } });
    }
    go('');
  };
  const subs = ['Contesta', 'Cómo lo diría un noruego', 'Repite', 'Repite', 'Repite'];
  return html`<div class="exam" data-c="speak">
    <div class="exam-bar">
      <a class="iconbtn" href="#/" aria-label="Salir" onClick=${() => stopAudio()}><${Icon} name="close" /></a>
      <div class="ttl"><b>${ep.n} · ${ep.title_no}</b><span>${subs[step]}</span></div>
    </div>
    <div class="exam-progress"><i style=${`width:${(100 * (step + 1)) / 5}%`}></i></div>
    <div class="exam-body"><div class="inner">
      ${step === 0 && html`<${Answer} ep=${ep} rec=${rec} onSent=${(j) => { startJob(j); setStep(1); }} />`}
      ${step === 1 && (!job || (job.status !== 'done' && job.status !== 'error')) && html`<${JobWait} job=${job} />`}
      ${step === 1 && job?.status === 'error' && html`<div class="card stack"><b>No se pudo corregir.</b>
        <div class="small muted">${job.error}</div>
        <button class="btn" onClick=${() => api.post(`jobs/${job.id}/retry`).then(() => location.reload())}>Reintentar</button></div>`}
      ${step === 1 && job?.status === 'done' && html`<${Feedback} job=${job} ep=${ep} again=${() => { clearJob(); setStep(0); }} />
        <button class=${'btn block ' + (job.result.answered ? 'tint' : 'soft')} style="margin-top:14px" onClick=${() => setStep(2)}>Seguir</button>`}
      ${step >= 2 && html`<${Shadow} key=${step} ep=${ep} k=${step - 2} idx=${sh[step - 2]} rec=${rec} result=${results[step - 2]}
        onResult=${(r) => setResults({ ...results, [step - 2]: r })} onNext=${nextShadow} last=${step === 4} />`}
    </div></div>
  </div>`;
}
