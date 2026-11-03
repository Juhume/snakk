"""Léxico noruego en solo lectura: lemas (Ordbank), pronunciación y tono (NB Uttale, este), sílabas.

La base la construye build/data/lex_build.py y vive en data/lex.sqlite (o $SNAKK_LEX), fuera del backup.
Si no está, `available()` da False y lo demás lanza sqlite3.OperationalError: que el servidor decida, no hay datos
falsos. Sin estado: se puede usar desde varios hilos (una conexión por hilo) y no se carga nada en memoria.

Mayúsculas: una forma en minúsculas ve antes lo escrito tal cual («i» la preposición, no «I» el pronombre antiguo);
si no hay, cualquier grafía («oslo» → Oslo). Una forma con mayúscula ve además la minúscula («Han» a principio de
frase es «han», aunque exista el apellido).
"""
import os
import re
import sqlite3
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config   # noqa: E402 — carga el .env

PATH = os.environ.get('SNAKK_LEX') or str(config.LEX)
WORD = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*")
VOWELS = re.compile(r'[aeiouyæøåàáâäéèêëíìîïóòôöúùûü]+')
NAME_POS = 'PM'
_local = threading.local()


def available():
    return Path(PATH).is_file()


def _db():
    db = getattr(_local, 'db', None)
    if db is None:
        # immutable: la base no cambia mientras se usa (se reemplaza entera con un rename) y no deja ficheros al lado
        db = _local.db = sqlite3.connect(f'{Path(PATH).resolve().as_uri()}?mode=ro&immutable=1')
        db.row_factory = sqlite3.Row
    return db


def _elige(filas, form):
    """Aplica la regla de mayúsculas a filas con columnas `form` (minúscula) y `orig` (grafía si es otra)."""
    exactas = [f for f in filas if (f['orig'] or f['form']) == form]
    if form != form.lower():
        minus = [f for f in filas if f['orig'] is None]
        return exactas + [f for f in minus if f not in exactas]
    return exactas or filas


def lemmas(form):
    """Lecturas de una forma, la más frecuente en NoTa primero: [{'lemma', 'pos', 'feats', 'src'}].

    Una fila por lema, categoría y rasgos. `src`: BOB/IBM/NAOB… (Ordbank 2026), 'ordbank2005' u 'uttale'.
    """
    filas = _db().execute(
        """SELECT l.form, l.orig, m.lemma, m.pos, f.feats, s.src, COALESCE(q.count, 0) AS n
           FROM lectura l JOIN lemma m ON m.id = l.lemma_id
           LEFT JOIN feat f ON f.id = l.feat_id LEFT JOIN src s ON s.id = l.src_id
           LEFT JOIN lemma_freq q ON q.lemma = m.lemma AND q.pos = m.pos
           WHERE l.form = ?""", (form.lower(),)).fetchall()
    out, vistas = [], set()
    for f in sorted(_elige(filas, form), key=lambda f: (-f['n'], f['lemma'], f['pos'])):
        k = (f['lemma'], f['pos'], f['feats'])
        if k not in vistas:
            vistas.add(k)
            out.append({'lemma': f['lemma'], 'pos': f['pos'], 'feats': f['feats'] or '', 'src': f['src'] or ''})
    return out


def pron(form):
    """Pronunciaciones del este: [{'nofabet', 'ipa', 'tone', 'syllables', 'pos', 'style'}], la habitual primero.

    Orden: clases cerradas, verbos, adjetivos, nombres comunes y nombres propios («er» es antes verbo que la letra).
    `tone`: 1 o 2, 0 si la pronunciación es átona. `style`: 'both', 'spoken' o 'written'. `pos`: etiqueta del NST
    (VB, NN, 'PM|person|SUR'…).
    """
    filas = _db().execute('SELECT * FROM pron WHERE form = ? ORDER BY orden', (form.lower(),)).fetchall()
    estilo = {1: 'spoken', 2: 'written', 3: 'both'}
    out, vistas = [], set()
    for f in _elige(filas, form):
        if f['nofabet'] not in vistas:
            vistas.add(f['nofabet'])
            out.append({'nofabet': f['nofabet'], 'ipa': f['ipa'], 'tone': f['tone'], 'syllables': f['syllables'],
                        'pos': f['pos'] or '', 'style': estilo[f['estilo']]})
    return out


def known(form, names=True):
    """¿Es una palabra atestiguada? En una Ordbank o en NB Uttale con categoría (las filas sin ella traen erratas).

    Con names=False, un nombre propio no cuenta como palabra.
    """
    k = form.lower()
    db = _db()
    if db.execute('SELECT 1 FROM lectura WHERE form = ? LIMIT 1', (k,)).fetchone():
        return True
    cond = "pos IS NOT NULL" if names else "pos IS NOT NULL AND pos NOT LIKE 'PM%'"
    return db.execute(f'SELECT 1 FROM pron WHERE form = ? AND {cond} LIMIT 1', (k,)).fetchone() is not None


def is_name(form):
    """Solo existe como nombre propio: está en NB Uttale con PM y no como palabra común ni en las Ordbank."""
    k = form.lower()
    db = _db()
    if db.execute('SELECT 1 FROM lectura WHERE form = ? LIMIT 1', (k,)).fetchone():
        return False
    pos = [r[0] for r in db.execute('SELECT DISTINCT pos FROM pron WHERE form = ? AND pos IS NOT NULL', (k,))]
    return bool(pos) and all(p.startswith(NAME_POS) for p in pos)


def _vocal_groups(word):
    """Sílabas de una palabra desconocida: grupos de vocales. Se equivoca con los hiatos («Maria» = 2, son 3)."""
    return max(1, len(VOWELS.findall(word.lower())))


def _syllables_word(word):
    p = pron(word)
    if p:
        return p[0]['syllables']
    if '-' in word or "'" in word:
        return sum(_syllables_word(t) for t in re.split(r"[-']", word) if t)
    return _vocal_groups(word)


def syllables(text):
    """Sílabas de un texto según la pronunciación del este; las palabras desconocidas, por grupos de vocales.

    Las cifras no cuentan: en los textos de Snakk los números van escritos con letras.
    """
    return sum(_syllables_word(w) for w in WORD.findall(text or ''))
