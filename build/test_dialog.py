#!/usr/bin/env python3
"""Pruebas de server/dialog.py sin red ni Claude de verdad: eco, política de pista y modelo, objetivos, peldaños e
intenciones, sobre una BD en memoria.   venv/bin/python build/test_dialog.py"""
import atexit, json, os, shutil, sqlite3, sys, tempfile, types
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
TMP = Path(tempfile.mkdtemp(prefix='dialog-'))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
os.environ['SNAKK_NO_WORLD'] = '1'
os.environ['SNAKK_PERFIL'] = str(ROOT / 'config' / 'perfil.example.md')
os.environ['SNAKK_DB'] = str(TMP / 'x.sqlite')
import dialog   # noqa: E402
import igjen    # noqa: E402
import plan     # noqa: E402

TZ = ZoneInfo('Europe/Madrid')
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


con = sqlite3.connect(':memory:')
con.row_factory = sqlite3.Row
APP_SCHEMA = (ROOT / 'server' / 'app.py').read_text().split('SCHEMA = """')[1].split('"""')[0]
con.executescript(APP_SCHEMA + dialog.SCHEMA + igjen.SCHEMA)


class NoClose:
    """`with ctx.db() as con` igual que en app.py, pero siempre la misma BD en memoria."""
    def __enter__(self):
        return con

    def __exit__(self, *a):
        return False


NOW = dt.datetime(2026, 11, 4, 23, 0, tzinfo=TZ)
dialog.setup(types.SimpleNamespace(
    db=lambda: NoClose(), now=lambda: NOW, today=lambda: plan.logical_date(NOW).isoformat(),
    rows=lambda c, sql, *a: [dict(r) for r in c.execute(sql, a)], TTS_DIR=TMP,
    load_data=lambda k, r: None, kick_transcriber=lambda: None,
    save_attempt=lambda c, a: c.execute('INSERT INTO attempts(ts,day,kind,mode,ref) VALUES(?,?,?,?,?)', (a.get('at') or NOW.isoformat(), plan.logical_date(a.get('at') or NOW).isoformat(), a['kind'], a['mode'], a['ref']))))
dialog.speak_as = lambda who, text, name: f'api/tts/{name}'

LINE = lambda no: {'no': no, 'es': 'es:' + no, 'audio': 'a/' + no}  # noqa: E731
SCENE = {'who': 'siri', 'place_es': 'Kafé', 'facts': 'f', 'frame_no': 'Jeg vil ha …', 'ep': 'ep-004',
         'goals': [{'id': 'g1', 'es': 'Pide', 'example_no': 'x'}, {'id': 'g2', 'es': 'Precio', 'example_no': 'y'}],
         'openers': {'free': LINE('Hva vil du ha?'), 'frame': LINE('Hva vil du ha?'), 'word': LINE('Kaffe?'),
                     'either': LINE('Vil du ha kaffe eller te?'), 'yesno': LINE('Vil du ha en kaffe?')},
         'closing': LINE('Ha det!')}
dialog.load_scene = lambda ep: SCENE

# --- eco
check('eco: repite la pregunta', dialog.is_echo('hva vil du ha på butikken hva vil du ha på', 'Hva vil du ha på butikken?'), True)
check('eco: con vacilación', dialog.is_echo('hei hva vil du ha', 'Hei! Hva vil du ha?'), True)
check('no es eco: contesta usando sus palabras', dialog.is_echo('ja jeg er fra bergen', 'Er du fra Bergen?'), False)
check('no es eco: una palabra', dialog.is_echo('kaffe', 'Vil du ha kaffe eller te?'), False)
check('no es eco: nada', dialog.is_echo('', 'Vil du ha kaffe?'), False)
# contestar con las palabras de la pregunta es la respuesta perfecta en A1: decirle «esa es mi pregunta» sería un error
for q, said in [('Vil du ha en kanelbolle?', 'Jeg vil ha en kanelbolle'), ('Vil du ha en kaffe?', 'Jeg vil ha en kaffe'),
                ('Jobber du på et sykehus?', 'Jeg jobber på et sykehus'), ('Vil du ha en kaffe?', 'Vil ha en kaffe'),
                ('Er det fint i Bergen?', 'Det er fint i Bergen'), ('Er det kaldt i dag?', 'Ja det er kaldt i dag'),
                ('Kaffe?', 'Kaffe'), ('Vil du ha kaffe?', 'Ja, jeg vil ha kaffe'), ('Bor du i Bergen?', 'Jeg bor i Bergen')]:
    check(f'no es eco: «{q}» → «{said}»', dialog.is_echo(said, q), False)
