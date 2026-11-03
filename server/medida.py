"""La medida sellada de Snakk: ~14 min cada 12 semanas que SUSTITUYEN a la sesión de ese día (estudio, «Medir poco»).

Cuatro formas paralelas A-D (content/medida/forma-X.json, las escribe build/medida.py), en orden, con ítems que no
salen NUNCA en las lecciones: si salieran, el test mediría el currículo.

  1. Imitación diferida (EI), 12 frases: oír UNA vez, 2 s, repetir. Dos frases por banda de sílabas.
  2. Dictado, 6 frases: dos escuchas como mucho, nota por palabra. Si hay habla real (content/ekte), 4 fragmentos más al
     final, con su propia cifra: la distancia entre las dos es justo lo que Piper no puede enseñar.
  3. Clip nuevo de 40-50 s: dos escuchas como mucho, 4 preguntas (2 de idea general, 2 de detalle).
  4. Monólogo de 60 s: el mismo guion en todas las formas (es también la cápsula de voz).

El texto sellado no llega nunca al navegador: `UPLOAD_KINDS['ei']` lo resuelve aquí a partir de ref e idx, el dictado
se corrige aquí y las respuestas de la API solo llevan audio, preguntas en español y números. Por eso el navegador no
llama a GET /api/rec/<id>, que sí devuelve la frase palabra a palabra.

  GET  /api/medida/estado                  si toca, la sesión abierta y por dónde va
  POST /api/medida/empezar                 abre sesión con la forma siguiente (o devuelve la abierta)
  POST /api/medida/responder               {session, part, idx, play|text|choice}: una escucha o una respuesta
  POST /api/medida/terminar                {session}: cierra y cuenta el día
  GET  /api/medida/resultados              cifras de cada medida, con su ruido
  GET  /api/medida/audio/<forma>/<fichero> audio (las grabaciones van por /api/rec/upload, kinds `ei` y `monologo`)

Una grabación pertenece a la sesión por `recordings.session = medida-<id>`, así que basta con que llegue al servidor para
que la sesión pueda seguir por donde iba, aunque se pierda todo lo demás. Puntuar no espera a nadie: la transcripción
va por detrás y las cifras se calculan al pedirlas; cuando ya no queda nada en cola, se sellan en la sesión.

Puntuación. EI: estricta (ok/total) y amable (ok+casi/total), escala tipo Ortega 0-4 y span en sílabas. Una grabación
sin palabras o que falló puntúa 0 y queda marcada para auditar a oído (`build/medida.py audit <sesión>`): con el
reconocedor nunca se sabe a la primera si fue el micro, el silencio o la pronunciación.

Ruido. Las formas son paralelas ranura a ranura, así que dos medidas se comparan por diferencias pareadas: la banda es
t·s/√n de esas diferencias (con un suelo de un ítem, porque cuatro preguntas no dan para más) y un cambio solo se
afirma si la supera. Los segundos hablados y las sílabas por segundo salen de un único monólogo y no tienen varianza
propia: su banda es fija y PROVISIONAL (nadie ha medido la estabilidad de esto en noruego ni a este nivel); hay que
revisarla con las tres primeras medidas de verdad.
"""
import datetime as dt
import json
import math
import os
import re
import statistics
from pathlib import Path

import norsk
import plan as planmod

ROOT = Path(__file__).resolve().parent.parent
CONTENT = Path(os.environ.get('SNAKK_MEDIDA_CONTENT', ROOT / 'content' / 'medida'))
AUDIO = ROOT / 'www' / 'audio' / 'medida'
FORMAS = ('A', 'B', 'C', 'D')
CADA_DIAS = 84            # 12 semanas
BANDAS = ((6, 7), (8, 9), (10, 11), (12, 13), (14, 15), (16, 18))
SPAN_MIN = 0.75           # media estricta para dar una banda por superada
LIMITE_ESCUCHAS = {'ei': 1, 'dictado': 2, 'clip': 2}
MONO_MAX = 60
GUION = ('Quién eres', 'Dónde vives', 'Qué hiciste ayer', 'Qué harás el fin de semana')
# t de Student al 95 % (dos colas) según ítems emparejados; suelo de la banda = lo que vale un ítem más o menos
T95 = {12: 2.20, 6: 2.57, 4: 3.18}
BANDA_FIJA = {'speech_s': 10.0, 'syll_s': 0.5}   # provisional, ver arriba
RODAJE = 3                # las primeras medidas llevan también práctica con el formato (Scharfen et al. 2018)

