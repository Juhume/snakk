#!/usr/bin/env python3
"""Pruebas de build/build.py sin red, sin reconocedor y sin voces de verdad: qué se rehace, y qué pasa si la nube no contesta.
   venv/bin/python build/test_build.py"""
import atexit, json, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
TMP = Path(tempfile.mkdtemp(prefix='build-'))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
import numpy as np   # noqa: E402
import build as B    # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


B.AUDIO = TMP / 'audio'
B.DATA = TMP / 'data'
B.CONTENT = TMP / 'content'
B.TMP_WAV = TMP / 'qa.wav'
B.QA_FILE = TMP / 'qa.json'
B.NUBE_FILE = TMP / 'nube-caida'
(B.CONTENT / 'episodes').mkdir(parents=True)
calls = {'cloud': 0, 'piper': 0, 'asr': 0}
state = {'up': True, 'wer': 0.0}


def cloud(text, who, speed):
    calls['cloud'] += 1
    if not state['up']:
        raise OSError('sin Microsoft')
    return np.zeros(2205, dtype=np.float32)


def piper(text, who='tutor', speed=1.0):
    calls['piper'] += 1
    return np.zeros(2205, dtype=np.float32)


def wer(path, text, names=()):
    calls['asr'] += 1
    return state['wer'], 'oído'


B.tts.cloud = cloud
B.tts.piper = piper
B.Asr.wer = staticmethod(wer)
B.Asr.available = staticmethod(lambda: True)   # el reconocedor falso cuenta como instalado
B.time.sleep = lambda s: None


def reset():
    for k in calls:
        calls[k] = 0
    B.Nube.caida = B.Nube.usada = B.Nube.reserva = False


# --- una frase de la nube que el reconocedor entiende mal: se rehace una vez, no cada noche
d = B.AUDIO / 'x' / 'a.mp3'
manifest = {}
reset()
state['wer'] = 0.43
qa = []
B.clip('Ha ha, det er kaldt', 'siri', 1.15, d, manifest, qa, False, cloud=True)
check('la nube: una pasada', calls['cloud'], 1)
check('...y queda apuntada', len(qa), 1)
reset()
B.clip('Ha ha, det er kaldt', 'siri', 1.15, d, manifest, [], False, cloud=True)
check('la noche siguiente no se rehace (saldría igual)', calls, {'cloud': 0, 'piper': 0, 'asr': 0})

# --- Piper sí varía: la reintenta una vez con seis, y ya
d2 = B.AUDIO / 'x' / 'b.mp3'
reset()
B.clip('Jeg heter Ana', 'tutor', 1.0, d2, manifest, [], False)
check('sin cloud=True no se toca la nube', (calls['cloud'], calls['piper']), (0, 3))
reset()
B.clip('Jeg heter Ana', 'tutor', 1.0, d2, manifest, [], False)
check('Piper: un reintento con seis', calls['piper'], 6)
reset()
B.clip('Jeg heter Ana', 'tutor', 1.0, d2, manifest, [], False)
check('...y no más', calls['piper'], 0)

# --- la nube no contesta
state.update(up=False, wer=0.0)
d3 = B.AUDIO / 'x' / 'c.mp3'
reset()
try:
    B.clip('En ny linje', 'siri', 1.15, d3, manifest, [], False, cloud=True)
    check('episodio lejano: espera', False, True)
except B.SinNube:
    check('episodio lejano: espera', True, True)
check('...sin dejar nada en caché', str(d3.relative_to(B.AUDIO)) in manifest, False)
check('no se insiste más esta noche', (B.Nube.caida, calls['cloud']), (True, 2))
reset()
B.Nube.reserva = True
B.clip('En ny linje', 'siri', 1.15, d3, manifest, [], False, cloud=True)
check('episodio cercano: con Piper', (calls['piper'], d3.exists()), (1, True))
reset()
B.Nube.reserva = True
B.Nube.caida = True
B.clip('En ny linje', 'siri', 1.15, d3, manifest, [], False, cloud=True)
check('otra noche sin nube: el de Piper vale', calls, {'cloud': 0, 'piper': 0, 'asr': 0})
state['up'] = True
reset()
B.clip('En ny linje', 'siri', 1.15, d3, manifest, [], False, cloud=True)
check('vuelve la nube: se rehace con su voz', (calls['cloud'], calls['piper']), (1, 0))
reset()
B.clip('En ny linje', 'siri', 1.15, d3, manifest, [], False, cloud=True)
check('...una vez', calls['cloud'], 0)

