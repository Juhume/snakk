#!/usr/bin/env python3
"""Baja las transcripciones de NoTa-Oslo (GitHub, CC BY-NC-SA) a data/raw/nota/.

La lista va en nota_ficheros.txt (sacada del estudio) para no gastar cupo de la API de GitHub. Reanudable: lo que ya
está no se vuelve a pedir. Cuatro hilos: son 250 ficheros pequeños y no hay prisa.
"""
import concurrent.futures as cf
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comun  # noqa: E402

LISTA = Path(__file__).resolve().parent / 'nota_ficheros.txt'
BASE = ('https://raw.githubusercontent.com/humit-oslo/spoken_norwegian_resources/master/'
        'transcriptions/NOTA/txt/nota_without_informant_codes/files/')
DEST = comun.RAW / 'nota'


def baja(nombre):
    p = DEST / nombre
    if p.exists() and p.stat().st_size:
        return 'ya'
    for intento in range(4):
        try:
            p.write_bytes(urllib.request.urlopen(BASE + nombre, timeout=60).read())
            return 'ok'
        except OSError as e:
            comun.log(nombre, e)
            time.sleep(5 * (intento + 1))
    return 'fallo'


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    nombres = LISTA.read_text(encoding='utf8').split()
    with cf.ThreadPoolExecutor(4) as ex:
        r = list(ex.map(baja, nombres))
    print({k: r.count(k) for k in set(r)})
    if 'fallo' in r:
        sys.exit(1)


if __name__ == '__main__':
    main()
