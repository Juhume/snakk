#!/usr/bin/env python3
"""Frecuencia por lema de NoTa: content/lemmas-nota.tsv y la tabla lemma_freq de lex.sqlite.

Una forma puede ser de varios lemas y sin etiquetador no se sabe cuál en cada aparición, así que se REPARTE (EM): cada
forma da su recuento a sus lecturas en proporción a lo que pesa cada lema, que es lo que ya recibe, e iterando hasta
que se asienta. «var» acaba entero en «være» porque «er», «være» y «vært» solo pueden ser de ahí. Lo que se lleve menos
del 5 % de una forma vuelve a las demás, para no llenar la lista de lecturas fantasma.

Sin ayuda el EM se equivoca de forma sistemática: el imperativo de verbos raros se come a los nombres («folk» → folke,
«del» → dele), y las palabras de diccionario a las de uso («holdt» interjección, «vann» adverbio). De ahí:
  · pesos de partida (peso_lectura): lema escrito igual que la forma ×3, imperativo y pasiva casi nada, palabras
    gramaticales ×5, lemas solo de NAOB o IBM (diccionarios grandes con mucha rareza) ×0,1-0,2;
  · A_MANO: las ~100 formas frecuentes en las que eso no basta, repartidas a ojo (revisado el top 1.500 de ambiguas;
    el resto va sin revisar). Son criterio, no medida: «si» 85 % verbo, «så» 90 % adverbio…

Mismo lema en varias clases cerradas (så ADV/CCONJ/SCONJ, det PRON/DET) = una sola fila con las clases juntas; el
corpus no distingue y tres filas iguales inflarían los puestos. Las formas sin lectura (nombres de sitios, «ææ»,
«liskom») quedan con pos X.

Columnas: lemma, pos, count (redondeado), rank, forms (hasta 6, forma:recuento repartido).
"""
import collections
import os
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'server'))
import comun  # noqa: E402
import lex  # noqa: E402
import nota_freq  # noqa: E402

