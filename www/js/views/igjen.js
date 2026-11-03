// Hei igjen: se ve lo que quisiste decir, se dice de memoria, y luego se oye cómo era.
import { html, useState, useEffect, api, Icon, Loading, play, stopAudio, useRecorder, upload, waitRec, postLater, go, toast, useWakeLock } from '../lib.js';

function Card({ it, rec, onNext, last }) {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [graded, setGraded] = useState(false);
  const on = rec.state === 'rec';
  const toggle = async () => {
    if (!on) { stopAudio(); await rec.start(); return; }
    const r = await rec.stop();
    if (!r || r.secs < 0.5) return toast('Muy corto');
    setBusy(true);
    try {
      const { id } = await upload(r.blob, { kind: 'igjen', ref: 'igjen', idx: it.id });
      const out = await waitRec(id);
      if (out.status !== 'done') {   // no es que lo haya dicho mal: no se ha podido oír, y no cuenta
        toast('No he podido oírlo. Otra vez.', 4000);
        setBusy(false);
        return;
      }
      const result = { ...(out.result || {}), rec: id, said: out.transcript || '' };
      setRes(result);
      if (!result.silent && !graded) {   // cuenta el primer intento: es el que recupera de memoria
        setGraded(true);
        await postLater(`igjen/${it.id}/done`, { score: result.score ?? 0, said: result.said });
      }
      if (!result.silent) play(it.audio);
    } catch (e) { toast('No se pudo subir: ' + e.message, 4000); }
    setBusy(false);
  };
  const silent = res?.silent;
  const shown = res && !silent;
  return html`<div class="ig-card">
    <div class="ig-es">${it.es}</div>
    <div class="ig-no">
      ${shown ? html`<div class="heard">${(res.words || []).map((w) => html`<span class=${w.s}>${w.w}</span>`)}</div>
        ${(res.score ?? 0) < 1 && html`<div class="ig-model">${it.no}</div>`}
        ${it.said && html`<div class="ig-then">${it.said}</div>`}` : ''}
      ${silent ? html`<div class="ct-warn">No te he oído</div>` : ''}
    </div>
    ${shown ? html`<div class="ct-ab">
      <button onClick=${() => play(`api/rec/${res.rec}/audio`)}><${Icon} name="play" fill /> tú</button>
      <button onClick=${() => play(it.audio)}><${Icon} name="play" fill /> así</button>
    </div>` : ''}
    ${busy ? html`<div class="ig-dock"><div class="spinner"></div></div>` : html`<div class="ig-dock">
      <button class=${'recbtn' + (on ? ' on' : '')} aria-label=${on ? 'Parar' : 'Grabar'} onClick=${toggle}><${Icon} name=${on ? 'stop' : 'mic'} /></button>
    </div>`}
    ${shown && !on && !busy ? html`<button class="btn block tint" data-c="igjen" onClick=${onNext}>${last ? 'Hecho' : 'Siguiente'}</button>` : ''}
  </div>`;
}

export function Igjen() {
  const [items, setItems] = useState(null);
  const [i, setI] = useState(0);
  const rec = useRecorder();
  useWakeLock(true);
  useEffect(() => { api.get('igjen').then((d) => setItems(d.items)); api.post('warm').catch(() => {}); return () => stopAudio(); }, []);
  if (!items) return html`<div class="exam" data-c="igjen"><div class="exam-body"><div class="inner"><${Loading} /></div></div></div>`;
  if (!items.length) { go(''); return null; }
  const next = () => { stopAudio(); if (i + 1 < items.length) setI(i + 1); else go(''); };
  return html`<div class="exam ig" data-c="igjen">
    <div class="exam-bar">
      <a class="iconbtn" href="#/" aria-label="Salir" onClick=${() => stopAudio()}><${Icon} name="back" /></a>
      <div class="ttl"><b>Hei igjen</b></div>
      <div class="dots3">${items.map((_, k) => html`<i class=${k === i ? 'on' : k < i ? 'ok' : ''}></i>`)}</div>
    </div>
    <div class="exam-body"><div class="inner">
      <${Card} key=${items[i].id} it=${items[i]} rec=${rec} onNext=${next} last=${i + 1 === items.length} />
    </div></div>
  </div>`;
}
