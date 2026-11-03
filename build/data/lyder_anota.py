#!/usr/bin/env python3
"""NB Tale, anotación: fichas de tokens de palabra de los lectores nativos y, de ahí, si se pueden montar contrastes.

Solo lee Annotation (XML de los módulos 1 y 2, marcas de tiempo por segmento hechas a mano). El módulo 3, espontáneo,
no tiene tiempos por palabra. Escribe data/nbtale_tokens.jsonl: un token por línea con palabra, hablante,
frase, inicio, fin y segmentos. Es el índice que luego corta el audio; no carga audio.

Nativos del este = grupos 11 (Oppland, Hedmark, Telemark, Østfold, Vestfold, Buskerud) y 12 (Oslo y Akershus), según
02_NB_Tale_Innleseroversikt, salvo quien declara municipio de otra zona; y del grupo 24 (nativos del módulo 2, de todo
el país) los de municipios del este.
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comun  # noqa: E402

ANOT = comun.RAW / 'nbtale/x/Annotation'
SALIDA = comun.NORSK / 'nbtale_tokens.jsonl'
GRUPOS_ESTE = {'g11', 'g12'}
MUNICIPIOS_ESTE_G24 = {'Nøtterøy', 'Bærum', 'Halden', 'Oslo'}
MUNICIPIOS_FUERA = {'Trondheim'}      # un lector del grupo 12 declara Trondheim como municipio de origen
LETRAS = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def hablantes():
    """id → ficha, solo lectores de primera lengua (módulo 1 entero y grupo 24)."""
    out = {}
    for parte in (1, 2):
        cab = None
        for linea in open(ANOT / f'speakerinfo_part_{parte}.txt', encoding='utf8'):
            if linea.startswith('#name'):
                cab = [c.split(':')[0] for c in linea[1:].rstrip('\n').split('\t')]
            elif not linea.startswith('#') and linea.strip():
                d = dict(zip(cab, linea.rstrip('\n').split('\t')))
                nativo = parte == 1 or d['group'] == 'g24'
                if not nativo:
                    continue
                mun = d['municipality']
                este = (d['group'] in GRUPOS_ESTE and mun not in MUNICIPIOS_FUERA) or \
                       (d['group'] == 'g24' and mun in MUNICIPIOS_ESTE_G24)
                out[d['name']] = {'grupo': d['group'], 'genero': d['gender'], 'edad': d['age_group'],
                                  'nacido': d['birthyear'], 'municipio': mun, 'este': este}
    return out


def tokens(parte, habl):
    """Recorre el XML sin cargarlo entero. El XML es dato: sin DTD externa ni entidades, se comprueba antes."""
    ruta = ANOT / f'part_{parte}.xml'
    with open(ruta, encoding='utf8') as f:
        if '<!ENTITY' in f.read(4096):
            raise SystemExit(f'{ruta}: declara entidades, no se abre')
    for _, el in ET.iterparse(ruta, events=('end',)):
        if el.tag != 'annotation':
            continue
        sp = el.get('speaker')
        if sp in habl:
            aid = el.get('id')
            texto = el.get('text') or ''
            palabras = list(el.iter('word'))
            for i, w in enumerate(palabras):
                t = w.get('text') or ''
                segs = w.findall('seg')
                if not segs or t.startswith('<') or not LETRAS.fullmatch(t):
                    continue
                ini, fin = float(segs[0].get('start')), float(segs[-1].get('end'))
                yield {'w': t.lower(), 'sp': sp, 'id': aid, 'i': i, 'ini': round(ini, 4), 'fin': round(fin, 4),
                       'segs': [s.get('label') for s in segs],
                       'prev': (palabras[i - 1].get('text') if i else ''),
                       'next': (palabras[i + 1].get('text') if i + 1 < len(palabras) else ''),
                       'frase': texto if i < 2 else None}
        el.clear()


def main():
    habl = hablantes()
    este = [k for k, v in habl.items() if v['este']]
    print(f'{len(habl)} lectores nativos, {len(este)} del este', file=sys.stderr)
    n = 0
    with open(SALIDA, 'w', encoding='utf8') as f:
        f.write(json.dumps({'hablantes': habl}, ensure_ascii=False) + '\n')
        for parte in (1, 2):
            for t in tokens(parte, habl):
                f.write(json.dumps(t, ensure_ascii=False) + '\n')
                n += 1
    print(f'{n} tokens → {SALIDA} ({SALIDA.stat().st_size / 1e6:.1f} MB)')


if __name__ == '__main__':
    main()
