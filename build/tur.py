#!/usr/bin/env python3
"""El Tur: un MP3 de ~24 min para correr o cocinar, hecho cada noche con lo que intentaste decir ayer.

  tur.py hoy [--date AAAA-MM-DD] [--dry] [--db RUTA] [--force] [--no-qa] [--guion RUTA]
  tur.py enviar [fecha] [--dry] [--db RUTA]         Telegram en silencio (07:30)
  tur.py comprueba [fecha] [--db RUTA] [--muestra N] [--texto]    bloques, LUFS, pausas y nb-whisper sobre el mp3

`hoy`: día lógico de plan.logical_date (a las 03:10 aún es el día de ayer). Sin práctica en 3 días, no se genera: la
exposición sin práctica no enseña. --dry no escribe en la BD (ni usos ni intenciones), pero deja el mp3 junto a ella,
en `<carpeta de la BD>/tur/`, igual que sin --dry. --guion reutiliza el guion de un JSON ya generado, sin Claude.

Estructura (estudio, «El audio de correr y cocinar»): escena en frío, construcción hacia atrás, recombinar, escena,
«ayer quisiste decir», juego de rol, escena a velocidad natural. Ninguna revisión de Claude certifica naturalidad:
el verificador solo garantiza vocabulario, recuentos y duración, y el editor es barato, no un profesor.
"""
import argparse, collections, datetime as dt, fcntl, gc, html, itertools, json, os, re, resource, shutil, sqlite3
import subprocess, sys, time, urllib.parse, urllib.request, uuid, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import numpy as np   # noqa: E402
import aviso         # noqa: E402 — token, chat y URL de la app: los mismos que el aviso
import claude        # noqa: E402
import config        # noqa: E402
import grader        # noqa: E402
import medida        # noqa: E402
import norsk         # noqa: E402
import perfil        # noqa: E402
import plan          # noqa: E402
import tts           # noqa: E402

try:
    import lex       # noqa: E402 — lemas de la Ordbank; sin él, una flexión nueva es una palabra desconocida
except ImportError:
    lex = None

SR = tts.SR
TZ = config.TZ
EPISODES = ROOT / 'www' / 'data' / 'episodes'
INDEX = ROOT / 'www' / 'data' / 'index.json'
MODELS = config.MODELS
CHUNKS = ROOT / 'content' / 'chunks-nota.tsv'
BIBLE = ROOT / 'content' / 'serie.md'
HEAVY_LOCK = config.HEAVY_LOCK

# ---- Pausa de respuesta: fórmula POR PROBAR (estudio). Va al JSON de cada Tur para poder calibrarla.
PAUSE_MIN, PAUSE_K, PAUSE_B = 3.0, 1.6, 1.0     # max(3 s, 1,6 × duración del modelo + 1 s)
PAUSE_RUN = 1.25                                # corriendo: el estudio dice añadir un 20-30 %
REPEAT_K, REPEAT_B = 1.0, 0.5                   # hueco tras el modelo para repetirlo (× PAUSE_RUN)
GAP_SIGNAL = 0.9                                # silencio entre una señal y la siguiente

# ---- Voces (tts.CLOUD: el Tur es personal, así que tts.CLOUD_PERSONAL decide si van a la nube).
VOZ_MODELO = 'tutor'                # el noruego que imita (talesyntese, la más clara: 9 % de palabras perdidas)
VOZ_SENAL_NO = 'ingrid'             # la señal en noruego: otra voz, para que no se confunda con el modelo
VOZ_ES = 'es_ES-davefx-medium'      # la voz de las señales en español
ES_URL = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/'
# espeak noruego destroza los nombres españoles («Jorge» suena «Yorge»); davefx se atasca con los de Oslo. Los tuyos,
# como los escribas en `pronuncia:` del perfil.
NO_RESPELL = perfil.PRONUNCIA
ES_RESPELL = {'Grünerløkka': 'Grunerloka', 'Løkka': 'Loka'}

# ---- Objetivos del estudio: segundos por bloque (tabla de 24 min) y señales
OBJ = {'frio': 60, 'atras': 180, 'recombina': 360, 'escena': 180, 'ayer': 360, 'rol': 180, 'natural': 120}
TITULOS = {'frio': 'Escena en frío', 'atras': 'Hacia atrás', 'recombina': 'Recombinar', 'escena': 'La escena otra vez',
           'ayer': 'Ayer quisiste decir', 'rol': 'Juego de rol', 'natural': 'Velocidad natural'}
SENAL_MIN, SENAL_MAX = 25, 30
DUR_MIN, DUR_MAX = 21 * 60, 27 * 60             # 24 ± 3 min
DUR_ABORT = (15 * 60, 35 * 60)                  # fuera de esto no se publica: algo ha ido mal de verdad
REC_PIDE, ROL_PIDE = 34, 16                     # lo que se le pide al guionista (el montaje recorta al tiempo)
ROL_MIN = 12
LITERAL_MAX = 0.30                              # como mucho un 30 % de lo «recombinado» puede estar ya dicho tal cual
NO_CUE_MIN, NO_CUE_MAX = 0.25, 0.50             # parte de señales en noruego
MAX_PIEZAS, USOS_PIEZA, MAX_FLEX = 10, 3, 6     # piezas nuevas (≥ 3 usos, estudio) y flexiones nuevas de lemas conocidos
MAX_VUELTAS = 2                                 # reescrituras dirigidas
COBERTURA_MIN = 0.95
MAX_WORDS_NO = 12
NATURAL_ES_MAX = 10                             # palabras de una señal en español (se avisa, no se tira)

# ---- Intenciones
VENTANA_DIAS = 3                                # sin práctica en estos días, no hay Tur
LOOKBACK_DIAS = 14                              # hasta dónde se miran trabajos aún no leídos
MAX_INTENTS, MAX_DUE = 10, 6
SENAL_OBJ = 27
GAP_MIN, GAP_MAX = 120, 600                     # entre apariciones de lo mismo: 2-10 min
PESO_RECIENTE, VIDA_MEDIA_DIAS = 2.0, 2.0
PESO_NUEVO, PESO_DEBIDO, PESO_ECO = 1.0, 0.3, 0.3
BAD_WER = 0.34                                  # como build.py: el reconocedor pierde más de un tercio
QA_TOMAS, QA_MIN_WORDS = 3, 3
RETENER = 14
LUFS = -16
LIMITER = 'alimiter=limit=0.79:attack=5:release=50:level=false'   # −2 dBFS: el mp3 a 64 kbps rebasa ~1 dB y queda en ≈ −1 dBTP
SEND_MAX = 50 * 1024 * 1024

# Instrucciones: mínimas y solo las primeras veces. (texto, en los N primeros Turs; None = siempre)
FRASES = {
    'contrato': ('No tomes notas ni intentes acordarte de nada. De eso me encargo yo.', 3),
    'escucha': ('Primero, escucha.', 2),
    'atras': ('Vamos desde el final. Repite.', 3),
    'recombina': ('Te lo digo en español y tú lo montas en noruego. En voz alta, o por dentro si vas corriendo.', 3),
    'cambio': ('Ahora te hablan en noruego. Contesta.', 5),
    'otra': ('Otra vez. Solo escucha.', 2),
    'ayer': ('Ayer quisiste decir esto.', None),
    'estos_dias': ('Estos días quisiste decir esto.', None),
    'rol': ('Ahora te hablan a ti. Contesta tú.', 5),
    'natural': ('A velocidad normal. No tienes que hacer nada.', 2),
    'fin': ('Ya está. Hasta mañana.', None),
}


def log(msg):
    print(msg, flush=True)