ITERACIONES = 300
TOP_LEMAS = 10000
MIN_LEMA = 2          # como en freq-nota.tsv: los hápax cortados por orden alfabético no dicen nada
SUELO = 0.05
ABIERTAS = {'NOUN', 'VERB', 'ADJ'}
GRAMATICALES = {'CCONJ', 'SCONJ', 'ADP', 'PRON', 'DET', 'PART'}
SRC_PESO = {'BOB': 1, 'ordbank2005': 1, 'uttale': 1, 'IBM': 0.2, 'NAOB': 0.1}
# forma → {(lema, pos): parte}. Solo lo que peso_lectura + EM dejan mal; ver el docstring.
A_MANO = {
    'det': {('det', 'PRON'): 1}, 'ikke': {('ikke', 'ADV'): 1}, 'jeg': {('jeg', 'PRON'): 1},
    'så': {('så', 'ADV'): .9, ('se', 'VERB'): .1}, 'si': {('si', 'VERB'): .85, ('sin', 'DET'): .15},
    'men': {('men', 'CCONJ'): 1}, 'for': {('for', 'CCONJ'): .5, ('for', 'ADP'): .5},
    'litt': {('litt', 'ADV'): 1}, 'lite': {('liten', 'ADJ'): 1}, 'helt': {('helt', 'ADV'): 1},
    'hele': {('hel', 'ADJ'): 1}, 'hel': {('hel', 'ADJ'): 1}, 'bare': {('bare', 'ADV'): 1},
    'mange': {('mange', 'DET'): 1}, 'holdt': {('holde', 'VERB'): 1}, 'vann': {('vann', 'NOUN'): 1},
    'snart': {('snart', 'ADV'): 1}, 'dritt': {('dritt', 'NOUN'): 1}, 'videre': {('videre', 'ADV'): 1},
    'veldig': {('veldig', 'ADV'): 1}, 'husker': {('huske', 'VERB'): 1}, 'folk': {('folk', 'NOUN'): 1},
    'lyst': {('lyst', 'NOUN'): 1}, 'klart': {('klar', 'ADJ'): 1}, 'klar': {('klar', 'ADJ'): 1},
    'klare': {('klare', 'VERB'): .7, ('klar', 'ADJ'): .3}, 'bedre': {('god', 'ADJ'): 1}, 'best': {('god', 'ADJ'): 1},
    'beste': {('god', 'ADJ'): 1}, 'verre': {('dårlig', 'ADJ'): 1}, 'verste': {('dårlig', 'ADJ'): 1},
    'fort': {('fort', 'ADV'): 1}, 'norsk': {('norsk', 'ADJ'): .6, ('norsk', 'NOUN'): .4}, 'norske': {('norsk', 'ADJ'): 1},
    'gamle': {('gammel', 'ADJ'): 1}, 'eldre': {('gammel', 'ADJ'): 1}, 'språket': {('språk', 'NOUN'): 1},
    'språk': {('språk', 'NOUN'): 1}, 'liv': {('liv', 'NOUN'): 1}, 'livet': {('liv', 'NOUN'): 1},
    'venner': {('venn', 'NOUN'): 1}, 'jobb': {('jobb', 'NOUN'): 1}, 'jobber': {('jobbe', 'VERB'): .8, ('jobb', 'NOUN'): .2},
    'vente': {('vente', 'VERB'): 1}, 'land': {('land', 'NOUN'): 1}, 'landet': {('land', 'NOUN'): 1},
    'lov': {('lov', 'NOUN'): 1}, 'del': {('del', 'NOUN'): 1}, 'fall': {('fall', 'NOUN'): 1}, 'forhold': {('forhold', 'NOUN'): 1},
    'par': {('par', 'NOUN'): 1}, 'hus': {('hus', 'NOUN'): 1}, 'huset': {('hus', 'NOUN'): 1}, 'kort': {('kort', 'ADJ'): .6, ('kort', 'NOUN'): .4},
    'pappa': {('pappa', 'NOUN'): 1}, 'mai': {('mai', 'NOUN'): 1}, 'sport': {('sport', 'NOUN'): 1}, 'slutt': {('slutt', 'NOUN'): 1},
    'tull': {('tull', 'NOUN'): 1}, 'snakk': {('snakk', 'NOUN'): 1}, 'lag': {('lag', 'NOUN'): 1}, 'besøk': {('besøk', 'NOUN'): 1},
    'merker': {('merke', 'VERB'): .7, ('merke', 'NOUN'): .3}, 'asker': {('Asker', 'X'): 1}, 'stille': {('stille', 'ADJ'): 1},
    'la': {('la', 'VERB'): .8, ('legge', 'VERB'): .2}, 'redd': {('redd', 'ADJ'): 1}, 'lei': {('lei', 'ADJ'): 1}, 'lett': {('lett', 'ADJ'): 1},
    'komma': {('komme', 'VERB'): 1}, 'klarer': {('klare', 'VERB'): 1}, 'synd': {('synd', 'NOUN'): 1}, 'fast': {('fast', 'ADJ'): 1},
    'fornøyd': {('fornøyd', 'ADJ'): 1}, 'fælt': {('fæl', 'ADJ'): 1}, 'stund': {('stund', 'NOUN'): 1}, 'kul': {('kul', 'ADJ'): 1},
    'kult': {('kul', 'ADJ'): 1}, 'fint': {('fin', 'ADJ'): 1}, 'lenger': {('lenge', 'ADV'): .6, ('lang', 'ADJ'): .4},
    'syns': {('synes', 'VERB'): 1}, 'bygd': {('bygd', 'NOUN'): 1}, 'opptatt': {('opptatt', 'ADJ'): 1}, 'tillegg': {('tillegg', 'NOUN'): 1},
    'råd': {('råd', 'NOUN'): 1}, 'matte': {('matte', 'NOUN'): 1}, 'sett': {('se', 'VERB'): 1}, 'sette': {('sette', 'VERB'): 1},
    'noe': {('noe', 'PRON'): 1}, 'noen': {('noen', 'PRON'): 1}, 'en': {('en', 'DET'): .85, ('en', 'PRON'): .15},
    'siden': {('siden', 'SCONJ'): .7, ('side', 'NOUN'): .3}, 'heller': {('heller', 'ADV'): 1}, 'helst': {('helst', 'ADV'): 1},
    'like': {('like', 'ADV'): .5, ('like', 'VERB'): .5}, 'greie': {('grei', 'ADJ'): 1}, 'dyr': {('dyr', 'NOUN'): .5, ('dyr', 'ADJ'): .5},
    'mer': {('mer', 'ADV'): 1}, 'mest': {('mest', 'ADV'): 1}, 'meste': {('mest', 'ADV'): 1}, 'to': {('to', 'DET'): 1},
    'ti': {('ti', 'DET'): 1}, 'åtte': {('åtte', 'DET'): 1}, 'tretten': {('tretten', 'DET'): 1}, 'seksten': {('seksten', 'DET'): 1},
    'mot': {('mot', 'ADP'): 1}, 'før': {('før', 'ADV'): .5, ('før', 'SCONJ'): .5}, 'ville': {('ville', 'VERB'): 1},
    'liten': {('liten', 'ADJ'): 1}, 'små': {('liten', 'ADJ'): 1}, 'mindre': {('liten', 'ADJ'): 1}, 'lille': {('liten', 'ADJ'): 1},
    'ho': {('hun', 'PRON'): 1}, 'været': {('vær', 'NOUN'): 1}, 'løpet': {('løp', 'NOUN'): 1}, 'faren': {('far', 'NOUN'): 1},
    'godt': {('god', 'ADJ'): 1}, 'håret': {('hår', 'NOUN'): 1}, 'vent': {('vente', 'VERB'): 1}, 'alle': {('all', 'DET'): 1},
    'alt': {('all', 'DET'): 1}, 'vant': {('vinne', 'VERB'): .6, ('vant', 'ADJ'): .4}, 'nye': {('ny', 'ADJ'): 1},
    'har': {('ha', 'VERB'): 1}, 'er': {('være', 'VERB'): 1}, 'var': {('være', 'VERB'): 1}, 'vil': {('ville', 'VERB'): 1},
    'skal': {('skulle', 'VERB'): 1}, 'kan': {('kunne', 'VERB'): 1}, 'må': {('måtte', 'VERB'): 1}, 'får': {('få', 'VERB'): 1},
    'blir': {('bli', 'VERB'): 1}, 'går': {('gå', 'VERB'): 1}, 'bor': {('bo', 'VERB'): 1}, 'vet': {('vite', 'VERB'): 1},
}


