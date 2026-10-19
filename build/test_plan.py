#!/usr/bin/env python3
"""Pruebas de server/plan.py con una BD en memoria (no toca state/): racha, días de descanso, episodio del día,
subida y bajada de nivel, prueba de punto de partida y tope de tarjetas.   venv/bin/python build/test_plan.py"""
import datetime as dt, json, os, sqlite3, sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
# un arranque fijo y una racha que viene de antes (SNAKK_RACHA_PREVIA): las cuentas de abajo cuentan con ellos
os.environ.update(SNAKK_START='2026-11-01', SNAKK_RACHA_PREVIA='100')
import plan   # noqa: E402

TZ = ZoneInfo('Europe/Madrid')
SCHEMA = (ROOT / 'server' / 'app.py').read_text().split('SCHEMA = """')[1].split('"""')[0]
INDEX = {'episodes': [{'id': f'ep-{n:03d}', 'n': n, 'level': 'A1', 'title_no': f'T{n}', 'title_es': '', 'dur': 40}
                      for n in range(1, 21)], 'diag': ['diagnostico-1', 'diagnostico-2']}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


def con_new():
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def at(day, h=20):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(h), TZ)


def do_day(c, day, listen=True, speak=True, score=3, taps=0.02, level='A1'):
    """Pide el estado de ese día (congela el episodio) y hace lo que toque."""
    st = plan.state(c, INDEX, at(day, 9))
    ep = st['today']['ep']
    if listen and ep:
        c.execute("INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)",
                  (at(day).isoformat(), day, 'listen', 'main', ep['id'], score, 3,
                   json.dumps({'tap_rate': taps, 'level': level, 'heard_s': 40})))
        plan.adjust_level(c, INDEX)
    if speak and ep:
        c.execute("INSERT INTO jobs(id,ts,kind,ref,status,input) VALUES(?,?,?,?,?,?)",
                  (f'{day}x'.replace('-', '')[:12], at(day).isoformat(), 'speak', ep['id'], 'done', '{}'))
    return ep


c = con_new()
st = plan.state(c, INDEX, at('2026-11-01'))
check('día 1 = punto de partida', [i['k'] for i in st['today']['items']], ['diag'])
c.execute("INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)",
          (at('2026-11-01').isoformat(), '2026-11-01', 'diag', 'main', 'diagnostico-1', None, None, json.dumps({'vocab': 400})))
st = plan.state(c, INDEX, at('2026-11-01', 21))
check('día 1 hecho tras la prueba', st['today']['done'], True)
check('racha 101 (100 previos + hoy)', st['streak'], 101)
check('uno más = episodio 1', st['extra_ep']['id'], 'ep-001')
ep = do_day(c, '2026-11-02')
check('día 2 = episodio 1', ep['id'], 'ep-001')
check('racha 102', plan.state(c, INDEX, at('2026-11-02', 21))['streak'], 102)
# 3-nov de descanso; 4-nov aún sin hacer: la racha sigue en 102
check('descanso ayer, hoy sin hacer', plan.state(c, INDEX, at('2026-11-04', 10))['streak'], 102)
ep = do_day(c, '2026-11-04')
check('tras el descanso, episodio 2', ep['id'], 'ep-002')
check('racha 103 (descanso perdonado)', plan.state(c, INDEX, at('2026-11-04', 21))['streak'], 103)
do_day(c, '2026-11-05', speak=False)
check('solo escucha = día a medias', plan.day_status(c, INDEX, '2026-11-05'), 'part')
# 3 sin hacer, 5 a medias y 6 sin hacer: sin reservas ya, el tercero corta
do_day(c, '2026-11-07')
check('el tercer día sin reservas corta la racha', plan.state(c, INDEX, at('2026-11-07', 21))['streak'], 1)
# el episodio de hoy se congela aunque haga uno de más
st = plan.state(c, INDEX, at('2026-11-08', 9))
e8 = st['today']['ep']['id']
c.execute("INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)",
          (at('2026-11-08').isoformat(), '2026-11-08', 'listen', 'main', e8, 3, 3, '{}'))