# ------------------------------------------------------------------------------ recogida del material
def open_db(path, dry):
    uri = f'file:{Path(path).resolve()}' + ('?mode=ro' if dry else '')
    con = sqlite3.connect(uri, uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA busy_timeout=30000')
    return con


def clave(text):
    """Una frase sin mayúsculas ni puntuación: para comparar."""
    return ' '.join(norsk.norm(w) for w in norsk.words(text or ''))


def frases(text):
    return [s.strip() for s in re.split(r'(?<=[.!?…])\s+', (text or '').strip()) if s.strip()]


def day_of(ts):
    return plan.logical_date(ts).isoformat()


def is_echo(transcript, question):
    """Ha repetido la pregunta en vez de contestarla (como app.is_echo; los trabajos viejos no lo traen)."""
    a = norsk.align(question or '', transcript or '')
    return bool(a) and sum(x['ok'] or x['near'] for x in a) / len(a) >= 0.6


def fin_del_dia(day):
    """El instante en que acaba un día lógico (las 04:00 de la mañana siguiente)."""
    d = dt.date.fromisoformat(day) + dt.timedelta(days=1)
    return dt.datetime.combine(d, dt.time(plan.ROLLOVER_H), TZ).isoformat()


def candidates_from_jobs(con, day, vistos=()):
    """Cada corrección de `speak`/`diag` de los últimos días, tal como quedó: lo dicho, la corrección y la versión
    mejor. Lo que no se oyó (`_silent`) no es un intento. Los trabajos ya leídos en noches anteriores se saltan."""
    desde = (dt.date.fromisoformat(day) - dt.timedelta(days=LOOKBACK_DIAS)).isoformat()
    out = []
    for j in con.execute("SELECT id, ts, kind, ref, input, result FROM jobs WHERE kind IN ('speak','diag') "
                         "AND status='done' ORDER BY ts"):
        d = day_of(j['ts'])
        if not desde <= d <= day or f"job:{j['id']}" in vistos:
            continue
        res = json.loads(j['result'] or '{}')
        if res.get('_silent'):
            continue
        inp = json.loads(j['input'] or '{}')
        rec = con.execute('SELECT transcript FROM recordings WHERE id=?', (inp.get('rec'),)).fetchone()
        transcript = (rec['transcript'] if rec else '') or ''
        echo = bool(res.get('echo')) or (not res.get('answered', True) and is_echo(transcript, inp.get('q_no')))
        out.append({'source': f"job:{j['id']}", 'ts': j['ts'], 'day': d, 'kind': j['kind'], 'ref': j['ref'],
                    'q_no': inp.get('q_no') or '', 'q_es': inp.get('q_es') or '', 'answered': bool(res.get('answered', True)),
                    'echo': echo, 'transcript': transcript, 'better_no': res.get('better_no') or '',
                    'better_es': res.get('better_es') or '',
                    'corrections': [{'said': c.get('original', ''), 'no': c.get('corrected', ''), 'why_es': c.get('why_es', ''),
                                     'tag': c.get('tag', '')}
                                    for c in res.get('corrections') or []
                                    if clave(c.get('original')) != clave(c.get('corrected'))]})
    return out


NO_ES_PRACTICA = ('silent', 'control', 'echo')   # un silencio, un «igjen» o repetir la pregunta no alargan la regla de los tres días


def practice_days(con):
    """Días con algo dicho de verdad: trabajos corregidos que se oyeron e intenciones del libro."""
    days = set()
    for j in con.execute("SELECT ts, result FROM jobs WHERE kind IN ('speak','diag','dialog') AND status='done'"):
        res = json.loads(j['result'] or '{}')
        if not res.get('_silent') and res.get('kind') not in NO_ES_PRACTICA:
            days.add(day_of(j['ts']))
    days |= {i['day'] for i in intents_table(con) if i.get('day')}
    return days


def hay_practica(con, day):
    d = dt.date.fromisoformat(day)
    ventana = {(d - dt.timedelta(days=k)).isoformat() for k in range(VENTANA_DIAS)}
    return bool(practice_days(con) & ventana)


def intents_table(con):
    try:
        return [dict(r) for r in con.execute('SELECT * FROM intents ORDER BY ts')]
    except sqlite3.OperationalError:   # una copia anterior a la tabla
        return []


def kv_json(con, k, default):
    try:
        return json.loads(plan.kv_get(con, k) or 'null') or default
    except (sqlite3.OperationalError, ValueError):
        return default


def intents_guardadas(con, day):
    """El libro de intenciones hasta ese día, con lo que no cabe en sus columnas (eco y pregunta) del kv."""
    eco = kv_json(con, 'tur:eco', {})
    out = []
    for r in intents_table(con):
        if (r.get('day') or '9') > day:
            continue
        k = clave(r['no'])
        r['echo'] = r.get('tag') == 'eco' or k in eco
        r['q_no'] = eco.get(k) or ''
        out.append(r)
    return out


def listened_eps(con, day):
    """Episodios escuchados hasta ese día, del último al primero (si dos el mismo día, primero el más avanzado)."""
    eps = []
    for ref, d in plan.listened(con).items():
        p = EPISODES / f'{ref}.json'
        if d <= day and p.exists():
            eps.append((d, json.loads(p.read_text())))
    eps.sort(key=lambda x: (x[0], x[1]['n']), reverse=True)
    return [e for _, e in eps]


def due_cards(con, day):
    """Lo debido: errores y frases vencidas. Primero errores, luego lo ya visto en Repaso y lo más fallado."""
    rows = [dict(r) for r in con.execute(
        "SELECT card, kind, payload, due, first_seen, lapses FROM srs WHERE kind IN ('fix','phrase') AND due<=?",
        (fin_del_dia(day),))]
    rows.sort(key=lambda r: (r['kind'] != 'fix', r['first_seen'] is None, -(r['lapses'] or 0), r['due']))
    for r in rows:
        r['payload'] = json.loads(r['payload'] or '{}')
    return rows


# Los de la serie y los del perfil, palabra a palabra («Las Palmas» → Las, Palmas), que es como los ve el comprobador.
NAMES = list(dict.fromkeys(norsk.SERIE + [w for n in perfil.NOMBRES for w in n.split()]))
# Las palabras sueltas de un nombre compuesto no se le enseñan al guionista como nombres: él ve «Las Palmas» entero.
PARTES = {norsk.norm(w) for n in norsk.SERIE + perfil.NOMBRES if ' ' in n for w in n.split()}


class Vocab:
    """Lo que el alumno puede construir: formas de los glosarios y líneas de lo escuchado, sus intenciones y nombres.

    Una forma nueva de un lema conocido cuenta aparte (`flex`), como los «parent terms» de Lute.
    """
    def __init__(self, eps, intents=(), past_ok=False):
        self.forms, self.lemmas, self.names = set(), set(), {norsk.norm(n) for n in NAMES}
        self.shown = {n for n in NAMES if norsk.norm(n) not in PARTES} | set(norsk.SERIE) | set(perfil.NOMBRES)
        self.past_ok = past_ok
        for e in eps:
            for g in e.get('glossary', []):
                for w in norsk.words(g['w']):
                    (self.names if g.get('pos') == 'nombre' else self.forms).add(norsk.norm(w))
                if g.get('pos') == 'nombre':
                    if norsk.norm(g['w']) not in PARTES:
                        self.shown.add(g['w'])
                else:
                    self.lemmas.add(self.lemma_clean(g.get('lemma', '')))
            for line in e.get('lines', []):
                self.forms |= {norsk.norm(w) for w in norsk.words(line['no'])}
        self.forms -= self.names
        for it in intents:
            self.add_text(it.get('no'))

    def add_text(self, text):
        self.forms |= {norsk.norm(w) for w in norsk.words(text or '')} - self.names

    @staticmethod
    def lemma_clean(lemma):
        return re.sub(r'^(å|en|ei|et|ei/en|en/ei)\s+', '', (lemma or '').strip().lower())

    def classify(self, word):
        w = norsk.norm(word)
        if w in self.names:
            return 'name'
        if w in self.forms:
            return 'known'
        if lex is not None and lex.available():
            lec = [x for x in lex.lemmas(word) if x['lemma'].lower() in self.lemmas]
            if not self.past_ok:   # la biblia: nada de pasado hasta el episodio 15
                lec = [x for x in lec if not re.search(r'\bPast\b|<PerfPart>', x['feats'])]
            if lec:
                return 'flex'
        return 'unknown'


def literal_set(eps):
    """Lo que ya ha oído tal cual: frases sueltas de las líneas de los episodios."""
    return {clave(f) for e in eps for line in e['lines'] for f in frases(line['no'])}


def active_pieces(tur_dir, day):
    """Piezas que ya salieron en Turs anteriores: «nuevas» son las que aún no le han pedido decir."""
    out = set()
    for p in sorted(tur_dir.glob('20??-??-??.json')):
        if p.stem >= day:
            continue
        try:
            out |= {clave(x['no']) for x in json.loads(p.read_text()).get('pieces', [])}
        except (OSError, ValueError, KeyError):
            pass
    return out


def n_previos(tur_dir, day):
    return sum(1 for p in tur_dir.glob('20??-??-??.mp3') if p.stem < day)


def prev_days_label(intents, day):
    """¿De verdad es de ayer? Si lo último que dijo es más viejo, no decir «ayer»."""
    return 'ayer' if any(i.get('day') == day for i in intents) else 'estos_dias'


# ------------------------------------------------------------------------------ intenciones: Claude deduce el español
STR = {'type': 'string'}
INTENTS_SCHEMA = {'type': 'object', 'properties': {'intents': {'type': 'array', 'items': {'type': 'object', 'properties': {
    'source': {'type': 'string', 'description': 'the source id it comes from, exactly as given'},
    'said': {'type': 'string', 'description': 'the literal piece of the transcript for this idea (as transcribed, even if garbled)'},
    'es': {'type': 'string', 'description': 'what he meant, first person, natural Spanish of Spain, one short sentence'},
    'no': {'type': 'string', 'description': 'the natural spoken Bokmål sentence, complete, at most 9 words'},
    'why_es': {'type': 'string', 'description': "the teacher's correction note if any, else empty"},
    'tag': {'type': 'string', 'enum': grader.TAGS + ['eco']},
    'q_no': {'type': 'string', 'description': 'only if he echoed the question instead of answering: the short question this sentence answers, in Norwegian; else empty'}},
    'required': ['source', 'said', 'es', 'no', 'why_es', 'tag', 'q_no']}}}, 'required': ['intents']}

INTENTS_SYSTEM = """You read what a Spanish beginner of Norwegian (A1) said aloud, as transcribed automatically, with the
corrections his teacher made. You list WHAT HE WANTED TO SAY, one item per idea, so a lesson can give him the Spanish
and ask him for the natural Norwegian.
- `no` is a complete, short, natural sentence of spoken Bokmål (Oslo), built from the teacher's correction and better
  version. Corrections may be fragments («moren min og faren min bor»): complete them from the better version. Do not
  add ideas or words that are not needed.
- `es` is the same sentence in natural Spanish of Spain, first person when he speaks of himself. It will be read aloud
  as the cue: it must say exactly what `no` says, nothing else, no quotes, no explanation.
- Keep HIS facts even if they look odd (if he says he lives somewhere, that is what he meant).
- If he repeated the question instead of answering (an echo), the item is the ANSWER he should have given: `no` from
  the teacher's better version, tag `eco`, and `q_no` the question it answers, short, in Norwegian.
- One item per idea across all sources: merge duplicates, keeping the most recent source.
  If he echoed that question in any source, the merged item is that echo (its source, tag `eco` and `q_no`): that is
  what he most needs to fix.
- Leave out what cannot be understood at all. The transcript has errors{OIDOS}.
Return only the JSON requested.""".replace(
    '{OIDOS}', (': ' + ', '.join(perfil.oidos())) if perfil.oidos() else '')


def intents_prompt(cands, sueltas):
    parts = []
    for c in cands:
        fix = '\n'.join(f"    «{x['said']}» → «{x['no']}» ({x['why_es']})" for x in c['corrections']) or '    (none)'
        parts.append(f"""Source {c['source']}
  Question he was answering: {c['q_no']} (Spanish: {c['q_es']})
  Transcript of what he said: «{c['transcript']}»
  He answered the question: {'yes' if c['answered'] else 'no'}. He just repeated it (echo): {'yes' if c['echo'] else 'no'}.
  Teacher's better version: {c['better_no']} (Spanish: {c['better_es']})
  Corrections:
{fix}""")
    for s in sueltas:
        parts.append(f"Source {s['source']}\n  He said: «{s.get('said') or ''}»\n  Corrected: {s['no']}\n  (only `es` is missing; keep this `no` unless it is not a sentence)")
    return '\n\n'.join(parts)


def valida_intenciones(items, cands, sueltas, voc):
    """Lo que devuelve Claude no se da por bueno: cada palabra tiene que venir de lo dicho, lo corregido o lo conocido."""
    fuente = {}
    for c in cands:
        fuente[c['source']] = ' '.join([c['transcript'], c['better_no'], c['q_no']] + [x['no'] for x in c['corrections']])
    for s in sueltas:
        fuente[s['source']] = ' '.join([s.get('said') or '', s['no']])
    out, malas = [], []
    for it in items:
        src = {norsk.norm(w) for w in norsk.words(fuente.get(it.get('source'), ''))}
        ajenas = [w for w in norsk.words(it.get('no')) if norsk.norm(w) not in src and voc.classify(w) == 'unknown']
        if it.get('source') not in fuente or not it.get('es', '').strip() or not it.get('no', '').strip() or ajenas \
                or len(norsk.words(it['no'])) > MAX_WORDS_NO:
            malas.append((it.get('no'), ajenas))
        else:
            out.append(it)
    for no, ajenas in malas:
        log(f'  intención descartada: «{no}» {ajenas or ""}')
    return out


def recoge_intenciones(con, day, voc, ask, due, dry):
    """Las intenciones del libro + las que aún no están (de `jobs`, con Claude). Devuelve (todas, nuevas)."""
    tabla = intents_guardadas(con, day)
    for it in tabla:
        voc.add_text(it['no'])
    vistos = set(kv_json(con, 'tur:jobs', []))
    cands = candidates_from_jobs(con, day, vistos)
    sueltas = [{'source': f"intent:{r['id']}", 'said': r.get('said'), 'no': r['no']} for r in tabla if not (r.get('es') or '').strip()]
    # un error vencido cuyo trabajo ya no está a la vista: también es algo que quiso decir
    jobs_vistos = {c['source'].split(':', 1)[1] for c in cands} | {v.split(':', 1)[1] for v in vistos if v.startswith('job:')}
    conocidas = {clave(r['no']) for r in tabla}
    for r in due:
        job = r['card'].split(':')[1] if r['card'].startswith('e:') else ''
        if r['kind'] == 'fix' and job not in jobs_vistos and clave(r['payload'].get('term')) not in conocidas:
            sueltas.append({'source': f"srs:{r['card']}", 'said': r['payload'].get('said'), 'no': r['payload'].get('term', '')})
    nuevas = []
    if cands or sueltas:
        res = ask(intents_prompt(cands, sueltas), INTENTS_SYSTEM, INTENTS_SCHEMA)
        items = valida_intenciones(res.get('intents', []), cands, sueltas, voc)
        por_fuente = {c['source']: c for c in cands}
        for it in items:
            src = it['source']
            if src.startswith('intent:'):   # solo faltaba el español
                for r in tabla:
                    if f"intent:{r['id']}" == src:
                        r['es'] = it['es']
                        r['_es_nueva'] = True
                continue
            c = por_fuente.get(src, {})
            echo = it.get('tag') == 'eco' or (bool(it.get('q_no')) and c.get('echo', False))
            nuevas.append({'source': src, 'ts': c.get('ts') or dt.datetime.now(TZ).isoformat(), 'day': c.get('day') or day,
                           'ref': c.get('ref'), 'said': it['said'].strip(), 'es': it['es'].strip(), 'no': it['no'].strip(),
                           'why_es': it.get('why_es', ''), 'tag': it.get('tag', ''), 'echo': echo,
                           'q_no': (it.get('q_no') or '').strip() if echo else '', 'hits': 0, 'last_hit': None})
    # mismo `no` que ya está: no es nueva, pero sí más reciente
    por_clave = {clave(r['no']): r for r in tabla}
    frescas = {}
    for it in sorted(nuevas, key=lambda x: x['ts']):
        k = clave(it['no'])
        if k in por_clave:
            viejo = por_clave[k]
            viejo['day'], viejo['ts'] = max(viejo['day'], it['day']), max(viejo['ts'], it['ts'])
            if it['echo']:
                viejo['echo'], viejo['q_no'] = True, viejo.get('q_no') or it['q_no']
        else:
            frescas[k] = {**frescas.get(k, {}), **it}
    jobs = [c['source'] for c in cands]
    return tabla + list(frescas.values()), list(frescas.values()), jobs


def guarda_intenciones(con, nuevas, jobs, tabla):
    """Al libro: lo de `jobs` deja de deducirse cada noche, y `hits` tiene dónde vivir."""
    con.executescript("""CREATE TABLE IF NOT EXISTS intents(
      id INTEGER PRIMARY KEY, ts TEXT, day TEXT, source TEXT, ref TEXT,
      said TEXT, es TEXT, no TEXT UNIQUE, why_es TEXT, tag TEXT, audio TEXT, hits INTEGER DEFAULT 0, last_hit TEXT);""")
    for it in nuevas:
        cur = con.execute('INSERT OR IGNORE INTO intents(ts,day,source,ref,said,es,no,why_es,tag) VALUES(?,?,?,?,?,?,?,?,?)',
                          (it['ts'], it['day'], it['source'], it.get('ref'), it['said'], it['es'], it['no'], it.get('why_es'), it.get('tag')))
        it['id'] = cur.lastrowid if cur.rowcount else None
    for r in tabla:
        if r.get('_es_nueva'):
            con.execute('UPDATE intents SET es=? WHERE id=?', (r['es'], r['id']))
    eco = kv_json(con, 'tur:eco', {})
    eco.update({clave(it['no']): it['q_no'] for it in nuevas if it.get('echo') and it.get('q_no')})
    plan.kv_set(con, 'tur:eco', json.dumps(eco, ensure_ascii=False))
    vistos = set(kv_json(con, 'tur:jobs', [])) | set(jobs)
    plan.kv_set(con, 'tur:jobs', json.dumps(sorted(vistos)))


def apunta_usos(con, usadas, now_iso):
    """hits+1 y last_hit a cada intención que ha salido en este Tur (una vez por Tur, no por aparición)."""
    for it in usadas:
        con.execute('UPDATE intents SET hits=COALESCE(hits,0)+1, last_hit=? WHERE no=?', (now_iso, it['no']))


# ------------------------------------------------------------------------------ selección y calendario de «ayer»
def prioridad(it, day):
    """Pesa más lo reciente y lo que no ha salido; algo más si está vencido o si contestó con un eco."""
    edad = max(0, (dt.date.fromisoformat(day) - dt.date.fromisoformat(it['day'])).days)
    return (PESO_RECIENTE * 0.5 ** (edad / VIDA_MEDIA_DIAS) + PESO_NUEVO / (1 + (it.get('hits') or 0))
            + (PESO_DEBIDO if it.get('due') else 0) + (PESO_ECO if it.get('echo') else 0))


def marca_debidas(intents, due):
    """Una tarjeta de error vencida suele ser ya una intención: se une a ella. Devuelve las frases sueltas restantes."""
    resto = []
    for r in due:
        p = r['payload']
        if r['kind'] == 'fix':
            term = set(clave(p.get('term')).split())
            for it in intents:   # sin intención que case (Claude la descartó) no hay español, y sin él no hay señal
                if term and term <= set(clave(it['no']).split()):
                    it['due'] = True
        elif p.get('no') and p.get('es'):
            resto.append({'key': r['card'], 'kind': 'debido', 'cue': p['es'], 'no': p['no'], 'es': p['es']})
    return resto


def reparto(intents, debidas, relleno, day, objetivo=SENAL_OBJ, hi=SENAL_MAX):
    """Cuántas veces sale cada cosa. 2-3 veces cada intención; lo debido, una; si no llega a las señales del bloque,
    líneas de los episodios (también es «lo ya entendido vuelve como producción»)."""
    vistas, elegidas = set(), []
    for i in sorted([i for i in intents if i.get('es') and i.get('no')], key=lambda i: -prioridad(i, day)):
        k = clave(i['no'])     # «Jeg heter Ana» y «Jeg heter Ana.» son la misma, aunque el libro tenga las dos
        if k not in vistas and len(elegidas) < MAX_INTENTS:
            vistas.add(k)
            elegidas.append(i)
    deb = []
    for d in debidas:
        k = clave(d['no'])
        if k not in vistas:
            vistas.add(k)
            deb.append(d)
    deb = deb[:MAX_DUE]
    plazas = max(objetivo - len(deb), 0)
    veces = [2] * len(elegidas)
    i = 0
    while sum(veces) < plazas and i < len(veces):   # el extra, para las de más prioridad
        veces[i] = 3
        i += 1
    while sum(veces) > min(plazas, hi) and len(veces) > 1:   # si no caben, se quedan para mañana
        elegidas, veces = elegidas[:-1], veces[:-1]
    prios = [prioridad(i, day) for i in elegidas] or [1]
    a, b = min(prios), max(prios)
    items = []
    for it, n, p in zip(elegidas, veces, prios):
        peso = (p - a) / (b - a) if b > a else 1
        items.append({'key': f'i:{clave(it["no"])}', 'kind': 'intencion', 'cue': it['es'], 'no': it['no'], 'es': it['es'], 'n': n,
                      'gap': GAP_MIN + 10 + (1 - peso) * 50, 'q_no': it.get('q_no') if it.get('echo') else '', 'intent': it})
    for d in deb:
        items.append({**d, 'n': 1, 'gap': 0, 'q_no': ''})
    reserva = []
    for r in relleno:
        k = clave(r['no'])
        if k not in vistas:
            vistas.add(k)
            reserva.append({**r, 'n': 1, 'gap': 0, 'q_no': ''})
    return items, reserva


def calendario(items, reserva, dur, objetivo=OBJ['ayer'], lo=SENAL_MIN, hi=SENAL_MAX):
    """El orden de las señales: cada repetición, en cuanto toca (≥ 2 min desde la anterior); entre medias, lo nuevo.
    `dur(item, ocurrencia)` en segundos. Devuelve [(item, ocurrencia)]."""
    t, out = 0.0, []
    occ = {it['key']: 0 for it in items}
    next_at = {}
    cola, reserva = list(items), list(reserva)
    while len(out) < hi:
        listas = [it for it in items if 0 < occ[it['key']] < it['n'] and next_at[it['key']] <= t]
        pendientes = [it for it in items if 0 < occ[it['key']] < it['n']]
        if len(out) >= lo and (t >= objetivo * 1.15 or (t >= objetivo and not listas)):
            break
        if listas:
            it = min(listas, key=lambda x: next_at[x['key']])
        elif cola:
            it = cola.pop(0)
        elif reserva and (pendientes or len(out) < lo or t < objetivo):
            it = reserva.pop(0)
            occ.setdefault(it['key'], 0)
        else:
            break   # lo que quede esperando se queda sin su última aparición antes que romper el hueco
        k = occ[it['key']]
        out.append((it, k))
        next_at[it['key']] = t + it.get('gap', 0)
        t += dur(it, k)
        occ[it['key']] = k + 1
    return out


def pausa(d, factor=PAUSE_RUN):
    """La pausa de respuesta. Fórmula por probar: max(3 s; 1,6 × modelo + 1 s), × 1,25 corriendo."""
    return round(max(PAUSE_MIN, PAUSE_K * d + PAUSE_B) * factor, 2)


def hueco_repite(d):
    return round((REPEAT_K * d + REPEAT_B) * PAUSE_RUN, 2)


def dur_senal(cue_d, d, segundo=True):
    return cue_d + pausa(d) + d + (hueco_repite(d) + d if segundo else 0) + GAP_SIGNAL


# ------------------------------------------------------------------------------ el guion: Claude escribe
SPEAKERS = ['ingrid', 'siri', 'lars', 'andre_m', 'andre_f']
SCRIPT = {'type': 'object', 'properties': {
    'new_pieces': {'type': 'array', 'maxItems': MAX_PIEZAS, 'items': {'type': 'object', 'properties': {
        'no': STR, 'es': STR}, 'required': ['no', 'es']},
        'description': 'chunks of 1-4 words from the listened episodes that he has not been asked to say yet'},
    'backchain': {'type': 'array', 'minItems': 2, 'maxItems': 3, 'items': {'type': 'object', 'properties': {
        'es': {'type': 'string', 'description': 'the whole sentence in Spanish'},
        'steps': {'type': 'array', 'minItems': 3, 'maxItems': 6, 'items': STR,
                  'description': 'from the END of the sentence to the whole sentence; each step ends exactly as the previous one'}},
        'required': ['es', 'steps']}},
    'recombine': {'type': 'array', 'items': {'type': 'object', 'properties': {
        'cue_lang': {'type': 'string', 'enum': ['es', 'no']},
        'cue': {'type': 'string', 'description': 'what he hears: short Spanish, or a Norwegian line he must answer or transform'},
        'no': {'type': 'string', 'description': 'the Norwegian sentence he has to build'},
        'es': {'type': 'string', 'description': 'translation of `no`'}},
        'required': ['cue_lang', 'cue', 'no', 'es']}},
    'roleplay': {'type': 'array', 'items': {'type': 'object', 'properties': {
        'who': {'type': 'string', 'enum': SPEAKERS},
        'line_no': {'type': 'string', 'description': 'what the character says to the learner'},
        'line_es': STR,
        'reply_no': {'type': 'string', 'description': 'what the learner answers, as himself'},
        'reply_es': STR}, 'required': ['who', 'line_no', 'line_es', 'reply_no', 'reply_es']}},
}, 'required': ['new_pieces', 'backchain', 'recombine', 'roleplay']}
EDITED = {'type': 'object', 'properties': {
    'script': SCRIPT,
    'intents': {'type': 'array', 'items': {'type': 'object', 'properties': {'i': {'type': 'integer'}, 'es': STR, 'no': STR},
                                           'required': ['i', 'es', 'no']}},
    'changes': {'type': 'array', 'items': STR, 'description': 'what you changed and why, in Spanish, one line each'}},
    'required': ['script', 'intents', 'changes']}

WRITER = """You write the script of a hands-free audio lesson of Norwegian (Bokmål as spoken in Oslo) for one Spanish
adult learner, level A1. He hears it while running or cooking: no screen, no text. The method is Pimsleur plus Michel
Thomas: a cue, a silence in which he builds the sentence aloud, then the model. Remembering is the lesson's job, not
his; there is no grammar and nobody announces anything.

Norwegian:
- Natural spoken Bokmål a native in Oslo would really say. Short: at most 9 words. Punctuation matters: a speech
  synthesiser reads it. Numbers in words, no abbreviations. Present tense only unless the spec says otherwise.
- ONLY the allowed word forms and names you are given. A script checker deletes any line with another word, whatever
  its quality. Think of what can be said with those words: the world is small and that is the point (same people,
  same places, so everything keeps coming back).
Spanish:
- Spain. Short: the cue says only what he has to say: «¿Dónde vive Ingrid?», «Dile que vives en Oslo.» It is read aloud
  by a Spanish voice, so never Norwegian words inside it, only names. It must be unambiguous: Spanish drops subjects,
  so say «Mateo vive en Oslo» or «Él vive en Oslo», not «Vive en Oslo», whenever the Norwegian needs han, du or vi.
Never: his job details, money beyond the prices in the episodes, health, politics, comments about his mistakes or
about learning; no new characters beyond those in the scene and the list.
Return only the JSON requested.""" + ('\n' + perfil.trato() if perfil.trato() else '')

EDITOR = """You are a native Norwegian language editor from Oslo and an experienced teacher of Norwegian as a second
language. You review the script of an audio lesson written by someone else for one Spanish adult at A1. The learner
will imitate every sentence aloud, so a wrong or unnatural sentence does real harm.
Check and fix: grammar, Bokmål spelling, word order (V2, inversion, ikke), idiomaticity (would a native say exactly
this, here, aloud?), that each cue and its Norwegian say the same thing, that a Norwegian cue determines the answer,
that Spanish is natural Spanish of Spain. Sentences by the learner about himself keep his facts.
You may ONLY use the allowed word forms and names: if a sentence cannot be natural with them, replace it with another
one that can, of the same kind. Keep the number of items and every backchain step ending exactly as the previous one.
Return the full corrected script, the corrected new intents, and a list of changes.""" + (
    '\n' + perfil.trato() if perfil.trato() else '')


def trozos_frecuentes(voc, n=40):
    """Bloques frecuentes del habla real (NoTa) hechos solo con lo que sabe: una pista de lo natural para el guionista."""
    if not CHUNKS.exists():
        return []
    out = []
    with open(CHUNKS, encoding='utf-8') as f:
        next(f, None)
        for line in f:
            parts = line.rstrip('\n').split('\t')
            if len(parts) >= 2 and all(w in voc.forms for w in parts[0].split()):
                out.append(parts[0])
                if len(out) >= n:
                    break
    return out


def escena_texto(ep):
    return '\n'.join(f"{l['who']}: {l['no']}   ({l['es']})" for l in ep['lines'])


def guion_prompt(mat):
    voc = mat['vocab']
    intents = mat['intents']
    ecos = [i for i in intents[:MAX_INTENTS] if i.get('echo') and i.get('q_no')]
    past = '' if voc.past_ok else 'Present tense only: he has not met the past tense yet.'
    return f"""# Today's scene (episode {mat['ep']['n']}, «{mat['ep']['title_no']}», he has listened to it)
{escena_texto(mat['ep'])}

# Earlier episodes he has listened to
{chr(10).join(f"- {e['n']} «{e['title_no']}»: {e.get('summary_es', '')}" for e in mat['eps'][1:]) or '(none)'}

# Allowed word forms ({len(voc.forms)}). Nothing else.
{', '.join(sorted(voc.forms))}

# Allowed names
{', '.join(sorted(voc.shown))}

# Frequent spoken chunks made only of those words (real spoken Norwegian: lean on them where they fit)
{', '.join(mat['trozos']) or '(none)'}

# What he tried to say on his own lately (Spanish → natural Norwegian). They have their own block; here, reuse their parts.
{chr(10).join(f"- {i['es']} → {i['no']}" for i in intents[:MAX_INTENTS]) or '(none)'}

# The learner, about whom the role play talks (his own statements above win over this)
{perfil.texto()}

# Chunks already asked for in earlier lessons (not new)
{', '.join(sorted(mat['activas'])) or '(none)'}

# What to write
{past}
new_pieces: up to {MAX_PIEZAS} chunks of 1-4 words from the episodes above that he has not been asked to say. Each must
be used in at least {USOS_PIEZA} sentences across the lesson, starting with the backchain.

backchain: 3 of the most reusable sentences from the scene or from what he tried to say. Built from the END: each step
adds words in FRONT and ends exactly as the previous step: «takk» → «et brød, takk» → «vil ha et brød, takk» →
«Jeg vil ha et brød, takk.» Break only where a native would pause. 3-5 steps; the last is the whole sentence.

recombine: {REC_PIDE} signals, easy to harder (I will use {SENAL_MIN}-{SENAL_MAX} of them). This is the heart of the lesson: almost
every signal must make him BUILD a sentence he has never heard as such, from parts he knows: change the subject
(jeg, du, han, vi, Ingrid, Mateo), the place, statement into question and back, add også or og, join two parts.
Use all the verbs, people and places you are given: at most 6 signals may turn around the same verb and object, even if
the scene is about it (not ten ways of wanting bread).
At most {int(LITERAL_MAX * 100)} % may be sentences already heard literally in the episodes. Each `no` and each cue only once.
The first {REC_PIDE - 12} have Spanish cues. The last 12 have Norwegian cues (cue_lang "no"): a question he has to answer or
a line he has to turn around, spoken by someone else; the cue must determine the answer from the scene or from what
he says about himself, and the answer must not be the cue repeated.

roleplay: {ROL_PIDE} exchanges, in 2 or 3 short conversations with characters of the series. The character talks to the learner,
who answers as himself, with what he tried to say. Every line must be answerable with what he knows.
{('He has a habit of repeating the question instead of answering. Each of these questions must appear, with its answer as the reply:' + chr(10) + chr(10).join(f"- {i['q_no']} → {i['no']}" for i in ecos)) if ecos else ''}
"""


def reescribe_prompt(s, fails, mat):
    voc = mat['vocab']
    return f"""A script checker rejected parts of this lesson script. Fix EXACTLY these problems and leave everything else
word for word. An item with an unknown word must be rewritten with allowed words only; do not just delete it unless the
list says there are too many.

# Problems
{chr(10).join(f"- {f['where']}: {f['msg']}" for f in fails)}

# Allowed word forms. Nothing else.
{', '.join(sorted(voc.forms))}

# Allowed names
{', '.join(sorted(voc.shown))}

# Script (JSON)
{json.dumps(s, ensure_ascii=False, indent=0)}"""


def editor_prompt(s, mat):
    voc = mat['vocab']
    return f"""Scene he knows:
{escena_texto(mat['ep'])}

Allowed word forms: {', '.join(sorted(voc.forms))}
Allowed names: {', '.join(sorted(voc.shown))}
{'Present tense only.' if not voc.past_ok else ''}

New intents: what he tried to say, Spanish cue and Norwegian (he will hear them as they are):
{json.dumps([{'i': k, 'es': i['es'], 'no': i['no']} for k, i in enumerate(mat['nuevas'])], ensure_ascii=False, indent=0)}

Script (JSON):
{json.dumps(s, ensure_ascii=False, indent=0)}"""


# ------------------------------------------------------------------------------ el verificador (sin LLM)
def sil(text):
    if lex is not None and lex.available():
        return lex.syllables(text)
    return sum(max(1, len(re.findall(r'[aeiouyæøå]+', w.lower()))) for w in norsk.words(text))


def est_no(text):
    return 0.3 + 0.24 * sil(text)      # medido en las frases de Mateo, a la velocidad de A1


def est_es(text):
    return 0.1 + 0.058 * len(text)     # medido con davefx


def estima(s, mat):
    """Duración por bloque antes de sintetizar nada."""
    esc = mat['ep'].get('audio', {}).get('dur') or 40
    b = {'frio': 2 * esc + 6, 'escena': max(OBJ['escena'], esc), 'natural': max(OBJ['natural'], esc), 'ayer': OBJ['ayer']}
    atras = 12.0
    for bc in s.get('backchain', []):
        pasos = bc.get('steps', [])
        d = est_no(pasos[-1]) if pasos else 2
        atras += est_es(bc.get('es', '')) + d + 1.2 + dur_senal(est_es(bc.get('es', '')), d) + dur_senal(est_es(bc.get('es', '')), d, False)
        atras += sum(dur_senal(est_no(p), est_no(p), False) for p in pasos)
    b['atras'] = atras
    rec = [dur_senal(est_no(x['cue']) if x['cue_lang'] == 'no' else est_es(x['cue']), est_no(x['no']))
           for x in s.get('recombine', [])]
    b['recombina'] = min(sum(rec[:SENAL_MAX]), OBJ['recombina'] * 1.1)
    rol = [dur_senal(est_no(x['line_no']), est_no(x['reply_no']), False) for x in s.get('roleplay', [])]
    b['rol'] = min(sum(rol), OBJ['rol'] * 1.2)
    return {k: round(v, 1) for k, v in b.items()}


def all_no(s):
    """(bloque, índice, texto noruego) de todo lo que se va a decir en el guion."""
    for i, b in enumerate(s.get('backchain', [])):
        for st in b.get('steps', []):
            yield 'backchain', i, st
    for i, r in enumerate(s.get('recombine', [])):
        yield 'recombine', i, r.get('no', '')
        if r.get('cue_lang') == 'no':
            yield 'recombine', i, r.get('cue', '')
    for i, r in enumerate(s.get('roleplay', [])):
        yield 'roleplay', i, r.get('line_no', '')
        yield 'roleplay', i, r.get('reply_no', '')


def es_mal(texto):
    """Lo que la voz española no puede leer bien: letras noruegas fuera de los nombres que sabe decir."""
    t = texto
    for n in ES_RESPELL:
        t = t.replace(n, '')
    return re.findall(r'\S*[æøåÆØÅ]\S*', t)


def verifica(s, mat):
    """Sin LLM. {fails, stats}; cada fallo dice dónde está, qué le pasa y si se puede quitar sin más (`drop`)."""
    voc = mat['vocab']
    fails = []

    def falla(bloque, i, msg, drop=True):
        fails.append({'where': f'{bloque}[{i}]' if i is not None else bloque, 'block': bloque, 'i': i, 'msg': msg, 'drop': drop})

    toks = collections.Counter()
    flex = {}
    malas = collections.defaultdict(set)
    for bloque, i, text in all_no(s):
        ws = norsk.words(text)
        if not ws:
            falla(bloque, i, 'vacío')
        if len(ws) > MAX_WORDS_NO:
            falla(bloque, i, f'demasiado larga ({len(ws)} palabras): «{text}»')
        if re.search(r'\d', text):
            falla(bloque, i, f'con cifras (van en letras): «{text}»')
        for w in ws:
            c = voc.classify(w)
            toks[c] += 1
            if c == 'unknown':
                malas[(bloque, i)].add(norsk.norm(w))
            elif c == 'flex':
                flex.setdefault(norsk.norm(w), []).append((bloque, i))
    for (bloque, i), ws in malas.items():
        falla(bloque, i, f"palabras que no sabe: {', '.join(sorted(ws))}")
    for w in sorted(flex)[MAX_FLEX:]:   # demasiadas flexiones nuevas en una sesión
        for bloque, i in flex[w]:
            falla(bloque, i, f'flexión nueva de más: {w}')
    total = sum(toks.values())
    cobertura = round(1 - toks['unknown'] / total, 3) if total else 0

    # hacia atrás: cada paso acaba exactamente como el anterior
    bc = s.get('backchain', [])
    if not 2 <= len(bc) <= 3:
        falla('backchain', None, f'hacen falta 2-3 frases, hay {len(bc)}', drop=False)
    for i, b in enumerate(bc):
        pasos = [clave(p).split() for p in b.get('steps', [])]
        if len(pasos) < 3:
            falla('backchain', i, f'solo {len(pasos)} pasos')
        for a, c in zip(pasos, pasos[1:]):
            if len(c) <= len(a) or c[-len(a):] != a:
                falla('backchain', i, f"«{' '.join(c)}» no acaba en «{' '.join(a)}»")
        if not b.get('es', '').strip():
            falla('backchain', i, 'sin español')
        if es_mal(b.get('es', '')):
            falla('backchain', i, f"palabras noruegas en el español: {', '.join(es_mal(b['es']))}")

    # recombinar: recuentos, únicas, señal que pasa a noruego, construir y no repetir
    rec = s.get('recombine', [])
    if len(rec) < SENAL_MIN:
        falla('recombine', None, f'hay {len(rec)} señales y hacen falta al menos {SENAL_MIN}: escribe {REC_PIDE - len(rec)} más', drop=False)
    vistos_no, vistos_cue, literales = set(), set(), []
    for i, r in enumerate(rec):
        kn, kc = clave(r.get('no')), clave(r.get('cue'))
        if kn in vistos_no:
            falla('recombine', i, f"repetida: «{r.get('no')}»")
        if kc in vistos_cue:
            falla('recombine', i, f"señal repetida: «{r.get('cue')}»")
        vistos_no.add(kn)
        vistos_cue.add(kc)
        if kn in mat['literal']:
            literales.append(i)
        if r.get('cue_lang') == 'no' and kc == kn:
            falla('recombine', i, f"la señal es la respuesta: «{r.get('no')}»")
        if r.get('cue_lang') == 'es':
            mal = es_mal(r.get('cue', ''))
            if mal:
                falla('recombine', i, f"palabras noruegas en la señal en español: {', '.join(mal)}")
    if rec and len(literales) / len(rec) > LITERAL_MAX:
        sobran = len(literales) - int(LITERAL_MAX * len(rec))
        for i in literales[-sobran:]:
            falla('recombine', i, f"ya la ha oído tal cual, no construye: «{rec[i].get('no')}»")
    n_no = sum(r.get('cue_lang') == 'no' for r in rec)
    if rec and not NO_CUE_MIN <= n_no / len(rec) <= NO_CUE_MAX + 0.05:
        falla('recombine', None, f'{n_no} de {len(rec)} señales en noruego: tiene que ser un {int(NO_CUE_MIN * 100)}-{int(NO_CUE_MAX * 100)} %', drop=False)

    # juego de rol
    rol = s.get('roleplay', [])
    if len(rol) < ROL_MIN:
        falla('roleplay', None, f'hay {len(rol)} turnos y hacen falta al menos {ROL_MIN}', drop=False)
    for i, r in enumerate(rol):
        if r.get('who') not in SPEAKERS:
            falla('roleplay', i, f"voz desconocida: {r.get('who')}")
        if clave(r.get('line_no')) == clave(r.get('reply_no')):
            falla('roleplay', i, f"contesta repitiendo: «{r.get('reply_no')}»")

    # piezas nuevas: de lo escuchado, con usos suficientes
    frases_no = [clave(t) for _, _, t in all_no(s)]
    for i, p in enumerate(s.get('new_pieces', [])):
        k = clave(p.get('no'))
        if not k:
            falla('new_pieces', i, 'vacía')
            continue
        if any(voc.classify(w) in ('unknown', 'flex') for w in norsk.words(p.get('no'))):
            falla('new_pieces', i, f"«{p.get('no')}» no sale de los episodios escuchados")
        usos = sum(f' {k} ' in f' {f} ' for f in frases_no)
        if usos < USOS_PIEZA:
            falla('new_pieces', i, f"«{p.get('no')}» solo se usa {usos} veces (mínimo {USOS_PIEZA})")
    if len(s.get('new_pieces', [])) > MAX_PIEZAS:
        for i in range(MAX_PIEZAS, len(s['new_pieces'])):
            falla('new_pieces', i, f'más de {MAX_PIEZAS} piezas')

    # lo sellado no sale nunca en una lección: si no, la medida (server/medida.py) mediría el currículo
    for bloque, i, t in all_no(s):
        if medida.sellada_en([t])[0]:
            falla(bloque, i, 'esta frase no se puede usar: dila de otra manera')   # sin citarla: esto acaba en el log y en el JSON del Tur
    grams_sellados = len(medida.sellada_en([t for _, _, t in all_no(s)])[1])

    est = estima(s, mat)
    total_s = round(sum(est.values()), 1)
    if not DUR_MIN <= total_s <= DUR_MAX:
        falla('duracion', None, f'duración estimada {total_s / 60:.1f} min (tiene que ser 24 ± 3): {est}', drop=False)
    return {'fails': fails, 'stats': {'cobertura': cobertura, 'palabras': total, 'desconocidas': toks['unknown'],
                                      'flexiones': sorted(flex), 'literales': len(literales), 'n_recombine': len(rec),
                                      'n_no': n_no, 'n_rol': len(rol), 'estimado_s': total_s, 'bloques': est, 'grams_sellados': grams_sellados}}


def quita(s, fails):
    """Lo que sigue mal se quita: no se publica. Lo que no se puede quitar (recuentos, duración) lo juzga quien llama."""
    fuera = collections.defaultdict(set)
    for f in fails:
        if f['drop'] and f['i'] is not None:
            fuera[f['block']].add(f['i'])
    out = dict(s)
    for bloque, idx in fuera.items():
        out[bloque] = [x for i, x in enumerate(s.get(bloque, [])) if i not in idx]
    return out


def asegura_ecos(s, intents):
    """Las preguntas a las que contestó con un eco salen en el juego de rol, aunque el guionista las olvide: es el
    único sitio donde se entrena justo eso."""
    rol = list(s.get('roleplay', []))
    frases_rol = {clave(r.get('line_no')) for r in rol}
    extra = []
    for it in intents:
        if it.get('echo') and it.get('q_no') and not any(clave(it['q_no']) in f for f in frases_rol):
            extra.append({'who': 'ingrid', 'line_no': it['q_no'], 'line_es': '', 'reply_no': it['no'], 'reply_es': it.get('es', '')})
    return {**s, 'roleplay': extra + rol}


def hacer_guion(mat, ask):
    """Guionista → reescritura dirigida (≤ 2 vueltas en total) → editor nativo → lo que siga mal, fuera."""
    info = {'vueltas': [], 'cambios': []}
    s = {k: v for k, v in ask(guion_prompt(mat), WRITER, SCRIPT).items() if not k.startswith('_')}
    vueltas = 0

    def arregla(s):
        nonlocal vueltas
        rep = verifica(s, mat)
        info['vueltas'].append(len(rep['fails']))
        while rep['fails'] and vueltas < MAX_VUELTAS:
            vueltas += 1
            log(f"  verificador: {len(rep['fails'])} fallos, reescritura {vueltas}")
            for f in rep['fails'][:12]:
                log(f"    {f['where']}: {f['msg']}")
            s = {k: v for k, v in ask(reescribe_prompt(s, rep['fails'], mat), WRITER, SCRIPT).items() if not k.startswith('_')}
            rep = verifica(s, mat)
            info['vueltas'].append(len(rep['fails']))
        return s, rep

    s, rep = arregla(s)
    ed = ask(editor_prompt(s, mat), EDITOR, EDITED)
    info['cambios'] = ed.get('changes', [])
    log(f"  editor: {len(info['cambios'])} cambios")
    s = {k: v for k, v in ed['script'].items() if not k.startswith('_')}
    for x in ed.get('intents', []):
        if 0 <= x.get('i', -1) < len(mat['nuevas']) and x.get('no') and x.get('es'):
            it = mat['nuevas'][x['i']]
            if all(mat['vocab'].classify(w) != 'unknown' or norsk.norm(w) in clave(it['no']).split() for w in norsk.words(x['no'])):
                it['no'], it['es'] = x['no'].strip(), x['es'].strip()
                mat['vocab'].add_text(it['no'])
    s, rep = arregla(s)
    quitadas = [f for f in rep['fails'] if f['drop'] and f['i'] is not None]
    if quitadas:
        log(f'  se quitan {len(quitadas)} cosas que siguen mal:')
        for f in quitadas:
            log(f"    {f['where']}: {f['msg']}")
        info['quitadas'] = [{'where': f['where'], 'msg': f['msg']} for f in quitadas]
        s = quita(s, quitadas)
        rep = verifica(s, mat)
    info['estadisticas'] = rep['stats']
    info['fallos_finales'] = [f['msg'] for f in rep['fails']]
    if rep['stats']['cobertura'] < COBERTURA_MIN:
        raise RuntimeError(f"cobertura {rep['stats']['cobertura']} tras quitar lo malo")
    if len(s.get('recombine', [])) < SENAL_MIN - 7 or len(s.get('roleplay', [])) < ROL_MIN - 6 or len(s.get('backchain', [])) < 1:
        raise RuntimeError(f"guion demasiado corto tras quitar lo malo: {rep['stats']}")
    return s, info


# ------------------------------------------------------------------------------ voces
CIFRAS = set('en ett to tre fire fem seks sju åtte ni ti elleve tolv tretten fjorten femten seksten sytten atten nitten '
             'tjue tretti førti femti seksti sytti åtti nitti hundre tusen'.split())


def oido(wav, text, names):
    """(palabras perdidas, lo oído). nb-whisper oye «tjue» y escribe «20», y norsk.wer no cuenta las cifras: «Det koster
    tjue» salía con un tercio perdido estando perfecto."""
    from build import Asr     # noqa: E402 — build/build.py
    w, heard = Asr.wer(str(wav), text, names)
    if re.search(r'\d', heard):
        w = norsk.wer(' '.join(x for x in norsk.words(text) if x.lower() not in CIFRAS), heard, names)
    return w, heard


class Voces:
    """La síntesis, con memoria: la misma frase suena igual todas las veces dentro de un Tur."""
    def __init__(self, speed, tmp=None):
        self.speed, self.tmp, self.memo, self.qa = speed, tmp, {}, {}
        self._es = None

    def no(self, text, who=VOZ_MODELO):
        k = (text, who)
        if k not in self.memo:
            t = text
            for a, b in NO_RESPELL.items():
                t = t.replace(a, b)
            self.memo[k] = tts.synth(t, who, self.speed)
        return self.memo[k]

    def ensaya(self, textos, names):
        """Cada frase larga que el alumno va a imitar: la mejor de tres síntesis según nb-whisper (Piper varía en cada
        pasada; como build.py). Devuelve las que siguen sin entenderse."""
        from build import Asr     # noqa: E402 — build/build.py
        wav = self.tmp / 'qa.wav'
        malas = []
        for text in textos:
            mejor = None
            for _ in range(QA_TOMAS):
                self.memo.pop((text, VOZ_MODELO), None)
                x = self.no(text)
                tts.to_wav(x, wav)
                w, heard = oido(wav, text, names)
                if mejor is None or w < mejor[0]:
                    mejor = (w, x, heard)
                if w <= 0.1:
                    break
            self.memo[(text, VOZ_MODELO)] = mejor[1]
            self.qa[text] = {'wer': mejor[0], 'heard': mejor[2]}
            if mejor[0] > BAD_WER:
                malas.append(text)
        Asr.model = None
        gc.collect()
        return malas

    def es(self, text):
        for a, b in ES_RESPELL.items():
            text = text.replace(a, b)
        k = ('es', text)
        if k not in self.memo:
            self.memo[k] = sintetiza_es(self._voz_es(), text)
        return self.memo[k]

    def _voz_es(self):
        if self._es is None:
            from piper import PiperVoice
            path = MODELS / f'{VOZ_ES}.onnx'
            if not path.exists():
                raise SystemExit(f'falta {path}: bájala de {ES_URL}{VOZ_ES}.onnx (y su .json) a models/')
            self._es = PiperVoice.load(str(path))
        return self._es

    def escena(self, ep, tempo=1.0):
        """El episodio tal como lo oye en la app (sus voces, sus tomas elegidas). tempo > 1 = más rápido sin cambiar el tono."""
        k = ('escena', ep['id'], tempo)
        if k not in self.memo:
            src = ROOT / 'www' / ep['audio']['full']
            af = ['-filter:a', f'atempo={tempo}'] if abs(tempo - 1) > 0.001 else []
            p = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(src), *af, '-f', 's16le', '-ac', '1', '-ar', str(SR), '-'],
                               capture_output=True, check=True)
            self.memo[k] = np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768
        return self.memo[k]

    def suelta(self):
        tts._voice.cache_clear()
        self._es = None
        gc.collect()


