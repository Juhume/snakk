// Medida sellada: ~14 min cada 12 semanas en lugar de la sesión del día. Sin nota durante la prueba y sin texto: lo
// sellado nunca llega aquí, solo audio. Un toque por frase: el toque que para la grabación lanza la siguiente.
// Reanudable: lo que ya está en el servidor no se repite (server/medida.py manda sobre por dónde se va).
import { html, useState, useEffect, useRef, api, Icon, ICONS, Loading, Spinner, go, toast, stopAudio, useWakeLock, upload, dayName } from '../lib.js';

ICONS.medida = 'M6 11h12v9H6zM8.5 11V7.5a3.5 3.5 0 0 1 7 0V11';
const RETARDO_MS = 2000;      // entre oír y repetir
const GUARDA_MS = 600;        // un toque doble no para la grabación recién abierta
const PICO_MIN = 0.05;        // por debajo, el micro no ha oído nada
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- audio ----------
// Reproductor propio: aquí oír «una vez» es la prueba, y hay que saber si de verdad empezó y si llegó al final.
const player = typeof Audio !== 'undefined' ? new Audio() : null;
if (player) { player.playsInline = true; player.preload = 'auto'; }
const SILENCIO = 'data:audio/wav;base64,UklGRiwAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQgAAACAgICAgICAgA==';
let abierto = false;
// iOS solo deja sonar sin toque a un elemento que ya sonó con uno: se llama dentro del propio toque
function desbloquea() {
  if (abierto || !player) return;
  abierto = true;
  player.src = SILENCIO;
  player.play().catch(() => {});
}
const blobs = new Map();
// la frase se baja antes de sonar: se oye una sola vez y un corte del túnel a media frase la estropearía
function precarga(url) {
  if (!blobs.has(url)) {
    blobs.set(url, fetch(url).then((r) => (r.ok ? r.blob() : Promise.reject(new Error('audio'))))
      .then((b) => URL.createObjectURL(b)).catch(() => { blobs.delete(url); return url; }));
  }
  return blobs.get(url);
}
function oyeUna(src, dur, onStart) {
  return new Promise((resolve) => {
    let started = false;
    const fin = (ended) => {
      clearTimeout(t);
      player.removeEventListener('playing', onPlaying);
      player.removeEventListener('ended', onEnded);
      player.removeEventListener('pause', onPause);
      player.removeEventListener('error', onError);
      resolve({ started, ended });
    };
    const onPlaying = () => { if (!started) { started = true; if (onStart) onStart(); } };
    const onEnded = () => fin(started);
    const onPause = () => { if (!player.ended) fin(false); };   // al acabar llega pause justo antes de ended
    const onError = () => fin(false);
    const t = setTimeout(() => fin(false), ((dur || 10) + 8) * 1000);
    player.addEventListener('playing', onPlaying);
    player.addEventListener('ended', onEnded);
    player.addEventListener('pause', onPause);
    player.addEventListener('error', onError);
    if (player.getAttribute('src') !== src) player.src = src;
    try { player.currentTime = 0; } catch { /* */ }
    player.play().catch(() => fin(false));
  });
}
async function oye(url, dur, onStart) {
  const src = await precarga(url);
  const r = await oyeUna(src, dur, onStart);
  // si el blob no suena (no empezó, así que no se ha oído nada), por la ruta normal
  return !r.started && src !== url ? oyeUna(url, dur, onStart) : r;
}
function calla() { if (player && !player.paused) player.pause(); }

