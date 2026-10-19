#!/usr/bin/env python3
"""Transcribe las grabaciones pendientes con nb-whisper small VERBATIM (Biblioteca Nacional de Noruega, CPU int8)
y sale.

Lo lanza app.py cuando hay grabaciones en cola; mantiene el modelo cargado mientras lleguen y sale tras IDLE_S sin
trabajo para devolver la RAM (~500 MB) al servidor.

Por qué la variante «verbatim»: escribe lo que se dijo, con titubeos y errores, en vez de «limpiarlo» como el whisper
normal (que corrige lo que oye). Sin `initial_prompt` con la frase objetivo: le haría «oír» la frase bien
dicha aunque no lo estuviera.

- `shadow` (repetir una frase): cada palabra del objetivo queda ok (verde), casi (se oyó una casi igual) o miss.
  La nota es la parte de palabras reconocidas.
- Sin tiempos por palabra (`word_timestamps`): en esta CPU multiplicaban la espera por 4-10 (medido el 19-oct:
  5 s frente a 20-50 s por frase con el servidor ocupado) y con silencio al final inventaban palabras.
- `speak` y `diag`: texto + métricas de fluidez para el corrector.
- Cualquier tipo con frase objetivo (`target`) se compara palabra a palabra como `shadow`.
- La fluidez sale del AUDIO (VAD), no de la transcripción: sin tiempos por palabra, whisper dio un tramo de voz de
  0,2 s para 21,9 s de habla y «3.600 palabras por minuto» (1-nov).
"""
import json, os, re, sqlite3, sys, time
from pathlib import Path

import numpy as np
from faster_whisper.audio import decode_audio
from faster_whisper.vad import VadOptions, get_speech_timestamps

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config  # noqa: E402 — carga el .env
import norsk   # noqa: E402

DB_PATH = Path((os.environ.get('SNAKK_DB') or config.DB))
MODEL = config.WHISPER   # la carpeta ct2/ de NbAiLab/nb-whisper-small-verbatim (ver el README)
IDLE_S = 120
MAX_TRIES = 3


def db():
    con = sqlite3.connect(DB_PATH, timeout=60)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA busy_timeout=60000')
    return con


def tries(r):
    return json.loads(r['result'] or '{}').get('tries', 0)


def claim():
    with db() as con:
        r = con.execute("SELECT * FROM recordings WHERE status='queued' ORDER BY ts LIMIT 1").fetchone()
        if not r:
            return None
        n = con.execute("UPDATE recordings SET status='running', result=? WHERE id=? AND status='queued'",
                        (json.dumps({'tries': tries(r) + 1}), r['id'])).rowcount
        return dict(r) if n else claim()


def requeue_orphans():
    """app.py lanza uno a la vez: lo que siga «running» al arrancar es de otro que murió a mitad (el servidor anda justa de
    memoria). Vuelve a la cola, hasta MAX_TRIES: un audio que mata al reconocedor no puede matarlo siempre."""
    with db() as con:
        for r in con.execute("SELECT id, result FROM recordings WHERE status='running'").fetchall():
            if tries(r) < MAX_TRIES:
                con.execute("UPDATE recordings SET status='queued' WHERE id=?", (r['id'],))
            else:
                con.execute("UPDATE recordings SET status='error', transcript='', result=? WHERE id=?",
                            (json.dumps({'error': 'el reconocedor murió con este audio'}, ensure_ascii=False), r['id']))


def metrics(segs, duration):
    """Fluidez con los tiempos por frase (los tiempos por palabra multiplicaban por 4-10 la espera en esta CPU):
    palabras por minuto entre el principio y el final del habla y pausas entre frases."""
    nw = sum(len(norsk.words(s['text'])) for s in segs)
    m = {'duration': round(duration, 1), 'words': nw}
    if not segs or not nw:
        return {**m, 'wpm': 0, 'speech_span': 0, 'pauses_1s': 0, 'longest_pause': None}
    span = max(segs[-1]['end'] - segs[0]['start'], 0.1)
    gaps = [b['start'] - a['end'] for a, b in zip(segs, segs[1:])]
    return {**m, 'speech_span': round(span, 1), 'wpm': round(nw / span * 60),
            'pauses_1s': sum(1 for g in gaps if g >= 1.0), 'longest_pause': round(max(gaps), 1) if gaps else 0}


VOWELS = re.compile(r'[aeiouyæøåAEIOUYÆØÅ]+')


