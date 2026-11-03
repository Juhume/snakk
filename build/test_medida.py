#!/usr/bin/env python3
"""Pruebas de la medida sellada: puntuación, span, ruido, formas, sellado, día contado y sesión reanudable.

Levanta la API de verdad (app.H) en un puerto libre contra una BD temporal y unas formas de juguete; no toca state/ ni
lanza whisper (los resultados de transcripción se escriben a mano). Las formas de verdad se comprueban con
`build/medida.py check`.   venv/bin/python build/test_medida.py
"""
import datetime as dt, importlib.util, json, os, shutil, sqlite3, subprocess, sys, tempfile, threading
import urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix='medida-'))
os.environ['SNAKK_DB'] = str(TMP / 'snakk.sqlite')
os.environ['SNAKK_MEDIDA_CONTENT'] = str(TMP / 'content')
os.environ['SNAKK_NO_GEN'] = '1'
os.environ['SNAKK_NOW'] = '2026-11-04T20:00:00+01:00'
sys.path.insert(0, str(ROOT / 'server'))
import app        # noqa: E402
import medida as M   # noqa: E402
import norsk      # noqa: E402
import plan       # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}" + (f': {got!r}' if ok else f': {got!r} (esperaba {want!r})'))


# ---------------------------------------------------------------- formas de juguete
def palabra(pref, i):
    return pref + 'aeiouyæøå'[i % 9] + 'bdgklmnprst'[(i // 9) % 11] + 'bdgklmnprst'[(i // 99) % 11]


def frase(pref, base, n):
    return ' '.join(palabra(pref, base + k) for k in range(n)).capitalize() + '.'


def forma_juguete(letra):
    pref = {'A': 'f', 'B': 'h', 'C': 'j', 'D': 'v'}[letra]
    low = letra.lower()
    base = 0
    ei = []
    for slot in range(12):
        b = slot // 2
        n = M.BANDAS[b][0] + slot % 2
        no = frase(pref, base, n)
        base += n
        ei.append({'idx': slot, 'no': no, 'es': '…', 'band': b, 'syll': n, 'audio': f'{low}/ei-{slot:02d}.mp3', 'dur': 2.0, 'k': 'k',
                   'qa': {'ok': 1.0, 'heard': no}})
    dic = []
    for slot, n in enumerate((5, 6, 7, 7, 8, 9)):
        no = frase(pref, base, n)
        base += n
        dic.append({'idx': slot, 'no': no, 'es': '…', 'words': n, 'audio': f'{low}/dic-{slot:02d}.mp3', 'dur': 2.0, 'k': 'k', 'qa': {'ok': 1.0}})
    lines = [{'no': frase(pref, base, 8), 'es': '…'}]
    qs = [{'type': t, 'q_es': f'¿Pregunta {i}?', 'options_es': ['uno', 'dos', 'tres'], 'answer': i % 3, 'why_es': 'SECRETO'}
          for i, t in enumerate(('gist', 'gist', 'detail', 'detail'))]
    return {'id': M.ref_de(letra), 'forma': letra, 'ei': ei, 'dictado': dic,
            'clip': {'lines': lines, 'names': [], 'questions': qs, 'audio': f'{low}/clip.mp3', 'dur': 45.0, 'k': 'k', 'topic_es': 't'}}


CONT = TMP / 'content'
CONT.mkdir()
FORMAS = {x: forma_juguete(x) for x in M.FORMAS}
for x, f in FORMAS.items():
    (CONT / f'forma-{x}.json').write_text(json.dumps(f, ensure_ascii=False))
AUD = TMP / 'audio'
M.AUDIO = AUD
for f in FORMAS.values():
    for it in f['ei'] + f['dictado'] + [f['clip']]:
        p = AUD / it['audio']
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'\xff\xfb' + b'\0' * 100)
sealed = [t for f in FORMAS.values() for t in [i['no'] for i in f['ei'] + f['dictado']] + [l['no'] for l in f['clip']['lines']]]
(CONT / 'sealed.txt').write_text('\n'.join(sealed) + '\n')

# ---------------------------------------------------------------- puntuación
print('-- puntuación')
words = lambda oks, casi, miss: {'result': json.dumps({'words': [{'w': 'x', 's': 'ok'}] * oks + [{'w': 'x', 's': 'casi'}] * casi + [{'w': 'x', 's': 'miss'}] * miss}), 'status': 'done'}  # noqa: E731
p = M.puntua_ei(words(5, 0, 0))
check('exacta = 4', (p['strict'], p['kind'], p['ortega'], p['silent']), (1.0, 1.0, 4, False))
p = M.puntua_ei(words(4, 1, 0))
check('4 de 5 = 80 %: Ortega 3, amable 100 %', (p['strict'], p['kind'], p['ortega']), (0.8, 1.0, 3))
check('la mitad: Ortega 2', M.puntua_ei(words(2, 0, 2))['ortega'], 2)
check('algo por debajo de la mitad: Ortega 1', M.puntua_ei(words(1, 0, 4))['ortega'], 1)
check('solo un «casi»: Ortega 1', M.puntua_ei(words(0, 1, 4))['ortega'], 1)
check('todo mal: Ortega 0', M.puntua_ei(words(0, 0, 5))['ortega'], 0)
p = M.puntua_ei({'result': json.dumps({'silent': True}), 'status': 'done'})
check('sin palabras = 0 y marcada', (p['strict'], p['ortega'], p['silent']), (0.0, 0, True))
p = M.puntua_ei({'result': None, 'status': 'error'})
check('reconocedor roto = 0 y marcada aparte', (p['strict'], p['silent'], p['error']), (0.0, False, True))
p = M.puntua_dictado('Jeg bor i en liten by.', 'jeg  BOR i en liten, by')
check('dictado: sin mayúsculas ni puntuación', (p['ok'], p['n']), (6, 6))
p = M.puntua_dictado('Jeg bor i en liten by.', 'jeg bur i liten by')
check('dictado: por palabra', (p['ok'], p['near'], p['n']), (4, 1, 6))
check('dictado vacío', M.puntua_dictado('Jeg bor her.', '')['ok'], 0)

print('-- span')
it = lambda pares: [{'band': b, 'strict': s} for b, s in pares]  # noqa: E731
check('nada', M.span(it([(0, 0.5), (0, 0.5)])), 0)
check('primera banda justo en 0,75', M.span(it([(0, 0.75), (0, 0.75), (1, 0.5), (1, 0.5)])), 7)
check('hasta 10-11', M.span(it([(0, 1), (0, 1), (1, 1), (1, .6), (2, 1), (2, .5), (3, .2), (3, .2)])), 11)
check('un hueco corta aunque arriba vaya bien', M.span(it([(0, 1), (0, 1), (1, 0), (1, 0), (2, 1), (2, 1)])), 7)
check('todo perfecto', M.span(it([(b, 1) for b in range(6) for _ in (0, 1)])), 18)

print('-- ruido')
def res(ei, dic, clip, sp=30.0, sy=3.0):
    return {'span': 7, 'ei': {'items': [{'strict': x} for x in ei]}, 'dictado': {'pct': round(100 * sum(dic) / 6), 'items': [{'strict': x} for x in dic]},
            'clip': {'right': sum(clip), 'items': [{'right': bool(x)} for x in clip]}, 'mono': {'speech_s': sp, 'syll_s': sy}}
a = res([.5] * 12, [.5] * 6, [1, 0, 1, 0])
c = M.compara(a, res([.5] * 12, [.5] * 6, [1, 0, 1, 0]))
check('sin diferencia: nada cambia', any(x['cambio'] for x in c.values()), False)
c = M.compara(a, res([.55, .45] * 6, [.55] * 6, [1, 1, 1, 0], 34, 3.2))
check('diferencia pequeña y una pregunta más: dentro del ruido', any(x['cambio'] for x in c.values()), False)
c = M.compara(a, res([.9] * 12, [.9] * 6, [1, 1, 1, 1], 45, 4.0))
check('subida grande y estable: se afirma', (c['ei']['cambio'], c['dictado']['cambio'], c['speech_s']['cambio'], c['syll_s']['cambio']), (True, True, True, True))
check('dos preguntas de cuatro: aún dentro del ruido', c['clip']['cambio'], False)
ruido = [.1, .9] * 6
c = M.compara(a, res(ruido, [.5] * 6, [1, 0, 1, 0]))
check('muy dispar: su banda es ancha y no se afirma', c['ei']['cambio'], False)

print('-- sellado en las lecciones')
spec = importlib.util.spec_from_file_location('episodes_x', ROOT / 'build' / 'episodes.py')
ep_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ep_mod)
fr = FORMAS['A']['ei'][0]['no']
ep = {'lines': [{'who': 'mateo', 'no': 'Ja. ' + fr + ' Ja.'}, {'who': 'mateo', 'no': 'Hei.'}, {'who': 'mateo', 'no': 'Takk.'}],
      'glossary': [{'w': norsk.norm(w), 'lemma': '', 'es': '', 'pos': 'expr.'} for w in norsk.words('Ja. ' + fr + ' Hei Takk')],
      'phrases': [0, 1, 2], 'shadow': [0, 1, 2], 'questions': [], 'speak': {'q_no': 'Hei?', 'model_no': 'Hei.'}}