SCHEMA = """
CREATE TABLE IF NOT EXISTS medida_session(
  id INTEGER PRIMARY KEY, forma TEXT NOT NULL, day TEXT NOT NULL, started TEXT NOT NULL,
  finished TEXT, finished_day TEXT, attempt INTEGER, result TEXT);
CREATE TABLE IF NOT EXISTS medida_item(
  session INTEGER NOT NULL, part TEXT NOT NULL, idx INTEGER NOT NULL, plays INTEGER NOT NULL DEFAULT 0,
  answer TEXT, ts TEXT, PRIMARY KEY(session, part, idx));
"""
ctx = None
_formas = {}


def setup(c):
    global ctx
    ctx = c


# ---------------------------------------------------------------- formas
def forma(letra):
    """La forma con su texto. Solo la lee el servidor: content/ no se sirve."""
    p = CONTENT / f'forma-{letra}.json'
    try:
        mt = p.stat().st_mtime_ns
    except OSError:
        return None
    if letra not in _formas or _formas[letra][0] != mt:
        _formas[letra] = (mt, json.loads(p.read_text()))
    f = _formas[letra][1]
    # a medio escribir (build/medida.py guarda ranura a ranura) no es una forma
    return f if all(f.get('ei') or [None]) and all(f.get('dictado') or [None]) and f.get('clip') else None


def ref_de(letra):
    return f'medida-{letra.lower()}'     # app.py limpia ref a [a-z0-9-]: en mayúsculas se quedaría en «medida-»


def _forma_de_ref(ref):
    m = re.fullmatch(r'medida-([a-d])', ref or '')
    return forma(m[1].upper()) if m else None


def ei_objetivo(ref, idx):
    f = _forma_de_ref(ref)
    if not f or not 0 <= idx < len(f['ei']):
        raise ValueError('frase desconocida')
    return f['ei'][idx]['no']


def mono_objetivo(ref, idx):
    if not _forma_de_ref(ref) or idx != 0:
        raise ValueError('monólogo desconocido')
    return None


UPLOAD_KINDS = {'ei': ei_objetivo, 'monologo': mono_objetivo}


def silabas(texto):
    """Sílabas = grupos de vocales, la misma cuenta que usa transcribe.py para las sílabas por segundo."""
    return len(re.findall(r'[aeiouyæøå]+', (texto or '').lower()))


def banda_de(silab):
    return next((b for b, (lo, hi) in enumerate(BANDAS) if lo <= silab <= hi), None)


def tokens(texto):
    return [norsk.norm(w) for w in norsk.words(texto)]


def cuatrigramas(texto):
    t = tokens(texto)
    return {tuple(t[i:i + 4]) for i in range(len(t) - 3)}


def sellado():
    """Las frases selladas, una por línea. Vacío si aún no se han escrito las formas."""
    try:
        return [x.strip() for x in (CONTENT / 'sealed.txt').read_text().splitlines() if x.strip()]
    except OSError:
        return []


def sellada_en(textos):
    """Qué frases selladas aparecen enteras en estos textos, y qué 4-gramas comparten. Lo usa build/episodes.py."""
    enteras, grams = [], set()
    frases = sellado()
    if not frases:
        return enteras, grams
    gs = set().union(*(cuatrigramas(f) for f in frases))
    for texto in textos:
        t = ' ' + ' '.join(tokens(texto)) + ' '
        enteras += [f for f in frases if ' ' + ' '.join(tokens(f)) + ' ' in t]
        grams |= cuatrigramas(texto) & gs
    return sorted(set(enteras)), grams


