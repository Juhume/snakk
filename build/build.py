#!/usr/bin/env python3
"""Publica el contenido: voces de cada episodio (Piper), comprobación de que se entienden (nb-whisper) y JSON
para la web.

  build.py            todo lo que haya cambiado (los audios se rehacen solo si cambia el texto, la voz o la velocidad)
  build.py --no-qa    sin pasar los audios nuevos por el reconocedor (más rápido)
  build.py --force    rehace todos los audios
  build.py --piper    todo con Piper, sin la nube (si Microsoft no contesta, o no quieres que salga nada de casa); la
                      próxima pasada sin --piper cambia a la nube lo que pueda

content/episodes/ep-NNN.json → www/data/episodes/ep-NNN.json + www/audio/ep-NNN/*.mp3; www/data/index.json.
content/diagnostico-*.json  → www/data/diag/… + audios. El informe de inteligibilidad queda en state/build-qa.json.
"""
import argparse, hashlib, json, sqlite3, sys, time
import datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config  # noqa: E402
import norsk   # noqa: E402
import plan    # noqa: E402
import tts     # noqa: E402

CONTENT = ROOT / 'content'
DATA = ROOT / 'www' / 'data'
AUDIO = ROOT / 'www' / 'audio'
QA_FILE = config.STATE / 'build-qa.json'
# El que comprueba las voces: nb-whisper small (no verbatim) si está; si no, el mismo que transcribe lo que dices.
_QA = config.MODELS / 'nb-whisper-small' / 'ct2'
ASR_DIR = config.env('SNAKK_WHISPER_QA', str(_QA) if _QA.is_dir() else config.WHISPER)
PAUSE_SAME, PAUSE_TURN = 0.45, 0.75
TMP_WAV = ROOT / '.tmp' / 'qa.wav'
BAD_WER = 0.34   # más de un tercio de palabras perdidas por el reconocedor: probablemente mal pronunciada
RESERVA = {'forteller': 'tutor'}
CERCA = 3        # episodios por delante del que toca: sin la nube, estos salen con Piper; los demás esperan a la noche siguiente
AVISA_DIAS = 3   # noches sin la nube antes de que la unit falle y llegue el aviso (Microsoft, sin contrato, puede cerrarlo)
NUBE_FILE = config.STATE / 'nube-caida'


class SinNube(Exception):
    """Este episodio no tiene voz esta noche y puede esperar."""


class Nube:
    """La voz de la nube en esta pasada: si no contesta, no se insiste hasta la noche siguiente."""
    caida = False
    reserva = False   # este episodio está cerca: mejor con Piper que sin episodio
    usada = False

    @classmethod
    def say(cls, text, who, speed):
        """Las muestras, o None si hay que tirar de Piper."""
        for espera in (0, 5) if not cls.caida else ():
            time.sleep(espera)
            try:
                x = tts.cloud(text, who, speed)
                cls.usada = True
                return x
            except Exception as e:  # noqa: BLE001
                print(f'  sin voz de la nube ({who}): {type(e).__name__}: {e}', flush=True)
        cls.caida = True
        if cls.reserva:
            return None
        raise SinNube(who)


class Asr:
    model = None

    @staticmethod
    def available():
        return Path(ASR_DIR).is_dir()

    @classmethod
    def wer(cls, x, text, names=()):
        if cls.model is None:
            if not cls.available():
                raise FileNotFoundError(f'falta el modelo del reconocedor en {ASR_DIR} (ver el README)')
            from faster_whisper import WhisperModel
            cls.model = WhisperModel(ASR_DIR, device='cpu', compute_type='int8', cpu_threads=4)
        segs, _ = cls.model.transcribe(x, language='no', beam_size=1, condition_on_previous_text=False)
        heard = ' '.join(s.text for s in segs).strip()
        return norsk.wer(text, heard, names), heard


def key(*parts):
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:12]


