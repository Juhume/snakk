// Contesta: notas de voz con un personaje. Hay algo que conseguir (arriba), se contesta de oído, y lo que no salió vuelve
// a decirse al final con el sándwich (modelo, tu toma, modelo).
// Antes, sus frases: oídas y dichas, y luego de memoria desde el español. Durante, a mano encima del micro, y «No sé» da
// una respuesta sin tener que fallar antes (con solo la nota de Siri y el micro, no se sabía por dónde empezar).
import { html, useState, useEffect, useRef, api, Icon, Loading, play, stopAudio, usePlayer, useRecorder, upload,
  waitRec, store, go, toast, useWakeLock, hashStr } from '../lib.js';

const MAX_S = 40;
const needsPrep = (d) => d.status === 'open' && d.prep && !d.prep.done && d.prep.items.length > 0 && !d.turns.some((t) => t.role === 'me');

function Bars({ seed, n = 26, p = 0 }) {
  let x = seed || 5;
  return html`<span class="ct-bars">${Array.from({ length: n }, (_, i) => {
    x = (x * 1103515245 + 12345) % 2147483648;
    return html`<i class=${i / n < p ? 'on' : ''} style=${`height:${6 + (x % 19)}px`}></i>`;
  })}</span>`;
}

function Note({ src, secs, seed }) {
  const pl = usePlayer();
  const on = pl.src === src;
  const playing = on && pl.playing;
  const [dur, setDur] = useState(secs || 0);
  useEffect(() => { if (on && pl.t > dur) setDur(pl.t); }, [pl.t]);
  const p = on && dur ? pl.t / dur : 0;
  return html`<div class="ct-vn">
    <button class="ct-p" aria-label=${playing ? 'Pausa' : 'Escuchar'} onClick=${() => (playing ? stopAudio() : play(src))}><${Icon} name=${playing ? 'pause' : 'play'} fill /></button>
    <${Bars} seed=${seed} p=${p} />
  </div>`;
}

// lo que dice el personaje: se oye; el noruego está velado, y la traducción, velada otra vez
function Them({ t, last }) {
  const [lvl, setLvl] = useState(0);
  return html`<div class="ct-bub ct-them">
    <${Note} src=${t.audio} seed=${hashStr(t.no)} />
    ${last && html`<div class="ct-ctl"><button onClick=${() => play(t.audio)}>igjen</button><button onClick=${() => play(t.audio, { rate: 0.75 })}>sakte</button></div>`}
    <div class=${'ct-tx' + (lvl ? '' : ' veil')} onClick=${() => setLvl(1)}>${t.no}</div>
    ${lvl > 0 && html`<div class=${'ct-es' + (lvl > 1 ? '' : ' veil')} onClick=${() => setLvl(2)}>${t.es}</div>`}
    ${t.meta?.frame && html`<div class="ct-frame">${t.meta.frame}</div>`}
  </div>`;
}

function Me({ t }) {
  return html`<div class="ct-bub ct-me">
    <${Note} src=${`api/rec/${t.rec}/audio`} seed=${hashStr(t.rec)} />
    <div class="ct-tx">${t.transcript}</div>
  </div>`;
}

// lo mismo oído dos veces: tú y así
function Better({ t }) {
  return html`<div class="ct-note">
    <div class="ct-better">${t.no}</div>
    ${t.meta.why_es && html`<div class="ct-why">${t.meta.why_es}</div>`}
    <div class="ct-ab">
      <button onClick=${() => play(`api/rec/${t.rec}/audio`)}><${Icon} name="play" fill /> tú</button>
      <button onClick=${() => play(t.audio)}><${Icon} name="play" fill /> así</button>
    </div>
  </div>`;
}