errs, _ = ep_mod.problems(ep, 'A1')
check('un episodio con una frase sellada es error', [e for e in errs if e.startswith('frase sellada')], [f'frase sellada: {fr}'])
ep['lines'][0]['no'] = 'Ja. Ja.'
ep['glossary'] = [{'w': x, 'lemma': '', 'es': '', 'pos': 'expr.'} for x in ('ja', 'hei', 'takk')]
errs, _ = ep_mod.problems(ep, 'A1')
check('sin frase sellada, nada', errs, [])

print('-- formas')
spec = importlib.util.spec_from_file_location('medida_build', ROOT / 'build' / 'medida.py')
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
B.AUDIO = AUD
check('formas de juguete bien', B.comprueba(FORMAS), [])
malo = json.loads(json.dumps(FORMAS))
malo['B']['ei'][11]['no'] = FORMAS['A']['ei'][11]['no']
errs = B.comprueba(malo)
check('4-grama compartido con otra forma: se ve', any('comparte 4-grama con la forma A' in e for e in errs), True)
malo = json.loads(json.dumps(FORMAS))
malo['C']['ei'][0]['no'] = 'Jeg.'
errs = B.comprueba(malo)
check('banda incompleta: se ve', any('banda (6, 7) con 1' in e for e in errs), True)
malo = json.loads(json.dumps(FORMAS))
malo['D']['clip']['dur'] = 60
check('clip largo: se ve', any('el clip dura' in e for e in B.comprueba(malo)), True)
malo = json.loads(json.dumps(FORMAS))
malo['D']['dictado'][0]['no'] = 'Tre ord her.'
check('dictado corto: se ve', any('dictado de 3 palabras' in e for e in B.comprueba(malo)), True)
malo = json.loads(json.dumps(FORMAS))
malo['A']['ei'][0]['qa']['ok'] = 0.5
check('voz por debajo del 90 %: se ve', any('por debajo del 90' in e for e in B.comprueba(malo)), True)
malo = json.loads(json.dumps(FORMAS))
malo['A']['ei'][0]['no'] = 'Vi kommer klokka åtte.'
check('un número en la imitación: se ve', any('número en la imitación' in e for e in B.comprueba(malo)), True)
malo = json.loads(json.dumps(FORMAS))
malo['A']['dictado'][0]['no'] = 'Vi kommer klokka åtte i dag.'
check('en el dictado sí vale', any('número' in e for e in B.comprueba(malo)), False)