# ---------------------------------------------------------------- puntuación
def puntua_ei(rec):
    """rec: fila de `recordings` (o None). Estricta, amable, escala Ortega 0-4 y marcas para auditar."""
    res = json.loads(rec['result']) if rec and rec.get('result') else {}
    words = res.get('words') or []
    out = {'strict': 0.0, 'kind': 0.0, 'ortega': 0, 'silent': False, 'error': False}
    if not rec:
        out['error'] = True
    elif rec['status'] == 'error':
        out['error'] = True
    if not words:
        out['silent'] = not out['error']
        return out
    n = len(words)
    ok = sum(w['s'] == 'ok' for w in words)
    casi = sum(w['s'] == 'casi' for w in words)
    out['strict'], out['kind'] = ok / n, (ok + casi) / n
    out['ortega'] = ortega(out['strict'], out['kind'])
    return out


def ortega(strict, kind):
    if strict >= 1:
        return 4
    if strict >= 0.8:
        return 3
    if strict >= 0.5:
        return 2
    return 1 if kind > 0 else 0


def span(items):
    """Span en sílabas: el tope de la banda más larga con media estricta ≥ 0,75, sin huecos por debajo.

    Es el tope de la BANDA y no la sílaba de la frase: así dos formas se comparan aunque sus frases no midan igual."""
    out = 0
    for b, (lo, hi) in enumerate(BANDAS):
        xs = [i['strict'] for i in items if i['band'] == b]
        if not xs or statistics.mean(xs) < SPAN_MIN:
            break
        out = hi
    return out


def puntua_dictado(objetivo, escrito):
    """Por palabra, sin mayúsculas ni puntuación: `ok` exacta, `near` casi (solo informa, no cuenta en la nota)."""
    a = norsk.align(objetivo, escrito or '')
    n = max(1, len(a))
    return {'ok': sum(x['ok'] for x in a), 'near': sum(x['near'] for x in a), 'n': len(a),
            'strict': sum(x['ok'] for x in a) / n}


def dictables(f):
    """Lo que se teclea: las frases de Piper y, detrás, los fragmentos de habla real si la forma los tiene."""
    return f['dictado'] + (f.get('ekte') or [])


def faltan(con, s):
    """Lo que queda por hacer en una sesión, en el orden del test."""
    f = forma(s['forma'])
    items = _items(con, s['id'])
    recs = grabaciones(con, s['id'])
    out = [('ei', i) for i in range(len(f['ei'])) if ('ei', i) not in recs]
    out += [('dictado', it['idx']) for it in dictables(f) if items.get(('dictado', it['idx']), {}).get('answer') is None]
    out += [('pregunta', i) for i in range(len(f['clip']['questions'])) if items.get(('pregunta', i), {}).get('answer') is None]
    if ('monologo', 0) not in recs:
        out.append(('monologo', 0))
    return out


def grabaciones(con, sid):
    """(kind, idx) → grabación; si hay varias (reintento de subida), manda la última."""
    out = {}
    for r in con.execute("SELECT * FROM recordings WHERE session=? AND kind IN ('ei','monologo') ORDER BY ts, rowid",
                         (f'medida-{sid}',)):
        out[(r['kind'], r['idx'])] = dict(r)
    return out


def _items(con, sid):
    return {(r['part'], r['idx']): dict(r) for r in con.execute('SELECT * FROM medida_item WHERE session=?', (sid,))}