for q, said in [('Vil du ha en kaffe?', 'Vil du ha en kaffe'), ('Kan jeg hjelpe deg?', 'kan jeg hjelpe deg'),
                ('Hei! Hva vil du ha?', 'hva vil du ha'), ('Kaffe eller te?', 'kaffe eller te')]:
    check(f'eco: «{q}» → «{said}»', dialog.is_echo(said, q), True)


def fake_turn(**kw):
    base = {'understood': True, 'answered': True, 'intended_es': 'Un café', 'goals_done': [], 'feedback_kind': 'none',
            'hint_es': '', 'better_no': '', 'better_es': '', 'why_es': '', 'tag': 'other', 'reply_no': 'Javel.', 'reply_es': 'Vale.',
            'remember_es': '', 'finished': False, '_secs': 1}
    return {**base, **kw}


def recording(rid, voice=1.5):
    con.execute('INSERT OR REPLACE INTO recordings(id,ts,kind,status,result) VALUES(?,?,?,?,?)',
                (rid, NOW.isoformat(), 'dialog', 'done', json.dumps({'voice': {'speech_s': voice, 'pauses': 0}})))


def say(d, text, rid, answer=None, voice=1.5):
    recording(rid, voice)
    dialog.call_turn = lambda prompt: (answer if answer else fake_turn())
    return dialog.run_turn({'id': 'j' + rid}, {'dialog': d['id'], 'rec': rid, 'recording': {'transcript': text}})


def kinds(d):
    return [t['meta'].get('kind') or t['role'] for t in dialog.turns_of(con, d['id'])]


# --- sin historia abre en sí/no (6-nov); el resto de la prueba parte de «¿esto o aquello?»
check('sin historia: sí/no', dialog.RUNGS[dialog.current_rung(con)], 'yesno')
plan.kv_set(con, 'rung', '1')
d = dialog.open_dialog(con, 'ep-004', SCENE)
first = dialog.turns_of(con, d['id'])[0]
check('primera nota en «esto o aquello»', first['no'], 'Vil du ha kaffe eller te?')

# --- silencio: ni turno ni nota de voz, y el día sigue sin hacer
out = say(d, '', 'r0', voice=0)
check('el silencio no hace el día', plan.spoken(con).get('ep-004'), None)
check('sin voz: no te he oído', out['kind'], 'silent')
check('el silencio no cuenta como turno suyo', [t['role'] for t in dialog.turns_of(con, d['id'])].count('me'), 0)

# --- las palabras de mando: repiten la nota sin gastar turno ni preguntar a Claude
dialog.call_turn = lambda p: 1 / 0
for said, rate in [('igjen', 1), ('kan du si det en gang til', 1), ('sakte', 0.75), ('kan du snakke litt saktere', 0.75),
                   ('hva', 0.85), ('jeg forstår ikke', 0.85)]:
    check(f'«{said}» repite', dialog.control_rate(said), rate)