def sintetiza_es(voz, text):
    """Como tts.synth, con la voz española y al mismo volumen."""
    import io
    from piper import SynthesisConfig
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        voz.synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=1.0))
    buf.seek(0)
    with wave.open(buf) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    voiced = x[np.abs(x) > 0.02]
    rms = float(np.sqrt(np.mean(voiced ** 2))) if voiced.size else 0
    if rms > 0:
        x = x * min(tts.TARGET_RMS / rms, 0.97 / max(1e-6, float(np.abs(x).max())))
    return x


def campana():
    """Separador entre bloques: dos notas suaves, mi y la, que se apagan solas. Nadie anuncia nada."""
    n = int(SR * 1.3)
    t = np.arange(n) / SR
    x = np.zeros(n, dtype=np.float32)
    for f, ini in ((659.25, 0.0), (880.0, 0.16)):
        i = int(ini * SR)
        tt = t[:n - i]
        x[i:] += (np.sin(2 * np.pi * f * tt) * np.exp(-3.5 * tt) + 0.2 * np.sin(4 * np.pi * f * tt) * np.exp(-6 * tt)).astype(np.float32)
    x *= 0.05
    x[:int(0.004 * SR)] *= np.linspace(0, 1, int(0.004 * SR), dtype=np.float32)
    x[-int(0.05 * SR):] *= np.linspace(1, 0, int(0.05 * SR), dtype=np.float32)
    return x


