#!/usr/bin/env python3
"""Paso 2 del banco de habla real: oír cada candidato con nb-whisper small verbatim y medir el audio.

Corre con el venv (faster-whisper, numpy) y a poca prioridad:
    MALLOC_ARENA_MAX=2 nice -n 15 ionice -c3 venv/bin/python -I build/data/ekte_asr.py
Uno a uno desde el zip, sin descomprimir nada a disco ni cargar más que el clip en curso. Reanudable: añade a
data/ekte/asr.jsonl y salta lo que ya esté. Un solo proceso, 3 hilos.

Mide también lo que el oído no da: nivel, ruido de fondo (percentil 10 de energía por tramos), voz sobre el total,
silencio al principio y al final. Los WAV son estéreo: si un canal está vacío la media lo diluye, por eso se guarda
la diferencia entre canales. Sin frase de pista, como server/transcribe.py: sin pista no puede «oír» lo que se espera.
Y sin VAD: el de faster-whisper (onnxruntime) subía el residente de ~550 a 810 MB (pico 1 GB) y aquí no hace falta,
cada clip es casi todo voz y un trozo de 8 s no da para inventarse nada largo.
"""
import io
import json
import sys
import time
import wave
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ekte_comun as ec  # noqa: E402
import config            # noqa: E402 — ekte_comun pone server/ en la ruta

MODELO = config.WHISPER
TRAMO = 0.03     # segundos


def lee_wav(z, nombre):
    with z.open(nombre) as f, wave.open(io.BytesIO(f.read())) as w:
        if w.getsampwidth() != 2:
            raise ValueError(f'{nombre}: {w.getsampwidth() * 8} bits')
        sr, nc = w.getframerate(), w.getnchannels()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return pcm.reshape(-1, nc), sr


def mide(x, sr):
    canales = 20 * np.log10(np.sqrt((x ** 2).mean(axis=0)) + 1e-9)
    mono = x.mean(axis=1)
    n = int(TRAMO * sr)
    k = len(mono) // n
    if k < 4:
        return mono, {'corto': True}
    e = 20 * np.log10(np.sqrt((mono[:k * n].reshape(k, n) ** 2).mean(axis=1)) + 1e-9)
    p10, p50, p95 = np.percentile(e, [10, 50, 95])
    umbral = max(p95 - 30, p10 + 6)
    voz = e > umbral
    idx = np.flatnonzero(voz)
    return mono, {
        'rms_db': round(float(20 * np.log10(np.sqrt((mono ** 2).mean()) + 1e-9)), 1),
        'pico': round(float(np.abs(mono).max()), 3),
        'recorte': round(float((np.abs(x) > 0.985).mean()), 5),
        'ruido_db': round(float(p10), 1),
        'voz_db': round(float(p95), 1),
        'snr_db': round(float(p95 - p10), 1),
        'voz_parte': round(float(voz.mean()), 3),
        'sil_ini': round(float(idx[0] * TRAMO), 2) if len(idx) else None,
        'sil_fin': round(float((k - 1 - idx[-1]) * TRAMO), 2) if len(idx) else None,
        'canales_db': [round(float(c), 1) for c in canales],
    }


def main():
    from faster_whisper import WhisperModel
    candidatos = [json.loads(x) for x in open(ec.CANDIDATOS, encoding='utf8')]
    hechos = set()
    if ec.ASR.exists():
        hechos = {json.loads(x)['id'] for x in open(ec.ASR, encoding='utf8')}
    pend = [c for c in candidatos if c['id'] not in hechos]
    print(f'{len(hechos)} hechos, {len(pend)} pendientes', flush=True)
    if not pend:
        return
    z = zipfile.ZipFile(ec.ZIP)
    t0 = time.time()
    model = WhisperModel(MODELO, device='cpu', compute_type='int8', cpu_threads=3)
    print(f'modelo en {time.time() - t0:.1f} s', flush=True)
    t0, audio = time.time(), 0.0
    with open(ec.ASR, 'a', encoding='utf8') as f:
        for i, c in enumerate(pend, 1):
            try:
                x, sr = lee_wav(z, c['file'])
                mono, m = mide(x, sr)
                if sr != 16000:
                    raise ValueError(f'frecuencia {sr}')
                segs, _ = model.transcribe(mono, language='no', task='transcribe', vad_filter=False,
                                           condition_on_previous_text=False, beam_size=1, without_timestamps=True)
                texto = ' '.join(s.text.strip() for s in segs).strip()
                f.write(json.dumps({'id': c['id'], 'asr': texto, **m}, ensure_ascii=False) + '\n')
            except Exception as e:  # noqa: BLE001  un clip raro no para el lote: queda anotado y se excluye luego
                f.write(json.dumps({'id': c['id'], 'error': f'{type(e).__name__}: {e}'}, ensure_ascii=False) + '\n')
            f.flush()
            audio += c['duration']
            if i % 25 == 0:
                print(f'{i}/{len(pend)} · {audio / (time.time() - t0):.2f}× tiempo real', flush=True)
    print(f'fin: {len(pend)} clips, {audio / 60:.1f} min de audio en {(time.time() - t0) / 60:.1f} min', flush=True)


if __name__ == '__main__':
    with ec.pesado():
        main()