check('«jeg liker igjen» es una respuesta', dialog.control_rate('jeg liker igjen'), None)
recording('rc')
out = dialog.run_turn({'id': 'jrc'}, {'dialog': d['id'], 'rec': 'rc', 'recording': {'transcript': 'Kan du si det en gang til?'}})
check('mando → repetir', (out['kind'], out['rate']), ('control', 1))
check('no cuenta como turno suyo', [t['role'] for t in dialog.turns_of(con, d['id'])].count('me'), 0)

# --- eco: baja un peldaño sin preguntar a Claude
dialog.call_turn = lambda p: 1 / 0
recording('r1')
out = dialog.run_turn({'id': 'jr1'}, {'dialog': d['id'], 'rec': 'r1', 'recording': {'transcript': 'vil du ha kaffe eller te'}})
check('eco → aviso', out['kind'], 'echo')
check('eco → baja a sí/no', dialog.turns_of(con, d['id'])[-1]['no'], 'Vil du ha en kaffe?')
check('repetir la pregunta no hace el día', plan.spoken(con).get('ep-004'), None)

# --- pista: primero pista, sin contestar; al segundo intento, modelo y sigue
out = say(d, 'blabla', 'r2', fake_turn(feedback_kind='hint', hint_es='¿Café o té?', answered=False, reply_no=''))
check('primer fallo: pista', out['kind'], 'hint')
check('tras la pista no habla el personaje', dialog.turns_of(con, d['id'])[-1]['role'], 'note')
check('sin entenderle, el día sigue sin hacer', plan.spoken(con).get('ep-004'), None)
out = say(d, 'blabla bla', 'r3', fake_turn(feedback_kind='hint', hint_es='otra', better_no='Ja, takk.', better_es='Sí, gracias',
                                          why_es='x', reply_no='En kaffe, ja.', goals_done=['g1']))
check('segundo fallo: ya no hay otra pista', out['kind'], 'reply')
check('…y se da el modelo', kinds(d)[-2:], ['better', 'them'])
check('objetivo 1 conseguido', out['goals_done'], ['g1'])
row = con.execute("SELECT * FROM intents WHERE no='Ja, takk.'").fetchone()
check('queda en el libro de intenciones', (row['said'], row['source']), ('blabla bla', 'dialog'))
check('contestar hace el día', plan.spoken(con).get('ep-004'), '2026-11-04')

# --- la misma frase con otra puntuación no es otra intención
check('misma frase, misma intención', dialog.save_intent(con, 'how', 'ep-004', '', 'x', 'ja, TAKK', '', 'other', 'zz') == row['id'], True)
check('…sin duplicarla', con.execute("SELECT COUNT(*) FROM intents WHERE lower(no) LIKE 'ja%'").fetchone()[0], 1)

# --- lo ya bien dicho no es una corrección
n = con.execute('SELECT COUNT(*) FROM intents').fetchone()[0]
out = say(d, 'hvor mye koster det', 'r4', fake_turn(better_no='Hvor mye koster det?', goals_done=['g2'], finished=True, reply_no='Tjue kroner. Ha det!'))
check('sin diferencias, sin intención', con.execute('SELECT COUNT(*) FROM intents').fetchone()[0], n)
check('todos los objetivos = termina', out['finished'], True)
d = dict(con.execute('SELECT * FROM dialogs WHERE id=?', (d['id'],)).fetchone())
check('queda volver a decir', d['status'], 'redo')
res = json.loads(d['result'])
check('el resultado cuenta el eco', res['echoes'], 1)
check('con eco, baja el peldaño de mañana', res['rung_next'], 0)
check('answered', res['answered'], True)
check('volver a decir: lo que no salió', [x['no'] for x in dialog.public(con, d, SCENE)['redo']], ['Ja, takk.'])

# --- dos conversaciones limpias suben un peldaño
plan.kv_set(con, 'rung', '1')
plan.kv_set(con, 'rung-clean', '0')
for i in (1, 2):
    con.execute('DELETE FROM dialogs')
    con.execute('DELETE FROM dialog_turns')
    d2 = dialog.open_dialog(con, 'ep-004', SCENE)
    out = say(d2, 'kan jeg få en kaffe', f'c{i}a', fake_turn(goals_done=['g1'], reply_no='Ja. Noe mer?'))
    out = say(d2, 'hvor mye koster det', f'c{i}b', fake_turn(goals_done=['g2'], finished=True, reply_no='Tjue. Ha det!'))
