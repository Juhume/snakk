"""Lo que pasa hoy fuera de la aplicación: el tiempo en Oslo y, si lo configuras, el último partido de tu equipo.

Lo usan los personajes («hace frío aquí, ¿y donde vives tú?») y el cielo de la pantalla. Se guarda en disco y se refresca
en segundo plano como mucho cada 30 min: una petición de la app nunca espera a Internet, y si no hay red se queda lo último.

SNAKK_EQUIPO = «liga/id» de ESPN: la liga (esp.1 = LaLiga, esp.2 = Segunda, eng.1 = Premier…) y el id del equipo, que
sale en https://site.api.espn.com/apis/site/v2/sports/soccer/<liga>/teams. Con él, los personajes pueden comentar su último
partido; sin él, no se consulta nada.
"""
import datetime as dt
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config  # noqa: E402 — carga el .env

TTL = 1800
OSLO = ('https://api.open-meteo.com/v1/forecast?latitude=59.9139&longitude=10.7522'
        '&current=temperature_2m,weather_code,is_day&timezone=Europe%2FOslo')
EQUIPO = config.env('SNAKK_EQUIPO')   # «liga/id» de ESPN, o nada
ESPN = 'https://site.api.espn.com/apis/site/v2/sports/soccer/{}/schedule'
# código WMO → [español, noruego fácil, cielo de la pantalla]
SKY = [((0, 1), 'despejado', 'klart', 'clear'), ((2, 3), 'nublado', 'overskyet', 'cloud'),
       ((45, 48), 'niebla', 'tåke', 'cloud'), ((51, 67), 'lluvia', 'regn', 'rain'), ((80, 82), 'lluvia', 'regn', 'rain'),
       ((71, 77), 'nieve', 'snø', 'snow'), ((85, 86), 'nieve', 'snø', 'snow'), ((95, 99), 'tormenta', 'torden', 'rain')]
_lock = threading.Lock()
_busy = False


def _path():
    return Path((os.environ.get('SNAKK_DB') or config.DB)).parent / 'world.json'


def _json(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'snakk/1'})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.load(r)


def sky_of(code):
    for (a, b), es, no, sky in SKY:
        if a <= code <= b:
            return es, no, sky
    return 'nublado', 'overskyet', 'cloud'


def _oslo():
    c = _json(OSLO)['current']
    es, no, sky = sky_of(c['weather_code'])
    return {'temp': round(c['temperature_2m']), 'es': es, 'no': no, 'sky': sky, 'day': bool(c['is_day'])}


def _partido():
    if not EQUIPO:
        return None
    liga, _, equipo = EQUIPO.partition('/')
    d = _json(ESPN.format(f'{liga}/teams/{equipo}'))
    done = [e for e in d.get('events', []) if e['competitions'][0]['status']['type'].get('completed')]
    if not done:
        return None
    e = max(done, key=lambda x: x['date'])
    when = dt.datetime.fromisoformat(e['date'].replace('Z', '+00:00'))
    if (dt.datetime.now(dt.timezone.utc) - when).days > 3:
        return None
    teams = {x['homeAway']: x for x in e['competitions'][0]['competitors']}
    goals = lambda x: x['score'].get('displayValue') if isinstance(x.get('score'), dict) else x.get('score')  # noqa: E731
    return {'team': (d.get('team') or {}).get('displayName', ''), 'date': e['date'][:10],
            'home': teams['home']['team']['displayName'], 'away': teams['away']['team']['displayName'],
            'home_goals': goals(teams['home']), 'away_goals': goals(teams['away'])}


def _refresh():
    global _busy
    try:
        out = {}
        p = _path()
        if p.exists():
            out = json.loads(p.read_text())
        for key, fn in (('oslo', _oslo), ('partido', _partido)):
            try:
                out[key] = fn()
            except Exception as e:  # noqa: BLE001 — sin red o API caída: se queda lo último
                print(f'world {key}: {type(e).__name__}: {e}', flush=True)
        out['ts'] = time.time()
        tmp = p.with_suffix('.tmp')
        tmp.write_text(json.dumps(out, ensure_ascii=False))
        tmp.replace(p)
    finally:
        _busy = False


def get():
    """Lo último que se sabe; si tiene más de 30 min, lo renueva en segundo plano."""
    global _busy
    p = _path()
    try:
        data = json.loads(p.read_text()) if p.exists() else {}
    except ValueError:
        data = {}
    if time.time() - data.get('ts', 0) > TTL and not os.environ.get('SNAKK_NO_WORLD'):
        with _lock:
            if not _busy:
                _busy = True
                threading.Thread(target=_refresh, daemon=True).start()
    return data
