#!/usr/bin/env python3
"""Pruebas del Tur, sin Claude, sin Piper y sin tocar state/: pausas, verificador, selección y espaciado de intenciones,
recogida desde `jobs`, «sin material no se genera», montaje con voces de mentira, publicación y API.
Usa los episodios publicados (solo lectura) para que el vocabulario sea el de verdad.

  venv/bin/python build/test_tur.py
"""
import argparse, atexit, datetime as dt, importlib.util, json, os, shutil, sqlite3, sys, tempfile, types
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
# Un perfil de prueba, no el tuyo ni el de ejemplo: con un nombre de dos palabras y nombres que se pronuncian mal
_perfil = Path(tempfile.mkdtemp(prefix='perfil-')) / 'perfil.md'
_perfil.write_text('nombre: Jorge\nnombres: Las Palmas, Cáceres\npronuncia: Jorge=Horhe, Cáceres=Kaseres\n\n'
                   '## Sobre mí\nJorge es de Las Palmas y vive en Cáceres.\n')
os.environ['SNAKK_PERFIL'] = str(_perfil)
atexit.register(shutil.rmtree, _perfil.parent, ignore_errors=True)


def carga(nombre, path):
    spec = importlib.util.spec_from_file_location(nombre, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


T = carga('tur_build', ROOT / 'build' / 'tur.py')
S = carga('tur_srv', ROOT / 'server' / 'tur.py')
import numpy as np   # noqa: E402
import norsk         # noqa: E402
import plan          # noqa: E402

TZ = ZoneInfo('Europe/Madrid')
SCHEMA = (ROOT / 'server' / 'app.py').read_text().split('SCHEMA = """')[1].split('"""')[0]
fails = 0


def check(name, got, want=True):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


def con_new(path=':memory:'):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def ep(n):
    return json.loads((ROOT / 'www' / 'data' / 'episodes' / f'ep-{n:03d}.json').read_text())


if not (ROOT / 'www' / 'data' / 'episodes' / 'ep-003.json').exists():
    sys.exit(print('se salta: hacen falta los episodios publicados (build/build.py, con las voces de Piper)'))


EPS = [ep(3), ep(2), ep(1)]
VOC = T.Vocab(EPS)
DAY = '2026-11-03'
titulo_real = T.titulo     # el título depende de la hora: las pruebas no pueden depender de cuándo se lanzan
T.titulo = lambda day, ahora=None: titulo_real(day, dt.datetime(2026, 11, 3, 15, 0, tzinfo=TZ))


def job(c, jid, ts, kind='speak', ref='ep-003', answered=True, corrections=(), better=('', ''), transcript='', q='', silent=False, status='done'):
    rid = f'rec{jid}'
    c.execute("INSERT INTO recordings(id,ts,kind,ref,idx,status,transcript) VALUES(?,?,?,?,0,'done',?)", (rid, ts, kind, ref, transcript))
    res = {'answered': answered, 'better_no': better[0], 'better_es': better[1], 'corrections': list(corrections)}
    if silent:
        res['_silent'] = True
    c.execute('INSERT INTO jobs(id,ts,kind,ref,status,input,result) VALUES(?,?,?,?,?,?,?)',
              (jid, ts, kind, ref, status, json.dumps({'rec': rid, 'q_no': q, 'q_es': 'x'}), json.dumps(res)))


def guion_valido(n_rec=34, n_rol=16):
    """Un guion que pasa el verificador, hecho con palabras de los episodios 1-3."""
    sujetos = [('Jeg', 'Yo'), ('Du', 'Tú'), ('Han', 'Él'), ('Vi', 'Nosotros'), ('Ingrid', 'Ingrid'), ('Mateo', 'Mateo'), ('Kari', 'Kari')]
    sitios = [('Oslo', 'Oslo'), ('Norge', 'Noruega'), ('Spania', 'España'), ('Las Palmas', 'Las Palmas'), ('Cáceres', 'Cáceres')]
    verbos = [('bor i', 'vive en'), ('kommer fra', 'viene de')]
    frases = [(f'{su} {v} {si}.', f'{ses} {ves} {ses2}, dicen.') for su, ses in sujetos for v, ves in verbos for si, ses2 in sitios]
    n_es = n_rec - 12
    rec = [{'cue_lang': 'es', 'cue': es, 'no': no, 'es': es} for no, es in frases[:n_es]]
    for k in range(12):
        su = sujetos[k % len(sujetos)][0]
        si = sitios[(k // len(sujetos)) % len(sitios)][0]
        rec.append({'cue_lang': 'no', 'cue': f'Hvor {"bor" if k % 2 else "kommer"} {su}{"" if k % 2 else " fra"}, {sitios[k % 5][0]}?',
                    'no': f'{su} {"bor i" if k % 2 else "kommer fra"} {si}, ja {sitios[k % 5][0]}.', 'es': 'x'})
    rol = [{'who': 'ingrid', 'line_no': f'Hei! Bor du i {si}{" også" if k % 2 else ""}, {su}?',
            'line_es': 'x', 'reply_no': f'Ja, jeg bor i {si}{" også" if k % 2 else ""}, {su}.', 'reply_es': 'y'}
           for k, ((su, _), (si, _)) in enumerate(zip(sujetos * 3, sitios * 4))][:n_rol]
    return {'new_pieces': [{'no': 'bor i', 'es': 'vive en'}],
            'backchain': [{'es': 'Quiero un pan, por favor.', 'steps': ['takk', 'et brød, takk', 'vil ha et brød, takk', 'Jeg vil ha et brød, takk.']},
                          {'es': 'También vivo en Oslo.', 'steps': ['også', 'i Oslo også', 'bor i Oslo også', 'Jeg bor i Oslo også.']},
                          {'es': '¿De dónde eres?', 'steps': ['fra', 'du fra', 'kommer du fra', 'Hvor kommer du fra?']}],
            'recombine': rec, 'roleplay': rol}


def mat_base(intents=(), debidas=(), n_prev=0):
    return {'day': DAY, 'ep': EPS[0], 'eps': EPS, 'vocab': T.Vocab(EPS, intents), 'intents': list(intents), 'nuevas': [], 'jobs': [],
            'debidas': list(debidas), 'relleno': T.relleno_escenas(EPS), 'literal': T.literal_set(EPS), 'activas': set(), 'n_prev': n_prev,
            'trozos': [], 'level': 'A1'}


# --------------------------------------------------------------------------------- pausas
print('# Pausas')
check('modelo corto: mínimo de 3 s × 1,25', T.pausa(0.5), 3.75)
check('modelo de 2 s: (1,6×2 + 1) × 1,25', T.pausa(2.0), 5.25)
check('sin el factor de correr', T.pausa(2.0, 1), 4.2)
check('modelo largo crece', T.pausa(4.0) > T.pausa(2.0))
check('el factor es una constante', T.PAUSE_RUN, 1.25)

# --------------------------------------------------------------------------------- reconocedor
print('\n# Reconocedor')


class AsrFalso:
    oye = ''

    @classmethod
    def wer(cls, x, text, names=()):
        return norsk.wer(text, cls.oye, names), cls.oye


sys.modules['build'] = types.SimpleNamespace(Asr=AsrFalso)
AsrFalso.oye = 'Det koster 20.'
check('«tjue» escrito con cifras no es una palabra perdida', T.oido('x', 'Det koster tjue.', ())[0], 0)
AsrFalso.oye = 'Det koster.'
check('...pero si no la oye, sí', round(T.oido('x', 'Det koster tjue.', ())[0], 2), 0.33)
AsrFalso.oye = '20, takk.'
check('...y da igual la mayúscula', T.oido('x', 'Tjue, takk.', ())[0], 0)
del sys.modules['build']

# --------------------------------------------------------------------------------- verificador
print('\n# Verificador')
check('palabra de un episodio: conocida', VOC.classify('brødet'), 'known')
check('nombre en la lista blanca', VOC.classify('Cáceres'), 'name')
check('palabra que no ha salido', VOC.classify('sjokolade'), 'unknown')
m = mat_base()
if T.lex and T.lex.available():
    check('otra forma de un lema conocido: flexión', VOC.classify('naboen'), 'flex')
    check('pasado de un lema conocido: no, hasta el 15', VOC.classify('bodde'), 'unknown')
    check('...desde el 15, sí', T.Vocab(EPS, past_ok=True).classify('bodde'), 'flex')
real_sellado = T.medida.sellado
T.medida.sellado = lambda: [guion_valido()['recombine'][3]['no']]
rep = T.verifica(guion_valido(), m)
check('una frase sellada en el guion: fuera', 'recombine[3]' in [f['where'] for f in rep['fails'] if 'no se puede usar' in f['msg']], True)
T.medida.sellado = real_sellado
g = guion_valido()
rep = T.verifica(g, m)
check('un guion bueno pasa', [f['msg'] for f in rep['fails']], [])
check('cobertura 100 %', rep['stats']['cobertura'], 1.0)
check('duración estimada en 24 ± 3', T.DUR_MIN <= rep['stats']['estimado_s'] <= T.DUR_MAX)

malo = guion_valido()
malo['recombine'][3]['no'] = 'Jeg vil ha sjokolade.'
rep = T.verifica(malo, m)
check('palabra desconocida: dónde y cuál', [(f['where'], 'sjokolade' in f['msg']) for f in rep['fails']], [('recombine[3]', True)])
check('el fallo baja la cobertura', rep['stats']['cobertura'] < 1)
quitado = T.quita(malo, rep['fails'])
check('lo que sigue mal se quita', (len(quitado['recombine']), any('sjokolade' in r['no'] for r in quitado['recombine'])), (33, False))

malo = guion_valido()
malo['recombine'][5]['no'] = malo['recombine'][4]['no']
check('señal repetida', any('repetida' in f['msg'] for f in T.verifica(malo, m)['fails']))

malo = guion_valido()
for k in range(12):
    malo['recombine'][k]['no'] = sorted(m['literal'])[k]
rep = T.verifica(malo, m)
check('construir no es repetir literal', sum('ya la ha oído' in f['msg'] for f in rep['fails']) >= 1)
check('...caben hasta un 30 %', T.verifica(guion_valido(), m)['stats']['literales'] <= 0.3 * 34)

malo = guion_valido()
malo['recombine'] = malo['recombine'][:20]
check('faltan señales: no se puede quitar', any(not f['drop'] and 'hacen falta al menos' in f['msg'] for f in T.verifica(malo, m)['fails']))

malo = guion_valido()
for r in malo['recombine']:
    r['cue_lang'], r['cue'] = 'es', r['cue'] + ' x'
check('la señal tiene que pasar a noruego', any('en noruego' in f['msg'] for f in T.verifica(malo, m)['fails']))

malo = guion_valido()
malo['backchain'][0]['steps'] = ['takk', 'et brød', 'Jeg vil ha et brød, takk.']
check('hacia atrás: cada paso acaba como el anterior', any('no acaba en' in f['msg'] for f in T.verifica(malo, m)['fails']))

malo = guion_valido()
malo['recombine'][0]['cue'] = 'Vive en Sagene på Løkka dag'
check('noruego en la señal española: la voz no sabe leerlo', any('noruegas' in f['msg'] for f in T.verifica(malo, m)['fails']))
malo['recombine'][0]['cue'] = 'Vive en Grünerløkka.'
check('...salvo los nombres que sabe decir', any('noruegas' in f['msg'] for f in T.verifica(malo, m)['fails']), False)

malo = guion_valido()
malo['recombine'][0]['no'] = 'Det koster 20.'
check('las cifras van en letras', any('cifras' in f['msg'] for f in T.verifica(malo, m)['fails']))

malo = guion_valido()
corto = T.estima({'backchain': [], 'recombine': [], 'roleplay': []}, m)
check('sin guion la duración estimada no llega', sum(corto.values()) < T.DUR_MIN)
rep = T.verifica({**malo, 'backchain': [], 'recombine': [], 'roleplay': []}, m)
check('duración fuera de 24 ± 3: fallo', any(f['block'] == 'duracion' for f in rep['fails']))

malo = guion_valido()
malo['new_pieces'] = [{'no': 'sjokolade', 'es': 'chocolate'}, {'no': 'bor i', 'es': 'vive en'}, {'no': 'hun bor', 'es': 'ella vive'}]
check('pieza que no sale de los episodios', sum('no sale de los episodios' in f['msg'] for f in T.verifica(malo, m)['fails']), 2)
malo['new_pieces'] = [{'no': 'tjue', 'es': 'veinte'}]
check('pieza con menos de 3 usos', any('solo se usa' in f['msg'] for f in T.verifica(malo, m)['fails']))
malo['new_pieces'] = [{'no': 'bor i', 'es': 'vive en'}]
check('pieza bien usada', any(f['block'] == 'new_pieces' for f in T.verifica(malo, m)['fails']), False)

malo = guion_valido()
ec = T.asegura_ecos(malo, [{'echo': True, 'q_no': 'Hva vil du ha på butikken?', 'no': 'Jeg vil ha et brød, takk.', 'es': 'Quiero un pan.'}])
check('la pregunta que repitió va al juego de rol', (len(ec['roleplay']), ec['roleplay'][0]['reply_no']), (17, 'Jeg vil ha et brød, takk.'))
check('...solo si no está ya', len(T.asegura_ecos(ec, [{'echo': True, 'q_no': 'Hva vil du ha på butikken?', 'no': 'x', 'es': 'y'}])['roleplay']), 17)

# --------------------------------------------------------------------------------- bucle de escritura
print('\n# Guion: reescritura dirigida y editor')


class Falso:
    """Claude de mentira: el guionista falla y va corrigiendo lo que se le pide."""
    def __init__(self, guiones, editado=None):
        self.guiones, self.editado, self.prompts = list(guiones), editado, []

    def __call__(self, prompt, system, schema, effort='medium'):
        self.prompts.append((system, prompt))
        if system is T.EDITOR:
            return {'script': self.editado or self.ultimo, 'intents': [], 'changes': ['un cambio']}
        self.ultimo = self.guiones.pop(0)
        return self.ultimo


con_palabra = guion_valido()
con_palabra['recombine'][2]['no'] = 'Jeg vil ha sjokolade.'
f = Falso([con_palabra, guion_valido()])
s, info = T.hacer_guion(mat_base(), f)
check('una reescritura arregla el fallo', info['vueltas'], [1, 0, 0])
check('la reescritura lleva la lista exacta de fallos', 'recombine[2]: palabras que no sabe: sjokolade' in f.prompts[1][1])
check('el editor pasa después', f.prompts[2][0] is T.EDITOR)

siempre_mal = guion_valido()
siempre_mal['recombine'][2]['no'] = 'Jeg vil ha sjokolade.'
f = Falso([siempre_mal, siempre_mal, siempre_mal])
s, info = T.hacer_guion(mat_base(), f)
check('como mucho dos reescrituras', sum(sys_ is T.WRITER for sys_, _ in f.prompts), 3)
check('lo que sigue mal no se publica', any('sjokolade' in r['no'] for r in s['recombine']), False)
check('...y queda anotado', info['quitadas'][0]['where'], 'recombine[2]')
check('sin palabras desconocidas al final', T.verifica(s, mat_base())['stats']['desconocidas'], 0)

editado = guion_valido()
editado['recombine'][1]['no'] = 'Mateo bor i Oslo, sjokolade.'
f = Falso([guion_valido(), editado, editado], editado)
s, info = T.hacer_guion(mat_base(), f)
check('lo que estropea el editor también pasa por el verificador', any('sjokolade' in r['no'] for r in s['recombine']), False)

try:
    casi = guion_valido()
    for r in casi['recombine']:
        r['no'] += ' sjokolade'
    T.hacer_guion(mat_base(), Falso([casi, casi, casi]))
    check('guion irrecuperable: falla en vez de publicar', False)
except RuntimeError as e:
    check('guion irrecuperable: falla en vez de publicar', 'cobertura' in str(e) or 'corto' in str(e))

# --------------------------------------------------------------------------------- selección y espaciado
print('\n# Intenciones: selección y espaciado')


def intent(no, es, day=DAY, hits=0, said='x', **k):
    return {'no': no, 'es': es, 'day': day, 'hits': hits, 'said': said, 'ts': f'{day}T20:00:00+01:00', **k}


ayer, viejo, usado = intent('A b', 'x'), intent('C d', 'y', day='2026-10-20'), intent('E f', 'z', hits=5)
check('pesa más lo reciente', T.prioridad(ayer, DAY) > T.prioridad(viejo, DAY))
check('pesa más lo que no ha salido', T.prioridad(ayer, DAY) > T.prioridad(usado, DAY))
check('lo vencido suma', T.prioridad({**ayer, 'due': True}, DAY) > T.prioridad(ayer, DAY))
check('un eco suma', T.prioridad({**ayer, 'echo': True}, DAY) > T.prioridad(ayer, DAY))


def dur_fija(it, k):
    return T.dur_senal(1.6, 1.8, k < 2)


TALL = 'null en to tre fire fem seks sju åtte ni ti elleve tolv tretten fjorten femten seksten sytten atten nitten tjue'.split()
ints = [intent(f'Jeg bor i {TALL[k]}.', f'Vivo en {k}.', day=(dt.date(2026, 11, 3) - dt.timedelta(days=k // 3)).isoformat()) for k in range(12)]
deb = [{'key': f'p:{k}', 'kind': 'debido', 'cue': f'frase {k}', 'no': f'Det er frase {TALL[k]}.', 'es': f'frase {k}'} for k in range(8)]
rell = [{'key': f'l:{k}', 'kind': 'escena', 'cue': f'línea {k}', 'no': f'Det er linje {TALL[k]}.', 'es': f'línea {k}'} for k in range(20)]


def corre(ints, deb, rell, dur=dur_fija):
    items, reserva = T.reparto(ints, deb, rell, DAY)
    orden = T.calendario(items, reserva, dur)
    t, por, sale = 0.0, {}, []
    for it, k in orden:
        por.setdefault(it['key'], []).append(t)
        sale.append(it['key'])
        t += dur(it, k)
    return items, orden, por, t


items, orden, por, t = corre(ints, deb, rell)
intenciones = [it for it in items if it['kind'] == 'intencion']
check('como mucho 10 intenciones', len(intenciones) <= T.MAX_INTENTS)
check('se quedan fuera las más viejas', {it['no'] for it in intenciones} & {ints[10]['no'], ints[11]['no']}, set())
check('el bloque tiene 25-30 señales', T.SENAL_MIN <= len(orden) <= T.SENAL_MAX)
check('cada intención sale 2-3 veces', sorted({len(por[it['key']]) for it in intenciones}) in ([2], [2, 3], [3]))
gaps = [b - a for ts in por.values() for a, b in zip(ts, ts[1:])]
check('huecos ≥ 2 min', min(gaps) >= T.GAP_MIN)
check('huecos ≤ 10 min', max(gaps) <= T.GAP_MAX)
check('el bloque dura ~6 min', 300 <= t <= 450)
check('lo debido cabe', any(it['kind'] == 'debido' for it, _ in orden))

items, orden, por, t = corre(ints[:2], [], rell)
check('con 2 intenciones el relleno completa', T.SENAL_MIN <= len(orden) <= T.SENAL_MAX)
check('...y siguen a su hueco', all(b - a >= T.GAP_MIN for ts in por.values() for a, b in zip(ts, ts[1:])))
items, orden, por, t = corre(ints[:3], [], [])
check('sin relleno, antes una aparición de menos que romper el hueco', all(b - a >= T.GAP_MIN for ts in por.values() for a, b in zip(ts, ts[1:])))
items, orden, por, t = corre([], deb[:2], [])
check('sin intenciones, solo lo debido', (len(orden), {it['kind'] for it, _ in orden}), (2, {'debido'}))
it_dup = intent(deb[1]['no'], 'x')
items, _ = T.reparto([it_dup], deb, [], DAY)
check('lo debido que ya es intención no sale dos veces', sum(T.clave(i['no']) == T.clave(deb[1]['no']) for i in items), 1)

items, _ = T.reparto([intent('Jeg heter Jorge.', 'x'), intent('Jeg heter Jorge', 'y')], [], [], DAY)
check('la misma frase con otra puntuación es la misma intención', len(items), 1)

marcadas = [intent('Jeg heter Jorge.', 'Me llamo Jorge.'), intent('Jeg bor i Oslo.', 'Vivo en Oslo.')]
resto = T.marca_debidas(marcadas, [{'card': 'e:a:0', 'kind': 'fix', 'payload': {'said': 'jeg er', 'term': 'Jeg heter Jorge'}},
                                   {'card': 'p:ep-1:2', 'kind': 'phrase', 'payload': {'no': 'Hei!', 'es': 'Hola'}},
                                   {'card': 'p:ep-1:3', 'kind': 'phrase', 'payload': {'no': 'Sin español'}}])
check('el error vencido se une a su intención', (marcadas[0].get('due'), marcadas[1].get('due')), (True, None))
check('las frases vencidas son señales sueltas', [r['key'] for r in resto], ['p:ep-1:2'])

# --------------------------------------------------------------------------------- recogida desde jobs
print('\n# Recogida desde jobs')
c = con_new()
job(c, 'a1', '2026-11-02T00:09:53+01:00', corrections=[{'original': 'jeg er horhe', 'corrected': 'Jeg heter Jorge', 'why_es': 'nombre', 'tag': 'verb'},
                                                       {'original': 'igual', 'corrected': 'Igual.', 'why_es': '', 'tag': 'other'}],
    better=('Jeg heter Jorge.', 'Me llamo Jorge.'), transcript='jeg er horhe', q='Hva heter du?')
job(c, 'a2', '2026-11-03T00:02:40+01:00', answered=False, better=('Jeg vil ha et brød, takk.', 'Quiero un pan.'),
    transcript='hva vil du ha på butikken hva vil du ha på butikken', q='Hva vil du ha på butikken?')
job(c, 'a3', '2026-11-03T00:05:00+01:00', answered=False, silent=True, transcript='')
job(c, 'a4', '2026-11-03T00:06:00+01:00', status='error', transcript='nada')
job(c, 'a5', '2026-09-01T20:00:00+01:00', transcript='hace mucho')
job(c, 'a6', '2026-11-04T20:00:00+01:00', transcript='futuro')
cs = T.candidates_from_jobs(c, DAY)
check('solo los corregidos, oídos y dentro de la ventana', [x['source'] for x in cs], ['job:a1', 'job:a2'])
check('el día es el lógico (las 00:09 son de la noche de antes)', cs[0]['day'], '2026-11-01')
check('trae lo dicho de la grabación', cs[0]['transcript'], 'jeg er horhe')
check('una «corrección» que no cambia nada no vale', [x['said'] for x in cs[0]['corrections']], ['jeg er horhe'])
check('la versión mejor viene con su español', (cs[0]['better_no'], cs[0]['better_es']), ('Jeg heter Jorge.', 'Me llamo Jorge.'))
check('detecta el eco de un trabajo viejo', (cs[0]['echo'], cs[1]['echo']), (False, True))
check('lo ya leído se salta', [x['source'] for x in T.candidates_from_jobs(c, DAY, {'job:a1'})], ['job:a2'])

voc = T.Vocab(EPS)
buenas = [{'source': 'job:a1', 'said': 'jeg er horhe', 'es': 'Me llamo Jorge.', 'no': 'Jeg heter Jorge.', 'why_es': 'nombre', 'tag': 'verb', 'q_no': ''},
          {'source': 'job:a2', 'said': 'hva vil du ha på butikken', 'es': 'Quiero un pan, por favor.', 'no': 'Jeg vil ha et brød, takk.', 'why_es': '', 'tag': 'eco', 'q_no': 'Hva vil du ha?'},
          {'source': 'job:a2', 'said': 'x', 'es': 'Me gusta el chocolate.', 'no': 'Jeg liker sjokolade.', 'why_es': '', 'tag': 'other', 'q_no': ''},
          {'source': 'job:nada', 'said': 'x', 'es': 'x', 'no': 'Jeg bor i Oslo.', 'why_es': '', 'tag': 'other', 'q_no': ''},
          {'source': 'job:a1', 'said': 'x', 'es': '', 'no': 'Jeg heter Mateo.', 'why_es': '', 'tag': 'other', 'q_no': ''}]
pregs = []


def ask_int(prompt, system, schema, effort='medium'):
    pregs.append(prompt)
    return {'intents': buenas}


todas, nuevas, jobs = T.recoge_intenciones(c, DAY, voc, ask_int, [], True)
check('Claude deduce: lo inventado, sin fuente o sin español se descarta', [i['no'] for i in nuevas], ['Jeg heter Jorge.', 'Jeg vil ha et brød, takk.'])
check('el prompt lleva lo que dijo y lo que le corrigieron', 'jeg er horhe' in pregs[0] and 'Jeg vil ha et brød, takk.' in pregs[0])
check('el eco lleva su pregunta', [(i['echo'], i['q_no']) for i in nuevas], [(False, ''), (True, 'Hva vil du ha?')])
check('los trabajos quedan por apuntar', jobs, ['job:a1', 'job:a2'])

# al libro, sin repetir trabajo: la noche siguiente no se pregunta a Claude
with c:
    T.guarda_intenciones(c, nuevas, jobs, todas)
    T.apunta_usos(c, nuevas[:1], '2026-11-04T03:10:00+01:00')
filas = [dict(r) for r in c.execute('SELECT no, es, source, hits, last_hit, day FROM intents ORDER BY id')]
check('van a la tabla intents', [f['no'] for f in filas], ['Jeg heter Jorge.', 'Jeg vil ha et brød, takk.'])
check('hits+1 y last_hit al usarla', (filas[0]['hits'], filas[0]['last_hit'], filas[1]['hits']), (1, '2026-11-04T03:10:00+01:00', 0))
pregs.clear()
todas2, nuevas2, jobs2 = T.recoge_intenciones(c, DAY, T.Vocab(EPS), ask_int, [], False)
check('la segunda noche no pregunta lo ya leído', (pregs, nuevas2, jobs2), ([], [], []))
check('el eco sobrevive en el kv', [(i['echo'], i['q_no']) for i in todas2 if 'brød' in i['no']], [(True, 'Hva vil du ha?')])

c.execute("INSERT INTO intents(ts,day,source,said,no) VALUES('2026-11-03T20:00:00+01:00','2026-11-03','dialog','jeg vil kaffe','Jeg vil ha brød.')")


def ask_es(prompt, system, schema, effort='medium'):
    pregs.append(prompt)
    src = next(l.split()[1] for l in prompt.splitlines() if l.startswith('Source'))
    return {'intents': [{'source': src, 'said': 'jeg vil kaffe', 'es': 'Quiero pan.', 'no': 'Jeg vil ha brød.', 'why_es': '', 'tag': 'other', 'q_no': ''}]}


todas3, _, _ = T.recoge_intenciones(c, DAY, T.Vocab(EPS), ask_es, [], True)
check('una intención de la tabla sin español: lo deduce Claude', next(i['es'] for i in todas3 if i['no'] == 'Jeg vil ha brød.'), 'Quiero pan.')

# --------------------------------------------------------------------------------- material y días
print('\n# Sin material no se genera')
c = con_new()
check('BD vacía: nada', T.hay_practica(c, DAY), False)
job(c, 'b1', '2026-10-31T20:00:00+01:00', transcript='algo', better=('Jeg bor i Oslo.', 'Vivo en Oslo.'))
check('hace 3 días: fuera de la ventana', T.hay_practica(c, DAY), False)
check('un día antes aún cuenta', T.hay_practica(c, '2026-11-02'), True)
job(c, 'b2', '2026-11-03T20:00:00+01:00', silent=True, transcript='')
check('un micro mudo no es práctica', T.hay_practica(c, DAY), False)
c.execute("INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES('2026-11-03T20:00:00+01:00','2026-11-03','listen','main','ep-003',3,3,'{}')")
check('escuchar sin hablar no es práctica', T.hay_practica(c, DAY), False)
job(c, 'b3', '2026-11-02T20:00:00+01:00', transcript='algo', better=('Jeg bor i Oslo.', 'Vivo en Oslo.'))
check('hablar anteayer sí', T.hay_practica(c, DAY), True)
for kind in ('silent', 'control', 'echo'):
    c2 = con_new()
    c2.execute("INSERT INTO jobs(id,ts,kind,ref,status,input,result) VALUES('j','2026-11-03T21:00:00+01:00','dialog','ep-001','done','{}',?)", (json.dumps({'kind': kind}),))
    check(f'una conversación que solo fue «{kind}» no es práctica', T.hay_practica(c2, DAY), False)
    c2.close()
c2 = con_new()
c2.execute("INSERT INTO jobs(id,ts,kind,ref,status,input,result) VALUES('j','2026-11-03T21:00:00+01:00','dialog','ep-001','done','{}',?)", (json.dumps({'kind': 'reply'}),))
check('contestar a un personaje sí', T.hay_practica(c2, DAY), True)
c2.close()
sucios = [{'said': 'ovenfor kommer det fra', 'no': 'Jeg kommer fra Spania.', 'es': 'e', 'day': DAY},
          {'said': 'jeg er horhe', 'no': 'Jeg heter Jorge.', 'es': 'e', 'day': DAY}]
destac = {x['no']: x['said'] for x in T.destacados(sucios, DAY)}
check('tachado solo si se parece: lo del reconocedor, fuera', destac, {'Jeg heter Jorge.': 'jeg er horhe', 'Jeg kommer fra Spania.': ''})
check('…y primero lo que sí se parece', T.destacados(sucios, DAY)[0]['no'], 'Jeg heter Jorge.')
pie = T.pie({'title': 'Tur', 'dur': 1500, 'highlights': T.destacados(sucios, DAY)})
check('el pie de Telegram, sin «» vacías', ('«»' in pie, '«jeg er horhe» → <b>Jeg heter Jorge.</b>' in pie, '\n<b>Jeg kommer fra Spania.</b>' in pie), (False, True, True))
check('a las 03:10 es el día de ayer', plan.logical_date(dt.datetime(2026, 11, 4, 3, 10, tzinfo=TZ)).isoformat(), DAY)

tmp = Path(tempfile.mkdtemp(prefix='test-tur-'))
db_vacia = tmp / 'vacia' / 'snakk.sqlite'
db_vacia.parent.mkdir()
con_new(db_vacia).close()


def no_llamar(*a, **k):
    raise AssertionError('no debía llamar a Claude')


args = argparse.Namespace(db=str(db_vacia), date=DAY, dry=False, force=False, no_qa=True, guion=None)
check('sin material: sale bien', T.hoy(args, ask=no_llamar), 0)
check('...y no deja nada', list((db_vacia.parent / 'tur').glob('*')), [])

# --------------------------------------------------------------------------------- montaje con voces de mentira
print('\n# Montaje')


class VocesFalsas:
    """Un tono en vez de voz, con la duración que tendría la frase: el montaje no sabe la diferencia."""
    def __init__(self):
        self.qa = {}

    @staticmethod
    def _tono(d):
        n = int(d * T.SR)
        return (0.25 * np.sin(2 * np.pi * 220 * np.arange(n) / T.SR)).astype(np.float32)

    def no(self, text, who=T.VOZ_MODELO):
        return self._tono(T.est_no(text))

    def es(self, text):
        return self._tono(T.est_es(text))

    def escena(self, e, tempo=1.0):
        return self._tono(e['audio']['dur'] / tempo)

    def suelta(self):
        pass


ints_real = [intent('Jeg heter Jorge.', 'Me llamo Jorge.', said='jeg er horhe'),
             intent('Jeg bor i Cáceres.', 'Vivo en Cáceres.', said='jeg bor på kaseres'),
             intent('Jeg vil ha et brød, takk.', 'Quiero un pan, por favor.', said='hva vil du ha på butikken', echo=True, q_no='Hva vil du ha på butikken?'),
             intent('Moren min og faren min bor i Las Palmas.', 'Mis padres viven en Las Palmas.', said='moren min enn for'),
             intent('Søsteren min bor også der.', 'Mi hermana también vive allí.', said='søsteren min bor laspalma'),
             intent('Jeg snakker veldig godt norsk.', 'Hablo muy bien noruego.', said='veldig god norsk'),
             intent('Jeg kommer fra Spania.', 'Soy de España.', said='ovenfor kommer det fra', day='2026-11-01')]
mat = mat_base(ints_real)
s = T.asegura_ecos(guion_valido(), ints_real)
check('el guion con esas intenciones también pasa', [f['msg'] for f in T.verifica(s, mat)['fails']], [])
wav = tmp / 'crudo.wav'
p = T.Pista(wav)
res = T.monta(s, mat, VocesFalsas(), p)
p.cierra()
secs = {x['id']: x for x in res['sections']}
check('bloques en el orden del estudio', [x['id'] for x in res['sections']], ['frio', 'atras', 'recombina', 'escena', 'ayer', 'rol', 'natural'])
check('señales de recombinar: 25-30', T.SENAL_MIN <= secs['recombina']['signals'] <= T.SENAL_MAX)
check('señales de «ayer»: 25-30', T.SENAL_MIN <= secs['ayer']['signals'] <= T.SENAL_MAX)
for k, x in secs.items():
    # la escena en frío dura lo que dure el episodio, dos veces; recombinar y «ayer» le ceden lo que se pase (cuenta el total)
    objetivo = 2 * mat['ep']['audio']['dur'] + 6 if k == 'frio' else x['target']
    check(f'{k}: tiempo cercano a la tabla ({x["dur"]:.0f} s de {objetivo:.0f})', 0.65 * objetivo <= x['dur'] <= 1.45 * objetivo)
total = res['sections'][-1]['end']
check(f'total {total / 60:.1f} min, en 24 ± 3', T.DUR_MIN <= total <= T.DUR_MAX)
rec = [x for x in res['signals'] if x['sec'] == 'recombina']
primera_no = next(i for i, x in enumerate(rec) if x['cue_lang'] == 'no')
check('la señal pasa a noruego a lo largo del bloque', (primera_no > len(rec) / 3, rec[-1]['cue_lang'], rec[0]['cue_lang']), (True, 'no', 'es'))
sg = rec[0]
d = sg['model_end'] - sg['model']
check('la pausa de respuesta es la de la fórmula', round(sg['model'] - sg['cue_end'], 1), round(T.pausa(round(d, 3)), 1))
check('...y el hueco de repetir, antes del segundo modelo', round(sg['model2'] - sg['model_end'], 1), round(T.hueco_repite(round(d, 3)), 1))
gaps = T.huecos(res['signals'])
check('apariciones separadas 2-10 min en el audio', (min(gaps) >= T.GAP_MIN, max(gaps) <= T.GAP_MAX), (True, True))
ay = [x for x in res['signals'] if x['sec'] == 'ayer' and x.get('key', '').startswith('i:') and 'brød' in x['no']]
check('el eco se entrena con su pregunta en noruego', [x['cue_lang'] for x in ay][:2], ['es', 'no'])
check('la pregunta que repitió sale en el juego de rol', any('butikken' in x['cue'] for x in res['signals'] if x['sec'] == 'rol'))
check('el juego de rol tiene personaje, pausa y modelo', all(x['model'] > x['cue_end'] for x in res['signals'] if x['sec'] == 'rol'))
check('las intenciones usadas', {i['no'] for i in res['usadas']}, {i['no'] for i in ints_real})

m2 = mat_base(ints_real, n_prev=9)
p2 = T.Pista(tmp / 'crudo2.wav')
res2 = T.monta(s, m2, VocesFalsas(), p2)
p2.cierra()
check('a la décima vez, sin instrucciones sobra tiempo', res2['sections'][0]['dur'] < res['sections'][0]['dur'])
check('el contrato se dice las primeras veces', (T.FRASES['contrato'][1], T.FRASES['ayer'][1]), (3, None))

ord_rec = T.ordena_recombina(guion_valido()['recombine'])
mitad = len(ord_rec) // 2
check('orden: español al principio, noruego al final', (ord_rec[0]['cue_lang'], ord_rec[-1]['cue_lang'], all(r['cue_lang'] == 'es' for r in ord_rec[:mitad])), ('es', 'no', True))
aj = T.ajusta_recombina(ord_rec, lambda r: 13.0, 360, mat['literal'])
check('se recorta al tiempo del bloque', (T.SENAL_MIN <= len(aj) <= T.SENAL_MAX, sum(r['cue_lang'] == 'no' for r in aj) >= 6), (True, True))

check('los nombres del perfil, bien dichos', (T.NO_RESPELL['Jorge'], T.NO_RESPELL['Cáceres']), ('Horhe', 'Kaseres'))
check('el nombre real no cambia en el texto', 'Jorge' in T.clave('Jeg heter Jorge.').title(), True)

# --------------------------------------------------------------------------------- de punta a punta, con Claude y Piper falsos
print('\n# De punta a punta (--no-qa, voces y Claude falsos)')
db = tmp / 'copia' / 'snakk.sqlite'
db.parent.mkdir()
c = con_new(db)
c.execute('PRAGMA journal_mode=WAL')
for n, d in ((1, '2026-11-01'), (2, '2026-11-01'), (3, '2026-11-02')):
    c.execute("INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)",
              (f'{d}T23:00:00+01:00', d, 'listen', 'main', f'ep-{n:03d}', 3, 3, '{}'))
job(c, 'c1', '2026-11-03T00:02:40+01:00', answered=False, better=('Jeg vil ha et brød, takk.', 'Quiero un pan, por favor.'),
    transcript='hva vil du ha på butikken', q='Hva vil du ha på butikken?')
job(c, 'c2', '2026-11-02T00:09:53+01:00', corrections=[{'original': 'jeg er horhe', 'corrected': 'Jeg heter Jorge', 'why_es': 'nombre', 'tag': 'verb'}],
    better=('Jeg heter Jorge.', 'Me llamo Jorge.'), transcript='jeg er horhe', q='Hva heter du?')
c.execute("INSERT INTO srs(card,kind,payload,ef,ivl,reps,lapses,due,added,first_seen) VALUES('p:ep-003:4','phrase',?,2.5,1,1,0,?,?,?)",
          (json.dumps({'no': 'Hva koster brødet?', 'es': '¿Cuánto cuesta el pan?'}), '2026-11-03T04:00:00+01:00', '2026-11-02', '2026-11-02'))
c.commit()
antes = (c.execute('SELECT COUNT(*) FROM attempts').fetchone()[0], c.execute('SELECT COUNT(*) FROM srs').fetchone()[0],
         json.dumps([dict(r) for r in c.execute('SELECT * FROM kv')]))
c.close()


def ask_todo(prompt, system, schema, effort='medium'):
    if system is T.INTENTS_SYSTEM:
        return {'intents': [
            {'source': 'job:c2', 'said': 'jeg er horhe', 'es': 'Me llamo Jorge.', 'no': 'Jeg heter Jorge.', 'why_es': 'nombre', 'tag': 'verb', 'q_no': ''},
            {'source': 'job:c1', 'said': 'hva vil du ha på butikken', 'es': 'Quiero un pan, por favor.', 'no': 'Jeg vil ha et brød, takk.', 'why_es': '', 'tag': 'eco', 'q_no': 'Hva vil du ha på butikken?'}]}
    if system is T.EDITOR:
        return {'script': guion_valido(), 'intents': [], 'changes': ['ninguno']}
    return guion_valido()


Verdadera = T.Voces
T.Voces = lambda speed, tmp=None: VocesFalsas()
args = argparse.Namespace(db=str(db), date=DAY, dry=True, force=False, no_qa=True, guion=None)
check('--dry genera', T.hoy(args, ask=ask_todo), 0)
tur = db.parent / 'tur'
check('deja mp3 y json junto a la BD', sorted(p.name for p in tur.glob('*')), [f'{DAY}.json', f'{DAY}.mp3'])
c = con_new(db)
check('--dry no escribe en la BD', (c.execute('SELECT COUNT(*) FROM intents').fetchone()[0],
                                    json.dumps([dict(r) for r in c.execute('SELECT * FROM kv')])), (0, antes[2]))
c.close()
meta = json.loads((tur / f'{DAY}.json').read_text())
check('título y fecha', (meta['date'], meta['title']), (DAY, 'Tur · 3 nov'))
check('registra la fórmula de la pausa', meta['params']['pausa_run'], 1.25)
check('tres destacados como mucho, con lo dicho y lo natural', [(h['said'], h['no']) for h in meta['highlights']],
      [('jeg er horhe', 'Jeg heter Jorge.'), ('', 'Jeg vil ha et brød, takk.')])
print('  comprueba (sobre el mp3 real de esta prueba):')
args_c = argparse.Namespace(db=str(db), fecha=DAY, muestra=0, texto=False)
check('el mp3 pasa la comprobación: bloques, LUFS, pausas en silencio', T.comprueba(args_c), 0)
tags = T.subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags=title,album', '-of', 'json', str(tur / f'{DAY}.mp3')], capture_output=True, text=True).stdout
check('ID3', json.loads(tags)['format']['tags'], {'title': 'Tur · 3 nov', 'album': 'Snakk'})

check('un segundo lanzamiento no rehace', T.hoy(args, ask=no_llamar), 0)
args = argparse.Namespace(db=str(db), date=DAY, dry=False, force=True, no_qa=True, guion=None)
masteriza_real = T.masteriza    # el máster ya está probado: aquí solo importa lo que se escribe en la BD
T.masteriza = lambda wav, dst, title: (shutil.copy(tur / f'{DAY}.mp3', dst), {'tipo': 'copia'})[1]
check('sin --dry apunta los usos', T.hoy(args, ask=ask_todo), 0)
T.masteriza, T.Voces = masteriza_real, Verdadera
c = con_new(db)
filas = {r['no']: dict(r) for r in c.execute('SELECT * FROM intents')}
check('intenciones en el libro con sus usos', {k: v['hits'] for k, v in filas.items()}, {'Jeg heter Jorge.': 1, 'Jeg vil ha et brød, takk.': 1})
check('sin tocar nada más', (c.execute('SELECT COUNT(*) FROM attempts').fetchone()[0], c.execute('SELECT COUNT(*) FROM srs').fetchone()[0]), antes[:2])
c.close()

# --------------------------------------------------------------------------------- Telegram (sin mandar nada)
print('\n# Envío (solo --dry)')
check('el pie lleva lo dicho y lo natural', '«jeg er horhe» → <b>Jeg heter Jorge.</b>' in T.pie(meta))
check('el pie no pasa de 1.024 caracteres', len(T.pie({**meta, 'highlights': [{'said': 'x' * 400, 'no': 'y' * 400, 'es': ''}] * 3})) <= 1024)
cc = T.campos_audio(meta)
check('en silencio, con título y botón', (cc['disable_notification'], cc['title'], cc['performer'], 'inline_keyboard' in cc['reply_markup'], cc['parse_mode']),
      ('true', 'Tur · 3 nov', 'Snakk', True, 'HTML'))
hoy_l = dt.date(2026, 11, 4)
check('a las 07:30 toca el de anoche', T.ultimo(tur, hoy_l), DAY)
check('uno de hace días no se manda como si fuera de hoy', T.ultimo(tur, dt.date(2026, 11, 8)), None)
args_e = argparse.Namespace(db=str(db), fecha=None, dry=True)
envia_real = T.urllib.request.urlopen
T.urllib.request.urlopen = no_llamar
check('--dry no llama a Telegram', T.enviar(argparse.Namespace(db=str(db), fecha=DAY, dry=True)), 0)
check('sin Tur reciente, calla', T.enviar(argparse.Namespace(db=str(tmp / 'vacia' / 'snakk.sqlite'), fecha=None, dry=False)), 0)
T.urllib.request.urlopen = envia_real
d, ct = T.multipart({'a': 'b'}, 'audio', tur / f'{DAY}.json', 'audio/mpeg')
check('multipart bien formado', d.startswith(b'--') and d.endswith(b'--\r\n') and ct.startswith('multipart/form-data; boundary='))
check('título: lo de las 03:10 se oye al día siguiente', titulo_real('2026-11-03', dt.datetime(2026, 11, 4, 3, 10, tzinfo=TZ)), 'Tur · 4 nov')
check('título: a mano por la tarde, ese día', titulo_real('2026-11-03', dt.datetime(2026, 11, 3, 22, 0, tzinfo=TZ)), 'Tur · 3 nov')

# --------------------------------------------------------------------------------- retención
print('\n# Retención')
ret = tmp / 'ret'
ret.mkdir()
for k in range(1, 21):
    (ret / f'2026-10-{k:02d}.mp3').write_bytes(b'x')
    (ret / f'2026-10-{k:02d}.json').write_text('{}')
T.poda(ret)
check('quedan los 14 últimos', (len(list(ret.glob('*.mp3'))), len(list(ret.glob('*.json'))), sorted(p.stem for p in ret.glob('*.mp3'))[0]), (14, 14, '2026-10-07'))

# --------------------------------------------------------------------------------- módulo del servidor
print('\n# API (server/tur.py)')


class H:
    """Lo que app.py le da a un módulo: jbody, send_json y send_file."""
    def __init__(self, body=None):
        self._b, self.out, self.code, self.f = body or {}, None, None, None

    def jbody(self):
        return self._b

    def send_json(self, o, code=200):
        self.out, self.code = o, code

    def send_file(self, f, mime, cache='no-cache'):
        self.f, self.mime = f, mime


def fake_db():
    c = sqlite3.connect(db, timeout=5)
    c.row_factory = sqlite3.Row
    return c


def save_attempt(con, a):
    con.execute('INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)',
                ('2026-11-04T08:00:00+01:00', '2026-11-04', a['kind'], a.get('mode', 'main'), a.get('ref'), a.get('score'), a.get('max'), json.dumps(a.get('detail') or {})))


S.setup(types.SimpleNamespace(DB_PATH=db, db=fake_db, save_attempt=save_attempt))
h = H()
check('la ruta es suya', S.get(h, '/api/tur/latest', {}), True)
check('latest', (h.out['date'], h.out['url'], h.out['heard_s'], h.out['title']), (DAY, f'api/tur/{DAY}.mp3', 0, 'Tur · 3 nov'))
check('secciones con su inicio', [x['id'] for x in h.out['sections']][:2], ['frio', 'atras'])
check('destacados: lo dicho, lo natural y el español', sorted(h.out['highlights'][0]), ['es', 'no', 'said'])
check('otra ruta no es suya', S.get(H(), '/api/otra', {}), False)
h = H()
S.get(h, f'/api/tur/{DAY}.mp3', {})
check('el mp3 va por send_file (admite Range)', (h.f == tur / f'{DAY}.mp3', h.mime), (True, 'audio/mpeg'))
h = H()
S.get(h, '/api/tur/2026-01-01.mp3', {})
check('mp3 que no existe', h.code, 404)
h = H()
check('una fecha rara no casa con la ruta', S.get(h, '/api/tur/..%2f..%2fetc.mp3', {}), False)

c = fake_db()
st = {}
S.on_state(c, st, None)
check('on_state añade st.tur', st['tur']['date'], DAY)
index = json.loads(T.INDEX.read_text())
racha_antes = plan.streak(c, index, dt.date(2026, 11, 4))
dias_antes = plan.day_status(c, index, '2026-11-04')
mins_antes = plan.stats(c, index)['min_listened']
c.close()
h = H({'date': DAY, 'seconds': 300})
check('POST heard', (S.post(h, '/api/tur/heard', {}), h.out['heard_s']), (True, 300.0))
h = H({'date': DAY, 'seconds': 60.5})
S.post(h, '/api/tur/heard', {})
check('se suma', (h.out['heard_s'], h.out['heard_total_s']), (360.5, 360.5))
for mala, code in (({'date': '2026-01-01', 'seconds': 1}, 404), ({'date': '../x', 'seconds': 1}, 404),
                   ({'date': DAY, 'seconds': -1}, 400), ({'date': DAY, 'seconds': 'mucho'}, 400), ({'date': DAY, 'seconds': 99999}, 400)):
    h = H(mala)
    S.post(h, '/api/tur/heard', {})
    check(f'heard rechaza {mala}', h.code, code)
c = fake_db()
check('guarda un attempt tur', c.execute("SELECT COUNT(*) FROM attempts WHERE kind='tur'").fetchone()[0], 2)
check('NO cuenta para la racha', plan.streak(c, index, dt.date(2026, 11, 4)), racha_antes)
check('NO hace el día', plan.day_status(c, index, '2026-11-04'), dias_antes)
check('NO suma a los minutos de escucha', plan.stats(c, index)['min_listened'], mins_antes)
st = {}
S.on_state(c, st, None)
check('el estado lo cuenta aparte', st['tur']['heard_total_s'], 360.5)
c.close()

copia_db = tmp / 'otra' / 'snakk.sqlite'
copia_db.parent.mkdir()
con_new(copia_db).close()


def otra_db():
    c = sqlite3.connect(copia_db)
    c.row_factory = sqlite3.Row
    return c


S.setup(types.SimpleNamespace(DB_PATH=copia_db, db=otra_db, save_attempt=save_attempt))
c = otra_db()
st = {}
S.on_state(c, st, None)
check('una copia no ve los Turs de otra (st.tur = None)', st['tur'], None)
c.close()
h = H()
S.get(h, '/api/tur/latest', {})
check('latest sin ninguno = null', (h.out, h.code), (None, 200))

shutil.rmtree(tmp, ignore_errors=True)
print('\nFALLOS:', fails)
sys.exit(1 if fails else 0)
