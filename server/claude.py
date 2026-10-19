"""Llamada a Claude por el CLI (`claude -p`, con tu sesión de Claude Code), compartida por el corrector y el generador.

- `--restricted`: sin las herramientas que ejecutan cosas y sin los hooks ni ajustes de tu ~/.claude, que se colarían en
  un CLI lanzado por otro proceso.
- Sin herramientas (`--tools ""`) y salida validada con `--json-schema`.
- SNAKK_CLAUDE apunta al binario (por defecto, `claude` del PATH); build/stub_claude.py lo sustituye en las pruebas.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config   # noqa: E402 — carga el .env

CLAUDE = config.env('SNAKK_CLAUDE', shutil.which('claude') or str(Path.home() / '.local' / 'bin' / 'claude'))
CWD = config.STATE / 'claude-cwd'
CWD.mkdir(parents=True, exist_ok=True)
MODEL = os.environ.get('SNAKK_MODEL', 'opus')
FALLBACK = os.environ.get('SNAKK_MODEL_FALLBACK', 'sonnet')


def available():
    return bool(shutil.which(CLAUDE) or Path(CLAUDE).is_file())


def call(prompt, system, schema, model=MODEL, effort='medium', timeout=600):
    if not available():
        raise RuntimeError(f'no encuentro el CLI de Claude ({CLAUDE}): instala Claude Code y entra con tu cuenta, '
                           'o pon su ruta en SNAKK_CLAUDE (ver el README)')
    cmd = [CLAUDE, '-p', '--restricted', '--tools', '', '--strict-mcp-config', '--no-session-persistence',
           '--model', model, '--effort', effort, '--output-format', 'json',
           '--json-schema', json.dumps(schema), '--system-prompt', system]
    env = dict(os.environ)
    env.setdefault('HOME', str(Path.home()))
    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=CWD, env=env)
    if p.returncode != 0:
        raise RuntimeError(f'claude salió con {p.returncode}: {(p.stderr or p.stdout)[-600:]}')
    out = json.loads(p.stdout)
    if out.get('is_error'):
        raise RuntimeError(f"claude: {str(out.get('result'))[:600]}")
    res = out.get('structured_output')
    if not res:
        res = json.loads(out.get('result') or '{}')
    res['_model'] = list((out.get('modelUsage') or {}).keys())
    res['_secs'] = round((out.get('duration_ms') or 0) / 1000)
    return res


def ask(prompt, system, schema, effort='medium'):
    """Opus y, si falla, un segundo intento con el modelo de respaldo."""
    try:
        return call(prompt, system, schema, MODEL, effort)
    except Exception as e:  # noqa: BLE001
        time.sleep(2)
        res = call(prompt, system, schema, FALLBACK, effort)
        res['_fallback'] = f'{type(e).__name__}: {str(e)[:200]}'
        return res