// ---------- micro ----------
function pickMime() {
  const c = ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus'];
  return c.find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || '';
}
// Como useRecorder de lib.js (mismo micro, se suelta al parar para que en iPhone no suene por el auricular), pero
// graba() no vuelve hasta que está grabando de verdad y dice si llegó señal.
function useMic() {
  const r = useRef({});
  const vu = useRef(null);
  function suelta() {
    const x = r.current;
    x.vez = (x.vez || 0) + 1;   // si el micro está abriéndose, en cuanto abra se cierra: no puede quedar abierto mientras suena
    cancelAnimationFrame(x.raf);
    if (x.stream) x.stream.getTracks().forEach((t) => t.stop());
    if (x.ctx) x.ctx.close().catch(() => {});
    x.stream = null; x.ctx = null; x.flow = false; x.mide = false; x.abriendo = null;
  }
  function abre() {
    const x = r.current;
    if (x.stream) return Promise.resolve();
    if (!x.abriendo) x.abriendo = abrir();   // el permiso puede tardar más que los 2 s: nunca dos micros a la vez
    return x.abriendo;
  }
  async function abrir() {
    const x = r.current;
    const vez = x.vez;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } finally {
      if (vez === x.vez) x.abriendo = null;
    }
    if (vez !== x.vez) { stream.getTracks().forEach((t) => t.stop()); return; }
    x.stream = stream;
    x.flow = false;
    try {
      x.ctx = new (window.AudioContext || window.webkitAudioContext)();
      x.ctx.resume().catch(() => {});   // sin await: fuera de un toque, en iOS puede tardar en resolverse
      const an = x.ctx.createAnalyser();
      an.fftSize = 512;
      x.ctx.createMediaStreamSource(x.stream).connect(an);
      const d = new Uint8Array(an.fftSize);
      const loop = () => {
        an.getByteTimeDomainData(d);
        let s = 0;
        let plano = true;
        for (const v of d) { s += ((v - 128) / 128) ** 2; if (v !== 128) plano = false; }
        const l = Math.min(1, Math.sqrt(s / d.length) * 4);
        if (!plano) x.flow = true;
        if (x.mide && l > x.peak) x.peak = l;
        if (vu.current) vu.current.style.setProperty('--lv', l.toFixed(3));
        x.raf = requestAnimationFrame(loop);
      };
      loop();
    } catch { x.ctx = null; }
  }
  async function graba() {
    await abre();
    const x = r.current;
    if (!x.stream) throw new Error('sin micro');
    const t0 = Date.now();
    while (x.ctx && !x.flow && Date.now() - t0 < 800) await sleep(30);   // un micro recién abierto da ceros ~300 ms
    if (!x.stream) throw new Error('sin micro');
    const mime = pickMime();
    x.chunks = [];
    x.rec = new MediaRecorder(x.stream, mime ? { mimeType: mime } : undefined);
    x.rec.ondataavailable = (e) => e.data.size && x.chunks.push(e.data);
    await new Promise((res) => {
      const t = setTimeout(res, 1500);
      x.rec.onstart = () => { clearTimeout(t); res(); };
      x.rec.start(250);
    });
    x.t0 = Date.now();
    x.peak = 0;
    x.mide = true;
  }
  function para() {
    const x = r.current;
    return new Promise((resolve) => {
      if (!x.rec || x.rec.state === 'inactive') { suelta(); return resolve(null); }
      x.rec.onstop = () => {
        const out = { blob: new Blob(x.chunks, { type: x.rec.mimeType || 'audio/mp4' }), secs: (Date.now() - x.t0) / 1000,
          peak: x.ctx && x.ctx.state === 'running' ? x.peak : null };
        suelta();
        resolve(out);
      };
      x.rec.stop();
    });
  }
  function aborta() {
    const x = r.current;
    try { if (x.rec && x.rec.state !== 'inactive') { x.rec.onstop = null; x.rec.stop(); } } catch { /* */ }
    suelta();
  }
  useEffect(() => aborta, []);
  return { vu, abre, graba, para, aborta };
}

