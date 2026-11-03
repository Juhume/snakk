#!/usr/bin/env python3
"""Construye data/lex.sqlite: forma → lemas (Ordbank) y forma → pronunciación (NB Uttale, este).

La Ordbank 2026 es casi solo nombres, verbos y adjetivos: de las 100 formas más oídas de NoTa le faltan 22 (det, og,
på, som, at, til, av, hva…) y «ikke» solo sale como sustantivo. Por eso las clases cerradas se completan con la Ordbank
de 2005 (sbr-5, misma casa, CC BY 4.0) y, lo que aún falte, con la etiqueta de NB Uttale (lema = la propia forma).
Cada lectura guarda de dónde viene (`src`).

NB Uttale: las listas «spoken» y «written» del este van alineadas fila a fila y solo discrepan en ~16.000 filas casi
todas de nombres propios y grupos con retrofleja, así que se guarda una fila por variante con `estilo` (1 spoken,
2 written, 3 ambas). Las filas con POS en blanco son formas sin revisar, muchas erratas («ogvår», «tifeldig»): tienen
pronunciación pero `known()` no las da por buenas.

Idempotente: escribe en un temporal y renombra al acabar. Las ordenaciones de SQLite van a disco (/tmp es RAM).
"""
import csv
import io
import os
import sqlite3
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comun  # noqa: E402

ORDBANK = comun.RAW / 'ordbank/x/nob-fullforms-sources.tsv'
ORDBANK05 = comun.RAW / 'ordbank2005/o.tar.gz'
UTTALE = comun.RAW / 'uttale/x/nb_uttale_leksika'
SALIDA = comun.NORSK / 'lex.sqlite'
TMPDIR = comun.NORSK / 'tmp'

# Ordbank 2005 → etiquetas de la 2026. Lo demás (subst, verb, adj, abreviaturas, multipalabra) no se toma.
POS05 = {'adv': 'ADV', 'prep': 'ADP', 'konj': 'CCONJ', 'sbu': 'SCONJ', 'interj': 'INTJ', 'pron': 'PRON', 'det': 'DET',
         'inf': 'PART', 'henv': 'PRON'}
# NB Uttale (etiquetas del léxico NST) → las mismas
POS_UTT = {'AB': 'ADV', 'PP': 'ADP', 'KN': 'CCONJ', 'IN': 'INTJ', 'PN': 'PRON', 'DT': 'DET', 'RG': 'NUM', 'RO': 'NUM',
           'IE': 'PART'}

# Lecturas que faltan en todas las fuentes y hacen falta: sin esto «litt» solo sería el participio del verbo «lite» y
# «veldig» un adjetivo. Pocas y a mano (src='snakk').
EXTRA = [('litt', 'ADV'), ('helt', 'ADV'), ('videre', 'ADV'), ('veldig', 'ADV'), ('fort', 'ADV'), ('mer', 'ADV'),
         ('mest', 'ADV')]

ESQUEMA = """
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID;
CREATE TABLE lemma(id INTEGER PRIMARY KEY, lemma TEXT NOT NULL, pos TEXT NOT NULL, seg TEXT, fuente_id INTEGER);
CREATE TABLE feat(id INTEGER PRIMARY KEY, feats TEXT NOT NULL UNIQUE);
CREATE TABLE src(id INTEGER PRIMARY KEY, src TEXT NOT NULL UNIQUE);
CREATE TABLE lectura(form TEXT NOT NULL, orig TEXT, lemma_id INTEGER NOT NULL, feat_id INTEGER, src_id INTEGER);
CREATE TABLE pron(form TEXT NOT NULL, orig TEXT, pos TEXT, feat_id INTEGER, nofabet TEXT NOT NULL, ipa TEXT NOT NULL,
                  tone INTEGER NOT NULL, syllables INTEGER NOT NULL, estilo INTEGER NOT NULL, orden INTEGER NOT NULL);
CREATE TABLE lemma_freq(lemma TEXT NOT NULL, pos TEXT NOT NULL, count REAL NOT NULL, PRIMARY KEY(lemma, pos))
    WITHOUT ROWID;
"""