check('dos limpias → sube', dialog.current_rung(con), 2)

# --- el tope de idas y vueltas cierra con la despedida de la escena
con.execute('DELETE FROM dialogs')
con.execute('DELETE FROM dialog_turns')
d3 = dialog.open_dialog(con, 'ep-004', SCENE)
for i in range(dialog.MAX_EXCHANGES):
    out = say(d3, f'jeg liker kaffe {i}', f'm{i}', fake_turn(reply_no=f'Javel {i}?'))
check('tope: termina', out['finished'], True)
check('tope: se despide con la línea de la escena', dialog.turns_of(con, d3['id'])[-1]['no'], 'Ha det!')

# --- no contesta a lo que le preguntan aunque se le entienda: pista, y a la segunda sigue
con.execute('DELETE FROM dialogs')
con.execute('DELETE FROM dialog_turns')
dn = dialog.open_dialog(con, 'ep-004', SCENE)
out = say(dn, 'kan jeg få en kaffe', 'n1', fake_turn(answered=False, hint_es='Te ha preguntado otra cosa'))
check('sin contestar: pista', out['kind'], 'hint')
out = say(dn, 'kan jeg få en kaffe', 'n2', fake_turn(answered=False, hint_es='Te ha preguntado otra cosa', better_no='Ja, takk.'))
check('a la segunda sigue la conversación', out['kind'], 'reply')

# --- contesta, pero el modelo pide otra vuelta: la respuesta ya hace el día (y el turno siguiente no se lo puede saltar)
con.execute('DELETE FROM dialogs')
con.execute('DELETE FROM dialog_turns')
con.execute('DELETE FROM attempts')
dh = dialog.open_dialog(con, 'ep-004', SCENE)
out = say(dh, 'jeg vil ha te', 'h1', fake_turn(feedback_kind='hint', hint_es='Otra vez', answered=True, reply_no=''))
check('pista con respuesta: sigue siendo pista', out['kind'], 'hint')
check('…y el día queda hecho', plan.spoken(con).get('ep-004'), '2026-11-04')
out = say(dh, 'jeg vil ha te takk', 'h2', fake_turn())
check('una sola vez', con.execute("SELECT COUNT(*) FROM attempts WHERE kind='dialog'").fetchone()[0], 1)

# --- una nota de las 03:59 que se corrige pasadas las 04:00 cuenta para el día en que se dijo
con.execute('DELETE FROM dialogs')
con.execute('DELETE FROM dialog_turns')
con.execute('DELETE FROM attempts')
dl = dialog.open_dialog(con, 'ep-004', SCENE)
recording('late')
con.execute('UPDATE recordings SET ts=? WHERE id=?', ('2026-11-05T03:59:00+01:00', 'late'))
AFTER = dt.datetime(2026, 11, 5, 4, 2, tzinfo=TZ)
keep, NOW = NOW, AFTER
dialog.call_turn = lambda p: fake_turn()
dialog.run_turn({'id': 'jlate'}, {'dialog': dl['id'], 'rec': 'late', 'recording': {'transcript': 'jeg vil ha te'}})
NOW = keep
check('la nota de las 03:59 es de ese día', plan.spoken(con).get('ep-004'), '2026-11-04')

# --- el tick de Hoy dice lo mismo que la racha: conversación cerrada sin contestar = día sin hacer
con.execute('DELETE FROM dialogs')
con.execute('DELETE FROM dialog_turns')
con.execute('DELETE FROM attempts')
dm = dialog.open_dialog(con, 'ep-004', SCENE)
for i in range(dialog.MAX_EXCHANGES):
    out = say(dm, f'bla bla {i}', f'x{i}', fake_turn(answered=False, understood=False, reply_no=f'Hva? {i}', feedback_kind='model', better_no=f'Ja, takk {i}.'))
