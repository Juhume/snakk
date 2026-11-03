#!/usr/bin/env python3
"""Frecuencia oral y bloques de NoTa-Oslo: content/freq-nota.tsv y content/chunks-nota.tsv.

Mismo criterio que el recuento del estudio de diseño (count.py y report.py, no incluidos): arranques en falso fuera,
relleno fuera de la lista. Con cuatro diferencias a propósito, porque aquí la salida se enseña y allí solo se medía:
  · los códigos de anonimización (F1, M2…) no son palabras: count.py los contaba como «f» y «m»;
  · un bloque no cruza pausas (#), solapes (*), comillas ni fin de pregunta: «ja # veldig bra» no es un bloque;
  · tampoco cruza relleno ni arranque en falso: «det er e veldig» da «det er», no «er veldig»;
  · letras latinas cualesquiera (ä, ö, è…), no solo las de la lista de count.py.
Por eso los recuentos de bloques salen algo por debajo de los del informe (ver --compara). Los bloques llevan PMI:
ordenar por recuento da «og det»; por recuento × PMI da «ikke sant». El orden del fichero es por recuento, como se pidió.

Corre con el Python del sistema y no carga más que texto (unos 5 MB) y contadores (<300 MB).
"""
import argparse
import collections
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comun  # noqa: E402

FUENTE = comun.RAW / 'nota'
# report.py: lo que no se cuenta como palabra de la lista
RELLENO = {'e', 'em', 'eh', 'm', 'mm', 'hm', 'mhm', 'ehm', 'ee', 'hmm', 'mmm', 'm-m', 'm-hm', 'øh', 'ah', 'æ'}
# Tope 15.000, pero con ≥2 apariciones: hay 14.300 hápax y cortarlos por orden alfabético dejaría «a…ek» sí y «el…ø» no
TOP_FORMAS = 15000
MIN_FORMA = 2
# Reparto del top de bloques: por recuento bruto casi todo serían bigramas
CUOTA = {2: 4500, 3: 2500, 4: 1000}
MIN_BLOQUE = 3
TOKEN = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*-?|[#*?\"«»!.,:;]+|[FM]\d+|\d+")


def trozos(linea):
    """Parte una línea en tramos sin frontera: listas de palabras en minúscula."""
    tramo = []
    for t in TOKEN.findall(linea.replace('_', ' ')):
        if not t[0].isalpha() or re.fullmatch(r'[FM]\d+', t):
            cerrar = True           # pausa, solape, puntuación, código de nombre, cifra
        elif t.endswith('-') or t.lower() in RELLENO:
            cerrar = True           # arranque en falso o relleno: rompe el bloque y no cuenta
        else:
            tramo.append(t.lower())
            cerrar = False
        if cerrar and tramo:
            yield tramo
            tramo = []
    if tramo:
        yield tramo


def cuenta():
    uni = collections.Counter()
    ngr = {2: collections.Counter(), 3: collections.Counter(), 4: collections.Counter()}
    ficheros = sorted(p for p in FUENTE.glob('*.anonym.txt'))
    for p in ficheros:
        for linea in p.read_text(encoding='utf8').splitlines():
            for ws in trozos(linea):
                uni.update(ws)
                for n, c in ngr.items():
                    for i in range(len(ws) - n + 1):
                        c[' '.join(ws[i:i + n])] += 1
    return ficheros, uni, ngr


def escribe(uni, ngr):
    total = sum(uni.values())
    comun.CONTENT.mkdir(exist_ok=True)
    with open(comun.CONTENT / 'freq-nota.tsv', 'w', encoding='utf8') as f:
        f.write('form\tcount\trank\n')
        for i, (w, c) in enumerate(sorted(uni.items(), key=lambda x: (-x[1], x[0]))[:TOP_FORMAS], 1):
            if c >= MIN_FORMA:
                f.write(f'{w}\t{c}\t{i}\n')
    filas = []
    for n, c in ngr.items():
        tot_n = sum(c.values())
        mejores = [(g, k) for g, k in c.items() if k >= MIN_BLOQUE]
        mejores.sort(key=lambda x: (-x[1], x[0]))
        for g, k in mejores[:CUOTA[n]]:
            esperado = math.prod(uni[w] / total for w in g.split())
            filas.append((g, k, n, round(math.log2((k / tot_n) / esperado), 2)))
    filas.sort(key=lambda x: (-x[1], x[0]))
    with open(comun.CONTENT / 'chunks-nota.tsv', 'w', encoding='utf8') as f:
        f.write('ngram\tcount\tn\tpmi\n')
        for fila in filas:
            f.write('\t'.join(map(str, fila)) + '\n')
    return total, len(filas)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--compara', action='store_true', help='enseña la cobertura y los bloques citados en el informe')
    a = ap.parse_args()
    ficheros, uni, ngr = cuenta()
    total, nb = escribe(uni, ngr)
    print(f'{len(ficheros)} ficheros, {total} palabras, {len(uni)} formas, {nb} bloques')
    if a.compara:
        orden = [c for _, c in uni.most_common()]
        for m in (500, 1000, 2000, 4000):
            print(f'  cobertura top {m}: {100 * sum(orden[:m]) / total:.1f} %')
        for g, ref in (('er det', 5060), ('var det', 2969), ('for det', 1383), ('har du', 1030), ('det er', None),
                       ('ikke sant', None)):
            print(f'  {g}: {ngr[2][g]} (informe: {ref})')


if __name__ == '__main__':
    main()