def clip(text, who, speed, dst, manifest, qa, force, names=(), cloud=False):
    """Un audio con caché por (texto, voz, velocidad). Con comprobación, si el reconocedor pierde palabras se
    sintetiza otra vez (Piper varía en cada pasada) y se queda la mejor de tres; la voz de la nube sale siempre igual, una basta.
    cloud=True: la voz de la nube, solo para lo que no habla de tu vida. Devuelve (muestras|None, duración)."""
    nube = cloud and who in tts.CLOUD
    voz = tts.voice_key(who, publico=True) if nube else tts.VOICES.get(who)
    k = key(text, voz, speed)
    k_piper = key(text, tts.VOICES.get(who), speed)
    rel = str(dst.relative_to(AUDIO))
    old = manifest.get(rel)
    hecho = lambda kk: old and old['k'] == kk and dst.exists() and not force  # noqa: E731
    # una frase que salió mal con tres intentos se reintenta UNA vez más con seis (Piper varía en cada pasada; la nube, no)
    retry_bad = qa is not None and old and old.get('wer', 0) > BAD_WER and not old.get('six') and not nube
    if hecho(k) and not retry_bad:
        return None, old['dur']
    de_nube = None
    if nube:
        de_nube = Nube.say(text, who, speed)
        if de_nube is None:   # hoy con Piper; con otra clave, para que la noche que vuelva la nube se rehaga
            nube, k = False, k_piper
            if hecho(k):
                return None, old['dur']
    tries = 6 if retry_bad or (old and old.get('wer', 0) > BAD_WER) else 3
    if nube:
        tries = 1
    best = None
    for _ in range(tries if qa is not None else 1):
        x = de_nube if nube else tts.piper(text, who, speed)
        if qa is None:
            best = (0, x, '')
            break
        tts.to_wav(x, TMP_WAV)
        w, heard = Asr.wer(str(TMP_WAV), text, names)
        if best is None or w < best[0]:
            best = (w, x, heard)
        if w <= 0.1:
            break
    w, x, heard = best
    used = who
    # el narrador no es un personaje: si su voz no se entiende ni con seis intentos, lee la voz clara (talesyntese)
    if qa is not None and w > BAD_WER and who in RESERVA and not nube:
        for _ in range(3):
            y = tts.piper(text, RESERVA[who], speed)
            tts.to_wav(y, TMP_WAV)
            w2, heard2 = Asr.wer(str(TMP_WAV), text, names)
            if w2 < w:
                w, x, heard, used = w2, y, heard2, RESERVA[who]
            if w <= 0.1:
                break
    dur = tts.to_mp3(x, dst)
    entry = {'k': k, 'dur': dur}
    if qa is not None:
        entry['wer'] = w
        entry['six'] = tries == 6
        if used != who:
            entry['voz'] = used
        if w > BAD_WER:
            qa.append({'file': rel, 'who': who, 'text': text, 'heard': heard, 'wer': w})
    manifest[rel] = entry
    return x, dur


def build_episode(src, manifest, qa, force):
    ep = json.loads(src.read_text())
    eid = ep['id']
    speed = norsk.LEVELS[ep['meta']['level']]['speed']
    d = AUDIO / eid
    xs, starts, t = [], [], 0.0
    changed = False
    names = [g['w'] for g in ep['glossary'] if g['pos'] == 'nombre']
    for i, line in enumerate(ep['lines']):
        x, dur = clip(line['no'], line['who'], speed, d / f'{i:02d}.mp3', manifest, qa, force, names, cloud=True)
        changed |= x is not None
        line['audio'] = f'audio/{eid}/{i:02d}.mp3'
        line['dur'] = dur
    # el episodio entero: las frases con pausas (más larga al cambiar de voz) y dónde empieza cada una
    full = d / 'full.mp3'
    if changed or force or not full.exists() or f'{eid}/full.mp3' not in manifest:
        prev = None
        for i, line in enumerate(ep['lines']):
            x = tts.load_mp3(d / f'{i:02d}.mp3')
            if prev is not None:
                gap = PAUSE_SAME if prev == line['who'] else PAUSE_TURN
                xs.append(tts.silence(gap))
                t += gap
            starts.append(round(t, 2))
            xs.append(x)
            t += len(x) / tts.SR
            prev = line['who']
        import numpy as np
        dur = tts.to_mp3(np.concatenate([tts.silence(0.3)] + xs + [tts.silence(0.5)]), full)
        starts = [round(s + 0.3, 2) for s in starts]
        manifest[f'{eid}/full.mp3'] = {'k': 'full', 'dur': dur, 'starts': starts}
    fm = manifest[f'{eid}/full.mp3']
    for line, s in zip(ep['lines'], fm['starts']):
        line['t'] = s
    sp = ep['speak']
    # hablan de tu vida, a diferencia de la serie: a la nube solo con tts.CLOUD_PERSONAL
    _, qd = clip(sp['q_no'], 'tutor', speed, d / 'q.mp3', manifest, qa, force, cloud=tts.CLOUD_PERSONAL)
    _, md = clip(sp['model_no'], 'tutor', speed, d / 'model.mp3', manifest, qa, force, cloud=tts.CLOUD_PERSONAL)
    sp['q_audio'], sp['model_audio'] = f'audio/{eid}/q.mp3', f'audio/{eid}/model.mp3'
    ep['audio'] = {'full': f'audio/{eid}/full.mp3', 'dur': fm['dur']}
    ep['level'] = ep['meta']['level']
    ep['focus'] = ep.pop('focus_es')
    meta = ep.pop('meta')
    ep['coverage'] = meta.get('coverage')
    (DATA / 'episodes').mkdir(parents=True, exist_ok=True)
    (DATA / 'episodes' / f'{eid}.json').write_text(json.dumps(ep, ensure_ascii=False))
    return {'id': eid, 'n': ep['n'], 'level': ep['level'], 'title_no': ep['title_no'], 'title_es': ep['title_es'],
            'dur': fm['dur'], 'words': sum(len(norsk.words(l['no'])) for l in ep['lines'])}