# ------------------------------------------------------------------------------ el montaje
class Pista:
    """El audio crudo, a disco y sobre la marcha: 24 min en float32 serían 127 MB de RAM en un servidor que va justo."""
    def __init__(self, path):
        self.w = wave.open(str(path), 'wb')
        self.w.setnchannels(1)
        self.w.setsampwidth(2)
        self.w.setframerate(SR)
        self.n = 0

    @property
    def t(self):
        return round(self.n / SR, 3)

    def add(self, x):
        pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
        self.w.writeframes(pcm.tobytes())
        self.n += len(pcm)

    def calla(self, s):
        n = int(round(s * SR))
        self.w.writeframes(b'\0\0' * n)
        self.n += n

    def cierra(self):
        self.w.close()


def segs(x):
    return len(x) / SR


def tempo_natural(ep):
    return norsk.LEVELS.get(ep.get('level', 'A1'), {'speed': 1.0})['speed']


def relleno_escenas(eps, n=30):
    """Líneas de lo escuchado que sirven de señal cuando no hay bastante material: lo último, primero."""
    out = []
    for e in eps:
        for i, l in enumerate(e['lines']):
            if l['who'] != 'forteller' and 3 <= len(norsk.words(l['no'])) <= 9:
                out.append({'key': f"l:{e['id']}:{i}", 'kind': 'escena', 'cue': l['es'], 'no': l['no'], 'es': l['es']})
    return out[:n]


