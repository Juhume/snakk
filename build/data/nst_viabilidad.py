#!/usr/bin/env python3
"""Plan B del banco HVPT: ¿tiene NST palabras sueltas de los mismos contrastes? Solo metadatos (CSV de 22 MB), sin audio.

NST: 312 líneas por hablante, cada una su fichero. Las de tipo IW/phIW son una sola palabra: no hace falta cortar nada.
Las de tipo IS son frases, sin marcas de tiempo por palabra. Cuenta por contraste con los mismos pares que
lyder_viabilidad.py y dice qué trozos de audio (lydfiler_16_1_a…d, ~10 GB cada uno) harían falta.
"""
import collections
import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'server'))
import comun  # noqa: E402
import lex  # noqa: E402
import lyder_viabilidad as lv  # noqa: E402

ZIP = comun.RAW / 'nst/metadata_no_csv.zip'
SALIDA = comun.NORSK / 'nst_viabilidad.json'
# Zona de quien creció allí: lo que el CSV llama Region_of_Youth. Se ve con --regiones.
ESTE = re.compile(r'oslo|akershus|østfold|vestfold|hedmark|oppland|buskerud|telemark|øst', re.I)
PAL = re.compile(r"[^\W\d_]+")


def main():
    csv.field_size_limit(10 ** 7)
    z = zipfile.ZipFile(ZIP)
    aisladas = collections.defaultdict(set)   # palabra → hablantes que la leen sola
    frases = collections.defaultdict(set)     # palabra → hablantes que la leen dentro de una frase
    regiones = collections.Counter()
    hablantes, tipos = {}, collections.Counter()
    for nombre in ('ADB_NOR_0463.csv', 'ADB_NOR_0464.csv'):
        with io.TextIOWrapper(z.open(nombre), encoding='utf8', newline='') as f:
            for r in csv.DictReader(f):
                sp = r['pid']
                reg = r['Region_of_Youth'] or r['Region_of_Birth']
                if sp not in hablantes:
                    hablantes[sp] = (reg, r['Sex'], r['Age'], r['dir_channel_1'])
                    regiones[reg] += 1
                t = r['type']
                cat = re.match(r'[a-zA-Z]+?(?=p?\d|$)', t)
                tipo = re.sub(r'[\dp]+$', '', t)
                tipos[tipo] += 1
                ws = PAL.findall(r['text'].lower())
                if tipo in ('IW', 'phIW', 'dIW') and len(ws) == 1:
                    aisladas[ws[0]].add(sp)
                elif 'IS' in tipo:
                    for w in set(ws):
                        frases[w].add(sp)
    print('hablantes', len(hablantes), 'regiones', regiones.most_common(), file=sys.stderr)
    print('tipos', tipos.most_common(24), file=sys.stderr)
    este = {k for k, v in hablantes.items() if ESTE.search(v[0] or '')}
    print(f'{len(hablantes)} hablantes, {len(este)} del este; {len(aisladas)} palabras sueltas distintas, '
          f'{sum(len(v) >= 4 for v in aisladas.values())} con ≥4 hablantes')
    a_este = {w: len(v & este) for w, v in aisladas.items()}
    f_este = {w: len(v & este) for w, v in frases.items()}
    res = {}
    for c, grupos in lv.CONTRASTES.items():
        cand = [w for w, n in a_este.items() if n >= lv.UMBRAL]
        pares = sorted(lv.pares_de_contraste(cand, grupos))
        cand2 = [w for w, n in f_este.items() if n >= lv.UMBRAL]
        pares2 = sorted(lv.pares_de_contraste(cand2, grupos))
        ped = [{'set': s, 'sueltas_este': [a_este.get(w, 0) for w in s.split()],
                'frase_este': [f_este.get(w, 0) for w in s.split()]} for s in lv.PEDIDOS[c]]
        res[c] = {'pares_sueltas': pares, 'pares_frase': pares2, 'pedidos': ped}
        ok_s = sum(all(n >= lv.UMBRAL for n in p['sueltas_este']) for p in ped)
        ok_f = sum(all(n >= lv.UMBRAL for n in p['frase_este']) for p in ped)
        print(f'== {c}: pedidos con ≥4 del este, sueltas {ok_s}/{len(ped)}, en frase {ok_f}/{len(ped)}; '
              f'pares NB Uttale: sueltas {len(pares)}, en frase {len(pares2)}')
        print('   sueltas:', ', '.join('/'.join(p) for p in pares[:30]))
        print('   en frase:', ', '.join('/'.join(p) for p in pares2[:30]))
        print('   ', '; '.join(f"{p['set']} {'/'.join(map(str, p['sueltas_este']))} [{'/'.join(map(str, p['frase_este']))}]"
                               for p in ped[:14]))
    SALIDA.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf8')


if __name__ == '__main__':
    main()