def build_diag(src, manifest, qa, force):
    dg = json.loads(src.read_text())
    did = src.stem
    for i, c in enumerate(dg['listening']):
        _, dur = clip(c['no'], c.get('who', 'tutor'), c.get('speed', 1.0), AUDIO / did / f'l{i}.mp3', manifest, qa, force)
        c['audio'], c['dur'] = f'audio/{did}/l{i}.mp3', dur
    for i, w in enumerate(dg['words']):
        _, dur = clip(w['w'], 'tutor', 1.0, AUDIO / did / f'w{i}.mp3', manifest, None, force)
        w['audio'] = f'audio/{did}/w{i}.mp3'
    sp = dg['speaking']
    _, _ = clip(sp['q_no'], 'tutor', 1.1, AUDIO / did / 'q.mp3', manifest, qa, force)
    sp['q_audio'] = f'audio/{did}/q.mp3'
    (DATA / 'diag').mkdir(parents=True, exist_ok=True)
    (DATA / 'diag' / f'{did}.json').write_text(json.dumps(dg, ensure_ascii=False))
    return did


def first_unheard():
    """El episodio que toca. Sin BD (una copia recién hecha): el primero."""
    if not config.DB.exists():   # sqlite3.connect la crearía vacía
        return 1
    try:
        return plan.generation_target()[0]
    except (OSError, ValueError, sqlite3.Error):
        return 1


def nube_al_dia():
    """¿Hay que avisar? Una noche sin la nube es normal; varias seguidas, no."""
    if Nube.usada and not Nube.caida:
        NUBE_FILE.unlink(missing_ok=True)
    if not Nube.caida:
        return True
    if not NUBE_FILE.exists():
        NUBE_FILE.parent.mkdir(exist_ok=True)
        NUBE_FILE.write_text(dt.date.today().isoformat())
    return (dt.date.today() - dt.date.fromisoformat(NUBE_FILE.read_text().strip())).days < AVISA_DIAS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-qa', action='store_true')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--piper', action='store_true')
    a = ap.parse_args()
    Nube.caida = a.piper
    t0 = time.time()
    if not a.no_qa and not Asr.available():
        print(f'sin modelo del reconocedor ({ASR_DIR}): publico sin comprobar las voces, como con --no-qa', flush=True)
        a.no_qa = True
    TMP_WAV.parent.mkdir(exist_ok=True)
    config.STATE.mkdir(exist_ok=True)
    first = first_unheard()
    AUDIO.mkdir(parents=True, exist_ok=True)
    mf = AUDIO / 'manifest.json'
    manifest = json.loads(mf.read_text()) if mf.exists() else {}
    qa = None if a.no_qa else []
    eps, waiting = [], []
    for src in sorted((CONTENT / 'episodes').glob('ep-*.json')):
        Nube.reserva = a.piper or int(src.stem[3:]) < first + CERCA
        try:
            eps.append(build_episode(src, manifest, qa, a.force))
        except SinNube:   # se publica lo que hay; este espera a la noche siguiente
            waiting.append(src.stem)
        mf.write_text(json.dumps(manifest, indent=0))
    diags = [build_diag(src, manifest, qa, a.force) for src in sorted(CONTENT.glob('diagnostico-*.json'))]
    mf.write_text(json.dumps(manifest, indent=0))
    (DATA / 'index.json').write_text(json.dumps({'episodes': eps, 'diag': diags}, ensure_ascii=False))
    if qa is not None:
        old = json.loads(QA_FILE.read_text()) if QA_FILE.exists() else []
        files = {q['file'] for q in qa}
        QA_FILE.write_text(json.dumps([q for q in old if q['file'] not in files] + qa, ensure_ascii=False, indent=1))
        for q in qa:
            print(f"  ¿se entiende? {q['file']} ({q['who']}, {q['wer']:.0%} perdido): «{q['text']}» → «{q['heard']}»")
    print(f'{len(eps)} episodios, {len(diags)} diagnósticos en {time.time() - t0:.0f}s')
    if waiting:
        print(f"sin voz de la nube; esperan a la noche siguiente (o a build.py --piper): {', '.join(waiting)}")
    if not a.piper and not nube_al_dia():
        sys.exit(f'la voz de la nube lleva desde {NUBE_FILE.read_text().strip()} sin contestar: '
                 'build.py --piper lo hace todo con Piper (ver el README)')


if __name__ == '__main__':
    main()
