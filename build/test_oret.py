#!/usr/bin/env python3
"""Pruebas de server/oret.py sobre una BD en memoria: huecos, qué toca hoy y vuelta de lo fallado.   venv/bin/python build/test_oret.py"""
import datetime as dt, json, shutil, sqlite3, sys, tempfile, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import oret   # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


def clip(n, text):
    return {'id': f'c{n}', 'rank': n, 'transcript': text, 'bokmal': text, 'duration': 3.0}


TEXTS = ['vi har jo egentlig lyst til dette', 'men her har jeg veldig lyst til å bruke et ord', 'det det er noe jeg vet du har vært opptatt av',
         'ja og det var vi ikke overhodet den gangen', 'gi dem en varm applaus', 'hurra hurra', 'jeg er her nå', 'vi er på jobb nå']
oret._clips = [clip(i, t) for i, t in enumerate(TEXTS)]
g, text = oret.gaps(oret._clips[0])
check('hasta dos huecos', len(g), 2)
check('la opción correcta está entre las opciones', all(x['word'].lower() in x['options'] for x in g), True)
check('tres opciones', [len(x['options']) for x in g], [3, 3])
check('nunca dos huecos seguidos', all(abs(text[:b['pos']].count(' ') - text[:a['pos']].count(' ')) > 1 for a, b in zip(g, g[1:])), True)
check('siempre el mismo ejercicio', oret.gaps(oret._clips[0])[0], g)
p = oret.public(oret._clips[0])
rebuilt = ''.join(x if isinstance(x, str) else p['gaps'][x['gap']]['word'] for x in p['parts'])
check('la frase se reconstruye entera', rebuilt, text)
check('sin nada que hueco, no se usa', oret.usable(clip(9, 'hurra hurra')), False)
check('no pregunta por lo que el reconocedor no confirma', [x['word'] for x in oret.gaps({**clip(10, 'vi er på jobb nå'), 'asr_doubt': [0, 1, 2]})[0]], ['nå'])

# los fragmentos de la medida no se practican: si los conoce, ya no miden
d = Path(tempfile.mkdtemp(prefix='oret-'))
(d / 'clips.jsonl').write_text('\n'.join(json.dumps(clip(i, t)) for i, t in enumerate(TEXTS[:3])) + '\n')
(d / 'sealed.txt').write_text('c1\n')
keep, oret._clips, oret.CLIPS, oret.SEALED = oret._clips, None, d / 'clips.jsonl', d / 'sealed.txt'
check('fuera los de la medida', [c['id'] for c in oret.clips()], ['c0', 'c2'])
oret._clips = keep
shutil.rmtree(d)

con = sqlite3.connect(':memory:')
con.row_factory = sqlite3.Row
con.executescript((ROOT / 'server' / 'app.py').read_text().split('SCHEMA = """')[1].split('"""')[0] + oret.SCHEMA)
TODAY = ['2026-11-05']
oret.setup(types.SimpleNamespace(
    today=lambda: TODAY[0], now=lambda: dt.datetime.fromisoformat(TODAY[0] + 'T23:00:00+01:00'),
    save_attempt=lambda c, a: c.execute('INSERT INTO attempts(ts,day,kind,mode,ref,score,max) VALUES(?,?,?,?,?,?,?)',
                                        (TODAY[0], TODAY[0], a['kind'], a['mode'], a['ref'], a['score'], a['max']))))
ids = lambda: [c['id'] for c in oret.due_today(con, TODAY[0])]  # noqa: E731
check('cinco de lo más fácil', ids(), ['c0', 'c1', 'c2', 'c3', 'c4'])
oret.grade(con, 'c0', 2, 2, 1, [])
check('bien: no vuelve; y hoy quedan cuatro', ids(), ['c1', 'c2', 'c3', 'c4'])
oret.grade(con, 'c1', 1, 2, 3, [])
check('hecho uno y fallado otro: quedan tres', ids(), ['c2', 'c3', 'c4'])
TODAY[0] = '2026-11-06'
check('mañana, lo siguiente', 'c1' in ids(), False)
TODAY[0] = '2026-11-08'
check('a los 3 días vuelve lo fallado, primero', ids()[0], 'c1')
oret.grade(con, 'c1', 0, 2, 1, [])
TODAY[0] = '2026-11-11'
oret.grade(con, 'c1', 0, 2, 1, [])
TODAY[0] = '2026-11-14'
check('tres veces fallado: se deja (no atasca)', 'c1' in ids(), False)

st = {'date': TODAY[0], 'today': {'ep': {'id': 'ep-004'}, 'items': [{'k': 'listen'}, {'k': 'speak'}]}}
oret.on_state(con, st, None)
check('escondida mientras Contesta va por debajo de la pauta', [x['k'] for x in st['today']['items']], ['listen', 'speak'])
con.execute("INSERT OR REPLACE INTO kv(k,v) VALUES('rung','3')")
oret.on_state(con, st, None)
check('va después de Escucha', [x['k'] for x in st['today']['items']], ['listen', 'oret', 'speak'])
check('no es obligatoria para el día', st['today']['items'][1]['optional'], True)
print('FALLOS:', fails)
sys.exit(1 if fails else 0)