c.execute("INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)",
          (at('2026-11-08').isoformat(), '2026-11-08', 'listen', 'main', 'ep-007', 3, 3, '{}'))
check('el de hoy no cambia al hacer otro', plan.state(c, INDEX, at('2026-11-08', 22))['today']['ep']['id'], e8)

# nivel: sube tras ≥ 7 en A1 con 5 seguidos ≥ 80 %
c = con_new()
c.execute("INSERT INTO attempts(ts,day,kind,mode,ref) VALUES(?,?,?,?,?)", (at('2026-11-01').isoformat(), '2026-11-01', 'diag', 'main', 'diagnostico-1'))
d0 = dt.date(2026, 11, 2)
for k in range(6):
    do_day(c, (d0 + dt.timedelta(days=k)).isoformat(), score=3)
check('6 episodios perfectos: sigue en A1', plan.current_level(c, INDEX), 'A1')
do_day(c, (d0 + dt.timedelta(days=6)).isoformat(), score=3)
check('7.º: sube a A1+', plan.current_level(c, INDEX), 'A1+')
for k in range(7, 10):
    do_day(c, (d0 + dt.timedelta(days=k)).isoformat(), score=1, level='A1+')
check('3 seguidos entendiendo 1/3: baja a A1', plan.current_level(c, INDEX), 'A1')
check('muchas palabras tocadas no sube', plan.UP_TAPS, 0.06)

# repaso: tope de nuevas al día
c = con_new()
for k in range(30):
    c.execute("INSERT INTO srs(card,kind,payload,ef,ivl,reps,lapses,due,added) VALUES(?,?,?,?,?,?,?,?,?)",
              (f'w:{k}', 'word', '{}', 2.5, 0, 0, 0, at('2026-11-02', 8).isoformat(), at('2026-11-02', 8).isoformat()))
cards, n = plan.srs_today(c, at('2026-11-02'), 200)
check('nuevas por día', n, plan.NEW_PER_DAY)

# prueba sí/no: decir «sí» a todo no da vocabulario
dg = json.loads((ROOT / 'content' / 'diagnostico-1.json').read_text())
everything = {str(i): True for i in range(len(dg['words']))}
check('todo «sí» = 0 palabras', plan.diag_score(dg, {'words': everything})['vocab'], 0)
honest = {str(i): w['real'] and w['band'] <= 1 for i, w in enumerate(dg['words'])}
check('sabe los dos primeros tramos = ~1500', plan.diag_score(dg, {'words': honest})['vocab'], 1500)
# el día acaba a las 04:00: lo de pasada la medianoche es de la noche anterior
check('las 00:10 son aún del día anterior', plan.logical_date(at('2026-11-03', 0)), dt.date(2026, 11, 2))
check('las 03:59 también', plan.logical_date(at('2026-11-03', 3).replace(minute=59)), dt.date(2026, 11, 2))
check('las 04:00 ya no', plan.logical_date(at('2026-11-03', 4)), dt.date(2026, 11, 3))
c = con_new()
c.execute("INSERT INTO attempts(ts,day,kind,mode,ref) VALUES(?,?,?,?,?)", (at('2026-11-01').isoformat(), '2026-11-01', 'diag', 'main', 'diagnostico-1'))
st = plan.state(c, INDEX, at('2026-11-02', 21))
e2 = st['today']['ep']['id']
check('a las 21:00 sin hacer: hay que avisar', st['today']['done'], False)
noche = at('2026-11-03', 0).replace(minute=10)
c.execute("INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)",
          (noche.isoformat(), plan.logical_date(noche).isoformat(), 'listen', 'main', e2, 3, 3, '{}'))
