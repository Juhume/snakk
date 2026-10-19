"""Voces noruegas: las de la nube (ver CLOUD) y Piper en local (CPU, ~0,07× tiempo real). Las usan
build/build.py y app.py (la versión corregida de lo que dices se oye con la voz del tutor).

Palabras perdidas según nb-whisper, 18 frases de la serie (4-nov): Pernille 1,4 %; Siri 2,3 %; Ingrid 2,3 %; Finn 2,9 %;
Lars 4,3 %. ~3 s por frase (Piper, una fracción), hasta 11 s.

Piper:

Voces elegidas por inteligibilidad (nb-whisper transcribe lo sintetizado; % de palabras perdidas, sin nombres):
- 2026-10-19, 36 frases reales de la serie ×2: talesyntese 9 % (50 de 72 perfectas); nvcc:0 21 %.
- mismo día, 24 frases ×1: nvcc:2 18 %, nvcc:6 20 %, nvcc:8 22 %, nvcc:9 22 %.
La mejor con diferencia (talesyntese) va a Mateo, que es quien más habla, y al tutor; el narrador, que dice dos o
tres frases cortas por episodio, a nvcc:2. build.py además elige la mejor de varias síntesis de cada frase.
"""
import asyncio, io, os, subprocess, sys, wave
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config   # noqa: E402 — carga el .env

MODELS = config.MODELS   # no_NO-talesyntese-medium.onnx y no_NO-nvcc-medium.onnx (+ .json), de rhasspy/piper-voices
VOICES = {
    'forteller': ('nvcc', 2), 'tutor': ('talesyntese', None),
    'mateo': ('talesyntese', None), 'ingrid': ('nvcc', 8), 'siri': ('nvcc', 9), 'lars': ('nvcc', 6),
    'andre_m': ('nvcc', 4), 'andre_f': ('nvcc', 0),
}
# Las voces que salieron mejor en una escucha a ciegas (4-nov-2026: Pernille; para los hombres, Finn, de la misma familia). Son de la
# nube de Microsoft por edge-tts: sin cuenta ni contrato, puede romperse (el audio ya hecho sigue valiendo, y en vivo cae a Piper).
# (voz, velocidad en %, tono en Hz): con solo dos voces, los personajes se distinguen por eso.
CLOUD = {
    'tutor': ('nb-NO-PernilleNeural', 0, 0), 'forteller': ('nb-NO-PernilleNeural', 0, 0),
    'siri': ('nb-NO-PernilleNeural', 4, 12), 'ingrid': ('nb-NO-PernilleNeural', -4, -14), 'andre_f': ('nb-NO-PernilleNeural', 0, -6),
    'mateo': ('nb-NO-FinnNeural', 0, 0), 'lars': ('nb-NO-FinnNeural', 3, -12), 'andre_m': ('nb-NO-FinnNeural', -3, 10),
}
# Lo que dice o intenta decir el alumno (y las conversaciones sobre eso) NO sale de casa sin su permiso: hasta entonces,
# Piper. Solo lo que sale de la serie pide la nube (publico=True en build.py): olvidarse del parámetro no saca nada de casa.
# SNAKK_NUBE_PERSONAL=1 da ese permiso: también lo tuyo con la voz de la nube (suena mejor; el texto va a Microsoft).
CLOUD_PERSONAL = config.env('SNAKK_NUBE_PERSONAL') == '1'
SR = 22050
TARGET_RMS = 0.075   # ~ −22 dBFS de voz: todas las voces al mismo volumen


@lru_cache(maxsize=4)
def _voice(model):
    from piper import PiperVoice
    path = MODELS / f'no_NO-{model}-medium.onnx'
    if not path.exists():
        raise FileNotFoundError(f'falta la voz {path} (y su .json): está en https://huggingface.co/rhasspy/piper-voices, '
                                f'carpeta no/no_NO/{model}/medium (ver el README)')
    return PiperVoice.load(str(path))


def voice_key(who, publico=False):
    """Qué identifica la voz en las cachés: si cambia, el audio se rehace."""
    return (*CLOUD[who], 'prieta') if who in CLOUD and (publico or CLOUD_PERSONAL) else VOICES.get(who)