def calcula(con, s):
    """Las cifras de una sesión, solo números (van a /api/attempts y al navegador), o pending > 0 si falta transcribir."""
    f = forma(s['forma'])
    items, recs = _items(con, s['id']), grabaciones(con, s['id'])
    pending = sum(r['status'] in ('queued', 'running') for r in recs.values())
    ei = []
    for it in f['ei']:
        r = recs.get(('ei', it['idx']))
        plays = items.get(('ei', it['idx']), {}).get('plays', 0)
        ei.append({'idx': it['idx'], 'band': it['band'], 'syll': it['syll'], 'plays': plays,
                   'replayed': plays > LIMITE_ESCUCHAS['ei'], **puntua_ei(r)})
    def dictado(lista):
        out = []
        for it in lista:
            row = items.get(('dictado', it['idx']), {})
            escrito = json.loads(row['answer']) if row.get('answer') else ''
            out.append({'idx': it['idx'], 'plays': row.get('plays', 0), **puntua_dictado(it['no'], escrito)})
        return out
    dic = dictado(f['dictado'])
    ekte = dictado(f.get('ekte') or [])
    preg = []
    for i, q in enumerate(f['clip']['questions']):
        row = items.get(('pregunta', i), {})
        elegida = json.loads(row['answer']) if row.get('answer') else None
        preg.append({'idx': i, 'type': q['type'], 'right': elegida == q['answer'], 'unknown': elegida is None})
    mono_rec = recs.get(('monologo', 0))
    v = (json.loads(mono_rec['result']).get('voice') if mono_rec and mono_rec.get('result') else None) or {}
    palabras = sum(x['n'] for x in dic)
    return {
        'pending': pending,
        'forma': s['forma'],
        'span': span(ei),
        'ei': {'strict': _media(x['strict'] for x in ei), 'kind': _media(x['kind'] for x in ei),
               'ortega': sum(x['ortega'] for x in ei), 'ortega_max': 4 * len(ei),
               'silent': sum(x['silent'] for x in ei), 'error': sum(x['error'] for x in ei),
               'replayed': sum(x['replayed'] for x in ei), 'items': ei},
        'dictado': {'pct': round(100 * sum(x['ok'] for x in dic) / max(1, palabras)), 'ok': sum(x['ok'] for x in dic),
                    'near': sum(x['near'] for x in dic), 'n': palabras, 'items': dic},
        'ekte': {'pct': round(100 * sum(x['ok'] for x in ekte) / max(1, sum(x['n'] for x in ekte))),
                 'ok': sum(x['ok'] for x in ekte), 'n': sum(x['n'] for x in ekte), 'items': ekte} if ekte else None,
        'clip': {'right': sum(x['right'] for x in preg), 'n': len(preg), 'unknown': sum(x['unknown'] for x in preg),
                 'gist': sum(x['right'] for x in preg if x['type'] == 'gist'),
                 'detail': sum(x['right'] for x in preg if x['type'] == 'detail'),
                 'plays': items.get(('clip', 0), {}).get('plays', 0), 'items': preg},
        'mono': {k: v.get(k) for k in ('speech_s', 'syll_s', 'pauses', 'longest_pause', 'first_voice_s', 'duration',
                                       'peak_db')},
    }


def _media(xs):
    xs = list(xs)
    return round(statistics.mean(xs), 3) if xs else 0.0


def _banda_pareada(a, b, suelo):
    """Diferencia media entre dos medidas y su banda al 95 %; `cambio` solo si la supera."""
    d = [y - x for x, y in zip(a, b)]
    n = len(d)
    media = statistics.mean(d) if d else 0.0
    sd = statistics.stdev(d) if n > 1 else 0.0
    banda = max(T95.get(n, 2.0) * sd / math.sqrt(n), suelo) if n else suelo
    return {'delta': round(media, 3), 'band': round(banda, 3), 'cambio': abs(media) > banda}


def compara(base, cur):
    """De la medida base a la actual: una entrada por cifra enseñada, cada una con su ruido. Sin base, nada."""
    out = {}
    ei_a, ei_b = [x['strict'] for x in base['ei']['items']], [x['strict'] for x in cur['ei']['items']]
    out['ei'] = {**_banda_pareada(ei_a, ei_b, 1 / max(1, len(ei_a))), 'antes': base['span'], 'ahora': cur['span']}
    dic_a, dic_b = [x['strict'] for x in base['dictado']['items']], [x['strict'] for x in cur['dictado']['items']]
    out['dictado'] = {**_banda_pareada(dic_a, dic_b, 1 / max(1, len(dic_a))),
                      'antes': base['dictado']['pct'], 'ahora': cur['dictado']['pct']}
    if base.get('ekte') and cur.get('ekte'):
        ek_a, ek_b = [x['strict'] for x in base['ekte']['items']], [x['strict'] for x in cur['ekte']['items']]
        out['ekte'] = {**_banda_pareada(ek_a, ek_b, 1 / max(1, len(ek_a))), 'antes': base['ekte']['pct'], 'ahora': cur['ekte']['pct']}
    cl_a = [float(x['right']) for x in base['clip']['items']]
    cl_b = [float(x['right']) for x in cur['clip']['items']]
    out['clip'] = {**_banda_pareada(cl_a, cl_b, 1 / max(1, len(cl_a))),
                   'antes': base['clip']['right'], 'ahora': cur['clip']['right']}
    for k in ('speech_s', 'syll_s'):
        a, b = base['mono'].get(k), cur['mono'].get(k)
        if a is None or b is None:
            out[k] = {'delta': None, 'band': BANDA_FIJA[k], 'cambio': False, 'antes': a, 'ahora': b}
        else:
            out[k] = {'delta': round(b - a, 2), 'band': BANDA_FIJA[k], 'cambio': abs(b - a) > BANDA_FIJA[k],
                      'antes': a, 'ahora': b}
    return out