# --- la pasada entera: se publica lo que hay, y falla la unit solo si la nube lleva noches sin contestar
def episode(n):
    return {'id': f'ep-{n:03d}', 'n': n, 'title_no': 't', 'title_es': 't', 'focus_es': 'f', 'meta': {'level': 'A1'}, 'glossary': [],
            'lines': [{'no': f'Linje {n}', 'who': 'siri'}], 'speak': {'q_no': 'Hei?', 'q_es': 'q', 'model_no': 'Hei.', 'model_es': 'm'}}


for n in range(1, 9):
    (B.CONTENT / 'episodes' / f'ep-{n:03d}.json').write_text(json.dumps(episode(n)))
B.first_unheard = lambda: 2
state.update(up=False, wer=0.0)
sys.argv = ['build.py']
reset()
B.main()
pub = [e['n'] for e in json.loads((B.DATA / 'index.json').read_text())['episodes']]
check('sin nube: se publican los cercanos, con Piper', pub, [1, 2, 3, 4])
check('...se apunta desde cuándo', B.NUBE_FILE.exists(), True)
B.NUBE_FILE.write_text('2026-01-01')
reset()
try:
    B.main()
    check('varias noches sin nube: la unit falla y avisa', False, True)
except SystemExit as e:
    check('varias noches sin nube: la unit falla y avisa', 'sin contestar' in str(e), True)
pub = [e['n'] for e in json.loads((B.DATA / 'index.json').read_text())['episodes']]
check('...pero ya ha publicado lo que hay', pub, [1, 2, 3, 4])
sys.argv = ['build.py', '--piper']
reset()
B.main()   # sin SystemExit: con --piper la nube no se espera
pub = [e['n'] for e in json.loads((B.DATA / 'index.json').read_text())['episodes']]
check('--piper: todos, con Piper y sin preguntar a la nube', (pub, calls['cloud']), (list(range(1, 9)), 0))
sys.argv = ['build.py']
state['up'] = True
reset()
B.main()
pub = [e['n'] for e in json.loads((B.DATA / 'index.json').read_text())['episodes']]
check('vuelve la nube: todos', pub, list(range(1, 9)))
check('...y se borra la marca', B.NUBE_FILE.exists(), False)

# --- lo que habla de tu vida no sale de casa por olvidarse de un parámetro
reset()
state['up'] = True
real_piper_called = []
B.tts.synth('Jeg heter Ana', 'tutor', 1.0)
check('synth sin más: Piper', (calls['cloud'], calls['piper']), (0, 1))
check('voice_key sin más: la local', B.tts.voice_key('tutor'), B.tts.VOICES['tutor'])
check('voice_key de la serie: la nube', B.tts.voice_key('siri', publico=True)[0], 'nb-NO-PernilleNeural')

# --- escribir un mp3 no deja a medias a quien lo lee
mp3 = TMP / 'f.mp3'
mp3.write_bytes(b'el anterior')
sub = B.tts.subprocess.run
seen = []


def spy(cmd, **k):
    seen.append(mp3.read_bytes())   # mientras ffmpeg escribe, el de siempre sigue entero
    return sub(cmd, **k)


B.tts.subprocess.run = spy
B.tts.to_mp3(np.zeros(2205, dtype=np.float32), mp3)
B.tts.subprocess.run = sub
check('mp3: se sustituye de una vez', (seen, mp3.read_bytes()[:11] != b'el anterior'), ([b'el anterior'], True))
check('...sin restos', [p.name for p in TMP.glob('.f*')], [])

print('FALLOS:', fails)
sys.exit(1 if fails else 0)
