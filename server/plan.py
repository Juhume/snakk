"""El día de Snakk, la racha y el nivel: todo sale de lo que se hace en la plataforma (sin registros a mano).

- Un episodio por día: el primero que no has escuchado. Se congela la primera vez que se pide (`kv plan:<fecha>`),
  así que hacer uno de más no cambia lo de hoy; mañana toca el siguiente sin hacer.
- Día hecho = Escucha + Habla del episodio de hoy (o la prueba de punto de partida). Repaso suma, no cuenta.
- El día de Snakk acaba a las 04:00: quien practica hacia medianoche no pierde el día, y lo de las 00:10 es de la noche
  anterior.
  Con el día de calendario, el aviso de las 21:00 creía «hoy ya está hecho» y callaba (2 y 3-nov).
- Racha: un día sin hacer no la corta mientras queden reservas (ver streak_run).
- Nivel de los episodios nuevos: sube cuando entiendes a la primera (≥ 80 % en las preguntas antes de ver el texto,
  pocas palabras tocadas) cinco episodios seguidos y llevas al menos siete en ese nivel; baja si en los tres últimos
  entiendes menos de la mitad. El generador (build/episodes.py ahead) escribe con ese nivel.
"""
import datetime as dt
import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import config  # noqa: E402 — carga el .env
import norsk   # noqa: E402

# SNAKK_START (AAAA-MM-DD): el día que se abre; antes, la app enseña una cuenta atrás. Sin ella, abre el primer día de uso.
# SNAKK_RACHA_PREVIA: días seguidos que traes de otra app hasta la víspera de la apertura; la racha sigue desde ahí.
RACHA_PREVIA = int(os.environ.get('SNAKK_RACHA_PREVIA') or 0)
NEW_PER_DAY = 8                # tarjetas nuevas por día en Repaso
REVIEW_CAP = 20                # tope de tarjetas por día (Repaso cabe en ~4 min)
UP_MIN_EPISODES, UP_FIRST, UP_TAPS, DOWN_FIRST = 7, 0.8, 0.06, 0.45
ROLLOVER_H = 4                 # hasta las 04:00 sigue siendo el día anterior
CEFR_ORDER = ['A0', 'A1', 'A1+', 'A2', 'A2+', 'B1', 'B1+', 'B2']


def logical_date(moment):
    """La fecha de Snakk de un instante (datetime o ISO): hasta las 04:00 cuenta como el día anterior."""
    if isinstance(moment, str):
        moment = dt.datetime.fromisoformat(moment)
    return (moment - dt.timedelta(hours=ROLLOVER_H)).date()


def rows(con, sql, *args):
    return [dict(r) for r in con.execute(sql, args)]


def kv_get(con, k):
    r = con.execute('SELECT v FROM kv WHERE k=?', (k,)).fetchone()
    return r['v'] if r else None


def kv_set(con, k, v):
    con.execute('INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)', (k, v))


def episodes(index):
    return sorted(index.get('episodes') or [], key=lambda e: e['n'])


def listened(con):
    """Episodios con su escucha principal hecha → día en que se hizo."""
    return {r['ref']: r['day'] for r in con.execute(
        "SELECT ref, MIN(day) AS day FROM attempts WHERE kind='listen' AND mode='main' GROUP BY ref")}


def spoken(con):
    """Episodios con su respuesta hablada → primer día en que se hizo. En la conversación cuenta haber contestado de
    verdad (answered): grabar un silencio o repetir la pregunta no hace el día."""
    out = {}
    for r in con.execute("SELECT ref, ts FROM jobs WHERE kind='speak' UNION ALL SELECT ref, ts FROM attempts WHERE kind='dialog' ORDER BY ts"):
        out.setdefault(r['ref'], logical_date(r['ts']).isoformat())
    return out


def diag_days(con):
    return [r['day'] for r in con.execute("SELECT day FROM attempts WHERE kind='diag' ORDER BY ts")]


def medida_days(con):
    """Días con la medida sellada completa (la medida sustituye a la sesión de ese día)."""
    return [r['day'] for r in con.execute("SELECT day FROM attempts WHERE kind='medida' AND mode='main' ORDER BY ts")]


def today_episode(con, index, day):
    """El episodio de hoy, congelado al pedirlo por primera vez."""
    eps = {e['id']: e for e in episodes(index)}
    k = f'plan:{day}'
    v = kv_get(con, k)
    if v and v in eps:
        return eps[v]
    done = listened(con)
    for e in episodes(index):
        if e['id'] not in done:
            kv_set(con, k, e['id'])
            return e
    return None


def next_unlistened(con, index):
    done = listened(con)
    return next((e for e in episodes(index) if e['id'] not in done), None)