// Oír → 2 s → grabar → tocar. Si la pantalla se apaga o llega una llamada, se corta y la frase espera a un toque.
function useCiclo(mic) {
  const [fase, setFase] = useState('idle');   // idle | hear | wait | rec
  const [maxS, setMaxS] = useState(10);
  const gen = useRef(0);
  const st = useRef({});
  const corta = () => { gen.current++; clearTimeout(st.current.timer); st.current = {}; calla(); mic.aborta(); };
  useEffect(() => {
    const f = () => {
      if (document.visibilityState === 'hidden') { corta(); setFase('idle'); }
    };
    document.addEventListener('visibilitychange', f);
    return () => { document.removeEventListener('visibilitychange', f); corta(); };
  }, []);
  async function para(auto = false) {
    const x = st.current;
    if (!x.onFin || (!auto && Date.now() - x.t0 < GUARDA_MS)) return;
    clearTimeout(x.timer);
    st.current = {};
    gen.current++;
    const out = await mic.para();
    setFase('idle');
    x.onFin(out, auto);
  }
  async function lanza({ audio, dur, onOido, max, onFin }) {
    const tok = ++gen.current;
    const vivo = () => tok === gen.current;
    setFase('hear');
    const r = await oye(audio, dur, onOido);
    if (!vivo()) return;
    if (!r.ended) { setFase('idle'); return; }   // no sonó o se cortó: un toque y otra vez
    setFase('wait');
    mic.abre().catch(() => {});                  // ya no suena nada: abrirlo aquí para que los 2 s sean 2 s
    await sleep(RETARDO_MS);
    if (!vivo()) return;
    try { await mic.graba(); } catch (e) {
      if (vivo()) { toast('Sin acceso al micrófono: ' + e.message, 6000); setFase('idle'); }
      return;
    }
    if (!vivo()) { mic.aborta(); return; }
    st.current = { onFin, t0: Date.now(), timer: setTimeout(() => para(true), max * 1000) };
    setMaxS(max);
    setFase('rec');
  }
  return { fase, maxS, lanza, para };
}

// ---------- piezas ----------
function Ring({ ms }) {
  return html`<svg class="md-ring" viewBox="0 0 100 100" aria-hidden="true"><circle class="bg" cx="50" cy="50" r="47" pathLength="100" />
    ${ms && html`<circle key=${ms} class="fg" cx="50" cy="50" r="47" pathLength="100" style=${`animation-duration:${ms}ms`} />`}</svg>`;
}
// El centro de la prueba: siempre en el mismo sitio, y solo es tocable cuando hay algo que tocar.
function Stage({ fase, maxS, vu, onPlay, onStop }) {
  return html`<div class="md-stage" data-fase=${fase}>
    <${Ring} ms=${fase === 'wait' ? RETARDO_MS : fase === 'rec' ? maxS * 1000 : null} />
    ${fase === 'idle' && html`<button class="bigplay" onClick=${onPlay} aria-label="Escuchar"><${Icon} name="play" fill /></button>`}
    ${fase === 'hear' && html`<div class="md-hear" aria-label="Escucha"><${Icon} name="listen" /></div>`}
    ${fase === 'wait' && html`<div class="md-wait" aria-label="Espera"><${Icon} name="mic" /></div>`}
    ${fase === 'rec' && html`<button ref=${vu} class="md-rec" onClick=${onStop} aria-label="Parar"><${Icon} name="stop" fill /></button>`}
  </div>`;
}
function Dots({ n, at }) {
  return html`<div class="dots3 md-dots">${Array.from({ length: n }, (_, i) => html`<i class=${i < at ? 'ok' : i === at ? 'on' : ''}></i>`)}</div>`;
}
function Escuchas({ left, max = 2 }) {
  return html`<div class="plays md-plays" aria-label=${`${left} escuchas`}>${Array.from({ length: max }, (_, i) => html`<i class=${i < left ? '' : 'used'}></i>`)}</div>`;
}
const fechaLarga = (iso) => dayName(new Date(iso + 'T12:00:00'));

// Reintenta para siempre si falla la red (el túnel se corta a diario); si el servidor rechaza el audio, no insiste y la frase
// volverá a salir al final.
function useSubidas() {
  const q = useRef([]);
  const [pend, setPend] = useState(0);
  const run = useRef(false);
  const dead = useRef(false);
  useEffect(() => () => { dead.current = true; }, []);
  async function corre() {
    if (run.current) return;
    run.current = true;
    while (q.current.length && !dead.current) {
      try {
        await upload(q.current[0].blob, q.current[0].q);
        q.current.shift();
      } catch (e) {
        if (e instanceof TypeError) { await sleep(3000); continue; }
        q.current.shift();
      }
      setPend(q.current.length);
    }
    run.current = false;
  }
  const sube = (blob, qs) => { q.current.push({ blob, q: qs }); setPend(q.current.length); corre(); };
  return { sube, pend };
}
async function marca(body, intentos = 5) {
  for (let i = 0; i < intentos; i++) {
    try { return await api.post('medida/responder', body); } catch (e) {
      if (!(e instanceof TypeError)) throw e;
      await sleep(1500 * (i + 1));
    }
  }
  throw new Error('Sin conexión con el servidor');
}