# ---------------------------------------------------------------- API de verdad contra una BD temporal
print('-- API')
app.kick_transcriber = lambda: None
app.setup_plugins()
srv = app.ThreadingHTTPServer(('127.0.0.1', 0), app.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{srv.server_address[1]}/api/'
respuestas = []


def http(method, path, body=None, raw=None, ctype='application/json'):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(URL + path, data=data, method=method, headers={'Content-Type': ctype})
    try:
        with urllib.request.urlopen(req) as r:
            code, txt = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, txt = e.code, e.read()
    txt_s = txt.decode('utf-8', 'replace')
    respuestas.append((path, txt_s))
    return code, (json.loads(txt_s) if txt_s[:1] in '{[' else txt)


def pon_dia(day, hora=20):
    os.environ['SNAKK_NOW'] = f'{day}T{hora:02d}:00:00+01:00'


def ses(n=None):
    return http('GET', 'medida/estado')[1]['session']


def transcribe_todo(bien=1.0, voz=None):
    """Hace de transcribe.py: la frase tal cual, con la parte `bien` de sus palabras oídas."""
    with app.db() as con:
        for r in con.execute("SELECT * FROM recordings WHERE status='queued'").fetchall():
            if r['target']:
                ws = norsk.words(r['target'])
                k = round(len(ws) * bien)
                res = {'words': [{'w': w, 's': 'ok' if i < k else 'miss'} for i, w in enumerate(ws)], 'voice': {'speech_s': 2.0}}
                texto = ' '.join(ws[:k])
            else:
                res = {'voice': voz or {'speech_s': 31.2, 'syll_s': 3.1, 'pauses': 9, 'longest_pause': 2.4, 'first_voice_s': 0.8}}
                texto = 'hei jeg heter ana'
            con.execute("UPDATE recordings SET status='done', transcript=?, result=? WHERE id=?", (texto, json.dumps(res), r['id']))


AUDIO_FALSO = b'\0' * 1000


def sube(s, kind, idx):
    return http('POST', f"rec/upload?kind={kind}&ref={s['ref']}&idx={idx}&session={s['rec_session']}", raw=AUDIO_FALSO, ctype='audio/mp4')


def contesta_dictado(s, f, bien=True):
    for it in f['dictado']:
        http('POST', 'medida/responder', {'session': s['id'], 'part': 'dictado', 'idx': it['idx'], 'text': it['no'].upper() if bien else ''})


def contesta_clip(s, f, bien=True):
    for i, q in enumerate(f['clip']['questions']):
        http('POST', 'medida/responder', {'session': s['id'], 'part': 'pregunta', 'idx': i, 'choice': q['answer'] if bien else None})


# hace falta el punto de partida hecho (si no, primero eso) y que el control de 28 días esté a la vista
with app.db() as con:
    con.execute("INSERT INTO attempts(ts,day,kind,mode,ref,detail) VALUES('2026-10-01T20:00:00+01:00','2026-10-01','diag','main','diagnostico-1','{}')")
idx = {'episodes': [{'id': f'ep-{n:03d}', 'n': n, 'level': 'A1', 'title_no': f'T{n}', 'title_es': '', 'dur': 40} for n in range(1, 30)],
       'diag': ['diagnostico-1', 'diagnostico-2']}
app.load_index = lambda: idx
(st_code, st) = http('GET', 'state')
check('hoy: la medida va la primera', st['today']['items'][0]['k'], 'medida')
check('...son 14 minutos', st['today']['items'][0]['min'], 14)
check('...y el resto sigue a la vista', [i['k'] for i in st['today']['items'][1:2]], ['listen'])
check('...sin el punto de control opcional', [i for i in st['today']['items'] if i['k'] == 'diag'], [])
check('st.medida', (st['medida']['done_n'], st['medida']['due'], st['medida']['next']), (0, True, '2026-11-04'))
check('el día no cuenta por empezar', st['today']['done'], False)

code, m = http('POST', 'medida/empezar')
s = m['session']
f = FORMAS['A']
check('empieza la forma A', (code, s['forma'], s['ref']), (200, 'A', 'medida-a'))
check('empezar dos veces devuelve la misma', http('POST', 'medida/empezar')[1]['session']['id'], s['id'])

# una grabación se puede subir por su ref; la frase la pone el servidor
code, r = sube(s, 'ei', 0)
check('sube una frase', code, 200)
with app.db() as con:
    fila = dict(con.execute('SELECT * FROM recordings').fetchone())
check('el objetivo sale de la forma, no del navegador', fila['target'], f['ei'][0]['no'])
check('ref limpia', fila['ref'], 'medida-a')
check('sesión anotada', fila['session'], s['rec_session'])
check('ref inventada: 400', sube({**s, 'ref': 'medida-z'}, 'ei', 0)[0], 400)
check('idx fuera: 400', sube(s, 'ei', 99)[0], 400)

# corte: al volver sigue por donde iba
s2 = ses()
check('reanudable: la 1.ª consta', [x['rec'] for x in s2['ei']][:2], [True, False])
for i in range(1, 7):
    sube(s, 'ei', i)
s2 = ses()
check('tras 7 frases y un corte, quedan 5', sum(not x['rec'] for x in s2['ei']), 5)
check('la siguiente es la 8.ª', next(x['idx'] for x in s2['ei'] if not x['rec']), 7)
check('terminar con cosas pendientes: 409', http('POST', 'medida/terminar', {'session': s['id']})[0], 409)
st = http('GET', 'state')[1]
check('a medias: sigue en Hoy, sin dar el día', (st['today']['items'][0]['k'], st['today']['items'][0]['sub'], st['today']['done']), ('medida', 'sigue por donde ibas', False))

# escuchas: las cuenta el servidor
code, r = http('POST', 'medida/responder', {'session': s['id'], 'part': 'ei', 'idx': 7, 'play': True})
check('una escucha', r['plays'], 1)
check('consta al volver', ses()['ei'][7]['plays'], 1)
http('POST', 'medida/responder', {'session': s['id'], 'part': 'ei', 'idx': 7, 'play': True})
check('una segunda escucha (corte a media frase) queda', ses()['ei'][7]['plays'], 2)
check('ítem inexistente: 400', http('POST', 'medida/responder', {'session': s['id'], 'part': 'ei', 'idx': 50, 'play': True})[0], 400)
check('parte inexistente: 400', http('POST', 'medida/responder', {'session': s['id'], 'part': 'x', 'idx': 0, 'text': 'a'})[0], 400)
for i in range(7, 12):
    sube(s, 'ei', i)

# dictado y clip
code, r = http('POST', 'medida/responder', {'session': s['id'], 'part': 'dictado', 'idx': 0, 'text': f['dictado'][0]['no'].upper()})
check('responder no da nota', sorted(r), ['ok', 'plays'])
http('POST', 'medida/responder', {'session': s['id'], 'part': 'dictado', 'idx': 0, 'text': 'otra cosa'})
s2 = ses()
check('dictado respondido', [x['done'] for x in s2['dictado']][:2], [True, False])
contesta_dictado(s, f)
check('el primer dictado no se pisa con el reintento', M.calcula(app.db(), M._sesion(app.db(), s['id']))['dictado']['items'][0]['ok'], 5)
check('la opción se valida', http('POST', 'medida/responder', {'session': s['id'], 'part': 'pregunta', 'idx': 0, 'choice': 7})[0], 400)
http('POST', 'medida/responder', {'session': s['id'], 'part': 'pregunta', 'idx': 0, 'choice': f['clip']['questions'][0]['answer']})
http('POST', 'medida/responder', {'session': s['id'], 'part': 'pregunta', 'idx': 1, 'choice': (f['clip']['questions'][1]['answer'] + 1) % 3})
http('POST', 'medida/responder', {'session': s['id'], 'part': 'pregunta', 'idx': 2, 'choice': f['clip']['questions'][2]['answer']})
http('POST', 'medida/responder', {'session': s['id'], 'part': 'pregunta', 'idx': 3, 'choice': None})
check('«no lo sé» cuenta como respondida', all(q['done'] for q in ses()['clip']['questions']), True)
check('falta el monólogo', http('POST', 'medida/terminar', {'session': s['id']})[1]['faltan'], [['monologo', 0]])
check('monólogo sin objetivo', (sube(s, 'monologo', 0)[0], sube({**s, 'ref': 'x'}, 'monologo', 0)[0]), (200, 400))

# terminar: cuenta el día, una vez
day0 = '2026-11-04'
code, r = http('POST', 'medida/terminar', {'session': s['id']})
check('terminar', (code, r['next']), (200, '2027-01-27'))
check('terminar dos veces no suma', http('POST', 'medida/terminar', {'session': s['id']})[0], 200)
with app.db() as con:
    fil = con.execute("SELECT * FROM attempts WHERE kind='medida'").fetchall()
    check('un solo intento', (len(fil), fil[0]['mode'], fil[0]['ref'], fil[0]['day']), (1, 'main', 'A', day0))
    check('día hecho por la medida', plan.day_status(con, idx, day0), 'done')
st = http('GET', 'state')[1]
check('hoy: hecho', st['today']['done'], True)
check('hoy: sellada', (st['today']['items'][0]['k'], st['today']['items'][0]['done'], st['today']['items'][0]['sub']), ('medida', True, 'sellada'))
check('racha', st['streak'], 1)
check('st.medida tras terminar', (st['medida']['done_n'], st['medida']['next'], st['medida']['due'], st['medida']['open']), (1, '2027-01-27', False, False))
(CONT / 'forma-B.json').rename(CONT / 'forma-B.oculta')
st = http('GET', 'state')[1]
check('la tarjeta de hoy no depende de que la forma siguiente exista', (st['medida']['ready'], st['today']['items'][0]['k'], st['today']['items'][0]['done']), (False, 'medida', True))
(CONT / 'forma-B.oculta').rename(CONT / 'forma-B.json')

# cifras: esperan a la transcripción
r = http('GET', 'medida/resultados')[1]
check('sin transcribir, pendiente', r['sessions'][0]['pending'] > 0, True)
transcribe_todo(1.0)
r = http('GET', 'medida/resultados')[1]
u = r['sessions'][0]
check('cifras', (u['pending'], u['span'], u['dictado_pct'], u['clip_right'], u['clip_n'], u['speech_s'], u['syll_s'], u['audit']),
      (0, 18, 100, 2, 4, 31.2, 3.1, 0))
check('sin comparación con una sola medida', (r['cambio'], r['hay_cambio']), (None, False))
with app.db() as con:
    fila = con.execute("SELECT score, detail FROM attempts WHERE kind='medida'").fetchone()
    check('el intento se completa al transcribir', (fila['score'], json.loads(fila['detail'])['span']), (1.0, 18))
    sesion = dict(con.execute('SELECT * FROM medida_session').fetchone())
check('se sella: cifras guardadas', json.loads(sesion['result'])['span'], 18)

# al día siguiente, la medida ya no está
pon_dia('2026-11-05')
st = http('GET', 'state')[1]
check('mañana no toca', [i['k'] for i in st['today']['items']].count('medida'), 0)
check('...y el punto de control no vuelve', [i['k'] for i in st['today']['items']].count('diag'), 0)
pon_dia('2027-01-26')
check('83 días: aún no', http('GET', 'state')[1]['medida']['due'], False)
pon_dia('2027-01-27')
st = http('GET', 'state')[1]
check('84 días: toca', (st['medida']['due'], st['today']['items'][0]['k'], st['medida']['forma']), (True, 'medida', 'B'))
# pasada la medianoche sigue siendo el mismo día de Snakk
pon_dia('2027-01-27', 23)
s = http('POST', 'medida/empezar')[1]['session']
f = FORMAS['B']
check('la segunda medida es la forma B', (s['forma'], s['ref']), ('B', 'medida-b'))
for i in range(12):
    sube(s, 'ei', i)
sube(s, 'monologo', 0)
contesta_dictado(s, f, bien=True)
contesta_clip(s, f, bien=True)
transcribe_todo(1.0)
os.environ['SNAKK_NOW'] = '2027-01-28T00:30:00+01:00'
code, r = http('POST', 'medida/terminar', {'session': s['id']})
check('a las 00:30 cuenta para la noche de antes', (code, r['day'], r['next']), (200, '2027-01-27', '2027-04-21'))
r = http('GET', 'medida/resultados')[1]
check('dos medidas: sin cambio detectable', (len(r['sessions']), r['hay_cambio'], r['rodaje']), (2, False, True))
check('...y la clave por cifra', sorted(r['cambio']), ['clip', 'dictado', 'ei', 'speech_s', 'syll_s'])
check('la de 2 preguntas más sigue en ruido', (r['cambio']['clip']['antes'], r['cambio']['clip']['ahora'], r['cambio']['clip']['cambio']), (2, 4, False))

# una frase sin voz puntúa 0 y se marca
pon_dia('2027-04-21')
s = http('POST', 'medida/empezar')[1]['session']
f = FORMAS['C']
for i in range(12):
    sube(s, 'ei', i)
sube(s, 'monologo', 0)
contesta_dictado(s, f, bien=False)
contesta_clip(s, f, bien=False)
transcribe_todo(0.5, {'speech_s': 3.0, 'syll_s': 2.0})
with app.db() as con:
    con.execute("UPDATE recordings SET result=? WHERE session=? AND kind='ei' AND idx=1", (json.dumps({'silent': True, 'voice': {'speech_s': 0}}), s['rec_session']))
    con.execute("UPDATE recordings SET status='error', result=NULL WHERE session=? AND kind='ei' AND idx=2", (s['rec_session'],))
http('POST', 'medida/terminar', {'session': s['id']})
r = http('GET', 'medida/resultados')[1]
u = r['sessions'][-1]
check('dos a auditar y span caído', (u['audit'], u['span'], u['dictado_pct'], u['clip_right']), (2, 0, 0, 0))
check('caída grande: se afirma', (r['hay_cambio'], r['cambio']['ei']['cambio']), (True, True))
with app.db() as con:
    res = M.calcula(con, M._sesion(con, s['id']))
check('la marca distingue silencio de error', (res['ei']['items'][1]['silent'], res['ei']['items'][2]['error']), (True, True))

# audio
M.AUDIO = AUD
check('audio servido', http('GET', 'medida/audio/a/ei-00.mp3')[0], 200)
check('audio inexistente', http('GET', 'medida/audio/a/nada.mp3')[0], 404)
check('sin salirse de la carpeta', http('GET', 'medida/audio/a/..%2F..%2Fx.mp3')[0], 404)
check('el texto no se sirve como estático', http('GET', '../content/medida/forma-A.json')[0], 404)

# sellado: en nada de lo que ha ido al navegador está el texto ni la respuesta
print('-- nada sellado en las respuestas')
filtradas = [(p, t) for p, t in respuestas if p.startswith(('medida/', 'state'))] + [('attempts', json.dumps(http('GET', 'attempts?kind=medida')[1], ensure_ascii=False))]
malas = [(p, x) for p, t in filtradas for x in sealed if x.rstrip('.').lower() in t.lower()]
check(f'{len(filtradas)} respuestas sin texto sellado', malas, [])
check('tampoco lo que explica la respuesta', [p for p, t in filtradas if 'SECRETO' in t], [])
check('ni qué opción es la buena', [p for p, t in filtradas if p == 'medida/estado' and '"answer"' in t], [])

# forma que falta: la medida no aparece (seguro para desplegar antes de tener las formas)
(CONT / 'forma-D.json').rename(CONT / 'forma-D.oculta')
with app.db() as con:
    con.execute('UPDATE medida_session SET finished_day=? WHERE id=(SELECT MAX(id) FROM medida_session)', ('2026-01-01',))
pon_dia('2027-08-01')
st = http('GET', 'state')[1]
check('sin forma construida, no sale', (st['medida']['ready'], [i['k'] for i in st['today']['items']].count('medida')), (False, 0))
check('...y empezar da error, sin romper nada', http('POST', 'medida/empezar')[0], 400)
(CONT / 'forma-D.oculta').rename(CONT / 'forma-D.json')
frag = {**FORMAS['D'], 'ei': [None] * 12}
(CONT / 'forma-D.json').write_text(json.dumps(frag))
check('una forma a medio escribir tampoco', http('GET', 'state')[1]['medida']['ready'], False)
(CONT / 'forma-D.json').write_text(json.dumps(FORMAS['D']))

# habla real: del banco a la forma, y de la forma a una cifra aparte
print('-- habla real')
BANCO = TMP / 'banco'
(BANCO / 'content' / 'ekte').mkdir(parents=True)
(BANCO / 'www-ekte').mkdir()


def fragmento(i, **extra):
    no = ' '.join(palabra('q', 20 * i + k) for k in range(6))
    (BANCO / 'www-ekte' / f'c{i}.mp3').write_bytes(b'\xff\xfb' + b'\0' * 50)
    return {'id': f'c{i}', 'difficulty': i / 100, 'bokmal': no, 'dialect_forms': [], 'n_words': 6, 'duration': 3.0, 'asr_pass': True, 'asr_exact': 1.0,
            'rarest_rank': 100, 'speaker': f'P{i}', 'asr_text': no, 'audio': f'www-ekte/c{i}.mp3', **extra}


def banco(filas):
    (BANCO / 'content' / 'ekte' / 'clips.jsonl').write_text('\n'.join(json.dumps(x) for x in filas) + '\n')


B.ROOT = BANCO
B.CONTENT, B.AUDIO = CONT, AUD
for x in FORMAS:
    (CONT / f'forma-{x}.json').write_text(json.dumps(FORMAS[x], ensure_ascii=False))
check('sin banco: no hace nada', B.habla_real(), False)
inutiles = [fragmento(100, asr_pass=False), fragmento(101, dialect_forms=['dokker']), fragmento(102, n_words=3), fragmento(103, duration=9.0),
            {**fragmento(104), 'audio': 'www-ekte/no-existe.mp3'}, fragmento(105, asr_exact=0.75), fragmento(106, rarest_rank=9000),
            {**fragmento(107), 'bokmal': 'hva hva hva kan vi gjøre'}]
banco([fragmento(i) for i in range(15)] + inutiles)
check('15 útiles (y 8 que no valen): no alcanza', B.habla_real(), False)
banco([fragmento(i, speaker=f'P{i % 15}') for i in range(48)])
check('16 fragmentos pero solo 15 personas: tampoco', B.habla_real(), False)
check('...y la forma sigue sin ellos', M.forma('A').get('ekte'), None)
banco([fragmento(i) for i in range(48)] + inutiles + [{**fragmento(0), 'id': 'c49', 'speaker': 'P49', 'difficulty': 0.001}])   # el mismo texto, otra persona
check('con 16 o más: se reparten', B.habla_real(), True)
ek = {x: M.forma(x)['ekte'] for x in M.FORMAS}
check('4 por forma', [len(v) for v in ek.values()], [4, 4, 4, 4])
check('...numerados detrás del dictado', [i['idx'] for i in ek['A']], [6, 7, 8, 9])
ids = [i['clip'] for v in ek.values() for i in v]
check('...sin repetir fragmento', len(set(ids)), 16)
check('...ni comparten 4-gramas', len({i['no'] for v in ek.values() for i in v}), 16)
banco_filas = {f'c{i}': f'P{i}' for i in range(50)}
check('...cada uno de una persona distinta', len({banco_filas[c] for c in ids}), 16)
check('...del tercio más fácil', max(int(c[1:]) for c in ids if c != 'c49') < 18, True)
media = {x: sum(i['difficulty'] for i in v) / 4 for x, v in ek.items()}
check('...formas igual de difíciles', max(media.values()) - min(media.values()) < 0.01, True)
check('ids en sealed-clips.txt', sorted((CONT / 'sealed-clips.txt').read_text().split()), sorted(ids))
check('el audio se copia a la forma', all((AUD / i['audio']).exists() for v in ek.values() for i in v), True)
check('una segunda pasada no toca nada', B.habla_real(), False)
B.sella()
sellados = M.sellado()
check('su texto queda sellado', all(i['no'] in sellados for v in ek.values() for i in v), True)
sin_qa = {x: M.forma(x) for x in M.FORMAS}
check('las formas siguen pasando la comprobación', B.comprueba(sin_qa), [])

with app.db() as con:
    con.execute('UPDATE medida_session SET finished_day=? WHERE id=(SELECT MAX(id) FROM medida_session)', ('2026-01-01',))
pon_dia('2027-09-01')
s = http('POST', 'medida/empezar')[1]['session']
fd = M.forma(s['forma'])
check('el fragmento sale al final del dictado', [x['idx'] for x in s['dictado']], list(range(10)))
crudo = json.dumps(http('GET', 'medida/estado')[1], ensure_ascii=False).lower()
check('...sin su texto', [i['clip'] for i in fd['ekte'] if i['no'].lower() in crudo], [])
for i in range(12):
    sube(s, 'ei', i)
sube(s, 'monologo', 0)
contesta_clip(s, fd, bien=False)
contesta_dictado(s, fd, bien=True)
check('sin teclear los fragmentos no se termina', http('POST', 'medida/terminar', {'session': s['id']})[1]['faltan'],
      [['dictado', i['idx']] for i in fd['ekte']])
for k, it in enumerate(fd['ekte']):
    http('POST', 'medida/responder', {'session': s['id'], 'part': 'dictado', 'idx': it['idx'], 'text': it['no'] if k < 2 else ''})
transcribe_todo(1.0)
check('terminar con todo', http('POST', 'medida/terminar', {'session': s['id']})[0], 200)
r = http('GET', 'medida/resultados')[1]
u = r['sessions'][-1]
check('cifra aparte: no contamina el dictado', (u['dictado_pct'], u['ekte_pct']), (100, 50))
check('con la primera medida sin fragmentos no se compara esa cifra', 'ekte' in r['cambio'], False)

# las formas de verdad (content/medida/ no va en el repo: build/medida.py build las escribe)
if (ROOT / 'content' / 'medida').is_dir():
    print('-- formas de verdad (build/medida.py check)')
    env = {k: v for k, v in os.environ.items() if k not in ('SNAKK_MEDIDA_CONTENT', 'SNAKK_DB', 'SNAKK_NOW')}
    pr = subprocess.run([sys.executable, str(ROOT / 'build' / 'medida.py'), 'check'], capture_output=True, text=True, env=env)
    print(pr.stdout + pr.stderr[-500:])
    check('formas de verdad sin errores', pr.returncode, 0)
else:
    print('-- formas de verdad: no hay content/medida/ (se escriben con build/medida.py build), se salta')

srv.shutdown()
shutil.rmtree(TMP, ignore_errors=True)
print('FALLOS:', fails)
sys.exit(1 if fails else 0)