def ordena_recombina(rec):
    """La señal pasa del español al noruego a lo largo del bloque: primero español; en el tramo central se alternan;
    al final, noruego."""
    es = [r for r in rec if r.get('cue_lang') != 'no']
    no = [r for r in rec if r.get('cue_lang') == 'no']
    corte = len(no) // 3
    if not no or len(es) <= corte:
        return es + no
    return es[:-corte] + [x for par in zip(es[-corte:], no[:corte]) for x in par] + no[corte:] if corte else es + no


def ajusta_recombina(rec, dur, objetivo, literal, lo=SENAL_MIN, hi=SENAL_MAX):
    """Las que caben: entre lo y hi señales y lo más cerca posible del tiempo del bloque. Primero se va lo que ya había
    oído tal cual, luego lo último de cada grupo, manteniendo la proporción de noruego."""
    rec = list(rec)
    total = lambda xs: sum(dur(x) for x in xs)   # noqa: E731
    while len(rec) > lo and (len(rec) > hi or total(rec) > objetivo * 1.05):
        n_no = sum(r.get('cue_lang') == 'no' for r in rec)
        grupo = 'no' if n_no / len(rec) > 0.4 else 'es'
        cand = [i for i, r in enumerate(rec) if (r.get('cue_lang') == 'no') == (grupo == 'no')] or list(range(len(rec)))
        lit = [i for i in cand if clave(rec[i]['no']) in literal]
        rec.pop(lit[-1] if lit else cand[-1])
    return rec