check('el tope cierra', out['finished'], True)
check('…sin día hecho', plan.spoken(con).get('ep-004'), None)
st = {'today': {'ep': {'id': 'ep-004'}, 'items': [{'k': 'speak', 'done': False}]}}
dialog.world.get = lambda: {}
dialog.on_state(con, st, NOW)
check('…y sin tick', st['today']['items'][0]['done'], False)
again = dialog.fresh_or_today(con, 'ep-004', SCENE)
check('volver a entrar abre otra conversación', (again['id'] != dm['id'], again['status']), (True, 'open'))
check('…y la cerrada se conserva', con.execute('SELECT COUNT(*) FROM dialogs').fetchone()[0], 2)
check('…y entrar dos veces no abre una tercera', dialog.fresh_or_today(con, 'ep-004', SCENE)['id'], again['id'])
out = say(again, 'jeg vil ha te', 'x9', fake_turn())
st = {'today': {'ep': {'id': 'ep-004'}, 'items': [{'k': 'speak', 'done': False}]}}
dialog.on_state(con, st, NOW)
check('contestar en la nueva hace el día y el tick', (plan.spoken(con).get('ep-004'), st['today']['items'][0]['done']), ('2026-11-04', True))

# --- si Claude falla, la nota no gasta uno de los cuatro turnos, y repetir el trabajo tras un reinicio no duplica nada
con.execute('DELETE FROM dialogs')
con.execute('DELETE FROM dialog_turns')
con.execute('DELETE FROM attempts')
df = dialog.open_dialog(con, 'ep-004', SCENE)
recording('f1')


def boom(p):
    raise RuntimeError('sin Claude')


dialog.call_turn = boom
try:
    dialog.run_turn({'id': 'jf1'}, {'dialog': df['id'], 'rec': 'f1', 'recording': {'transcript': 'jeg vil ha te'}})
    check('el error llega al trabajo', False, True)
except RuntimeError:
    pass
check('sin respuesta no hay turno suyo', [t['role'] for t in dialog.turns_of(con, df['id'])].count('me'), 0)
dialog.call_turn = lambda p: fake_turn(reply_no='Javel.')
for _ in range(2):   # el reinicio de recover() vuelve a poner el mismo trabajo en la cola
    out = dialog.run_turn({'id': 'jf1'}, {'dialog': df['id'], 'rec': 'f1', 'recording': {'transcript': 'jeg vil ha te'}})
check('el mismo trabajo dos veces: un turno suyo', [t['role'] for t in dialog.turns_of(con, df['id'])].count('me'), 1)
check('…y una respuesta', [t['role'] for t in dialog.turns_of(con, df['id'])].count('them'), 2)

# --- volver a pedir una frase que ya repasaba la trae de vuelta mañana
con.execute("INSERT INTO intents(ts,day,source,said,es,no,why_es,tag,audio) VALUES('2026-10-01','2026-10-01','dialog','x','es','Jeg heter Jorge','','other','a')")
iid = con.execute("SELECT id FROM intents WHERE no='Jeg heter Jorge'").fetchone()[0]
con.execute("INSERT INTO igjen(intent,reps,ivl,lapses,due,last,last_said,last_score) VALUES(?,4,30,0,'2026-12-20','2026-11-01','x',1)", (iid,))
dialog.save_intent(con, 'dialog', 'ep-004', 'jeg er horhe', 'Me llamo Jorge', 'jeg heter jorge.', '', 'other', 'zz2')
g = con.execute('SELECT * FROM igjen WHERE intent=?', (iid,)).fetchone()
check('vuelve a fallarla: mañana', (g['due'], g['reps'], g['lapses']), ('2026-11-05', 0, 1))
check('…con lo último que dijo', g['last_said'], 'jeg er horhe')