def peso_src(srcs):
    return max(SRC_PESO.get(s.split(',')[0], 0.3) for s in srcs)


def peso_lectura(form, lemma, pos, filas, hay_presente):
    p = peso_src(r['src'] for r in filas)
    # «skjønner», «ligger», «føler» son antes presente que el nombre de agente, aunque este se escriba igual que su lema
    if lemma.lower() == form and not (hay_presente and pos == 'NOUN'):
        p *= 3
    if pos in GRAMATICALES:
        p *= 5
    if pos == 'INTJ':   # «nei», «hei», «takk» no son el sustantivo
        p *= 3
    if pos == 'VERB':
        feats = {r['feats'] for r in filas}
        if feats <= {'Imp', 'Inf Pass', 'Pres Pass', 'Imp <SPass>'}:
            p *= 0.05
    return p


def lecturas(uni):
    """forma → {(lema, pos): peso a priori}."""
    out = {}
    for w in uni:
        if w in A_MANO:
            out[w] = dict(A_MANO[w])
            continue
        d = collections.defaultdict(list)
        for r in lex.lemmas(w):
            d[(r['lemma'], r['pos'])].append(r)
        presente = any(r['feats'] == 'Pres' for fs in d.values() for r in fs)
        out[w] = {k: peso_lectura(w, k[0], k[1], fs, presente) for k, fs in d.items()} or {(w, 'X'): 1.0}
    return out