// ---------- pantallas ----------
function Intro({ onGo }) {
  const partes = [['replay', 'Repite', 4], ['episodes', 'Escribe', 3], ['listen', 'Escucha', 4], ['mic', 'Habla', 2]];
  return html`<div class="stack md-center">
    <div class="md-lock"><${Icon} name="medida" /></div>
    <div class="md-partes">${partes.map(([ic, t, m]) => html`<div><${Icon} name=${ic} /><b>${t}</b><span class="num">${m}′</span></div>`)}</div>
    <p class="muted">Sin nota.</p>
    <button class="btn tint block" onClick=${onGo}>Empezar</button>
  </div>`;
}

// Una frase de prueba, sin puntuar: permiso del micro, volumen y el formato, sin tener que explicarlo.
function Muestra({ s, mic, onDone }) {
  const ciclo = useCiclo(mic);
  const [ok, setOk] = useState(null);   // null | true | 'mudo'
  useEffect(() => { precarga(s.muestra); }, []);
  const prueba = () => {
    desbloquea();
    setOk(null);
    ciclo.lanza({ audio: s.muestra, dur: 3, max: 8, onFin: (out) => setOk(!out || (out.peak !== null && out.peak < PICO_MIN) ? 'mudo' : true) });
  };
  if (ok === true) {
    return html`<div class="stack md-center">
      <div class="md-top"><${Dots} n=${s.ei.length} at=${s.ei.filter((x) => x.rec).length} /></div>
      <${Stage} fase="idle" vu=${mic.vu} onPlay=${() => { desbloquea(); onDone(); }} />
      <button class="btn ghost sm" onClick=${prueba}><${Icon} name="replay" /> Otra prueba</button>
    </div>`;
  }
  return html`<div class="stack md-center">
    <div class="md-top"><div class="caps">Prueba</div></div>
    <${Stage} fase=${ciclo.fase} maxS=${ciclo.maxS} vu=${mic.vu} onPlay=${prueba} onStop=${() => ciclo.para()} />
    ${ok === 'mudo' && html`<div class="small" style="color:var(--bad)">No te oigo</div>`}
  </div>`;
}

function Imitacion({ s, mic, sube, auto, onDone, onAvance }) {
  const ciclo = useCiclo(mic);
  const hechas = useRef(new Set(s.ei.filter((x) => x.rec).map((x) => x.idx)));
  const pend = () => s.ei.find((x) => !hechas.current.has(x.idx));
  const [it, setIt] = useState(pend);
  const dead = useRef(false);
  useEffect(() => () => { dead.current = true; }, []);
  useEffect(() => { if (it) { precarga(it.audio); const j = s.ei[it.idx + 1]; if (j) precarga(j.audio); } }, [it]);
  const lanza = (x) => ciclo.lanza({
    audio: x.audio, dur: x.dur, max: Math.max(8, Math.min(20, Math.ceil(x.dur * 3 + 3))),
    onOido: () => marca({ session: s.id, part: 'ei', idx: x.idx, play: true }).catch(() => {}),
    onFin: async (out, auto) => {
      if (out) sube(out.blob, { kind: 'ei', ref: s.ref, idx: x.idx, session: s.rec_session });
      hechas.current.add(x.idx);
      onAvance();
      const next = pend();
      if (!next) return onDone();
      setIt(next);
      // si no ha tocado nadie (se fue o se quedó en blanco), la siguiente espera: no quemar frases selladas sin él
      if (auto) return undefined;
      await sleep(500);   // en iPhone el audio tarda un momento en volver al altavoz tras soltar el micro
      if (!dead.current && document.visibilityState === 'visible') lanza(next);
      return undefined;
    },
  });
  useEffect(() => { if (auto && it) lanza(it); }, []);
  if (!it) return html`<${Loading} />`;
  return html`<div class="stack md-center">
    <div class="md-top"><${Dots} n=${s.ei.length} at=${hechas.current.size} /></div>
    <${Stage} fase=${ciclo.fase} maxS=${ciclo.maxS} vu=${mic.vu} onPlay=${() => { desbloquea(); lanza(it); }} onStop=${() => ciclo.para()} />
  </div>`;
}