async def _edge(text, voice, rate, pitch):
    import edge_tts
    out = bytearray()
    c = edge_tts.Communicate(text, voice, rate=f'{rate:+d}%', pitch=f'{pitch:+d}Hz', connect_timeout=8, receive_timeout=20)
    async for chunk in c.stream():
        if chunk['type'] == 'audio':
            out += chunk['data']
    return bytes(out)


def _normal(x):
    voiced = x[np.abs(x) > 0.02]
    rms = float(np.sqrt(np.mean(voiced ** 2))) if voiced.size else 0
    if rms > 0:
        x = x * min(TARGET_RMS / rms, 0.97 / max(1e-6, float(np.abs(x).max())))
    return x


def _prieta(x, antes=0.06, despues=0.12, hueco=0.38):
    """La nube deja ~0,3 s delante, ~1,1 s detrás y ~0,7 s entre frases: en turnos de cinco palabras, el diálogo se arrastra."""
    n = int(0.02 * SR)
    suena = np.abs(x[:len(x) // n * n].reshape(-1, n)).max(axis=1) > 0.004
    if not suena.any():
        return x
    on = np.flatnonzero(suena)
    keep = np.zeros(len(suena), dtype=bool)
    keep[max(0, on[0] - round(antes * SR / n)):on[-1] + 1 + round(despues * SR / n)] = True
    medio = round(hueco * SR / n / 2)
    for a, b in zip(on[:-1], on[1:]):   # entre frases: se queda el principio y el final del silencio
        if b - a > 2 * medio:
            keep[a + 1 + medio:b - medio] = False
    return x[:len(suena) * n].reshape(-1, n)[keep].ravel()


def cloud(text, who, speed):
    """La voz de la nube, o una excepción: quien la pide decide qué hacer si no contesta."""
    voice, rate, pitch = CLOUD[who]
    mp3 = asyncio.run(asyncio.wait_for(_edge(text, voice, round((1 / speed - 1) * 100) + rate, pitch), 30))
    p = subprocess.run(['ffmpeg', '-v', 'error', '-i', 'pipe:0', '-f', 's16le', '-ac', '1', '-ar', str(SR), '-'],
                       input=mp3, capture_output=True, check=True)
    return _normal(_prieta(np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768))


def synth(text, who='tutor', speed=1.0):
    """Texto → muestras float32 a 22 050 Hz, al volumen común. speed > 1 = más despacio. Va a la nube solo con CLOUD_PERSONAL."""
    if who in CLOUD and CLOUD_PERSONAL:
        try:
            return cloud(text, who, speed)
        except Exception as e:  # noqa: BLE001
            print(f'tts: sin voz de la nube ({who}): {type(e).__name__}: {e}', file=sys.stderr)
    return piper(text, who, speed)


def piper(text, who='tutor', speed=1.0):
    """La voz local. También lo que tiene que sonar igual siempre, como la medida."""
    from piper import SynthesisConfig
    model, spk = VOICES.get(who, VOICES['tutor'])
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        _voice(model).synthesize_wav(text, w, syn_config=SynthesisConfig(speaker_id=spk, length_scale=speed))
    buf.seek(0)
    with wave.open(buf) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return _normal(x)


def silence(s):
    return np.zeros(int(SR * s), dtype=np.float32)


def to_mp3(x, dst):
    """Sustituye el fichero de una vez: mientras tanto, quien lo esté leyendo (la web, el Tur de las 03:10) sigue con el anterior."""
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f'.{dst.stem}.{os.getpid()}.tmp')
    try:
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', str(SR), '-ac', '1', '-i', '-',
                        '-b:a', '64k', '-f', 'mp3', str(tmp)], input=pcm, check=True)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    return round(len(x) / SR, 2)


def to_wav(x, dst):
    with wave.open(str(dst), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def load_mp3(src):
    """mp3 → muestras float32 a 22 050 Hz (para montar el episodio entero con las frases ya elegidas)."""
    p = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(src), '-f', 's16le', '-ac', '1', '-ar', str(SR), '-'],
                       capture_output=True, check=True)
    return np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768