function NoteTurn({ t, retry }) {
  const k = t.meta.kind;
  if (k === 'better') return html`<${Better} t=${t} />`;
  if (k === 'how') return html`<div class="ct-note"><div class="ct-why">«${t.es}»</div>
    <div class="ct-better">${t.no}</div>
    <div class="ct-ab"><button onClick=${() => play(t.audio)}><${Icon} name="play" fill /> así</button></div></div>`;
  if (k === 'nose') return html`<div class="ct-note ct-nose"><div class="ct-why">${t.es}</div>
    <div class="ct-better">${t.no}</div>
    <div class="ct-ab"><button onClick=${() => play(t.audio)}><${Icon} name="play" fill /> así</button></div></div>`;
  if (k === 'echo') return html`<div class="ct-note ct-warn">Esa es mi pregunta. ¿Qué quieres tú?</div>`;
  if (k === 'hint') return html`<div class="ct-note ct-warn">${t.meta.hint_es}</div>`;
  if (k === 'silent') return html`<div class="ct-note ct-warn">No te he oído</div>`;
  if (k === 'control') return html`<div class="ct-said">${t.meta.said}</div>`;
  return null;
}

function Waiting({ name }) {
  return html`<div class="ct-wait"><span class="ct-dots"><i></i><i></i><i></i></span> ${name} está grabando</div>`;
}

function HowSheet({ onClose, onSend }) {
  const [v, setV] = useState('');
  const ref = useRef(null);
  useEffect(() => { ref.current && ref.current.focus(); }, []);
  return html`<div class="qsheet" onClick=${onClose}><div class="panel stack" onClick=${(e) => e.stopPropagation()}>
    <input ref=${ref} class="answer" placeholder="¿Cómo se dice…?" value=${v} onInput=${(e) => setV(e.target.value)}
      onKeyDown=${(e) => e.key === 'Enter' && v.trim() && onSend(v.trim())} />
    <button class="btn block tint" data-c="speak" disabled=${!v.trim()} onClick=${() => onSend(v.trim())}>Dímelo</button>
  </div></div>`;
}

// una de sus frases: primero se oye y se dice; de memoria, solo se ve el español y luego se oye cómo era
function Phrase({ p, memory, d, rec, onNext, last }) {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [first, setFirst] = useState(null);   // de memoria cuenta la primera toma que se oyó: es la que recupera
  const on = rec.state === 'rec';
  useEffect(() => { if (!memory && p.audio) play(p.audio); return () => stopAudio(); }, []);
  const toggle = async () => {
    if (!on) { stopAudio(); await rec.start(); return; }
    const r = await rec.stop();
    if (!r || r.secs < 0.5) return toast('Muy corto');
    setBusy(true);
    try {
      const { id } = await upload(r.blob, { kind: 'prep', ref: d.id, idx: p.i, session: d.id });
      const out = await waitRec(id);
      if (out.status !== 'done') toast('No he podido oírlo. Otra vez.', 4000);
      else {
        const x = { ...(out.result || {}), rec: id };
        setRes(x);
        if (!x.silent && first === null) setFirst(x.score ?? 0);
        if (!x.silent && memory && p.audio) play(p.audio);
      }
    } catch (e) { toast('No se pudo subir: ' + e.message, 4000); }
    setBusy(false);
  };
  const shown = res && !res.silent;
  return html`<div class="pp-card">
    <div class=${'pp-ctx ' + p.k}>${p.k === 'answer' ? html`<span class=${'ct-av ct-av-' + d.who}>${d.name[0]}</span>` : html`<i></i>`}<span>${p.ctx}</span></div>
    ${memory && html`<div class="pp-es">${p.es}</div>`}
    <div class="pp-no">
      ${shown ? html`<div class="heard">${(res.words || []).map((w) => html`<span class=${w.s}>${w.w}</span>`)}</div>
        ${memory && (res.score ?? 0) < 1 && html`<div class="ig-model">${p.no}</div>`}`
        : memory ? html`<div class="pp-blank"></div>` : html`<div class="target">${p.no}</div>`}
      ${!memory && html`<div class="small muted">${p.es}</div>`}
      ${res?.silent && html`<div class="ct-warn">No te he oído</div>`}
    </div>
    ${shown ? html`<div class="ct-ab">
      <button onClick=${() => play(`api/rec/${res.rec}/audio`)}><${Icon} name="play" fill /> tú</button>
      <button onClick=${() => play(p.audio)}><${Icon} name="play" fill /> así</button></div>`
      : !memory && p.audio ? html`<div class="ct-ab"><button onClick=${() => play(p.audio)}><${Icon} name="play" fill /> así</button></div>` : ''}
    <div class="ig-dock">${busy ? html`<div class="spinner"></div>`
      : html`<button class=${'recbtn' + (on ? ' on' : '')} aria-label=${on ? 'Parar' : 'Grabar'} onClick=${toggle}><${Icon} name=${on ? 'stop' : 'mic'} /></button>`}</div>
    ${shown && !on && !busy ? html`<button class="btn block tint" data-c="speak" onClick=${() => onNext(first)}>${last ? 'A hablar' : 'Siguiente'}</button>` : ''}
  </div>`;
}