function FraseDictado({ it, sid, onNext }) {
  const [txt, setTxt] = useState('');
  const [plays, setPlays] = useState(it.plays);
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const inp = useRef(null);
  const left = Math.max(0, 2 - plays);
  const oir = async () => {
    if (on || left <= 0) return;
    desbloquea();
    setOn(true);
    if (inp.current) inp.current.focus();
    await oye(it.audio, it.dur, () => { setPlays((p) => p + 1); marca({ session: sid, part: 'dictado', idx: it.idx, play: true }).catch(() => {}); });
    setOn(false);
  };
  useEffect(() => () => calla(), []);
  const letra = (c) => {
    const el = inp.current;
    const a = el ? el.selectionStart : txt.length;
    const b = el ? el.selectionEnd : txt.length;
    setTxt(txt.slice(0, a) + c + txt.slice(b));
    requestAnimationFrame(() => { if (el) { el.focus(); el.setSelectionRange(a + 1, a + 1); } });
  };
  const sig = async () => {
    calla();
    setBusy(true);
    try { await marca({ session: sid, part: 'dictado', idx: it.idx, text: txt }); onNext(); } catch (e) { toast(e.message, 4000); setBusy(false); }
  };
  return html`<div class="stack md-center">
    <div class="md-oir">
      <button class=${'bigplay' + (on ? ' playing' : '')} disabled=${left <= 0 && !on} onClick=${oir} aria-label="Escuchar"><${Icon} name=${on ? 'listen' : 'play'} fill=${!on} /></button>
      <${Escuchas} left=${left} />
    </div>
    <input ref=${inp} class="answer md-dict" type="text" lang="nb" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"
      value=${txt} onInput=${(e) => setTxt(e.target.value)} aria-label="Lo que has oído" />
    <div class="md-keys">
      ${['æ', 'ø', 'å'].map((c) => html`<button class="md-key" onPointerDown=${(e) => e.preventDefault()} onClick=${() => letra(c)}>${c}</button>`)}
      <button class="btn tint md-next" disabled=${(plays === 0 && !txt) || busy} onClick=${sig} aria-label="Siguiente"><${Icon} name="back" /></button>
    </div>
  </div>`;
}
function Dictado({ s, onDone, onAvance }) {
  const pend = s.dictado.filter((d) => !d.done);
  const [k, setK] = useState(0);
  const it = pend[k];
  useEffect(() => { if (it) { precarga(it.audio); if (pend[k + 1]) precarga(pend[k + 1].audio); } else onDone(); }, [k]);
  if (!it) return html`<${Loading} />`;
  return html`<div class="stack">
    <${Dots} n=${s.dictado.length} at=${s.dictado.length - pend.length + k} />
    <${FraseDictado} key=${it.idx} it=${it} sid=${s.id} onNext=${() => { onAvance(); setK(k + 1); }} />
  </div>`;
}

function Clip({ s, onDone, onAvance }) {
  const qs = s.clip.questions.filter((q) => !q.done);
  const [k, setK] = useState(0);
  const [plays, setPlays] = useState(s.clip.plays);
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { precarga(s.clip.audio); return () => calla(); }, []);
  useEffect(() => { if (!qs[k]) onDone(); }, [k]);
  const left = Math.max(0, 2 - plays);
  const oir = async () => {
    if (on || left <= 0) return;
    desbloquea();
    setOn(true);
    await oye(s.clip.audio, s.clip.dur, () => { setPlays((p) => p + 1); marca({ session: s.id, part: 'clip', idx: 0, play: true }).catch(() => {}); });
    setOn(false);
  };
  const q = qs[k];
  const elige = async (c) => {
    if (busy) return;
    setBusy(true);
    try { await marca({ session: s.id, part: 'pregunta', idx: q.idx, choice: c }); onAvance(); setK(k + 1); } catch (e) { toast(e.message, 4000); }
    setBusy(false);
  };
  const preguntas = q && plays > 0 && (!on || plays > 1);
  return html`<div class="stack" data-fase=${on ? 'hear' : 'idle'}>
    <div class="md-oir">
      <button class=${'bigplay' + (on ? ' playing' : '')} disabled=${left <= 0 && !on} onClick=${oir} aria-label="Escuchar"><${Icon} name=${on ? 'listen' : 'play'} fill=${!on} /></button>
      ${on && html`<div class="md-bar"><i style=${`animation-duration:${s.clip.dur}s`}></i></div>`}
      <${Escuchas} left=${left} />
    </div>
    ${preguntas && html`<div class="card" key=${q.idx}>
      <div style="font-weight:600">${q.q_es}</div>
      <div class="opts">${q.options_es.map((o, i) => html`<button class="opt" disabled=${busy} onClick=${() => elige(i)}><span class="k">${'ABC'[i]}</span><span>${o}</span></button>`)}
        <button class="opt" disabled=${busy} onClick=${() => elige(null)}><span class="k">?</span><span class="muted">No lo sé</span></button></div>
    </div>`}
  </div>`;
}

