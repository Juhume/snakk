"""Hei igjen: lo que quisiste decir y no te salió, otra vez, de memoria y en voz alta.

No son tarjetas: es lo tuyo. Sale del libro de intenciones (`intents`), que llenan las conversaciones y «¿cómo se dice?».
Se ve el español, se dice el noruego de memoria y luego se oye el modelo.

Por qué así (del estudio de diseño):
- Recuperar antes que repetir: decirlo de memoria fija más que volver a oírlo, sobre todo espaciado.
- Lo que quiso decir él pesa más que una frase de libro: es la distancia real entre lo que piensa y lo que le sale.
- Se puntúa solo el primer intento, que es la recuperación; los siguientes son práctica.
"""
import datetime as dt
import json
import re

import norsk
import plan

SCHEMA = """
CREATE TABLE IF NOT EXISTS igjen(
  intent INTEGER PRIMARY KEY, reps INTEGER DEFAULT 0, ivl INTEGER DEFAULT 0, lapses INTEGER DEFAULT 0,
  due TEXT, last TEXT, last_said TEXT, last_score REAL);
"""
STEPS = [1, 3, 7, 14, 30, 60]   # días hasta la siguiente vez, según cuántas seguidas le han salido
PER_DAY = 5                     # ~25 s cada una: cabe en los dos primeros minutos del día
NEW_FIRST = 3                   # sitio para lo de ayer, sin dejar sin repaso lo de la semana pasada
PASS = 0.8                      # palabras bien dichas para contar como recuperada
MAX_WORDS = 14                  # más larga no se recuerda de una vez
ctx = None


def setup(c):
    global ctx
    ctx = c


def due_today(con, day):
    """Lo de hoy: primero lo nuevo más reciente, luego lo que vence, y si sobra sitio, más de lo nuevo."""
    fresh = ctx.rows(con, """SELECT i.* FROM intents i LEFT JOIN igjen g ON g.intent=i.id
                             WHERE g.intent IS NULL AND i.day<? ORDER BY i.day DESC, i.id DESC""", day)
    old = ctx.rows(con, """SELECT i.*, g.reps, g.due, g.last_said FROM intents i JOIN igjen g ON g.intent=i.id
                           WHERE g.due<=? ORDER BY g.due, i.id""", day)
    short = lambda it: len(norsk.words(it['no'])) <= MAX_WORDS  # noqa: E731
    fresh, old = [x for x in fresh if short(x)], [x for x in old if short(x)]
    out = fresh[:NEW_FIRST] + old
    out += fresh[NEW_FIRST:]
    return out[:max(0, PER_DAY - done_today(con, day))]


def done_today(con, day):
    return con.execute("SELECT COUNT(*) FROM attempts WHERE kind='igjen' AND mode='main' AND day=?", (day,)).fetchone()[0]


def con_voz(con, it):
    """Las que vinieron de las tarjetas viejas no traen audio: sin él, después de decirla no se oye el modelo."""
    if not it['audio']:
        it['audio'] = ctx.say(it['no'], f"intent-{it['id']}")
        con.execute('UPDATE intents SET audio=? WHERE id=?', (it['audio'], it['id']))
    return it


def public(it):
    said = it.get('last_said') or it['said'] or ''
    return {'id': it['id'], 'no': it['no'], 'es': it['es'], 'audio': it['audio'], 'said': said if norsk.parecida(said, it['no']) else '',
            'why': it['why_es'] or ''}


def grade(con, iid, score, said, at=None):
    """Primer intento de hoy: sube o vuelve a empezar. Un silencio no llega hasta aquí. at: lo guardado sin conexión."""
    today = plan.logical_date(ctx.when(at)) if at else dt.date.fromisoformat(ctx.today())
    g = con.execute('SELECT * FROM igjen WHERE intent=?', (iid,)).fetchone()
    reps, lapses = (g['reps'], g['lapses']) if g else (0, 0)
    if score >= PASS:
        ivl = STEPS[min(reps, len(STEPS) - 1)]
        reps += 1
    else:
        ivl, reps, lapses = 1, 0, lapses + 1
    due = (today + dt.timedelta(days=ivl)).isoformat()
    con.execute('INSERT OR REPLACE INTO igjen(intent,reps,ivl,lapses,due,last,last_said,last_score) VALUES(?,?,?,?,?,?,?,?)',
                (iid, reps, ivl, lapses, due, ctx.now().isoformat(), said, score))
    ctx.save_attempt(con, {'kind': 'igjen', 'mode': 'main', 'ref': str(iid), 'score': score, 'max': 1, 'detail': {'said': said}, 'at': at})
    return {'ivl': ivl, 'reps': reps}


def target(ref, idx):
    with ctx.db() as con:
        r = con.execute('SELECT no FROM intents WHERE id=?', (idx,)).fetchone()
    if not r:
        raise ValueError('frase desconocida')
    return r['no']


UPLOAD_KINDS = {'igjen': target}


def get(h, path, q):
    if path != '/api/igjen':
        return False
    with ctx.db() as con:
        day = ctx.today()
        h.send_json({'items': [public(con_voz(con, x)) for x in due_today(con, day)], 'done': done_today(con, day)})
    return True


def post(h, path, q):
    m = re.fullmatch(r'/api/igjen/([0-9]+)/done', path)
    if not m:
        return False
    a = h.jbody()
    with ctx.db() as con:
        if not con.execute('SELECT 1 FROM intents WHERE id=?', (int(m[1]),)).fetchone():
            h.send_json({'error': 'frase desconocida'}, 404)
            return True
        h.send_json(grade(con, int(m[1]), float(a.get('score') or 0), (a.get('said') or '')[:300], a.get('at')))
    return True


def on_state(con, st, now):
    day = st['date']
    items = st['today']['items']
    # la medida sustituye a la sesión de ese día (y el punto de partida, también)
    if not st['today']['ep'] or any(it['k'] == 'medida' and not it.get('done') for it in items):
        return
    n = len(due_today(con, day))
    did = done_today(con, day)
    if not n and not did:
        return
    items.insert(0, {'k': 'igjen', 'title': 'Hei igjen', 'sub': f"{n} de ayer y de antes" if n else f"{did} dichas",
                     'min': max(1, round((n or did) * 25 / 60)), 'done': n == 0, 'href': 'igjen', 'optional': True})