c.execute("INSERT INTO jobs(id,ts,kind,ref,status,input) VALUES('aaa',?,?,?,?,?)", (noche.isoformat(), 'speak', e2, 'done', '{}'))
check('hecho a las 00:10: cuenta para la noche de antes', plan.state(c, INDEX, noche)['today']['done'], True)
check('...con el mismo episodio', plan.state(c, INDEX, noche)['today']['ep']['id'], e2)
st = plan.state(c, INDEX, at('2026-11-03', 21))
check('el 3-nov a las 21:00 vuelve a tocar', st['today']['done'], False)
check('...otro episodio', st['today']['ep']['id'] != e2, True)
# abrir la app un día y hacerlo al siguiente no da crédito a los dos
check('abierto el 3 y sin hacer', plan.day_status(c, INDEX, '2026-11-03'), 'none')
ep = do_day(c, '2026-11-04')
check('hecho el 4: el 3 sigue sin hacer', plan.day_status(c, INDEX, '2026-11-03'), 'none')
check('...y el 4 cuenta', plan.day_status(c, INDEX, '2026-11-04'), 'done')
# --- reservas: dos, un día sin hacer gasta una; sin ninguna, el aviso lo dice antes de que se corte
def racha_nueva():
    c = con_new()
    c.execute("INSERT INTO attempts(ts,day,kind,mode,ref) VALUES(?,?,'diag','main','diagnostico-1')", (at('2026-11-01').isoformat(), '2026-11-01'))
    do_day(c, '2026-11-02')
    return c


def de(c, day, h=21):
    st = plan.state(c, INDEX, at(day, h))
    return st['streak'], st['reservas']['left'], st['streak_at_risk']


c = racha_nueva()
check('hoy sin hacer aún no gasta nada', de(c, '2026-11-03'), (102, 2, False))
check('un día sin hacer: una reserva menos', de(c, '2026-11-04'), (102, 1, False))
check('dos seguidos: sin reservas, y ahora sí peligra', de(c, '2026-11-05'), (102, 0, True))
check('el tercero la corta (y vuelve a tener dos)', de(c, '2026-11-06'), (0, 2, False))
c = racha_nueva()
road = {d['date']: d['status'] for d in plan.state(c, INDEX, at('2026-11-05', 21))['road']}
check('los días cubiertos se distinguen', (road['2026-11-02'], road['2026-11-03'], road['2026-11-04'], road['2026-11-05']), ('done', 'reserva', 'reserva', 'none'))
do_day(c, '2026-11-05')
check('hecho: ya no peligra', de(c, '2026-11-05', 23), (103, 0, False))
check('«aquí» solo cuenta los días hechos', plan.state(c, INDEX, at('2026-11-05', 23))['here'], 3)
for n in range(6, 10):
    do_day(c, f'2026-11-{n:02d}')
check('cinco seguidos: aún ninguna', de(c, '2026-11-09', 23), (107, 0, False))
do_day(c, '2026-11-10')
check('seis seguidos reponen una', de(c, '2026-11-10', 23), (108, 1, False))
do_day(c, '2026-11-11', speak=False)
check('un día a medias cuenta como sin hacer', de(c, '2026-11-12'), (108, 0, True))
# no es más dura que la regla de antes: fallar un día por semana, durante meses, no la corta
c = racha_nueva()
d = dt.date(2026, 11, 3)
for k in range(120):
    if k % 7 != 6:
        c.execute("INSERT INTO attempts(ts,day,kind,mode,ref) VALUES(?,?,'diag','main','diagnostico-1')", (at(d.isoformat()).isoformat(), d.isoformat()))
    d += dt.timedelta(days=1)
check('un fallo por semana, cuatro meses', plan.streak_run(c, INDEX, d)[:2], (102 + 120 - 17, 1))

# --- a qué hora suele practicar: la mediana del primer rato de cada día, contando la noche como un solo día
con = con_new()
for ts in ('2026-11-01T23:50:00+01:00', '2026-11-03T00:08:00+01:00', '2026-11-03T00:40:00+01:00', '2026-11-04T00:13:00+01:00'):
    con.execute("INSERT INTO attempts(ts,day,kind,mode) VALUES(?,?,'listen','main')", (ts, plan.logical_date(ts).isoformat()))
check('costumbre: 00:08 (mediana de 23:50, 00:08 y 00:13)', plan.habit_minutes(con), 20 * 60 + 8)
con = con_new()
check('sin datos, sin costumbre', plan.habit_minutes(con), None)

print('FALLOS:', fails)
sys.exit(1 if fails else 0)