# --- lo sellado no sale: ni en lo que contesta el personaje ni en una escena
real_sellado = dialog.medida.sellado
dialog.medida.sellado = lambda: ['Javel sa katten til hunden']
con.execute('DELETE FROM dialogs')
con.execute('DELETE FROM dialog_turns')
ds = dialog.open_dialog(con, 'ep-004', SCENE)
recording('s1')
said = []


def sealed_then_ok(prompt):
    said.append(prompt)
    return fake_turn(reply_no='Javel sa katten til hunden.' if len(said) == 1 else 'Javel.')


dialog.call_turn = sealed_then_ok
dialog.run_turn({'id': 'js1'}, {'dialog': ds['id'], 'rec': 's1', 'recording': {'transcript': 'jeg vil ha te'}})
check('frase sellada: se pide otra', (len(said), dialog.turns_of(con, ds['id'])[-1]['no']), (2, 'Javel.'))
check('…sin citarla en la petición', 'katten' in said[1], False)
bad = {**SCENE, 'closing': LINE('Javel sa katten til hunden')}
check('escena con frase sellada: rechazada', any('not allowed' in x for x in dialog.scene_problems(bad)), True)
dialog.medida.sellado = real_sellado

# --- «Tu voz»: el monólogo de la medida es la nota más larga que hay
import voz   # noqa: E402
con.execute("INSERT INTO recordings(id,ts,kind,status,transcript,result) VALUES('v0','2026-11-01T12:00:00+01:00','diag','done','hei','{}')")
con.execute("INSERT INTO recordings(id,ts,kind,status,transcript,result) VALUES('v1','2026-11-04T12:00:00+01:00','monologo','done','jeg bor i bergen',?)",
            (json.dumps({'voice': {'speech_s': 40}}),))
st = {}
voz.on_state(con, st, NOW)
check('la medida también es tu voz', st['voz']['last']['rec'], 'v1')

# --- sus frases: antes de hablar, a mano y «No sé»
def line_a(no, ans):
    return {**LINE(no), 'answer_no': ans, 'answer_es': 'es:' + ans, 'answer_audio': 'a/' + ans}


AIDED = {**SCENE, 'goals': [{'id': 'g1', 'es': 'Pide', 'example_no': 'Kan jeg få en kaffe?', 'example_es': '¿Me pones un café?', 'audio': 'a/g1'},
                            {'id': 'g2', 'es': 'Precio', 'example_no': 'Hva koster det?', 'example_es': '¿Cuánto cuesta?', 'audio': 'a/g2'}],
         'openers': {'free': line_a('Hva vil du ha?', 'En kaffe, takk.'), 'frame': line_a('Hva vil du ha?', 'Jeg vil ha en kaffe.'),
                     'word': line_a('Kaffe?', 'Kaffe.'), 'either': line_a('Vil du ha kaffe eller te?', 'Kaffe, takk.'),
                     'yesno': line_a('Vil du ha en kaffe?', 'Ja, takk.')}}
check('sin frases: has_aids', dialog.has_aids(SCENE), False)
check('con frases: has_aids', dialog.has_aids(AIDED), True)
check('las respuestas se comprueban como el resto', 'Ja, takk.' in dialog.scene_lines(AIDED), True)
ps = dialog.phrases(AIDED, 0)
check('frases: respuesta del peldaño + una por objetivo', [p['no'] for p in ps], ['Ja, takk.', 'Kan jeg få en kaffe?', 'Hva koster det?'])
check('…con lo que le preguntan y lo que tiene que conseguir', [p['ctx'] for p in ps], ['es:Vil du ha en kaffe?', 'Pide', 'Precio'])
check('escena vieja: solo las de los objetivos', [p['no'] for p in dialog.phrases(SCENE, 0)], ['x', 'y'])