def publico(res):
    """Lo que ve el navegador: pocas cifras y sin ítem por ítem."""
    return {'pending': res['pending'], 'forma': res['forma'], 'span': res['span'], 'dictado_pct': res['dictado']['pct'],
            'ekte_pct': res['ekte']['pct'] if res.get('ekte') else None,
            'clip_right': res['clip']['right'], 'clip_n': res['clip']['n'], 'speech_s': res['mono']['speech_s'],
            'syll_s': res['mono']['syll_s'], 'audit': res['ei']['silent'] + res['ei']['error']}


def resultado(con, s):
    """Las cifras de una sesión terminada: se sellan en cuanto no queda nada por transcribir."""
    if s['result']:
        return json.loads(s['result'])
    res = calcula(con, s)
    if res['pending']:
        if ctx is not None:
            ctx.kick_transcriber()
        return res
    con.execute('UPDATE medida_session SET result=? WHERE id=?', (json.dumps(res, ensure_ascii=False), s['id']))
    if s['attempt']:
        con.execute('UPDATE attempts SET score=?, max=1, detail=? WHERE id=?',
                    (res['ei']['strict'], json.dumps({'session': s['id'], **publico(res)}, ensure_ascii=False), s['attempt']))
    return res


# ---------------------------------------------------------------- estado y sesiones
def terminadas(con):
    return [dict(r) for r in con.execute('SELECT * FROM medida_session WHERE finished IS NOT NULL ORDER BY id')]


def abierta(con):
    r = con.execute('SELECT * FROM medida_session WHERE finished IS NULL ORDER BY id DESC LIMIT 1').fetchone()
    return dict(r) if r else None


def _letra(con):
    """La forma que toca: en orden, y tras la D vuelve a la A (ya habrá pasado casi un año)."""
    return FORMAS[len(terminadas(con)) % len(FORMAS)]


def proxima(con, hoy):
    """Cuándo toca la siguiente: la primera, ya; luego 84 días tras la última."""
    t = terminadas(con)
    return dt.date.fromisoformat(t[-1]['finished_day']) + dt.timedelta(days=CADA_DIAS) if t else hoy


def info(con, now):
    hoy = planmod.logical_date(now)
    prox = proxima(con, hoy)
    s = abierta(con)
    letra = s['forma'] if s else _letra(con)
    lista = forma(letra) is not None
    return {'ready': lista, 'next': prox.isoformat(), 'done_n': len(terminadas(con)),
            'due': lista and (bool(s) or prox <= hoy), 'open': bool(s), 'forma': letra if lista else None}


def on_state(con, st, now):
    m = info(con, now)
    st['medida'] = m
    day = planmod.logical_date(now).isoformat()
    t = terminadas(con)
    hecha_hoy = bool(t) and t[-1]['finished_day'] == day
    # la tarjeta de hoy no depende de que la forma SIGUIENTE esté construida
    if not (m['ready'] or hecha_hoy) or not st.get('open', True):
        return
    # el Punto de control de cada 28 días mide casi siempre ruido (7 horas no mueven un test global): lo sustituye esto
    items = [i for i in st['today']['items'] if not (i['k'] == 'diag' and i.get('optional'))]
    if any(i['k'] == 'diag' and not i['done'] for i in items):   # sin punto de partida, primero eso
        st['today']['items'] = items
        return
    if hecha_hoy:
        items.insert(0, {'k': 'medida', 'title': 'Medida', 'sub': 'sellada', 'min': 14, 'done': True,
                         'href': 'medida/resultado'})
    elif m['due']:
        items.insert(0, {'k': 'medida', 'title': 'Medida', 'sub': 'sigue por donde ibas' if m['open'] else 'en lugar de hoy',
                         'min': 14, 'done': False, 'href': 'medida'})
    st['today']['items'] = items