class Dic:
    """Tabla de valores repetidos (rasgos, fuentes) → entero, para que la base no pese el doble."""

    def __init__(self, db, tabla, col):
        self.db, self.tabla, self.col, self.d = db, tabla, col, {}

    def __call__(self, v):
        if not v:
            return None
        i = self.d.get(v)
        if i is None:
            i = self.d[v] = len(self.d) + 1
            self.db.execute(f'INSERT INTO {self.tabla}(id, {self.col}) VALUES (?, ?)', (i, v))
        return i


def orig_si_distinto(form, clave):
    return form if form != clave else None


def carga_ordbank(db, feat, src):
    """Ordbank 2026. Devuelve sus clases cerradas {(forma, lema, pos)} para no repetirlas desde la de 2005."""
    lemmas, vistas, n = {}, set(), 0
    with open(ORDBANK, encoding='utf8') as f:
        next(f)
        for linea in f:
            lid, lemma, seg, form, pos, feats, fuentes = linea.rstrip('\n').split('\t')
            k = (lid, lemma, pos)
            i = lemmas.get(k)
            if i is None:
                i = lemmas[k] = len(lemmas) + 1
                db.execute('INSERT INTO lemma VALUES (?, ?, ?, ?, ?)', (i, lemma, pos, seg or None, int(lid)))
            clave = form.lower()
            db.execute('INSERT INTO lectura VALUES (?, ?, ?, ?, ?)',
                       (clave, orig_si_distinto(form, clave), i, feat(feats), src(fuentes or 'ordbank')))
            if pos not in ('NOUN', 'VERB', 'ADJ'):
                vistas.add((clave, lemma.lower(), pos))
            n += 1
    comun.log(f'Ordbank 2026: {n} filas, {len(lemmas)} lemas')
    return vistas, len(lemmas)


def carga_ordbank05(db, feat, src, vistas, ultimo):
    """Clases cerradas de la Ordbank de 2005: lo que le falta a la 2026 («på», «som», «ikke» adverbio…)."""
    with tarfile.open(ORDBANK05) as t:
        grunn = {}
        with io.TextIOWrapper(t.extractfile('lemma.txt'), encoding='latin-1') as f:
            next(f)
            for linea in f:
                p = linea.rstrip('\n').split('\t')
                grunn[p[1]] = p[2]
        lemmas, n = {}, 0
        with io.TextIOWrapper(t.extractfile('fullformsliste.txt'), encoding='latin-1') as f:
            next(f)
            for linea in f:
                p = linea.rstrip('\n').split('\t')
                if len(p) < 9:
                    continue
                lid, form, tag, tildato = p[1], p[2], p[3].split(), p[7]
                pos = POS05.get(tag[0])
                if not pos or tildato != '4000' or ' ' in form or lid not in grunn:
                    continue
                lemma = grunn[lid]
                clave = form.lower()
                if (clave, lemma.lower(), pos) in vistas:
                    continue
                k = (lid, lemma, pos)
                i = lemmas.get(k)
                if i is None:
                    i = lemmas[k] = ultimo + len(lemmas) + 1
                    db.execute('INSERT INTO lemma VALUES (?, ?, ?, NULL, ?)', (i, lemma, pos, int(lid)))
                feats = ' '.join(x for x in tag[1:] if x not in ('normert', 'unormert'))
                db.execute('INSERT INTO lectura VALUES (?, ?, ?, ?, ?)',
                           (clave, orig_si_distinto(form, clave), i, feat(feats), src('ordbank2005')))
                n += 1
    comun.log(f'Ordbank 2005: {n} filas de clase cerrada, {len(lemmas)} lemas')
    return ultimo + len(lemmas)


def tono_y_silabas(nofabet):
    """En NOFABET cada vocal o consonante silábica lleva dígito: 0 átona, 1 tono 1, 2 tono 2, 3 secundario."""
    digitos = [t[-1] for t in nofabet.split() if t[-1].isdigit()]
    tono = next((int(d) for d in digitos if d in '12'), 0)
    return tono, len(digitos)


def rango_pos(pos):
    if pos in POS_UTT:
        return 0
    if pos.startswith('PM'):
        return 5
    return {'VB': 1, 'JJ': 2, 'NN': 3}.get(pos, 4)