dialog.load_scene = lambda ep: AIDED
for k in ('dialogs', 'dialog_turns', 'attempts', 'kv'):
    con.execute(f'DELETE FROM {k}')
dp = dialog.open_dialog(con, 'ep-004', AIDED)
check('la primera nota trae su respuesta', dialog.turns_of(con, dp['id'])[0]['meta']['suggest']['no'], 'Ja, takk.')
check('frase para grabar: la de su índice', dialog.prep_target(dp['id'], 1), 'Kan jeg få en kaffe?')
try:
    dialog.prep_target(dp['id'], 7)
    check('índice fuera: error', False, True)
except ValueError:
    check('índice fuera: error', True, True)
pub = dialog.public(con, dp, AIDED)
check('antes de hablar: sus frases, sin hacer', (len(pub['prep']['items']), pub['prep']['done']), (3, False))
check('a mano, todas a la vista', [x['veil'] for x in pub['deck']['items']], [False, False, False])
check('«No sé» disponible', pub['nose'], True)
plan.kv_set(con, dialog.prep_key(dp), json.dumps({'scores': [1.0, 0.5, None]}))
pub = dialog.public(con, dp, AIDED)
check('lo que dijo de memoria, velado; lo demás, a la vista', [x['veil'] for x in pub['deck']['items']], [True, False, False])
check('…y la preparación, hecha', pub['prep']['done'], True)

dialog.nose(con, dp, AIDED)
dialog.nose(con, dp, AIDED)
noses = [t for t in dialog.turns_of(con, dp['id']) if t['meta'].get('kind') == 'nose']
check('«No sé»: una frase por nota', [(t['no'], t['audio']) for t in noses], [('Ja, takk.', 'a/Ja, takk.')])
check('…y ya no se ofrece', dialog.public(con, dp, AIDED)['nose'], False)
seen = []
recording('ns1')
dialog.call_turn = lambda prompt: (seen.append(prompt), fake_turn(feedback_kind='hint', hint_es='x', answered=True, reply_no='Kaffe kommer!',
                                                                 suggest_no='Hva koster det?', suggest_es='¿Cuánto cuesta?'))[1]
out = dialog.run_turn({'id': 'jns1'}, {'dialog': dp['id'], 'rec': 'ns1', 'recording': {'transcript': 'ja takk'}, 'peeked': [1]})
check('Claude sabe qué le dimos', '«Ja, takk.»' in seen[0], True)
check('decir lo que le dimos no recibe pista', out['kind'], 'reply')
ts = dialog.turns_of(con, dp['id'])
check('la respuesta trae la siguiente propuesta', ts[-1]['meta']['suggest'], {'no': 'Hva koster det?', 'es': '¿Cuánto cuesta?'})
check('lo que miró queda en su turno', next(t for t in ts if t['role'] == 'me')['meta']['peeked'], [1])
check('…y «No sé» vuelve a estar para la nota nueva', dialog.public(con, dp, AIDED)['nose'], True)
dialog.nose(con, dp, AIDED)
check('sin audio hecho: se hace con la voz de «así»', dialog.turns_of(con, dp['id'])[-1]['audio'].startswith('api/tts/nose-'), True)
say(dp, 'hva koster det', 'ns2', fake_turn(goals_done=['g1', 'g2'], finished=True, reply_no='Tjue. Ha det!'))
res = json.loads(con.execute('SELECT result FROM dialogs WHERE id=?', (dp['id'],)).fetchone()[0])
check('el resultado cuenta «No sé» y lo mirado', (res['noses'], res['peeks']), (2, 1))
check('con «No sé» no sube el peldaño', dialog.current_rung(con), 0)
check('…ni se recogen sus frases', plan.kv_get(con, 'deck-clean'), '0')