def _audio_url(rel, k=None):
    return f'api/medida/audio/{rel}' + (f'?v={k}' if k else '')


def vista(con, s):
    """La sesión tal como la ve el navegador: audios, cuántas veces se han oído y qué falta. Nunca el texto."""
    f = forma(s['forma'])
    items, recs = _items(con, s['id']), grabaciones(con, s['id'])
    plays = lambda part, i: items.get((part, i), {}).get('plays', 0)  # noqa: E731
    return {
        'id': s['id'], 'forma': s['forma'], 'ref': ref_de(s['forma']), 'rec_session': f"medida-{s['id']}",
        'finished': s['finished'],
        'muestra': _audio_url('comun/muestra.mp3'),
        'ei': [{'idx': it['idx'], 'audio': _audio_url(it['audio'], it.get('k')), 'dur': it['dur'],
                'plays': plays('ei', it['idx']), 'rec': ('ei', it['idx']) in recs} for it in f['ei']],
        'dictado': [{'idx': it['idx'], 'audio': _audio_url(it['audio'], it.get('k')), 'dur': it['dur'],
                     'plays': plays('dictado', it['idx']),
                     'done': items.get(('dictado', it['idx']), {}).get('answer') is not None} for it in dictables(f)],
        'clip': {'audio': _audio_url(f['clip']['audio'], f['clip'].get('k')), 'dur': f['clip']['dur'],
                 'plays': plays('clip', 0),
                 'questions': [{'idx': i, 'q_es': q['q_es'], 'options_es': q['options_es'],
                                'done': items.get(('pregunta', i), {}).get('answer') is not None}
                               for i, q in enumerate(f['clip']['questions'])]},
        'mono': {'guion': GUION, 'max': MONO_MAX, 'rec': ('monologo', 0) in recs},
    }


def empieza(con, now):
    s = abierta(con)
    if s:
        return s
    letra = _letra(con)
    if forma(letra) is None:
        raise ValueError('la forma aún no está construida')
    cur = con.execute('INSERT INTO medida_session(forma, day, started) VALUES(?,?,?)',
                      (letra, planmod.logical_date(now).isoformat(), now.isoformat()))
    return dict(con.execute('SELECT * FROM medida_session WHERE id=?', (cur.lastrowid,)).fetchone())


def _sesion(con, sid):
    r = con.execute('SELECT * FROM medida_session WHERE id=?', (int(sid),)).fetchone()
    if not r:
        raise ValueError('sesión desconocida')
    return dict(r)


def responde(con, a, now):
    """Una escucha ({play:true}) o una respuesta. Las respuestas no se pisan: lo primero que se contesta es lo que vale
    (si la red se corta, el reintento trae lo mismo)."""
    s = _sesion(con, a.get('session'))
    if s['finished']:
        raise ValueError('sesión cerrada')
    f = forma(s['forma'])
    part, idx = a.get('part'), int(a.get('idx', 0))
    tope = {'ei': len(f['ei']), 'dictado': len(dictables(f)), 'clip': 1, 'pregunta': len(f['clip']['questions'])}.get(part)
    if tope is None or not 0 <= idx < tope:
        raise ValueError('ítem desconocido')
    con.execute('INSERT OR IGNORE INTO medida_item(session, part, idx, ts) VALUES(?,?,?,?)',
                (s['id'], part, idx, now.isoformat()))
    if a.get('play'):
        if part not in LIMITE_ESCUCHAS:
            raise ValueError('esto no se escucha')
        con.execute('UPDATE medida_item SET plays=plays+1 WHERE session=? AND part=? AND idx=?', (s['id'], part, idx))
    elif part == 'dictado':
        valor = json.dumps(str(a.get('text') or '')[:300], ensure_ascii=False)
        con.execute('UPDATE medida_item SET answer=COALESCE(answer, ?), ts=? WHERE session=? AND part=? AND idx=?',
                    (valor, now.isoformat(), s['id'], part, idx))
    elif part == 'pregunta':
        c = a.get('choice')
        if c is not None and c not in (0, 1, 2):
            raise ValueError('opción no válida')
        con.execute('UPDATE medida_item SET answer=COALESCE(answer, ?), ts=? WHERE session=? AND part=? AND idx=?',
                    (json.dumps(c), now.isoformat(), s['id'], part, idx))
    else:
        raise ValueError('nada que guardar')
    r = con.execute('SELECT plays FROM medida_item WHERE session=? AND part=? AND idx=?', (s['id'], part, idx)).fetchone()
    return {'ok': True, 'plays': r['plays']}