def voice_metrics(path, text):
    """Lo que se ha dicho, medido en el audio: segundos de voz, pausas y sílabas por segundo de voz."""
    audio = decode_audio(path, sampling_rate=16000)
    dur = len(audio) / 16000
    runs = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=250, speech_pad_ms=30))
    speech = sum(r['end'] - r['start'] for r in runs) / 16000
    gaps = [(b['start'] - a['end']) / 16000 for a, b in zip(runs, runs[1:])]
    peak = float(np.abs(audio).max()) if len(audio) else 0
    syll = len(VOWELS.findall(text or ''))
    return {'speech_s': round(speech, 1), 'runs': len(runs), 'pauses': len(gaps),
            'longest_pause': round(max(gaps), 1) if gaps else 0,
            'first_voice_s': round(runs[0]['start'] / 16000, 1) if runs else None,
            'syll': syll, 'syll_s': round(syll / speech, 2) if speech >= 0.5 else None,
            'peak_db': round(20 * np.log10(peak), 1) if peak > 0 else None, 'duration': round(dur, 1)}


def shadow_result(target, heard):
    """Palabra a palabra: ok (se oyó igual), casi (se oyó una casi igual: «nye» por «ny») o miss."""
    out = [{'w': a['w'], 's': 'ok' if a['ok'] else 'casi' if a['near'] else 'miss'} for a in norsk.align(target, heard)]
    score = round(sum(x['s'] != 'miss' for x in out) / max(1, len(out)), 2)
    return out, score


def sin_modelo():
    """Sin el modelo no hay transcripción: lo pendiente acaba en error con el motivo, en vez de relanzarse sin fin."""
    msg = f'falta el modelo del reconocedor ({MODEL}): ver el README'
    print(msg, flush=True)
    with db() as con:
        con.execute("UPDATE recordings SET status='error', transcript='', result=? WHERE status IN ('queued','running')",
                    (json.dumps({'error': msg, 'sin_modelo': True}, ensure_ascii=False),))


def main():
    from faster_whisper import WhisperModel
    if not Path(MODEL).is_dir():
        return sin_modelo()
    requeue_orphans()
    model = None
    idle_since = time.time()
    while True:
        r = claim()   # antes de cargar: morir cargando también gasta un intento, y así no se relanza sin fin
        if model is None:   # se carga al arrancar (POST /api/warm lo lanza antes de la primera grabación)
            t = time.time()
            model = WhisperModel(MODEL, device='cpu', compute_type='int8', cpu_threads=4)
            print(f'modelo cargado en {time.time() - t:.1f}s', flush=True)
            idle_since = time.time()
        if not r:
            if time.time() - idle_since > IDLE_S:
                return
            time.sleep(0.5)
            continue
        t = time.time()
        try:
            segs, info = model.transcribe(
                r['path'], language='no', task='transcribe', vad_filter=True,
                vad_parameters={'min_silence_duration_ms': 700}, condition_on_previous_text=False,
                beam_size=1 if r['kind'] in ('shadow', 'redo', 'prep') else 5)
            segs = [{'text': s.text.strip(), 'start': s.start, 'end': s.end} for s in segs]
            text = ' '.join(s['text'] for s in segs if s['text'])
            res = {'metrics': metrics(segs, info.duration)}
            res['voice'] = voice_metrics(r['path'], text)
            if r['target']:
                if norsk.words(text):
                    res['words'], res['score'] = shadow_result(r['target'], text)
                else:   # no se oyó nada (toque doble, micro que no arrancó): no es un 0 de pronunciación
                    res['silent'] = True
            with db() as con:
                con.execute("UPDATE recordings SET status='done', transcript=?, result=? WHERE id=?",
                            (text, json.dumps(res, ensure_ascii=False), r['id']))
            print(f"{r['id']} {r['kind']} {info.duration:.0f}s audio en {time.time() - t:.1f}s: «{text[:80]}»", flush=True)
        except Exception as e:  # noqa: BLE001
            with db() as con:
                con.execute("UPDATE recordings SET status='error', transcript='', result=? WHERE id=?",   # el texto es lo que dijo: un error no lo es
                            (json.dumps({'error': f'{type(e).__name__}: {e}'[:500]}, ensure_ascii=False), r['id']))
            print(f"{r['id']} ERROR {e}", file=sys.stderr, flush=True)
        idle_since = time.time()


if __name__ == '__main__':
    main()