def em(uni, lect):
    claves = {k for w in lect for k in lect[w] if w not in A_MANO}
    peso = {k: 1.0 for k in claves}
    for _ in range(ITERACIONES):
        nuevo = dict.fromkeys(claves, 1e-6)
        for w, n in uni.items():
            if w in A_MANO:
                for k, v in A_MANO[w].items():
                    if k in nuevo:
                        nuevo[k] += n * v
                continue
            total = sum(p * peso[k] for k, p in lect[w].items()) or 1
            for k, p in lect[w].items():
                nuevo[k] += n * p * peso[k] / total
        peso = nuevo
    return peso


def reparto(uni, lect, peso):
    """Reparto final por forma, sin lecturas por debajo del suelo."""
    filas = collections.defaultdict(dict)
    for w, n in uni.items():
        if w in A_MANO:
            for k, v in A_MANO[w].items():
                filas[k][w] = n * v
            continue
        total = sum(p * peso[k] for k, p in lect[w].items()) or 1
        partes = {k: p * peso[k] / total for k, p in lect[w].items()}
        vivas = {k: v for k, v in partes.items() if v >= SUELO} or {max(partes, key=partes.get): 1.0}
        s = sum(vivas.values())
        for k, v in vivas.items():
            filas[k][w] = n * v / s
    return filas


def escribe_tsv(filas):
    """Junta el mismo lema en clases cerradas y escribe el TSV."""
    junto = collections.defaultdict(lambda: {'pos': set(), 'formas': collections.Counter()})
    for (lemma, pos), formas in filas.items():
        g = junto[(lemma, pos if pos in ABIERTAS or pos == 'X' else 'cerrada')]
        g['pos'].add(pos)
        g['formas'].update(formas)
    orden = sorted(junto.items(), key=lambda kv: (-sum(kv[1]['formas'].values()), kv[0][0], kv[0][1]))
    with open(comun.CONTENT / 'lemmas-nota.tsv', 'w', encoding='utf8') as f:
        f.write('lemma\tpos\tcount\trank\tforms\n')
        for i, ((lemma, _), g) in enumerate(orden[:TOP_LEMAS], 1):
            n = sum(g['formas'].values())
            if round(n) < MIN_LEMA:
                break
            formas = ','.join(f'{w}:{round(c)}' for w, c in g['formas'].most_common(6) if round(c))
            f.write(f"{lemma}\t{'|'.join(sorted(g['pos']))}\t{round(n)}\t{i}\t{formas}\n")
    return orden


def escribe_db(filas):
    """lemma_freq es lo que ordena lex.lemmas(). Sobre una copia y rename: quien la tenga abierta sigue con la vieja."""
    tmp = Path(lex.PATH).with_suffix('.freq.tmp')
    shutil.copyfile(lex.PATH, tmp)
    db = sqlite3.connect(tmp)
    db.execute('DELETE FROM lemma_freq')
    db.executemany('INSERT INTO lemma_freq VALUES (?, ?, ?)',
                   [(k[0], k[1], round(sum(v.values()), 2)) for k, v in filas.items() if k[1] != 'X'])
    db.commit()
    db.close()
    os.replace(tmp, lex.PATH)


def main():
    _, uni, _ = nota_freq.cuenta()
    lect = lecturas(uni)
    amb = sum(n for w, n in uni.items() if len(lect[w]) > 1)
    peso = em(uni, lect)
    filas = reparto(uni, lect, peso)
    orden = escribe_tsv(filas)
    escribe_db(filas)
    total = sum(uni.values())
    sin = sum(n for w, n in uni.items() if next(iter(lect[w]))[1] == 'X')
    a_mano = sum(n for w, n in uni.items() if w in A_MANO and len(A_MANO[w]) >= 1)
    print(f'{len(uni)} formas → {len(orden)} lemas; {100 * amb / total:.0f} % de las palabras tenían varias lecturas, '
          f'{100 * a_mano / total:.0f} % repartidas a mano ({len(A_MANO)} formas), '
          f'{100 * sin / total:.1f} % sin lectura en el léxico')


if __name__ == '__main__':
    main()