def termina(con, sid, now):
    """Cierra la sesión y cuenta el día. Repetirlo no suma otro intento."""
    s = _sesion(con, sid)
    if s['finished']:
        return s, []
    falta = faltan(con, s)
    if falta:
        return s, falta
    aid = ctx.save_attempt(con, {'kind': 'medida', 'mode': 'main', 'ref': s['forma'], 'detail': {'session': s['id']}})
    day = planmod.logical_date(now).isoformat()
    con.execute('UPDATE medida_session SET finished=?, finished_day=?, attempt=? WHERE id=?',
                (now.isoformat(), day, aid, s['id']))
    return _sesion(con, s['id']), []


def resultados(con, now):
    """Todas las medidas terminadas, la última con su comparación contra la primera (la base)."""
    hoy = planmod.logical_date(now)
    t = terminadas(con)
    calc = [(s, resultado(con, s)) for s in t]
    salida = [{'id': s['id'], 'day': s['finished_day'], **publico(r)} for s, r in calc]
    cambio = None
    listas = [r for _, r in calc if not r['pending']]
    if len(listas) >= 2:
        cambio = compara(listas[0], listas[-1])
    return {'sessions': salida, 'next': proxima(con, hoy).isoformat(), 'cambio': cambio,
            'hay_cambio': bool(cambio) and any(c['cambio'] for c in cambio.values()),
            'rodaje': len(listas) <= RODAJE}


# ---------------------------------------------------------------- HTTP
def get(h, path, q):
    if path == '/api/medida/estado':
        n = ctx.now()
        with ctx.db() as con:
            m = info(con, n)
            s = abierta(con)
            m['session'] = vista(con, s) if s else None
        h.send_json(m)
        return True
    if path == '/api/medida/resultados':
        with ctx.db() as con:
            out = resultados(con, ctx.now())
        h.send_json(out)
        return True
    m = re.fullmatch(r'/api/medida/audio/([a-d]|comun)/([a-z0-9-]+\.mp3)', path)
    if m:
        f = AUDIO / m[1] / m[2]
        if not f.is_file():
            h.send_json({'error': 'no existe'}, 404)
            return True
        h.send_file(f, 'audio/mpeg', 'private, max-age=86400')
        return True
    return False


def post(h, path, q):
    if path == '/api/medida/empezar':
        n = ctx.now()
        with ctx.db() as con:
            s = empieza(con, n)
            out = {**info(con, n), 'session': vista(con, s)}
        h.send_json(out)
        return True
    if path == '/api/medida/responder':
        a = h.jbody()
        with ctx.db() as con:
            out = responde(con, a, ctx.now())
        h.send_json(out)
        return True
    if path == '/api/medida/terminar':
        a = h.jbody()
        n = ctx.now()
        with ctx.db() as con:
            s, falta = termina(con, a.get('session'), n)
            if falta:
                h.send_json({'error': 'faltan ítems', 'faltan': falta}, 409)
                return True
            out = {'ok': True, 'next': proxima(con, planmod.logical_date(n)).isoformat(), 'day': s['finished_day']}
        h.send_json(out)
        return True
    return False