function Monologo({ s, mic, sube, onDone }) {
  const [fase, setFase] = useState('idle');   // idle | arm | rec
  const [mudo, setMudo] = useState(false);
  const [left, setLeft] = useState(s.mono.max);
  const t = useRef({});
  useEffect(() => () => clearInterval(t.current.iv), []);
  const parar = async (auto) => {
    if (!t.current.t0 || (!auto && Date.now() - t.current.t0 < GUARDA_MS)) return;
    clearInterval(t.current.iv);
    t.current.t0 = 0;
    const out = await mic.para();
    setFase('idle');
    if (!out || out.secs < 3 || (out.peak !== null && out.peak < PICO_MIN)) { setMudo(true); return; }
    sube(out.blob, { kind: 'monologo', ref: s.ref, idx: 0, session: s.rec_session });
    onDone();
  };
  const empieza = async () => {
    setMudo(false);
    setFase('arm');
    try { await mic.graba(); } catch (e) { toast('Sin acceso al micrófono: ' + e.message, 6000); setFase('idle'); return; }
    t.current.t0 = Date.now();
    setLeft(s.mono.max);
    setFase('rec');
    t.current.iv = setInterval(() => {
      const l = s.mono.max - (Date.now() - t.current.t0) / 1000;
      setLeft(l);
      if (l <= 0) parar(true);
    }, 250);
  };
  return html`<div class="stack md-center">
    <ol class="md-guion">${s.mono.guion.map((g) => html`<li>${g}</li>`)}</ol>
    <div class="md-stage" data-fase=${fase}>
      <${Ring} ms=${fase === 'rec' ? s.mono.max * 1000 : null} />
      ${fase === 'idle' && html`<button class="recbtn" onClick=${empieza} aria-label="Grabar"><${Icon} name="mic" /></button>`}
      ${fase === 'arm' && html`<div class="md-wait"><${Spinner} /></div>`}
      ${fase === 'rec' && html`<button ref=${mic.vu} class="md-rec" onClick=${() => parar(false)} aria-label="Parar"><${Icon} name="stop" fill /></button>`}
    </div>
    <div class="num faint md-secs">${fase === 'rec' ? `${Math.ceil(Math.max(0, left))} s` : ''}</div>
    ${mudo && html`<div class="small" style="color:var(--bad)">No te he oído</div>`}
  </div>`;
}

function Sellada({ next }) {
  return html`<div class="stack md-center">
    <div class="md-lock"><${Icon} name="medida" /></div>
    <h1>Sellada</h1>
    <p class="muted">Próxima: ${fechaLarga(next)}</p>
    <button class="btn tint block" onClick=${() => go('')}>Hecho</button>
    <a class="small faint md-link" href="#/medida/resultado">Ver cifras</a>
  </div>`;
}

function Pendiente({ m }) {
  return html`<div class="stack md-center">
    <div class="md-lock"><${Icon} name="medida" /></div>
    <p class="muted">Próxima: ${fechaLarga(m.next)}</p>
    ${m.done_n > 0 && html`<a class="btn ghost" href="#/medida/resultado">Ver cifras</a>`}
  </div>`;
}