// antes de hablar: cada frase dicha una vez oyéndola, y luego todas de memoria
function Prep({ d, rec, onDone }) {
  const items = d.prep.items;
  const steps = [...items.map((p) => ({ p, memory: false })), ...items.map((p) => ({ p, memory: true }))];
  const [k, setK] = useState(0);
  const scores = useRef(items.map(() => null));
  const next = async (first) => {
    const s = steps[k];
    if (s.memory) scores.current[s.p.i] = first;
    stopAudio();
    if (k + 1 < steps.length) return setK(k + 1);
    await api.post(`dialog/${d.id}/prep`, { scores: scores.current }).catch(() => {});
    onDone();
  };
  return html`<div class="pp">
    <div class="pp-dots">${steps.map((s, i) => html`<i class=${[i === k ? 'on' : i < k ? 'ok' : '', i === items.length ? 'split' : ''].join(' ')}></i>`)}</div>
    <${Phrase} key=${k} p=${steps[k].p} memory=${steps[k].memory} d=${d} rec=${rec} onNext=${next} last=${k + 1 === steps.length} />
  </div>`;
}

// sus frases, a mano: las que ya dijo de memoria, veladas (un toque las enseña); recogidas cuando ya no las necesita
function Deck({ deck, peek }) {
  const [open, setOpen] = useState(!deck.collapsed);
  const [seen, setSeen] = useState({});
  if (!deck.items.length) return null;
  if (!open) {
    return html`<div class="ct-deck"><button class="ct-chip more" onClick=${() => { peek(-1); setOpen(true); }}><${Icon} name="eye" /> frases</button></div>`;
  }
  return html`<div class="ct-deck">${deck.items.map((p) => {
    const veil = p.veil && !seen[p.i];
    return html`<button class=${'ct-chip' + (veil ? ' hid' : '')} key=${p.i}
      onClick=${() => { peek(p.i); setSeen({ ...seen, [p.i]: true }); if (p.audio) play(p.audio); }}>
      ${veil ? html`<span class="es"><${Icon} name="eye" /> ${p.es}</span>` : html`<span class="no">${p.no}</span><span class="es">${p.es}</span>`}
    </button>`;
  })}</div>`;
}

// al terminar: volver a decir lo que no salió
function Redo({ d, rec, onDone }) {
  const [i, setI] = useState(0);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [scores, setScores] = useState([]);
  const it = d.redo[i];
  const turn = useRef(0);   // parar el audio hace avanzar la cadena: sin esto, al pulsar grabar sonaría su toma
  const hush = () => { turn.current += 1; stopAudio(); };
  const sandwich = async () => {
    const me = ++turn.current;
    for (const src of [it.audio, it.take, it.audio]) {
      if (me !== turn.current) return;
      await play(src);
    }
  };
  useEffect(() => { sandwich(); return hush; }, [i]);
  const on = rec.state === 'rec';
  const toggle = async () => {
    if (!on) { hush(); await rec.start(); return; }
    const r = await rec.stop();
    if (!r || r.secs < 0.7) return toast('Muy corto');
    setBusy(true);
    try {
      const { id } = await upload(r.blob, { kind: 'redo', ref: d.id, idx: it.intent, session: d.id });
      const out = await waitRec(id);
      if (out.status !== 'done') toast('No he podido oírlo. Otra vez.', 4000);
      else {
        setRes(out.result || {});
        setScores([...scores, { intent: it.intent, score: out.result?.score ?? null, silent: !!out.result?.silent }]);
      }
    } catch (e) { toast('No se pudo subir: ' + e.message, 4000); }
    setBusy(false);
  };
  const next = () => { setRes(null); hush(); if (i + 1 < d.redo.length) setI(i + 1); else onDone(scores); };
  return html`<div class="ct-redo">
    <div class="dots3">${d.redo.map((_, k) => html`<i class=${k === i ? 'on' : k < i ? 'ok' : ''}></i>`)}</div>
    ${res?.words?.length ? html`<div class="heard">${res.words.map((w) => html`<span class=${w.s}>${w.w}</span>`)}</div>`
      : html`<div class="target">${it.no}</div>`}
    ${res?.silent && html`<div class="small" style="text-align:center;color:var(--bad)">No te he oído</div>`}
    <div class="ct-ab"><button onClick=${sandwich}><${Icon} name="replay" /> otra vez</button></div>
    ${busy ? html`<div style="display:grid;place-items:center;padding:14px 0"><div class="spinner"></div></div>` : html`
      <button class=${'recbtn' + (on ? ' on' : '')} aria-label=${on ? 'Parar' : 'Grabar'} onClick=${toggle}><${Icon} name=${on ? 'stop' : 'mic'} /></button>`}
    ${res && !busy && !on && html`<button class="btn block tint" data-c="speak" onClick=${next}>${i + 1 < d.redo.length ? 'Siguiente' : 'Hecho'}</button>`}
  </div>`;
}