def carga_uttale(db, feat):
    """Una fila por (forma, pos, pronunciación). `orden` pone delante lo que se dice de verdad: el fichero da primero
    «er» y «en» como la letra (dos sílabas), y las filas sin rasgos («|||FEM», entradas viejas del NST) traen a veces
    el tono mal (boka con tono 2)."""
    vistas, n, ambas = set(), 0, 0
    with open(UTTALE / 'e_spoken_pronunciation_lexicon.csv', encoding='utf8', newline='') as a, \
            open(UTTALE / 'e_written_pronunciation_lexicon.csv', encoding='utf8', newline='') as b:
        ra, rb = csv.reader(a), csv.reader(b)
        next(ra), next(rb)
        for fa, fb in zip(ra, rb):
            if fa[0] != fb[0]:
                raise SystemExit(f'spoken y written desalineadas: {fa[0]!r} {fb[0]!r}')
            for fila, estilo in (((fa, 1), (fb, 2)) if fa[5] != fb[5] else ((fa, 3),)):
                form, pos, feats, nof, ipa = fila[0], fila[1], fila[2], fila[5], fila[6]
                k = hash((form, pos, nof))   # ~60 MB para 820.000 filas; con las tuplas enteras, cuatro veces más
                if k in vistas:
                    continue
                vistas.add(k)
                clave = form.lower()
                tono, sil = tono_y_silabas(nof)
                orden = n + 10_000_000 * (2 * rango_pos(pos) + feats.startswith('|||'))
                db.execute('INSERT INTO pron VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                           (clave, orig_si_distinto(form, clave), pos or None, feat(feats), nof, ipa, tono, sil,
                            estilo, orden))
                n += 1
                ambas += estilo == 3
    comun.log(f'NB Uttale este: {n} filas, {ambas} iguales en spoken y written')


def completa_con_uttale(db, feat, src, ultimo):
    """Formas de clase cerrada que están en NB Uttale y en ninguna Ordbank: lema = la forma. Sirve para no perder
    «derre» ni «så» si alguna vez faltan; se etiquetan src='uttale' para poder ignorarlas."""
    filas = db.execute("""SELECT DISTINCT p.form, p.pos FROM pron p
                          WHERE p.pos IN ('AB','PP','KN','IN','PN','DT','RG','RO','IE')
                            AND p.orig IS NULL
                            AND NOT EXISTS (SELECT 1 FROM lectura l WHERE l.form = p.form)""").fetchall()
    n = 0
    for form, pos in filas:
        ultimo += 1
        db.execute('INSERT INTO lemma VALUES (?, ?, ?, NULL, NULL)', (ultimo, form, POS_UTT[pos]))
        db.execute('INSERT INTO lectura VALUES (?, NULL, ?, NULL, ?)', (form, ultimo, src('uttale')))
        n += 1
    comun.log(f'Completado desde NB Uttale: {n} formas')
    for form, pos in EXTRA:
        ultimo += 1
        db.execute('INSERT INTO lemma VALUES (?, ?, ?, NULL, NULL)', (ultimo, form, pos))
        db.execute('INSERT INTO lectura VALUES (?, NULL, ?, NULL, ?)', (form, ultimo, src('snakk')))


def main():
    t0 = time.time()
    TMPDIR.mkdir(parents=True, exist_ok=True)
    os.environ['SQLITE_TMPDIR'] = str(TMPDIR)
    tmp = SALIDA.with_suffix('.tmp')
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-65536; PRAGMA temp_store=1;'
                     + ESQUEMA)
    feat, src = Dic(db, 'feat', 'feats'), Dic(db, 'src', 'src')
    vistas, ultimo = carga_ordbank(db, feat, src)
    ultimo = carga_ordbank05(db, feat, src, vistas, ultimo)
    del vistas
    db.commit()
    carga_uttale(db, feat)
    db.commit()
    db.executescript('CREATE INDEX i_lectura ON lectura(form); CREATE INDEX i_pron ON pron(form, orden);')
    completa_con_uttale(db, feat, src, ultimo)
    db.executemany('INSERT INTO meta VALUES (?, ?)', [
        ('ordbank', '20260915_norsk_ordbank_nob (CC BY)'),
        ('ordbank2005', '20220201_norsk_ordbank_nob_2005, solo clases cerradas (CC BY 4.0)'),
        ('uttale', 'NB Uttale 1.0, e_spoken + e_written (CC0)'),
        ('creado', time.strftime('%Y-%m-%d %H:%M')),
    ])
    db.commit()
    db.execute('ANALYZE')
    db.commit()
    db.close()
    tmp.replace(SALIDA)
    print(f'{SALIDA}: {SALIDA.stat().st_size / 1e6:.0f} MB en {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