const FILAS = [
  ['ei', (x) => (x.span ? x.span : '< 7'), 'sílabas repetidas (span)', (c) => `±${Math.round(c.band * 100)} % de palabras`],
  ['dictado', (x) => html`${x.dictado_pct}<small> %</small>`, 'palabras al dictado', (c) => `±${Math.round(c.band * 100)} %`],
  ['ekte', (x) => (x.ekte_pct == null ? null : html`${x.ekte_pct}<small> %</small>`), 'palabras de habla real', (c) => `±${Math.round(c.band * 100)} %`],
  ['clip', (x) => html`${x.clip_right}<small> / ${x.clip_n}</small>`, 'preguntas de un clip nuevo', (c) => `±${(c.band * 4).toFixed(1)}`],
  ['speech_s', (x) => (x.speech_s == null ? '—' : html`${Math.round(x.speech_s)}<small> s</small>`), 'hablados en un minuto', (c) => `±${c.band} s`],
  ['syll_s', (x) => (x.syll_s == null ? '—' : x.syll_s.toLocaleString('es-ES', { maximumFractionDigits: 1 })), 'sílabas por segundo', (c) => `±${String(c.band).replace('.', ',')}`],
];
export function Cifras() {
  const [r, setR] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    let dead = false;
    let t;
    const tick = async () => {
      try {
        const x = await api.get('medida/resultados');
        if (dead) return;
        setR(x);
        const u = x.sessions[x.sessions.length - 1];
        if (u && u.pending > 0) t = setTimeout(tick, 3000);
      } catch (e) { if (!dead) setErr(e.message); }
    };
    tick();
    return () => { dead = true; clearTimeout(t); };
  }, []);
  if (err) return html`<div class="card"><b>No llego al servidor.</b><p class="small muted">${err}</p></div>`;
  if (!r) return html`<${Loading} />`;
  const u = r.sessions[r.sessions.length - 1];
  if (!u) return html`<div class="stack md-center"><p class="muted">Aún no hay ninguna.</p></div>`;
  if (u.pending > 0) return html`<div class="card waiting" style="justify-content:center;padding:28px"><${Spinner} /> Escuchándote…</div>`;
  const c = r.cambio;
  return html`<div class="stack">
    <div class="tiles md-tiles">${FILAS.filter(([, v]) => v(u) !== null).map(([k, v, l, b]) => html`<div class="tile" data-c="medida"><div class="v">${v(u)}</div><div class="l">${l}</div>
      ${c && c[k] && r.hay_cambio && c[k].antes != null && html`<div class="from num">${c[k].antes} → ${c[k].ahora} · ${c[k].cambio ? 'más que el ruido' : 'dentro del ruido'} (${b(c[k])})</div>`}</div>`)}</div>
    ${c && !r.hay_cambio && html`<p class="muted md-center">Sin cambio detectable aún.</p>`}
    ${c && r.hay_cambio && r.rodaje && html`<p class="small faint md-center">Las tres primeras medidas incluyen práctica con el formato.</p>`}
    ${u.audit > 0 && html`<p class="small faint md-center">${u.audit === 1 ? 'Una frase no se oyó y cuenta 0.' : `${u.audit} frases no se oyeron y cuentan 0.`}</p>`}
    <p class="small faint md-center">No verificado por una persona.</p>
    <p class="small faint md-center">Próxima: ${fechaLarga(r.next)}</p>
  </div>`;
}

const TITULOS = { intro: 'Medida', muestra: 'Medida', ei: 'Repite', dictado: 'Escribe', clip: 'Escucha', mono: 'Habla', fin: 'Medida', sellada: 'Medida' };
function pasoDe(s) {
  if (s.ei.some((x) => !x.rec)) return 'muestra';
  if (s.dictado.some((x) => !x.done)) return 'dictado';
  if (s.clip.questions.some((x) => !x.done)) return 'clip';
  if (!s.mono.rec) return 'mono';
  return 'fin';
}
const total = (s) => s.ei.length + s.dictado.length + s.clip.questions.length + 1;
const hechos = (s) => s.ei.filter((x) => x.rec).length + s.dictado.filter((x) => x.done).length
  + s.clip.questions.filter((x) => x.done).length + (s.mono.rec ? 1 : 0);