class Montaje:
    def __init__(self, mat, voces, pista):
        self.mat, self.v, self.p = mat, voces, pista
        self.sections, self.signals = [], []
        self.cur = None

    def abre(self, sid):
        self.p.calla(0.6)
        self.p.add(campana())
        self.p.calla(0.5)
        self.cur = {'id': sid, 'title': TITULOS[sid], 'start': self.p.t, 'target': OBJ[sid]}
        self.sections.append(self.cur)

    def cierra(self):
        self.cur['end'] = self.p.t
        self.cur['dur'] = round(self.cur['end'] - self.cur['start'], 1)
        self.cur['signals'] = sum(s['sec'] == self.cur['id'] for s in self.signals)

    def di(self, fid):
        texto, hasta = FRASES[fid]
        if hasta is None or self.mat['n_prev'] < hasta:
            self.p.add(self.v.es(texto))
            self.p.calla(0.7)

    def senal(self, kind, cue_audio, cue, cue_lang, no, es='', segundo=True, key=None, occ=0, who=VOZ_MODELO):
        """Señal, silencio para contestar, modelo; y si hace falta, hueco para repetir y modelo otra vez."""
        modelo = self.v.no(no, who)
        d = segs(modelo)
        rec = {'n': len(self.signals) + 1, 'sec': self.cur['id'], 'kind': kind, 'cue': cue, 'cue_lang': cue_lang, 'no': no, 'es': es,
               't': self.p.t}
        if key:
            rec['key'], rec['occ'] = key, occ
        self.p.add(cue_audio)
        rec['cue_end'] = self.p.t
        self.p.calla(pausa(d))
        rec['model'] = self.p.t
        self.p.add(modelo)
        rec['model_end'] = self.p.t
        if segundo:
            self.p.calla(hueco_repite(d))
            rec['model2'] = self.p.t
            self.p.add(modelo)
            rec['model2_end'] = self.p.t
        self.p.calla(GAP_SIGNAL)
        self.signals.append(rec)
        return rec

    def corre_escenas(self, objetivo, natural=False):
        """La escena, sin pausas. A A1 dura 36 s y el bloque tres minutos: la misma cinco veces sería un castigo, así
        que se alterna con los episodios anteriores (mismo mundo, mismas palabras); solo si no hay, se repite."""
        ep, prev = self.mat['ep'], self.mat['eps'][1:]
        turnos = itertools.chain.from_iterable((ep, e) for e in itertools.cycle(prev)) if prev else itertools.cycle([ep])
        t0 = self.p.t
        for e in turnos:
            x = self.v.escena(e, tempo_natural(e) if natural else 1.0)
            if self.p.t > t0 and (self.p.t - t0 + segs(x)) > objetivo * 1.1:
                break
            self.p.add(x)
            self.p.calla(1.5)
            self.cur.setdefault('escenas', []).append(e['id'])

    # ---- los bloques
    def frio(self):
        self.abre('frio')
        self.di('contrato')
        self.di('escucha')
        x = self.v.escena(self.mat['ep'])
        self.p.add(x)
        self.p.calla(1.5)
        self.p.add(x)
        self.cierra()

    def atras(self, chains):
        self.abre('atras')
        self.di('atras')
        for b in chains:
            full = b['steps'][-1]
            self.p.add(self.v.es(b['es']))
            self.p.calla(0.4)
            self.p.add(self.v.no(full))
            self.p.calla(0.9)
            for st in b['steps']:
                self.senal('paso', self.v.no(st), st, 'no', st, segundo=False)
            self.senal('recuerda', self.v.es(b['es']), b['es'], 'es', full, b['es'])
        for b in chains:   # y otra vez, ya sin ayuda
            self.senal('recuerda', self.v.es(b['es']), b['es'], 'es', b['steps'][-1], b['es'], segundo=False)
        self.cierra()

    def recombina(self, rec):
        self.abre('recombina')
        self.di('recombina')
        visto_no = False
        for r in rec:
            if r['cue_lang'] == 'no':
                if not visto_no:
                    self.di('cambio')
                visto_no = True
                audio = self.v.no(r['cue'], VOZ_SENAL_NO)
            else:
                audio = self.v.es(r['cue'])
            self.senal('construye', audio, r['cue'], r['cue_lang'], r['no'], r.get('es', ''))
        self.cierra()

    def escena(self):
        self.abre('escena')
        self.di('otra')
        self.corre_escenas(OBJ['escena'])
        self.cierra()

    def ayer(self, orden):
        self.abre('ayer')
        self.di(prev_days_label(self.mat['intents'], self.mat['day']))
        for it, k in orden:
            en_noruego = bool(it.get('q_no')) and k >= 1   # el eco se entrena con la pregunta que repitió
            audio = self.v.no(it['q_no'], VOZ_SENAL_NO) if en_noruego else self.v.es(it['cue'])
            self.senal(it['kind'], audio, it['q_no'] if en_noruego else it['cue'], 'no' if en_noruego else 'es', it['no'], it.get('es', ''),
                       segundo=k < 2, key=it['key'], occ=k)
        self.cierra()

    def rol(self, turnos):
        self.abre('rol')
        self.di('rol')
        prev = None
        for r in turnos:
            if prev and r['who'] != prev:
                self.p.calla(1.2)     # cambio de conversación
            prev = r['who']
            self.senal('rol', self.v.no(r['line_no'], r['who']), r['line_no'], 'no', r['reply_no'], r.get('reply_es', ''), segundo=False)
        self.cierra()

    def natural(self):
        self.abre('natural')
        self.di('natural')
        self.corre_escenas(OBJ['natural'], natural=True)
        self.cierra()

    def fin(self):
        self.p.calla(0.5)
        self.di('fin')
        self.p.add(campana())
        self.p.calla(1.0)


def plan_senal_dur(v):
    """Duración real de una señal de «ayer» (tras sintetizar), para calendario()."""
    def dur(it, k):
        d = segs(v.no(it['no']))
        cue = segs(v.no(it['q_no'], VOZ_SENAL_NO)) if it.get('q_no') and k >= 1 else segs(v.es(it['cue']))
        return dur_senal(cue, d, k < 2)
    return dur


def monta(s, mat, v, pista):
    """Del guion al audio crudo, con todos los tiempos. Devuelve las secciones, señales y lo que se ha usado."""
    dur_rec = lambda r: dur_senal(segs(v.no(r['cue'], VOZ_SENAL_NO)) if r['cue_lang'] == 'no' else segs(v.es(r['cue'])), segs(v.no(r['no'])))   # noqa: E731
    esc = segs(v.escena(mat['ep']))
    # si el episodio es largo (A2 en adelante), la escena en frío se come tiempo: se recorta de los dos bloques grandes
    sobra = max(0, 2 * esc + 6 - OBJ['frio']) / 2
    rec = ajusta_recombina(ordena_recombina(s['recombine']), dur_rec, OBJ['recombina'] - sobra, mat['literal'])
    rec = ordena_recombina(rec)
    items, reserva = reparto(mat['intents'], mat['debidas'], mat['relleno'], mat['day'])
    orden = calendario(items, reserva, plan_senal_dur(v), OBJ['ayer'] - sobra)
    turnos, t = [], 0.0
    for r in s['roleplay']:
        c = dur_senal(segs(v.no(r['line_no'], r['who'])), segs(v.no(r['reply_no'])), False)
        if turnos and t + c > OBJ['rol'] * 1.1:
            break
        turnos.append(r)
        t += c
    m = Montaje(mat, v, pista)
    m.frio()
    m.atras(s['backchain'])
    m.recombina(rec)
    m.escena()
    m.ayer(orden)
    m.rol(turnos)
    m.natural()
    m.fin()
    usadas = {id(it['intent']): it['intent'] for it, _ in orden if it.get('intent')}
    return {'sections': m.sections, 'signals': m.signals, 'usadas': list(usadas.values()), 'recombine': rec, 'roleplay': turnos}


