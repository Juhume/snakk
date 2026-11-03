"""Lo que comparten los scripts de datos: rutas, y abrir descargas como lo que son, datos no fiables.

Las descargas pueden traer de todo (scripts, xslt, rutas con «..»). Aquí solo se sacan los ficheros que se piden,
por nombre plano y dentro de la carpeta de destino, sin ejecutar nada; el NoTa, el NB Samtale, etc. no se tocan de
otra forma. Sin dependencias: los scripts que usan esto corren con el Python del sistema y `-I`.
"""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config  # noqa: E402 — solo stdlib: vale con el Python del sistema

NORSK = config.DATA            # data/ (SNAKK_DATA): descargas, lex.sqlite y el banco de habla real
RAW = NORSK / 'raw'
CONTENT = ROOT / 'content'


def extrae(zip_path, dest, quiere=None, max_bytes=20 * 1024 ** 3):
    """Saca de un zip lo que `quiere(nombre)` acepte. Idempotente: si ya está con su tamaño, no lo reescribe.

    Comprueba la ruta real de destino (zip slip) y un tope total (zip bomb). Devuelve las rutas extraídas.
    """
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    with zipfile.ZipFile(zip_path) as z:
        infos = [i for i in z.infolist() if not i.is_dir() and '__MACOSX' not in i.filename
                 and (quiere is None or quiere(i.filename))]
        total = sum(i.file_size for i in infos)
        if total > max_bytes:
            raise SystemExit(f'{zip_path}: {total} bytes extraídos superan el tope {max_bytes}')
        for i in infos:
            p = (dest / i.filename).resolve()
            if not p.is_relative_to(dest):
                raise SystemExit(f'{zip_path}: ruta fuera de destino: {i.filename!r}')
            if not (p.exists() and p.stat().st_size == i.file_size):
                p.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, open(p, 'wb') as dst:
                    while True:
                        b = src.read(1 << 20)
                        if not b:
                            break
                        dst.write(b)
            out.append(p)
    return out


def log(*a):
    print(*a, file=sys.stderr, flush=True)
