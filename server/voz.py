"""Tu voz: oírte el primer día y oírte ahora. Es la única prueba de progreso que no hay que creerse: se oye.

Sale de las grabaciones que ya hay, sin grabar nada a propósito. El primer día es la presentación del punto de partida; ahora
es la nota más larga de los últimos 7 días.
"""
import datetime as dt

import plan


def pick(con, sql, *args):
    r = con.execute(sql, args).fetchone()
    return r and {'rec': r['id'], 'date': plan.logical_date(r['ts']).isoformat()}


def on_state(con, st, now):
    first = pick(con, "SELECT id, ts FROM recordings WHERE kind='diag' AND status='done' AND transcript<>'' ORDER BY ts LIMIT 1")
    since = (now - dt.timedelta(days=7)).isoformat()
    last = pick(con, """SELECT id, ts FROM recordings WHERE kind IN ('dialog','monologo') AND status='done' AND transcript<>'' AND ts>=?
                        AND ROUND(COALESCE(json_extract(result,'$.voice.speech_s'),0),1)>=1.5
                        ORDER BY json_extract(result,'$.voice.speech_s') DESC LIMIT 1""", since)
    st['voz'] = {'first': first, 'last': last} if first and last and first['rec'] != last['rec'] else None