export function Chat({ id }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const [jid, setJid] = useState(() => store.get(`chat:${id}`));
  const [howOpen, setHowOpen] = useState(false);
  const [left, setLeft] = useState(MAX_S);
  const rec = useRecorder();
  const end = useRef(null);
  const timer = useRef(null);
  const lastPlayed = useRef(store.get(`chat-heard:${id}`) || 0);
  const peeked = useRef(new Set());   // sus frases que ha mirado desde su última nota
  useWakeLock(true);

  const load = async () => {
    try {
      const out = await api.get('dialog/' + id);
      if (out.preparing) { setJid(out.job); return null; }
      setD(out);
      if (out.job) setJid(out.job.id);
      const them = out.turns.filter((t) => t.role === 'them').pop();
      const lastTurn = out.turns[out.turns.length - 1];
      if (them && !out.job && !needsPrep(out)) {   // con sus frases por preparar, la nota suena al acabarlas
        // «igjen», «sakte»: la misma nota otra vez, a esa velocidad
        const ctl = lastTurn.meta?.kind === 'control' && lastTurn.id > lastPlayed.current ? lastTurn : null;
        if (ctl || them.id > lastPlayed.current) {
          lastPlayed.current = lastTurn.id;
          play(them.audio, { rate: ctl ? ctl.meta.rate : 1 }).then((ok) => { if (ok) store.set(`chat-heard:${id}`, lastTurn.id); });   // si no llegó a sonar, sigue pendiente
        }
      }
      return out;
    } catch (e) { setErr(e.message); return null; }
  };
  useEffect(() => { load(); api.post('warm').catch(() => {}); return () => { stopAudio(); clearInterval(timer.current); }; }, []);
  useEffect(() => {
    if (!jid) return undefined;
    let dead = false;
    const tick = async () => {
      try {
        const j = await api.get('jobs/' + jid);
        if (dead) return;
        if (j.status === 'done' || j.status === 'error') {
          store.del(`chat:${id}`);
          setJid(null);
          if (j.status === 'error') toast('No ha podido contestar: ' + (j.error || '').slice(0, 80), 5000);
          load();
          return;
        }
        setTimeout(tick, 1200);
      } catch { if (!dead) setTimeout(tick, 3000); }
    };
    tick();
    return () => { dead = true; };
  }, [jid]);
  useEffect(() => { end.current && end.current.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [d?.turns?.length, jid, d?.status]);

  if (err) return html`<div class="exam" data-c="speak"><div class="exam-bar"><a class="iconbtn" href="#/" aria-label="Salir"><${Icon} name="back" /></a></div>
    <div class="exam-body"><div class="inner"><div class="card">${err}</div></div></div></div>`;
  if (!d) return html`<div class="exam" data-c="speak"><div class="exam-body"><div class="inner">
    ${jid ? html`<${Waiting} name="" />` : html`<${Loading} />`}</div></div></div>`;

  const on = rec.state === 'rec';
  const stopRec = async () => {
    clearInterval(timer.current);
    const r = await rec.stop();
    if (!r) return;
    if (r.secs < 0.7) return toast('Muy corto');
    try {
      const { id: rid } = await upload(r.blob, { kind: 'dialog', ref: d.ep, session: d.id });
      const { job } = await api.post(`dialog/${d.id}/say`, { rec: rid, peeked: [...peeked.current] });
      peeked.current.clear();
      store.set(`chat:${id}`, job);
      setJid(job);
    } catch (e) { toast('No se pudo subir: ' + e.message, 4000); }
  };
  const startRec = async () => {
    stopAudio();
    if (!(await rec.start())) return;
    const t0 = Date.now();
    setLeft(MAX_S);
    timer.current = setInterval(() => {
      const l = MAX_S - (Date.now() - t0) / 1000;
      setLeft(l);
      if (l <= 0) stopRec();
    }, 200);
  };
  const askHow = async (es) => {
    setHowOpen(false);
    const { job } = await api.post(`dialog/${d.id}/how`, { es });
    store.set(`chat:${id}`, job);
    setJid(job);
  };
  const askNose = async () => {
    try {
      const out = await api.post(`dialog/${d.id}/nose`, {});
      setD(out);
      const n = out.turns.filter((t) => t.meta?.kind === 'nose').pop();
      if (n?.audio) play(n.audio);
    } catch (e) { toast(e.message, 4000); }
  };
  const finish = async (scores) => {
    await api.post(`dialog/${d.id}/finish`, { redo: scores }).catch(() => {});
    go('');
  };
  const talking = d.status === 'open';
  const lastThem = d.turns.filter((t) => t.role === 'them').pop()?.id;
  const prep = needsPrep(d);
  const skipPrep = async () => { stopAudio(); await api.post(`dialog/${d.id}/prep`, { skip: true }).catch(() => {}); load(); };
  return html`<div class="exam ct" data-c="speak">
    <div class="exam-bar">
      <a class="iconbtn" href="#/" aria-label="Salir" onClick=${() => stopAudio()}><${Icon} name="back" /></a>
      <span class=${'ct-av ct-av-' + d.who}>${d.name[0]}</span>
      <div class="ttl"><b>${d.name}</b><span>${d.place}</span></div>
      ${prep && html`<button class="pp-skip" onClick=${skipPrep}>Saltar</button>`}
    </div>
    <div class="ct-goals">${d.goals.map((g) => html`<span class=${g.done ? 'done' : ''}><i></i>${g.es}</span>`)}</div>
    ${prep ? html`<div class="exam-body"><div class="inner"><${Prep} d=${d} rec=${rec} onDone=${load} /></div></div>` : html`<div class="exam-body ct-thread">
      <div class="inner">
        ${d.turns.filter((t, i) => t.meta?.kind !== 'silent' || i === d.turns.length - 1).map((t) => (t.role === 'them' ? html`<${Them} key=${t.id} t=${t} last=${talking && t.id === lastThem} />`
          : t.role === 'me' ? html`<${Me} key=${t.id} t=${t} />` : html`<${NoteTurn} key=${t.id} t=${t} />`))}
        ${jid && html`<${Waiting} name=${d.name} />`}
        <div ref=${end}></div>
      </div>
    </div>`}
    ${d.status === 'redo' && html`<${Redo} d=${d} rec=${rec} onDone=${finish} />`}
    ${talking && !prep && html`<${Deck} deck=${d.deck} peek=${(i) => peeked.current.add(i)} />`}
    ${talking && !prep && html`<div class="ct-dock">
      ${on ? html`<span></span>` : html`<button class="ct-pill ct-dunno" disabled=${!d.nose || !!jid} onClick=${askNose}>No sé</button>`}
      <button class=${'recbtn' + (on ? ' on' : '')} disabled=${!!jid} aria-label=${on ? 'Parar' : 'Grabar'} onClick=${on ? stopRec : startRec}><${Icon} name=${on ? 'stop' : 'mic'} /></button>
      ${on ? html`<span class="ct-left num">${Math.ceil(left)}</span>`
        : html`<button class="ct-pill ct-how" disabled=${!!jid} onClick=${() => setHowOpen(true)}>¿Cómo se dice?</button>`}
    </div>`}
    ${d.status === 'done' && html`<div class="ct-dock"><button class="btn block tint" data-c="speak" onClick=${() => go('')}>Hecho</button></div>`}
    ${howOpen && html`<${HowSheet} onClose=${() => setHowOpen(false)} onSend=${askHow} />`}
  </div>`;
}