# dos conversaciones sin ayuda ni mirar: sus frases se recogen; mirarlas una vez las vuelve a sacar
for i in (1, 2):
    for k in ('dialogs', 'dialog_turns'):
        con.execute(f'DELETE FROM {k}')
    dc = dialog.open_dialog(con, 'ep-004', AIDED)
    say(dc, 'kan jeg få en kaffe', f'dk{i}a', fake_turn(goals_done=['g1'], reply_no='Ja. Noe mer?'))
    say(dc, 'hva koster det', f'dk{i}b', fake_turn(goals_done=['g2'], finished=True, reply_no='Tjue. Ha det!'))
check('dos sin ayuda: recogidas', dialog.public(con, dc, AIDED)['deck']['collapsed'], True)
for k in ('dialogs', 'dialog_turns'):
    con.execute(f'DELETE FROM {k}')
dc = dialog.open_dialog(con, 'ep-004', AIDED)
recording('dk3a')
dialog.call_turn = lambda p: fake_turn(goals_done=['g1', 'g2'], finished=True, reply_no='Ha det!')
dialog.run_turn({'id': 'jdk3a'}, {'dialog': dc['id'], 'rec': 'dk3a', 'recording': {'transcript': 'kan jeg få en kaffe'}, 'peeked': [0]})
check('las miró: vuelven a la vista', dialog.public(con, dc, AIDED)['deck']['collapsed'], False)

# --- ir a por su objetivo con su frase en vez de contestar no es «no contestar»
for k in ('dialogs', 'dialog_turns', 'attempts'):
    con.execute(f'DELETE FROM {k}')
dg = dialog.open_dialog(con, 'ep-004', AIDED)
out = say(dg, 'hva koster det', 'gt1', fake_turn(feedback_kind='hint', hint_es='Te ha preguntado otra cosa', answered=False, reply_no='Tjue kroner!'))
check('su frase de objetivo: sin pista', out['kind'], 'reply')
check('…y cuenta como contestar', plan.spoken(con).get('ep-004'), '2026-11-04')

# --- escenas de antes del 6-nov: sus frases, sin tocar lo que ya había
asked = []
real_ask, real_render, real_load = dialog.claude.ask, dialog.render_scene, dialog.load_scene
dialog.claude.ask = lambda prompt, system, schema: (asked.append(prompt), {
    'answers': {k: {'answer_no': 'Ja, takk.', 'answer_es': 'Sí, gracias.'} for k in dialog.RUNGS},
    'examples_es': ['¿Me pones un café?']})[1]
dialog.render_scene = lambda ep, sc: None
dialog.load_scene = lambda ep: {**SCENE, 'goals': [{'id': 'g1', 'es': 'Pide', 'example_no': 'Kan jeg få en kaffe?'},
                                                   {'id': 'g2', 'es': 'Precio', 'example_no': 'Hva koster det?'}], 'problems': []}
try:
    dialog.add_aids('ep-004')
    check('un ejemplo sin traducir: no se guarda a medias', False, True)
except ValueError:
    check('un ejemplo sin traducir: no se guarda a medias', dialog.scene_path('ep-004').exists(), False)
dialog.claude.ask = lambda prompt, system, schema: {
    'answers': {k: {'answer_no': 'Ja, takk.', 'answer_es': 'Sí, gracias.'} for k in dialog.RUNGS},
    'examples_es': ['¿Me pones un café?', '¿Cuánto cuesta?']}
new = dialog.add_aids('ep-004')
check('frases añadidas', (dialog.has_aids(new), new['openers']['yesno']['no'], new['goals'][1]['example_es']),
      (True, 'Vil du ha en kaffe?', '¿Cuánto cuesta?'))
check('…y guardadas', json.loads(dialog.scene_path('ep-004').read_text())['openers']['word']['answer_no'], 'Ja, takk.')
dialog.claude.ask, dialog.render_scene, dialog.load_scene = real_ask, real_render, real_load

print('FALLOS:', fails)
sys.exit(1 if fails else 0)