export function Medida({ sub }) {
  const [m, setM] = useState(null);
  const [paso, setPaso] = useState(null);
  const [err, setErr] = useState(null);
  const [next, setNext] = useState(null);
  const [extra, setExtra] = useState(0);
  const mic = useMic();
  const { sube, pend } = useSubidas();
  useWakeLock(!sub);
  const carga = () => api.get('medida/estado').then((x) => {
    setM(x);
    if (x.session) { setExtra(0); setPaso(pasoDe(x.session)); } else setPaso(x.due ? 'intro' : 'nada');
    return x;
  }).catch((e) => setErr(e.message));
  useEffect(() => { stopAudio(); if (!sub) carga(); return () => calla(); }, []);
  const avanza = () => setExtra((n) => n + 1);
  const empieza = async () => {
    desbloquea();
    try {
      const x = await api.post('medida/empezar');
      setM(x);
      setPaso(pasoDe(x.session));
    } catch (e) { toast(e.message, 4000); }
  };
  // terminar espera a que hayan llegado todas las grabaciones; si el servidor dice que falta algo, se vuelve ahí
  useEffect(() => {
    if (paso !== 'fin' || pend > 0 || !m?.session) return undefined;
    let dead = false;
    (async () => {
      try {
        const r = await api.post('medida/terminar', { session: m.session.id });
        if (!dead) { setNext(r.next); setPaso('sellada'); }
      } catch (e) {
        if (!dead) { if (/faltan/.test(e.message)) carga(); else { toast(e.message, 4000); await sleep(4000); if (!dead) setPaso('fin2'); } }
      }
    })();
    return () => { dead = true; };
  }, [paso, pend]);
  useEffect(() => { if (paso === 'fin2') setPaso('fin'); }, [paso]);

  if (sub === 'resultado') {
    return html`<div class="exam" data-c="medida">
      <div class="exam-bar"><a class="iconbtn" href="#/" aria-label="Salir"><${Icon} name="close" /></a><div class="ttl"><b>Medida</b></div></div>
      <div class="exam-body"><div class="inner"><${Cifras} /></div></div>
    </div>`;
  }
  const s = m?.session;
  const pct = s ? (100 * Math.min(total(s), hechos(s) + extra)) / total(s) : 0;
  return html`<div class="exam" data-c="medida">
    <div class="exam-bar">
      <a class="iconbtn" href="#/" aria-label="Salir"><${Icon} name="close" /></a>
      <div class="ttl"><b>${TITULOS[paso] || 'Medida'}</b></div>
    </div>
    <div class="exam-progress"><i style=${`width:${paso === 'sellada' ? 100 : pct}%`}></i></div>
    <div class="exam-body"><div class="inner">
      ${err && html`<div class="card"><b>No llego al servidor.</b><p class="small muted">${err}</p></div>`}
      ${!err && !paso && html`<${Loading} />`}
      ${paso === 'nada' && html`<${Pendiente} m=${m} />`}
      ${paso === 'intro' && html`<${Intro} onGo=${empieza} />`}
      ${paso === 'muestra' && s && html`<${Muestra} s=${s} mic=${mic} onDone=${() => setPaso('ei')} />`}
      ${paso === 'ei' && html`<${Imitacion} s=${s} mic=${mic} sube=${sube} auto=${true} onAvance=${avanza} onDone=${() => setPaso('dictado')} />`}
      ${paso === 'dictado' && html`<${Dictado} s=${s} onAvance=${avanza} onDone=${() => setPaso('clip')} />`}
      ${paso === 'clip' && html`<${Clip} s=${s} onAvance=${avanza} onDone=${() => setPaso('mono')} />`}
      ${paso === 'mono' && (s.mono.rec ? html`<${Loading} />` : html`<${Monologo} s=${s} mic=${mic} sube=${sube} onDone=${() => { avanza(); setPaso('fin'); }} />`)}
      ${(paso === 'fin' || paso === 'fin2') && html`<div class="card waiting" style="justify-content:center;padding:28px"><${Spinner} /></div>`}
      ${paso === 'sellada' && html`<${Sellada} next=${next} />`}
    </div></div>
  </div>`;
}
