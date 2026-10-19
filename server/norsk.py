"""Utilidades de texto noruego: palabras, frecuencia (subtítulos de OpenSubtitles) y comparación frase a frase."""
import re
import sys
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORD = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*")

# Nivel de cada episodio: lo que se escribe (líneas, palabras) y a qué velocidad se lee
LEVELS = {
    'A1':  {'lines': (8, 12),  'words': (50, 90),   'max_line': 10, 'new': 6,  'speed': 1.15},
    'A1+': {'lines': (10, 14), 'words': (80, 125),  'max_line': 12, 'new': 7,  'speed': 1.10},
    'A2':  {'lines': (12, 16), 'words': (110, 170), 'max_line': 14, 'new': 8,  'speed': 1.05},
    'A2+': {'lines': (14, 18), 'words': (150, 210), 'max_line': 16, 'new': 9,  'speed': 1.0},
    'B1':  {'lines': (14, 20), 'words': (180, 260), 'max_line': 18, 'new': 10, 'speed': 1.0},
}
ORDER = list(LEVELS)

# Los nombres propios de la serie (content/serie.md): los comprobadores de vocabulario los dejan pasar aunque no estén en
# el diccionario. Los de quien aprende salen de su perfil (server/perfil.py).
SERIE = ['Mateo', 'Ingrid', 'Siri', 'Lars', 'Ola', 'Kari', 'Pus', 'Oslo', 'Bilbao', 'Gardermoen', 'Grünerløkka', 'Løkka',
         'Spania', 'Norge', 'Bergen', 'Hjørnet', 'Rema']


def words(text):
    return WORD.findall(text or '')


def norm(w):
    return w.lower().strip("-'")


@lru_cache(maxsize=1)
def freq_rank():
    """palabra → puesto en la lista de frecuencia (1 = la más frecuente). Vacío si falta la lista (ver el README)."""
    out = {}
    path = ROOT / 'content' / 'freq-no-50k.txt'
    if not path.exists():
        print(f'aviso: falta {path.relative_to(ROOT)} (FrequencyWords, ver el README): sin cifras de frecuencia',
              file=sys.stderr)
        return out
    with open(path, encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            w = line.split(' ', 1)[0]
            out.setdefault(w, i)
    return out


def coverage(lines, names=()):
    """Parte de las palabras (sin nombres propios) que está entre las 1.000 y las 2.000 más frecuentes."""
    rank = freq_rank()
    skip = {n.lower() for n in names}
    toks = [norm(w) for line in lines for w in words(line) if norm(w) not in skip]
    if not toks:
        return {'top1k': 0, 'top2k': 0, 'rare': []}
    r = [rank.get(t, 99999) for t in toks]
    return {'top1k': round(sum(x <= 1000 for x in r) / len(r), 3),
            'top2k': round(sum(x <= 2000 for x in r) / len(r), 3),
            'rare': sorted({t for t, x in zip(toks, r) if x > 5000})}


def lev(a, b):
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return d[-1]


def near(a, b):
    """Casi la misma palabra («nye» por «ny», «kommer» por «komme»): misma inicial y a una letra (dos si es larga)."""
    return bool(a and b) and a[0] == b[0] and lev(a, b) <= (1 if max(len(a), len(b)) < 7 else 2)


def align(target, heard):
    """Compara la frase que había que repetir con lo que entendió el reconocedor (distancia de edición sobre
    palabras). Cada palabra del objetivo sale con ok (igual), near (casi igual) o ninguna, y el índice `h` de la
    palabra oída con la que casa."""
    t = words(target)
    tn = [norm(w) for w in t]
    hn = [norm(w) for w in words(heard)]
    n, m = len(tn), len(hn)
    sub = lambda i, j: 0 if tn[i] == hn[j] else (0.6 if near(tn[i], hn[j]) else 1)  # noqa: E731
    d = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + sub(i - 1, j - 1))
    res = [(None, None)] * n
    i, j = n, m
    while i > 0 and j > 0:
        c = sub(i - 1, j - 1)
        if c < 1 and abs(d[i][j] - (d[i - 1][j - 1] + c)) < 1e-9:
            res[i - 1] = ('ok' if c == 0 else 'near', j - 1)
            i, j = i - 1, j - 1
        elif abs(d[i][j] - (d[i - 1][j - 1] + 1)) < 1e-9:
            i, j = i - 1, j - 1
        elif abs(d[i][j] - (d[i - 1][j] + 1)) < 1e-9:
            i -= 1
        else:
            j -= 1
    return [{'w': w, 'ok': r == 'ok', 'near': r == 'near', 'h': h} for w, (r, h) in zip(t, res)]


def wer(target, heard, ignore=()):
    """Parte de las palabras del objetivo que el reconocedor no oyó (sin contar `ignore`: nombres propios,
    que nb-whisper no conoce y fallaría aunque estén bien dichos)."""
    skip = {norm(w) for w in ignore}
    a = [x for x in align(target, heard) if norm(x['w']) not in skip]
    return round(1 - sum(x['ok'] for x in a) / max(1, len(a)), 3)


def parecida(said, no, umbral=0.65):
    """¿Eso es un intento de esa frase? «jeg er ana» de «Jeg heter Ana», sí; «ovenfor kommer det fra» de «Jeg kommer fra
    Spania», no: lo ha entendido mal el reconocedor, y enseñarlo tachado no le dice nada."""
    a, b = (' '.join(norm(w) for w in words(x)) for x in (said or '', no or ''))
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= umbral