RESERVAS = 2   # dos, visibles (estudio: Sharif & Shu); sustituyen al hueco semanal gratuito
REPONE = 6     # días hechos seguidos que reponen una: quien falla un día por semana no la pierde


def day_status(con, index, day):
    diag = day in diag_days(con) or day in medida_days(con)
    ep_id = kv_get(con, f'plan:{day}')
    li = sp = False
    if ep_id:
        # hecho ese día o antes («Uno más»): abrir la app un día y hacerlo al siguiente no da crédito a los dos
        li = listened(con).get(ep_id, '9') <= day
        sp = spoken(con).get(ep_id, '9') <= day
    if diag or (li and sp):
        return 'done'
    if li or sp:
        return 'part'
    return 'none'


def streak_run(con, index, today):
    """La racha día a día desde la apertura: (días, reservas que quedan, días cubiertos por una reserva).

    Dos reservas: un día sin hacer gasta una y la racha sigue, sin sumar. Seis días hechos seguidos reponen una, hasta dos.
    Sin reservas, un día sin hacer la deja en 0. Hoy solo cuenta si ya está hecho.
    """
    st = {d: day_status(con, index, d) for d in all_days(con)}
    n, left, seguidos, usados = RACHA_PREVIA, RESERVAS, 0, set()
    d = start_date(con, today)
    while d <= today:
        if st.get(d.isoformat()) == 'done':
            n += 1
            seguidos += 1
            if seguidos >= REPONE:
                left, seguidos = min(RESERVAS, left + 1), 0
        elif d < today:
            seguidos = 0
            if left:
                left -= 1
                usados.add(d.isoformat())
            else:
                n, left = 0, RESERVAS
        d += dt.timedelta(days=1)
    return n, left, usados


def streak(con, index, today):
    return streak_run(con, index, today)[0]