def huecos(signals):
    """Segundos entre apariciones de lo mismo en el bloque de «ayer»."""
    por = collections.defaultdict(list)
    for s in signals:
        if s.get('key') and s['sec'] == 'ayer':
            por[s['key']].append(s['t'])
    return [round(b - a, 1) for ts in por.values() for a, b in zip(ts, ts[1:])]


# ------------------------------------------------------------------------------ master, publicación y limpieza
def mide_i(path, af=''):
    """Sonoridad integrada (el silencio de las pausas no cuenta: va con puerta)."""
    p = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(path), '-af', f'{af}ebur128=framelog=verbose', '-f', 'null', '-'],
                       capture_output=True, text=True, check=True)
    return float(re.findall(r'I:\s+(-?[\d.]+) LUFS', p.stderr)[-1])


def masteriza(wav, dst, title):
    """−16 LUFS con ganancia FIJA y limitador, y mp3. Sin el filtro loudnorm: en sus dos pasadas son 8 min de una CPU
    entera (lo remuestrea todo a 192 kHz), y como la voz de Piper pide +10 dB y se pasa de pico, no puede quedarse en
    lineal y cae a su modo dinámico, que sube y baja la ganancia alrededor de cada pausa. Esto suena igual todo el rato."""
    i0 = mide_i(wav)
    gain = LUFS - i0
    for _ in range(3):   # se mide el mp3, lo que se oye: el limitador y el codificador se comen algo de sonoridad
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(wav), '-af', f'volume={gain:.2f}dB,{LIMITER}', '-ar', str(SR), '-ac', '1',
                        '-c:a', 'libmp3lame', '-b:a', '64k', '-id3v2_version', '3', '-metadata', f'title={title}',
                        '-metadata', 'album=Snakk', '-metadata', 'artist=Snakk', str(dst)], check=True)
        i = mide_i(dst)
        if abs(i - LUFS) <= 0.2:
            break
        gain += LUFS - i
    return {'entrada_lufs': i0, 'ganancia_db': round(gain, 2), 'salida_lufs': i}


def duracion(path):
    p = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                       capture_output=True, text=True, check=True)
    return round(float(p.stdout.strip()), 2)


def titulo(day, ahora=None):
    """El título es el día en que se oye: lo de la noche del 3 llega la mañana del 4. `date` sigue siendo el día lógico."""
    d = dt.date.fromisoformat(day)
    ahora = ahora or dt.datetime.now(TZ)
    oir = d + dt.timedelta(days=1) if plan.logical_date(ahora) == d and ahora.hour < plan.ROLLOVER_H else d
    meses = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
    return f'Tur · {oir.day} {meses[oir.month - 1]}'


def poda(tur_dir, keep=RETENER):
    fechas = sorted(p.stem for p in tur_dir.glob('20??-??-??.mp3'))
    for f in fechas[:-keep] if len(fechas) > keep else []:
        for p in tur_dir.glob(f'{f}.*'):
            p.unlink()


def destacados(usadas, day, n=3):
    """Las tres mejores para el pie: lo que dijo de verdad y lo natural, más reciente primero y con diferencia real."""
    cand = [i for i in usadas if i.get('said') and clave(i['said']) != clave(i['no'])]
    cand.sort(key=lambda i: (len(norsk.words(i['said'])) > 10, not norsk.parecida(i['said'], i['no']), -prioridad(i, day)))
    # lo que no se parece es el reconocedor: tachado no dice nada, se queda solo la frase buena
    return [{'said': i['said'] if norsk.parecida(i['said'], i['no']) else '', 'no': i['no'], 'es': i.get('es', '')} for i in cand[:n]]


class Candado:
    """flock del trabajo pesado (whisper y síntesis larga): uno a la vez en todo el servidor."""
    def __init__(self, path=HEAVY_LOCK):
        self.path = path if Path(path).parent.exists() else config.STATE / 'heavy.lock'

    def __enter__(self):
        self.f = open(self.path, 'a')
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        self.f.close()


def materiales(con, day, tur_dir, ask, dry):
    """Todo lo de esta noche. None si no hay nada que hacer."""
    if not hay_practica(con, day):
        log(f'{day}: nada practicado en los últimos {VENTANA_DIAS} días. Sin Tur: la exposición sin práctica no enseña.')
        return None
    eps = listened_eps(con, day)
    if not eps:
        log(f'{day}: aún no ha escuchado ningún episodio. Sin escena no hay Tur.')
        return None
    past_ok = eps[0]['n'] >= 15 or eps[0].get('level', 'A1') != 'A1'
    voc = Vocab(eps, past_ok=past_ok)
    due = due_cards(con, day)
    intents, nuevas, jobs = recoge_intenciones(con, day, voc, ask, due, dry)
    for it in intents:
        voc.add_text(it['no'])
    debidas = marca_debidas(intents, due)
    intents.sort(key=lambda i: -prioridad(i, day))
    index = json.loads(INDEX.read_text()) if INDEX.exists() else {'episodes': []}
    return {'day': day, 'ep': eps[0], 'eps': eps, 'vocab': voc, 'intents': intents, 'nuevas': nuevas, 'jobs': jobs, 'debidas': debidas,
            'relleno': relleno_escenas(eps), 'literal': literal_set(eps), 'activas': active_pieces(tur_dir, day), 'n_prev': n_previos(tur_dir, day),
            'trozos': trozos_frecuentes(voc), 'level': plan.current_level(con, index)}


def textos_a_ensayar(s, mat):
    """Lo que va a imitar y es lo bastante largo como para que el reconocedor diga algo útil."""
    out = [b['steps'][-1] for b in s['backchain']] + [r['no'] for r in s['recombine']] + [r['reply_no'] for r in s['roleplay']]
    out += [i['no'] for i in mat['intents'][:MAX_INTENTS]] + [d['no'] for d in mat['debidas'][:MAX_DUE]]
    return list(dict.fromkeys(t for t in out if len(norsk.words(t)) >= QA_MIN_WORDS))


def hoy(a, ask=None):
    t0 = time.time()
    ask = ask or claude.ask
    db_path = Path(a.db or config.DB)
    tur_dir = db_path.parent / 'tur'
    tur_dir.mkdir(exist_ok=True)
    now = dt.datetime.now(TZ)
    day = a.date or plan.logical_date(now).isoformat()
    if (tur_dir / f'{day}.mp3').exists() and not a.force:
        log(f'{day}: ya hay Tur (--force para rehacerlo).')
        return 0
    con = open_db(db_path, a.dry)
    prev = json.loads(Path(a.guion).read_text()) if a.guion else None
    if prev:     # sin Claude: guion e intenciones de un Tur anterior
        ask = lambda *x, **k: {'intents': prev['intenciones']}   # noqa: E731
    mat = materiales(con, day, tur_dir, ask, a.dry)
    if not mat:
        return 0
    log(f"{day}: escena {mat['ep']['id']}, {len(mat['intents'])} intenciones ({len(mat['nuevas'])} nuevas), "
        f"{len(mat['debidas'])} frases debidas, {len(mat['vocab'].forms)} formas conocidas.")
    if prev:
        s, info = prev['guion'], prev.get('verificador', {})
    else:
        s, info = hacer_guion(mat, ask)
    s = asegura_ecos(s, mat['intents'][:MAX_INTENTS])
    tmp = tur_dir / f'.tmp-{day}-{uuid.uuid4().hex[:6]}'
    tmp.mkdir()
    try:
        with Candado():
            v = Voces(norsk.LEVELS.get(mat['level'], norsk.LEVELS['A1'])['speed'], tmp)
            if not a.no_qa:
                nombres = sorted(mat['vocab'].names)
                malas = v.ensaya(textos_a_ensayar(s, mat), nombres)
                intencion = {clave(i['no']) for i in mat['intents']}
                if malas:
                    log(f"  nb-whisper no entiende {len(malas)} frases tras {QA_TOMAS} síntesis: {malas}")
                    # lo suyo se queda (es el motivo del Tur) y queda anotado; lo demás, fuera
                    fuera = {clave(t) for t in malas} - intencion
                    s = {**s, 'recombine': [r for r in s['recombine'] if clave(r['no']) not in fuera],
                         'roleplay': [r for r in s['roleplay'] if clave(r['reply_no']) not in fuera]}
                    info['qa_quitadas'] = sorted(fuera)
                info['qa_medio_wer'] = round(sum(q['wer'] for q in v.qa.values()) / max(1, len(v.qa)), 3)
            pista = Pista(tmp / 'crudo.wav')
            res = monta(s, mat, v, pista)
            pista.cierra()
            title = titulo(day, now)
            mp3 = tmp / 'tur.mp3'
            master = masteriza(tmp / 'crudo.wav', mp3, title)
            qa = dict(v.qa)
            v.suelta()
        dur = duracion(mp3)
        if not DUR_ABORT[0] <= dur <= DUR_ABORT[1]:
            raise RuntimeError(f'el Tur dura {dur / 60:.1f} min: no se publica')
        if not DUR_MIN <= dur <= DUR_MAX:
            log(f'  OJO: dura {dur / 60:.1f} min (objetivo 24 ± 3)')
        gaps = huecos(res['signals'])
        meta = {
            'date': day, 'title': title, 'dur': dur, 'episode': mat['ep']['id'], 'level': mat['level'],
            'generated': now.isoformat(timespec='seconds'),
            'sections': res['sections'], 'signals': res['signals'], 'highlights': destacados(res['usadas'], day),
            'pieces': s.get('new_pieces', []),
            'params': {'pausa': f'max({PAUSE_MIN}; {PAUSE_K}·d + {PAUSE_B}) × {PAUSE_RUN}', 'pausa_run': PAUSE_RUN,
                       'hueco_repite': f'({REPEAT_K}·d + {REPEAT_B}) × {PAUSE_RUN}', 'voz_modelo': VOZ_MODELO, 'voz_es': VOZ_ES,
                       'gap_min': GAP_MIN, 'gap_max': GAP_MAX},
            'huecos': {'n': len(gaps), 'min': min(gaps, default=None), 'max': max(gaps, default=None)},
            'verificador': info, 'master': master, 'qa': qa, 'guion': s, 'nombres': sorted(mat['vocab'].names),
            'intenciones': [{k: i.get(k) for k in ('source', 'said', 'es', 'no', 'why_es', 'tag', 'q_no', 'hits', 'day', 'ts')} for i in mat['intents']],
            'secs': round(time.time() - t0), 'rss_mb': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
            'dry': a.dry,
        }
        shutil.move(str(mp3), tur_dir / f'{day}.mp3')
        js = tmp / 'tur.json'
        js.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
        shutil.move(str(js), tur_dir / f'{day}.json')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not a.dry:
        with con:
            guarda_intenciones(con, mat['nuevas'], mat['jobs'], mat['intents'])
            apunta_usos(con, res['usadas'], now.isoformat(timespec='seconds'))
    poda(tur_dir)
    bloques = ', '.join(f"{x['id']} {x['dur']:.0f}s/{x['signals']}" for x in res['sections'])
    log(f"{day}: «{title}» {dur / 60:.1f} min, {len(res['signals'])} señales. {bloques}. Hecho en {time.time() - t0:.0f} s.")
    log(f"  huecos entre apariciones: {meta['huecos']}. Máster: {master}. RAM máx. {meta['rss_mb']} MB.")
    return 0


