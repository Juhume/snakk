#!/usr/bin/env python3
"""Pruebas de server/igjen.py sobre una BD en memoria: qué toca hoy, intervalos y la entrada en Hoy.
venv/bin/python build/test_igjen.py"""
import datetime as dt, sqlite3, sys, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import igjen   # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


con = sqlite3.connect(':memory:')
con.row_factory = sqlite3.Row
con.executescript((ROOT / 'server' / 'app.py').read_text().split('SCHEMA = """')[1].split('"""')[0] + igjen.SCHEMA)
TODAY = ['2026-11-05']
igjen.setup(types.SimpleNamespace(
    today=lambda: TODAY[0], now=lambda: dt.datetime.fromisoformat(TODAY[0] + 'T23:00:00+01:00'),
    rows=lambda c, sql, *a: [dict(r) for r in c.execute(sql, a)], say=lambda text, name: f'api/tts/{name}',
    save_attempt=lambda c, a: c.execute('INSERT INTO attempts(ts,day,kind,mode,ref,score,max) VALUES(?,?,?,?,?,?,?)',
                                        (TODAY[0], TODAY[0], a['kind'], a['mode'], a['ref'], a['score'], a['max']))))


def add(no, day, said='x'):
    con.execute('INSERT INTO intents(ts,day,source,said,es,no,why_es,tag,audio) VALUES(?,?,?,?,?,?,?,?,?)',
                (day, day, 'dialog', said, 'es:' + no, no, '', 'other', 'a'))
    return con.execute('SELECT id FROM intents WHERE no=?', (no,)).fetchone()[0]


ids = lambda: [x['no'] for x in igjen.due_today(con, TODAY[0])]  # noqa: E731
a = add('Hvor mye koster det', '2026-11-04')
b = add('Jeg bor i Bergen', '2026-11-03')
hoy = add('Lo de hoy', '2026-11-05')
check('lo nuevo más reciente primero; lo de hoy, todavía no', ids(), ['Hvor mye koster det', 'Jeg bor i Bergen'])

long_one = add('en to tre fire fem seks sju åtte ni ti elleve tolv tretten fjorten femten', '2026-11-04')
check('demasiado larga para recuperarla de una vez', 'en to tre fire fem seks sju åtte ni ti elleve tolv tretten fjorten femten' in ids(), False)

r = igjen.grade(con, a, 1.0, 'hvor mye koster det')
check('bien a la primera: mañana', r, {'ivl': 1, 'reps': 1})
check('ya no toca hoy', 'Hvor mye koster det' in ids(), False)
check('queda contado', igjen.done_today(con, TODAY[0]), 1)
TODAY[0] = '2026-11-06'
check('mañana vuelve', 'Hvor mye koster det' in ids(), True)
check('otra vez bien: a los tres días', igjen.grade(con, a, 0.9, 'y'), {'ivl': 3, 'reps': 2})
TODAY[0] = '2026-11-09'
check('fallada: vuelve a empezar', igjen.grade(con, a, 0.4, 'z'), {'ivl': 1, 'reps': 0})
check('se recuerda lo último que dijo', con.execute('SELECT last_said FROM igjen WHERE intent=?', (a,)).fetchone()[0], 'z')

# --- no deja sin repaso a lo viejo aunque haya mucho nuevo
for i in range(4):
    x = add(f'gammel {i}', '2026-10-01')
    igjen.grade(con, x, 0.0, '')
for i in range(6):
    add(f'ny {i}', '2026-11-08')
TODAY[0] = '2026-11-20'
out = ids()
check('cinco al día', len(out), igjen.PER_DAY)
check('tres nuevas', sum(x.startswith('ny') for x in out), igjen.NEW_FIRST)
check('y dos de repaso', sum(not x.startswith('ny') for x in out), 2)

# --- en Hoy
st = {'date': TODAY[0], 'today': {'ep': {'id': 'ep-004'}, 'items': [{'k': 'listen'}]}}
igjen.on_state(con, st, None)
check('va la primera', st['today']['items'][0]['k'], 'igjen')
check('no es obligatoria para el día', st['today']['items'][0]['optional'], True)
st = {'date': TODAY[0], 'today': {'ep': None, 'items': [{'k': 'diag'}]}}
igjen.on_state(con, st, None)
check('el día del punto de partida, no', [x['k'] for x in st['today']['items']], ['diag'])
st = {'date': TODAY[0], 'today': {'ep': {'id': 'ep-004'}, 'items': [{'k': 'medida', 'done': False}]}}
igjen.on_state(con, st, None)
check('el día de la medida, no', [x['k'] for x in st['today']['items']], ['medida'])

# --- cinco al día de verdad: lo ya dicho hoy descuenta, también en la tarjeta de Hoy
con.execute('DELETE FROM igjen')
con.execute('DELETE FROM intents')
con.execute("DELETE FROM attempts WHERE kind='igjen'")
TODAY[0] = '2026-11-21'
nine = [add(f'frase {i}', '2026-11-20') for i in range(9)]
primeras = igjen.due_today(con, TODAY[0])
check('nueve frases: cinco', len(primeras), 5)
for it in primeras:
    igjen.grade(con, it['id'], 1.0, 'x')
check('hechas las cinco, nada más por hoy', igjen.due_today(con, TODAY[0]), [])
st = {'date': TODAY[0], 'today': {'ep': {'id': 'ep-004'}, 'items': []}}
igjen.on_state(con, st, None)
check('…y sale con su tick', st['today']['items'][0]['done'], True)
TODAY[0] = '2026-11-22'
check('mañana, las que faltan y las de ayer', len(igjen.due_today(con, TODAY[0])), 5)

# --- lo que oyó el reconocedor solo se enseña si se parece a la frase
x = {'id': 1, 'no': 'Jeg kommer fra Spania.', 'es': 'e', 'audio': 'a', 'said': 'ovenfor kommer det fra', 'why_es': ''}
check('basura del reconocedor: no se enseña', igjen.public(x)['said'], '')
x = {'id': 1, 'no': 'Jeg heter Jorge', 'es': 'e', 'audio': 'a', 'said': 'jeg er horhe', 'why_es': ''}
check('un intento de verdad: sí', igjen.public(x)['said'], 'jeg er horhe')

sin = add('Fra de gamle kortene', '2026-11-01')
con.execute('UPDATE intents SET audio=NULL WHERE id=?', (sin,))
x = igjen.con_voz(con, dict(con.execute('SELECT * FROM intents WHERE id=?', (sin,)).fetchone()))
check('sin audio: se hace y se guarda', (x['audio'], con.execute('SELECT audio FROM intents WHERE id=?', (sin,)).fetchone()[0]),
      (f'api/tts/intent-{sin}', f'api/tts/intent-{sin}'))

print('FALLOS:', fails)
sys.exit(1 if fails else 0)
