"""Configuración de Snakk: variables de entorno, con un `.env` en la raíz del repo si existe (plantilla: `.env.example`).

Lo que ya está en el entorno manda sobre el `.env`. Todas las rutas son relativas al repo por defecto, así que un clon
funciona tal cual; las variables solo hacen falta para llevar datos o modelos a otro disco.
"""
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent


# Las que son rutas: relativas, al repo (no a la carpeta desde la que se lance), y con ~ expandido.
RUTAS = ('SNAKK_DB', 'SNAKK_DATA', 'SNAKK_LEX', 'SNAKK_MODELS', 'SNAKK_WHISPER', 'SNAKK_WHISPER_QA', 'SNAKK_PERFIL',
         'SNAKK_MEDIDA_OBRA', 'SNAKK_MEDIDA_CONTENT')


def _carga_env(path):
    """KEY=valor por línea; # comenta (también al final de la línea, tras un espacio). Sin dependencias (python-dotenv)
    y sin pisar lo que ya venga del entorno."""
    if not path.is_file():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        k, v = k.strip().removeprefix('export ').strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
            v = v[1:-1]
        else:
            v = re.split(r'\s+#', v, maxsplit=1)[0]
        os.environ.setdefault(k, v)


_carga_env(ROOT / '.env')
for _k in RUTAS:
    if os.environ.get(_k):
        _p = Path(os.environ[_k]).expanduser()
        os.environ[_k] = str(_p if _p.is_absolute() else ROOT / _p)


def env(k, default=''):
    """La variable, o el valor por defecto si no está o está vacía."""
    return os.environ.get(k) or default


STATE = ROOT / 'state'
DB = Path(env('SNAKK_DB', STATE / 'snakk.sqlite'))          # progreso, grabaciones y correcciones (junto a la BD)
DATA = Path(env('SNAKK_DATA', ROOT / 'data'))               # datos abiertos y lo que sale de ellos (lex.sqlite…)
MODELS = Path(env('SNAKK_MODELS', ROOT / 'models'))         # voces de Piper y nb-whisper
LEX = Path(env('SNAKK_LEX', DATA / 'lex.sqlite'))
WHISPER = env('SNAKK_WHISPER', str(MODELS / 'nb-whisper-small-verbatim' / 'ct2'))   # transcribe lo que dices
TZ = ZoneInfo(env('SNAKK_TZ', 'Europe/Madrid'))
HEAVY_LOCK = DATA / 'heavy.lock'                             # un solo trabajo pesado a la vez (Tur, medida)
