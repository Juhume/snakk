#!/usr/bin/env python3
"""Pruebas de la cola de server/transcribe.py: el reconocedor que muere a mitad deja la grabación a medias.
venv/bin/python build/test_transcribe.py"""
import json, os, sqlite3, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tmp = tempfile.TemporaryDirectory(prefix='transcribe-')
os.environ['SNAKK_DB'] = f'{tmp.name}/t.sqlite'
sys.path.insert(0, str(ROOT / 'server'))
import transcribe   # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


con = sqlite3.connect(os.environ['SNAKK_DB'])
con.executescript((ROOT / 'server' / 'app.py').read_text().split('SCHEMA = """')[1].split('"""')[0])


def add(rid, status, ts):
    con.execute('INSERT INTO recordings(id,ts,kind,ref,path,mime,status) VALUES(?,?,?,?,?,?,?)', (rid, ts, 'igjen', 'igjen', '/x', 'audio/wav', status))
    con.commit()


def status(rid):
    return con.execute('SELECT status FROM recordings WHERE id=?', (rid,)).fetchone()[0]


add('vieja', 'running', '1')   # la dejó un reconocedor de antes de contar los intentos
add('otra', 'queued', '2')
transcribe.requeue_orphans()
check('la que dejó a medias vuelve a la cola', status('vieja'), 'queued')
check('la que esperaba sigue esperando', status('otra'), 'queued')

r = transcribe.claim()
check('se coge la más antigua', r['id'], 'vieja')
check('…y queda en marcha', status('vieja'), 'running')
for i in range(2):
    transcribe.requeue_orphans()
    check(f'muere {i + 1}: otra oportunidad', status('vieja'), 'queued')
    check('…y se vuelve a coger', transcribe.claim()['id'], 'vieja')
transcribe.requeue_orphans()
check('a la tercera, error (un audio que lo mata no puede matarlo siempre)', status('vieja'), 'error')
row = con.execute("SELECT transcript, result FROM recordings WHERE id='vieja'").fetchone()
check('el error no se hace pasar por lo que dijo', row[0], '')
check('…y dice qué pasó', 'error' in json.loads(row[1]), True)
check('la siguiente no paga por ella', transcribe.claim()['id'], 'otra')
check('cuenta sus propios intentos', json.loads(con.execute("SELECT result FROM recordings WHERE id='otra'").fetchone()[0])['tries'], 1)
check('nada más que hacer', transcribe.claim(), None)

# sin el modelo: lo pendiente acaba en error con el motivo (y app.py lo enseña así, no como «no se oyó nada»)
add('sin', 'queued', '9')
transcribe.MODEL = '/no/existe'
transcribe.main()
r = con.execute("SELECT status, result FROM recordings WHERE id='sin'").fetchone()
check('sin reconocedor: error marcado como tal', (r[0], json.loads(r[1]).get('sin_modelo')), ('error', True))

con.close()
tmp.cleanup()
print('FALLOS:', fails)
sys.exit(1 if fails else 0)