def habit_minutes(con, days=14):
    """A qué hora suele empezar (mediana, en minutos desde las 04:00 del día de Snakk) o None si aún no hay costumbre."""
    first = {}
    for r in con.execute("SELECT ts FROM attempts WHERE kind IN ('listen','igjen','dialog') ORDER BY ts DESC LIMIT 400"):
        t = dt.datetime.fromisoformat(r['ts'])
        first[logical_date(t)] = (t.hour - ROLLOVER_H) % 24 * 60 + t.minute   # descendente: se queda la primera del día
    mins = sorted(list(v for _, v in sorted(first.items(), reverse=True)[:days]))
    return mins[len(mins) // 2] if len(mins) >= 3 else None


def start_date(con, today):
    """La apertura: SNAKK_START si está; si no, el primer día con algo hecho (o hoy, si aún no hay nada)."""
    if os.environ.get('SNAKK_START'):
        return dt.date.fromisoformat(os.environ['SNAKK_START'])
    days = all_days(con)
    return min(dt.date.fromisoformat(days[0]), today) if days else today


def all_days(con):
    out = {r['day'] for r in con.execute("SELECT DISTINCT day FROM attempts")}
    out |= {logical_date(r['ts']).isoformat() for r in con.execute("SELECT ts FROM jobs")}
    out |= {r['k'][5:] for r in con.execute("SELECT k FROM kv WHERE k LIKE 'plan:%'")}
    return sorted(out)


def recent_listens(con, n):
    out = []
    for r in rows(con, "SELECT ref, score, max, detail FROM attempts WHERE kind='listen' AND mode='main' ORDER BY ts DESC LIMIT ?", n):
        d = json.loads(r['detail'] or '{}')
        out.append({'ref': r['ref'], 'first': (r['score'] or 0) / max(1, r['max'] or 3),
                    'taps': d.get('tap_rate', 0), 'level': d.get('level')})
    return out


def current_level(con, index):
    eps = episodes(index)
    level = eps[-1]['level'] if eps else 'A1'
    kv = kv_get(con, 'level')
    return kv or level


def adjust_level(con, index):
    """Sube o baja el nivel de los episodios que se escriban a partir de ahora (se llama tras cada escucha)."""
    level = current_level(con, index)
    i = norsk.ORDER.index(level)
    rec = recent_listens(con, 5)
    at_level = [x for x in rec if x['level'] == level]
    n_level = con.execute("SELECT COUNT(*) FROM attempts WHERE kind='listen' AND mode='main' AND json_extract(detail,'$.level')=?",
                          (level,)).fetchone()[0]
    new = level
    if len(at_level) == 5 and n_level >= UP_MIN_EPISODES and i + 1 < len(norsk.ORDER) \
            and sum(x['first'] for x in at_level) / 5 >= UP_FIRST and sum(x['taps'] for x in at_level) / 5 <= UP_TAPS:
        new = norsk.ORDER[i + 1]
    elif len(rec) >= 3 and i > 0 and sum(x['first'] for x in rec[:3]) / 3 < DOWN_FIRST:
        new = norsk.ORDER[i - 1]
    if new != level:
        kv_set(con, 'level', new)
        kv_set(con, f'level-change:{dt.date.today().isoformat()}', f'{level}->{new}')
    return new


def generation_target(db_path=None):
    """(n del primer episodio sin escuchar, nivel) para build/episodes.py ahead."""
    db_path = db_path or os.environ.get('SNAKK_DB') or config.DB
    index = json.loads((ROOT / 'www' / 'data' / 'index.json').read_text())
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        nxt = next_unlistened(con, index)
        n = nxt['n'] if nxt else (episodes(index)[-1]['n'] + 1 if episodes(index) else 1)
        return n, current_level(con, index)
    finally:
        con.close()


def srs_today(con, now, n):
    """Tarjetas de hoy: frases y luego palabras; las nuevas con tope diario."""
    day = logical_date(now)
    reviewed = con.execute("SELECT COUNT(*) FROM attempts WHERE kind='srs' AND day=?", (day.isoformat(),)).fetchone()[0]
    introduced = sum(logical_date(r['first_seen']) == day
                     for r in con.execute("SELECT first_seen FROM srs WHERE first_seen IS NOT NULL"))
    left = max(0, REVIEW_CAP - reviewed)
    # lo que quiso decir (`fix`) ya no va en tarjetas: se recupera en voz alta en Hei igjen
    order = "CASE kind WHEN 'phrase' THEN 1 ELSE 2 END"
    old = rows(con, f"SELECT * FROM srs WHERE kind!='fix' AND first_seen IS NOT NULL AND due<=? ORDER BY {order}, due", now.isoformat())
    new = rows(con, f"SELECT * FROM srs WHERE kind!='fix' AND first_seen IS NULL ORDER BY {order}, added LIMIT ?",
               max(0, NEW_PER_DAY - introduced))
    cards = (old + new)[:left]
    return cards[:n], len(cards)


def diag_score(dg, answers):
    """Prueba sí/no: aciertos por tramo corregidos por las inventadas que dijiste conocer → palabras estimadas."""
    yes = answers.get('words') or {}
    bands = dg['bands']
    real = [[0, 0] for _ in bands]
    fa = [0, 0]
    for i, w in enumerate(dg['words']):
        said = bool(yes.get(str(i)))
        if w['real']:
            real[w['band']][0] += said
            real[w['band']][1] += 1
        else:
            fa[0] += said
            fa[1] += 1
    f = fa[0] / max(1, fa[1])
    est = 0
    per = []
    for (a, b), (h, n) in zip(bands, real):
        hit = h / max(1, n)
        p = 0 if f >= 1 else max(0.0, min(1.0, (hit - f) / (1 - f)))
        per.append(round(p, 2))
        est += p * (b - a + 1)
    lis = answers.get('listening') or []
    right = sum(1 for c, a in zip(dg['listening'], lis) if a is not None and c['answer'] == a)
    return {'vocab': int(round(est / 50) * 50), 'bands': per, 'false_alarms': fa[0],
            'listening': {'right': right, 'n': len(dg['listening']),
                          'by_level': [{'level': c['level'], 'ok': a == c['answer']} for c, a in zip(dg['listening'], lis)]}}


def cefr_mid(vals):
    vals = sorted((v for v in vals if v in CEFR_ORDER), key=CEFR_ORDER.index)
    return vals[len(vals) // 2] if vals else None


def stats(con, index):
    rec = recent_listens(con, 7)
    # sin una palabra (micro mudo) no es un nivel
    speak = [x.get('cefr') for x in (json.loads(r['result'] or '{}') for r in con.execute(
        "SELECT result FROM jobs WHERE kind IN ('speak','diag') AND status='done' ORDER BY finished DESC LIMIT 8"))
             if not x.get('_silent')][:5]
    diags = rows(con, "SELECT day, detail FROM attempts WHERE kind='diag' ORDER BY ts")
    first_diag = json.loads(diags[0]['detail'] or '{}') if diags else None
    last_diag = json.loads(diags[-1]['detail'] or '{}') if diags else None
    learned = con.execute("SELECT COUNT(*) FROM srs WHERE kind IN ('word','phrase') AND ivl>=7").fetchone()[0]
    # escuchado = veces que pusiste el episodio entero × su duración (lo que oíste, no el rato en pantalla)
    secs_l = con.execute("SELECT COALESCE(SUM(json_extract(detail,'$.heard_s')),0) FROM attempts WHERE kind='listen'").fetchone()[0]
    secs_s = con.execute("SELECT COALESCE(SUM(COALESCE(json_extract(result,'$.voice.speech_s'), json_extract(result,'$.metrics.speech_span'))),0)"
                         " FROM recordings WHERE status='done' AND json_extract(result,'$.metrics.speech_span')<300").fetchone()[0]
    return {
        'first_listen': round(100 * sum(x['first'] for x in rec) / len(rec)) if rec else None,
        'first_listen_n': len(rec),
        'speak_cefr': cefr_mid(speak),
        'vocab_start': first_diag and first_diag.get('vocab'),
        'vocab_now': last_diag and last_diag.get('vocab'),
        'diag_days': [d['day'] for d in diags],
        'learned': learned,
        'min_listened': round((secs_l or 0) / 60),
        'min_spoken': round((secs_s or 0) / 60, 1),
        'episodes_done': len(listened(con)),
        'level': current_level(con, index),
    }


def road(con, index, today):
    out = []
    usados = streak_run(con, index, today)[2]
    start = start_date(con, today)
    for k in range(27, -1, -1):
        d = today - dt.timedelta(days=k)
        if d < start:
            continue
        status = day_status(con, index, d.isoformat())
        out.append({'date': d.isoformat(), 'status': 'reserva' if d.isoformat() in usados else status, 'today': k == 0})
    # hasta el primer día con algo hecho, nada (no pinta semanas vacías antes de empezar)
    while out and out[0]['status'] == 'none' and not out[0]['today'] and len(out) > 7:
        out.pop(0)
    return out


def state(con, index, now):
    today = logical_date(now)
    day = today.isoformat()
    ep = None
    items = []
    diags = diag_days(con)
    dg_ids = index.get('diag') or []
    if not diags:
        items.append({'k': 'diag', 'title': 'Punto de partida', 'sub': 'palabras · escucha · preséntate',
                      'min': 8, 'done': False, 'href': f'diag/{dg_ids[0]}' if dg_ids else ''})
    elif day in diags:
        items.append({'k': 'diag', 'title': 'Punto de partida', 'sub': 'hecho', 'min': 8, 'done': True, 'href': 'progreso'})
    else:
        ep = today_episode(con, index, day)
        last = dt.date.fromisoformat(diags[-1])
        nxt = dg_ids[len(diags)] if len(diags) < len(dg_ids) else None
        if (today - last).days >= 28 and nxt:
            items.append({'k': 'diag', 'title': 'Punto de control', 'sub': 'mismo formato que el primer día',
                          'min': 8, 'done': False, 'href': f'diag/{nxt}', 'optional': True})
        if ep:
            li = listened(con).get(ep['id']) is not None
            sp = spoken(con).get(ep['id']) is not None
            items.append({'k': 'listen', 'title': 'Escucha', 'sub': f"{ep['n']} · {ep['title_no']}",
                          'min': max(4, round(ep['dur'] * 3 / 60) + 2), 'done': li, 'href': f"escucha/{ep['id']}"})
            items.append({'k': 'speak', 'title': 'Habla', 'sub': 'repite y responde', 'min': 5, 'done': sp,
                          'href': f"habla/{ep['id']}"})
    due_cards, due = srs_today(con, now, 200)
    reviewed = con.execute("SELECT COUNT(*) FROM attempts WHERE kind='srs' AND day=?", (day,)).fetchone()[0]
    if due or reviewed:
        items.append({'k': 'review', 'title': 'Repaso', 'sub': (f"{due} {'tarjeta' if due == 1 else 'tarjetas'}" if due else f"{reviewed} {'hecha' if reviewed == 1 else 'hechas'}"),
                      'min': max(2, min(5, round(due * 12 / 60))), 'done': due == 0, 'href': 'repaso'})
    status = day_status(con, index, day)
    nxt_ep = next_unlistened(con, index)
    eps = episodes(index)
    ahead = sum(1 for e in eps if e['id'] not in listened(con))
    start = start_date(con, today)
    return {
        'date': day, 'now': now.isoformat(), 'start': start.isoformat(), 'open': today >= start,
        'day_n': max(1, (today - start).days + 1),
        'today': {'ep': ep, 'items': items, 'done': status == 'done'},
        'extra_ep': nxt_ep if status == 'done' and nxt_ep and (not ep or nxt_ep['id'] != ep['id']) else None,
        'streak': streak(con, index, today),
        # si hoy no se hace, se corta: mañana contaría menos que hoy
        'streak_at_risk': status != 'done' and streak(con, index, today + dt.timedelta(days=1)) < streak(con, index, today),
        'reservas': {'left': streak_run(con, index, today)[1], 'max': RESERVAS},
        'here': sum(1 for x in all_days(con) if dt.date.fromisoformat(x) <= today and day_status(con, index, x) == 'done'),
        'habit_min': habit_minutes(con),
        'road': road(con, index, today),
        'stats': stats(con, index),
        'srs_due': due,
        'bank': {'ahead': ahead, 'total': len(eps)},
    }