# ------------------------------------------------------------------------------ Telegram
def pie(meta):
    """Lo que va debajo del audio: lo que dijo → lo natural. Telegram corta a 1.024 caracteres."""
    e = html.escape
    txt = f"<b>{e(meta['title'])}</b> · {round(meta['dur'] / 60)} min"
    for h in meta.get('highlights', []):
        linea = f"\n«{e(h['said'])}» → <b>{e(h['no'])}</b>" if h['said'] else f"\n<b>{e(h['no'])}</b>"
        if len(txt) + len(linea) > 1000:
            break
        txt += linea
    return txt


def ultimo(tur_dir, hoy_logico):
    """El Tur que toca mandar: el más nuevo, si es de hoy o de anoche. Uno viejo no se manda como si fuera de hoy."""
    fechas = sorted(p.stem for p in tur_dir.glob('20??-??-??.mp3'))
    if not fechas:
        return None
    limite = (hoy_logico - dt.timedelta(days=1)).isoformat()
    return fechas[-1] if fechas[-1] >= limite else None


def multipart(campos, nombre, fichero, tipo):
    b = uuid.uuid4().hex
    out = bytearray()
    for k, v in campos.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += f'--{b}\r\nContent-Disposition: form-data; name="{nombre}"; filename="{fichero.name}"\r\nContent-Type: {tipo}\r\n\r\n'.encode()
    out += fichero.read_bytes()
    out += f'\r\n--{b}--\r\n'.encode()
    return bytes(out), f'multipart/form-data; boundary={b}'


def campos_audio(meta):
    return {'chat_id': aviso.CHAT_ID, 'title': meta['title'], 'performer': 'Snakk', 'duration': str(round(meta['dur'])),
            'caption': pie(meta), 'parse_mode': 'HTML', 'disable_notification': 'true',
            'reply_markup': json.dumps({'inline_keyboard': [[{'text': 'Abrir Snakk', 'url': aviso.URL}]]})}


def enviar(a):
    db_path = Path(a.db or config.DB)
    tur_dir = db_path.parent / 'tur'
    fecha = a.fecha or ultimo(tur_dir, plan.logical_date(dt.datetime.now(TZ)))
    if not fecha or not (tur_dir / f'{fecha}.mp3').exists():
        log('Nada que mandar: no hay Tur reciente.')
        return 0
    f, js = tur_dir / f'{fecha}.mp3', tur_dir / f'{fecha}.json'
    meta = json.loads(js.read_text())
    if f.stat().st_size > SEND_MAX:
        raise SystemExit(f'{f}: {f.stat().st_size} bytes, Telegram admite 50 MB')
    if meta.get('sent') and not a.fecha:
        log(f'{fecha}: ya se mandó ({meta["sent"]}).')
        return 0
    campos = campos_audio(meta)
    if a.dry:
        log(f'--dry: mandaría {f} ({f.stat().st_size // 1024} KB):')
        log(json.dumps(campos, ensure_ascii=False, indent=1))
        return 0
    token = aviso.token()
    data, ctype = multipart(campos, 'audio', f, 'audio/mpeg')
    req = urllib.request.Request(f'https://api.telegram.org/bot{token}/sendAudio', data=data, headers={'Content-Type': ctype})
    with urllib.request.urlopen(req, timeout=300) as r:
        res = json.load(r)
    if not res.get('ok'):
        raise SystemExit(f'Telegram: {res}')
    meta['sent'] = dt.datetime.now(TZ).isoformat(timespec='seconds')
    js.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    log(f'{fecha}: mandado.')
    return 0


# ------------------------------------------------------------------------------ comprobación del mp3 acabado
def lee_pcm(path, sr=16000):
    p = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 's16le', '-ac', '1', '-ar', str(sr), '-'], capture_output=True, check=True)
    return np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768


def db_rms(x):
    if not len(x):
        return -120.0
    r = float(np.sqrt(np.mean(x ** 2)))
    return round(20 * np.log10(r), 1) if r > 1e-6 else -120.0


def ventanas_pausa(sig):
    """Tramos de una señal en los que tiene que haber silencio."""
    w = [(sig['cue_end'], sig['model'])]
    if 'model2' in sig:
        w.append((sig['model_end'], sig['model2']))
    return w


def mide_loudness(path):
    p = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(path), '-af', 'ebur128=peak=true:framelog=verbose', '-f', 'null', '-'],
                       capture_output=True, text=True)
    tail = p.stderr[p.stderr.rfind('Summary:'):]
    i = re.search(r'I:\s+(-?[\d.]+) LUFS', tail)
    lra = re.search(r'LRA:\s+(-?[\d.]+) LU', tail)
    pk = re.search(r'Peak:\s+(-?[\d.]+) dBFS', tail)
    return {'lufs': float(i[1]) if i else None, 'lra': float(lra[1]) if lra else None, 'peak_dbtp': float(pk[1]) if pk else None}


def muestra_senales(signals, n):
    """n señales repartidas por los bloques de frases enteras."""
    pool = [s for s in signals if s['sec'] in ('recombina', 'ayer', 'rol') and len(norsk.words(s['no'])) >= QA_MIN_WORDS]
    if len(pool) <= n:
        return pool
    return [pool[int(i * len(pool) / n)] for i in range(n)]


def comprueba(a):
    db_path = Path(a.db or config.DB)
    tur_dir = db_path.parent / 'tur'
    fechas = sorted(p.stem for p in tur_dir.glob('20??-??-??.mp3'))
    fecha = a.fecha or (fechas[-1] if fechas else None)
    if not fecha:
        raise SystemExit('no hay ningún Tur')
    f = tur_dir / f'{fecha}.mp3'
    meta = json.loads((tur_dir / f'{fecha}.json').read_text())
    errores = []

    def mal(msg):
        errores.append(msg)
        print(f'  MAL: {msg}')

    dur = duracion(f)
    print(f"{f}: {dur / 60:.2f} min ({f.stat().st_size // 1024} KB). Episodio {meta['episode']}. Señales: {len(meta['signals'])}.")
    if not DUR_MIN <= dur <= DUR_MAX:
        mal(f'duración {dur / 60:.1f} min')
    print('\nBloques (real frente a la tabla):')
    acum = 0
    for s in meta['sections']:
        print(f"  {s['title']:22} {s['start'] / 60:5.1f}-{s['end'] / 60:5.1f} min (tabla {acum / 60:4.1f}-{(acum + s['target']) / 60:4.1f})  "
              f"{s['dur']:6.1f} s / {s['target']} s  señales {s['signals']}  {'+'.join(s.get('escenas', []))}")
        acum += s['target']
    for sid in ('recombina', 'ayer'):
        n = next(x['signals'] for x in meta['sections'] if x['id'] == sid)
        if not SENAL_MIN <= n <= SENAL_MAX:
            mal(f'{sid}: {n} señales')
    print(f"\nHuecos entre apariciones en «ayer»: {meta['huecos']}")
    h = huecos(meta['signals'])
    if h and not (GAP_MIN <= min(h) and max(h) <= GAP_MAX):
        mal(f'huecos fuera de {GAP_MIN}-{GAP_MAX} s: {sorted(h)}')
    loud = mide_loudness(f)
    print(f'\nSonoridad: {loud}. Máster: {meta["master"]}')
    if loud['lufs'] is None or abs(loud['lufs'] - LUFS) > 0.5:
        mal(f"LUFS {loud['lufs']}")
    if loud['peak_dbtp'] is None or loud['peak_dbtp'] > -0.5:
        mal(f"pico {loud['peak_dbtp']}")
    tags = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags=title,album:stream=codec_name,bit_rate,channels,sample_rate',
                           '-of', 'json', str(f)], capture_output=True, text=True).stdout
    tags = json.loads(tags)
    print(f"ID3 y formato: {tags['format'].get('tags')}, {tags['streams'][0]}")

    x = lee_pcm(f)
    sr = 16000
    pausas, voces = [], []
    for sg in meta['signals']:
        for a0, b0 in ventanas_pausa(sg):
            pausas.append(db_rms(x[int((a0 + 0.12) * sr):int((b0 - 0.12) * sr)]))
        voces.append(db_rms(x[int(sg['model'] * sr):int(sg['model_end'] * sr)]))
    print(f'\nPausas: {len(pausas)} tramos, RMS máx. {max(pausas)} dBFS (tiene que ser silencio). '
          f'Modelos: {len(voces)}, RMS mín. {min(voces)} dBFS, medio {round(float(np.mean(voces)), 1)}.')
    if max(pausas) > -50:
        mal(f'hay voz en una pausa: {max(pausas)} dBFS')
    if min(voces) < -40:
        mal(f'un modelo sin voz: {min(voces)} dBFS')

    if a.muestra:
        print(f'\nMuestreo de {a.muestra} señales con nb-whisper (cortadas del mp3 final por sus marcas de tiempo):')
        from build import Asr     # noqa: E402
        names = meta.get('nombres') or NAMES
        tmp = tur_dir / f'.tmp-qa-{uuid.uuid4().hex[:6]}.wav'
        wers = []
        with Candado():
            for sg in muestra_senales(meta['signals'], a.muestra):
                y = x[int((sg['model'] - 0.1) * sr):int((sg['model_end'] + 0.1) * sr)]
                with wave.open(str(tmp), 'wb') as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(sr)
                    w.writeframes((np.clip(y, -1, 1) * 32767).astype(np.int16).tobytes())
                wer, heard = oido(tmp, sg['no'], names)
                wers.append(wer)
                print(f"  #{sg['n']:3} {sg['sec']:9} {sg['model']:7.1f} s pierde {wer:.0%}  «{sg['no']}» → «{heard}»")
            Asr.model = None
        tmp.unlink(missing_ok=True)
        print(f'  media: {sum(wers) / max(1, len(wers)):.0%} de palabras perdidas (sin nombres propios)')

    if a.texto:
        print('\nLas 10 primeras señales de cada bloque:')
        for s in meta['sections']:
            sigs = [x for x in meta['signals'] if x['sec'] == s['id']][:10]
            print(f"\n## {s['title']} ({s['signals']} señales)")
            for sg in sigs:
                cue = sg['cue'] if sg['cue'] != sg['no'] else '(modelo)'
                print(f"  {sg['n']:3}. [{sg['cue_lang']}] {cue}  →  {sg['no']}")
    print(f"\n{'TODO BIEN' if not errores else 'FALLOS: ' + str(len(errores))}")
    return 1 if errores else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    h = sub.add_parser('hoy')
    h.add_argument('--date')
    h.add_argument('--dry', action='store_true', help='no escribe en la BD')
    h.add_argument('--db')
    h.add_argument('--force', action='store_true')
    h.add_argument('--no-qa', action='store_true', help='sin pasar las frases por nb-whisper')
    h.add_argument('--guion', help='reutiliza guion e intenciones de un <fecha>.json (sin Claude)')
    e = sub.add_parser('enviar')
    e.add_argument('fecha', nargs='?')
    e.add_argument('--dry', action='store_true')
    e.add_argument('--db')
    c = sub.add_parser('comprueba')
    c.add_argument('fecha', nargs='?')
    c.add_argument('--db')
    c.add_argument('--muestra', type=int, default=10)
    c.add_argument('--texto', action='store_true')
    a = ap.parse_args()
    return {'hoy': hoy, 'enviar': enviar, 'comprueba': comprueba}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
