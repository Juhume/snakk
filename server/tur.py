"""El Tur en la plataforma: el MP3 nocturno de build/tur.py, sus datos y las horas oídas.

Módulo enchufable (ver PLUGIN_NAMES en app.py). Solo lee lo que build/tur.py deja junto a la BD
(`<carpeta de SNAKK_DB>/tur/<fecha>.mp3` y `.json`), así que una copia de pruebas no ve los Turs de verdad.

  GET  /api/tur/latest        el último: {date, title, dur, url, highlights, sections, heard_s, heard_total_s} o null
  GET  /api/tur/<fecha>.mp3   el audio (admite Range)
  POST /api/tur/heard         {date, seconds}: segundos oídos DESDE el último aviso (se suman); no cuenta para la racha

Lo oído va a `attempts` con kind='tur' y su cifra es aparte: oír sin practicar no es un día hecho (plan.day_status no
lo mira) ni entra en stats.min_listened.
"""
import json
import math
import re
from pathlib import Path

import norsk

CTX = None
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')


def setup(ctx):
    global CTX
    CTX = ctx


def tur_dir():
    return Path(CTX.DB_PATH).parent / 'tur'


def load(date):
    """Los datos de un Tur publicado (el mp3 y su JSON), o None."""
    if not DATE.fullmatch(date or ''):
        return None
    d = tur_dir()
    if not (d / f'{date}.mp3').exists():
        return None
    try:
        return json.loads((d / f'{date}.json').read_text())
    except (OSError, ValueError):
        return None


def latest_date():
    fechas = sorted(p.stem for p in tur_dir().glob('*.mp3') if DATE.fullmatch(p.stem))
    return fechas[-1] if fechas else None


def heard(con, date=None):
    sql = "SELECT COALESCE(SUM(json_extract(detail,'$.heard_s')),0) FROM attempts WHERE kind='tur'"
    r = con.execute(sql + ' AND ref=?', (date,)) if date else con.execute(sql)
    return round(r.fetchone()[0] or 0, 1)


def info(con, date=None):
    date = date or latest_date()
    m = load(date) if date else None
    if not m:
        return None
    return {'date': m['date'], 'title': m.get('title'), 'dur': m['dur'], 'url': f'api/tur/{date}.mp3',
            'highlights': [{'said': h.get('said') if norsk.parecida(h.get('said'), h.get('no')) else '', 'no': h.get('no'), 'es': h.get('es')}
                           for h in m.get('highlights', [])],
            'sections': [{k: s.get(k) for k in ('id', 'title', 'start', 'end')} for s in m.get('sections', [])],
            'heard_s': heard(con, date), 'heard_total_s': heard(con)}


def on_state(con, st, now):
    st['tur'] = info(con)


def get(h, path, q):
    if path == '/api/tur/latest':
        with CTX.db() as con:
            h.send_json(info(con))
        return True
    m = re.fullmatch(r'/api/tur/(\d{4}-\d{2}-\d{2})\.mp3', path)
    if m:
        f = tur_dir() / f'{m[1]}.mp3'
        if f.exists():
            h.send_file(f, 'audio/mpeg', 'private, max-age=604800')
        else:
            h.send_json({'error': 'no existe'}, 404)
        return True
    return False


def post(h, path, q):
    if path != '/api/tur/heard':
        return False
    a = h.jbody()
    meta = load(a.get('date'))
    if not meta:
        h.send_json({'error': 'ese Tur no existe'}, 404)
        return True
    try:
        secs = float(a.get('seconds'))
    except (TypeError, ValueError):
        secs = math.nan
    if not 0 < secs <= meta['dur'] * 2:   # no se puede oír más que dos veces el fichero en un aviso
        h.send_json({'error': 'seconds fuera de rango'}, 400)
        return True
    with CTX.db() as con:
        CTX.save_attempt(con, {'kind': 'tur', 'ref': a['date'], 'detail': {'heard_s': round(secs, 1)}})
        h.send_json({'ok': True, 'heard_s': heard(con, a['date']), 'heard_total_s': heard(con)})
    return True
