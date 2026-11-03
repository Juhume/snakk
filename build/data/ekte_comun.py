"""NB Samtale: leer una transcripción tal como la escribe el corpus y puntuarla. Lo usan los tres pasos de ekte_*.

Notación del corpus (README y lo que aparece en metadata.jsonl):
  dokker\\dere      lo dicho \\ forma normativa (en las transcripciones bm, la normativa es bokmål)
  %eee %emm %mmm %heh %ttt   titubeo, risa, chasquido
  %unint %overlapping %foreign %music %noise %qqq    algo que no se entiende, otra voz encima, otra lengua…
  s£ ha£           arranque en falso
  D_N_A  i_hvert_fall   letras sueltas o varias palabras dichas como una
"""
import contextlib
import fcntl
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'server'))
import comun  # noqa: E402

ZIP = comun.RAW / 'samtale/nb_samtale.zip'
META = comun.RAW / 'samtale/x/nb_samtale/metadata.jsonl'
TRABAJO = comun.NORSK / 'ekte'
CANDIDATOS = TRABAJO / 'candidatos.jsonl'
ASR = TRABAJO / 'asr.jsonl'
SALIDA = comun.CONTENT / 'ekte' / 'clips.jsonl'
AUDIO = comun.ROOT / 'www-ekte'
ES = comun.CONTENT / 'ekte' / 'es.jsonl'      # traducciones: va en git, cuesta rehacerlas y no salen iguales
HEAVY = comun.NORSK / 'heavy.lock'            # el mismo candado que build/medida.py

TITUBEOS = {'eee', 'emm', 'mmm', 'heh', 'ttt'}
PROBLEMAS = {'unint', 'overlapping', 'foreign', 'music', 'noise', 'qqq'}
PUNT = '.,?!:;–-'
PAL = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*")


@contextlib.contextmanager
def pesado():
    """Lo que come CPU o RAM, de uno en uno con lo demás que se esté construyendo en el servidor."""
    with open(HEAVY, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def lee_transcripcion(raw):
    """→ {'dicho': [...], 'bokmal': [...], 'pares': [(dicho, bokmål)], 'titubeos': n, 'problemas': n, 'falsos': n,
    'letras': n, 'nombres': [palabras con mayúscula]}. `dicho` y `bokmal` van alineadas palabra a palabra salvo que una
    normalización cambie el número de palabras («hvert_fall\\iallfall»)."""
    out = {'dicho': [], 'bokmal': [], 'pares': [], 'titubeos': 0, 'problemas': 0, 'falsos': 0, 'letras': 0, 'nombres': []}
    for t in raw.split():
        t = t.strip(PUNT)
        if not t:
            continue
        if t.startswith('%'):
            tag = t[1:].lower()
            if tag in TITUBEOS:
                out['titubeos'] += 1
            else:
                out['problemas'] += 1       # lo que no se conozca también, por si acaso
            continue
        if t.endswith('£'):
            out['falsos'] += 1
            continue
        if '£' in t or '%' in t or re.search(r'\d', t):
            out['problemas'] += 1
            continue
        izq, _, dcha = t.partition('\\')
        dcha = dcha or izq
        if re.search(r'[A-ZÆØÅ]_', izq):      # D_N_A: letras sueltas
            out['letras'] += 1
            continue
        if izq != dcha:
            out['pares'].append((izq.replace('_', ' '), dcha.replace('_', ' ')))
        ws_i, ws_d = [PAL.findall(x.replace('_', ' ')) for x in (izq, dcha)]
        for w in ws_i:
            if w[0].isupper():
                out['nombres'].append(w)
        out['dicho'] += ws_i
        out['bokmal'] += ws_d
    return out
