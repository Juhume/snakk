#!/usr/bin/env python3
"""Snakk: API local para aprender noruego escuchando y hablando, 15 min al día.

Escucha en 127.0.0.1:8935 (SNAKK_HOST y SNAKK_PORT para cambiarlo). Para usarla desde el móvil, publícala detrás de
algo con HTTPS (el micrófono del navegador lo exige): Tailscale Serve, un proxy inverso… Ver el README.

  GET  /api/state                 el día: episodio, tareas, racha, nivel, camino
  POST /api/attempts              guarda una escucha, un «repite» o la prueba de punto de partida
  GET  /api/attempts?kind=        historial
  POST /api/rec/upload            sube una grabación (cuerpo = audio; kind/ref/idx/session en la query)
  GET  /api/rec/<id>              estado y resultado de una grabación (transcripción, palabras oídas)
  GET  /api/rec/<id>/audio        la grabación
  POST /api/speak                 manda corregir una respuesta (job; espera a la transcripción)
  POST /api/warm                  precarga el reconocedor (al abrir Habla)
  GET  /api/jobs/<id>             estado/resultado de una corrección
  GET  /api/tts/<id>              audio de la versión corregida (voz del tutor)
  GET  /api/srs/due?n=            tarjetas de repaso de hoy
  POST /api/srs/review            resultado de una tarjeta
  POST /api/srs/add               añade tarjetas (palabras tocadas, frases del episodio)
"""
import importlib, json, os, re, shlex, sqlite3, subprocess, sys, threading, time, types, uuid
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config               # noqa: E402 — antes que nada: carga el .env
import plan as planmod      # noqa: E402
import grader               # noqa: E402

WWW = ROOT / 'www'
STATE = ROOT / 'state'
DB_PATH = config.DB                  # SNAKK_DB: otra BD (una copia para pruebas, por ejemplo)
REC = DB_PATH.parent / 'recordings'   # junto a la BD: las pruebas no dejan grabaciones entre las de verdad
TTS_DIR = DB_PATH.parent / 'tts'
HOST = config.env('SNAKK_HOST', '127.0.0.1')
PORT = int(config.env('SNAKK_PORT', '8935'))
TZ = config.TZ
# el reconocedor y el generador corren con el Python del venv del repo si lo hay; si no, con el que lanza el servidor
VENV_PY = ROOT / 'venv' / 'bin' / 'python' if (ROOT / 'venv' / 'bin' / 'python').exists() else Path(sys.executable)
MAX_UPLOAD = 15 * 1024 * 1024
MAX_LATE = dt.timedelta(days=7)
AHEAD_MIN = 1   # sin ningún episodio por delante, se escriben ya; lo normal es que los escriba snakk-semana.timer de noche
                # (escribir y poner voces mientras practicas ralentizaría tu sesión)
for d in (STATE, DB_PATH.parent, REC, TTS_DIR):
    d.mkdir(exist_ok=True)
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
        '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.json': 'application/json; charset=utf-8', '.webmanifest': 'application/manifest+json',
        '.svg': 'image/svg+xml', '.png': 'image/png', '.mp3': 'audio/mpeg', '.m4a': 'audio/mp4',
        '.ico': 'image/x-icon', '.txt': 'text/plain; charset=utf-8'}

SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY, ts TEXT, day TEXT, kind TEXT, mode TEXT, ref TEXT, score REAL, max REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS attempts_k ON attempts(kind, ts);
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, ts TEXT, kind TEXT, ref TEXT, status TEXT, input TEXT, result TEXT, error TEXT, finished TEXT);
CREATE TABLE IF NOT EXISTS recordings(
  id TEXT PRIMARY KEY, ts TEXT, session TEXT, kind TEXT, ref TEXT, idx INTEGER, target TEXT, path TEXT, mime TEXT,
  status TEXT, transcript TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS srs(
  card TEXT PRIMARY KEY, kind TEXT, payload TEXT, ef REAL, ivl REAL, reps INTEGER, lapses INTEGER,
  due TEXT, last TEXT, added TEXT, first_seen TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS intents(
  id INTEGER PRIMARY KEY, ts TEXT, day TEXT, source TEXT, ref TEXT,
  said TEXT, es TEXT, no TEXT UNIQUE, why_es TEXT, tag TEXT, audio TEXT, hits INTEGER DEFAULT 0, last_hit TEXT);
"""
# Módulos que añaden pantallas enteras sin tocar este fichero (server/<nombre>.py, si existe). Cada uno puede traer:
#   SCHEMA = '…'                         tablas propias
#   UPLOAD_KINDS = {kind: f(ref, idx)}   tipos de grabación; f devuelve la frase objetivo o None (404 si lanza ValueError)
#   JOB_KINDS = {kind: f(job, inp)}      trabajos en cola; f devuelve el resultado
#   setup(ctx)                           recibe db, now, today, load_index, load_data, rows, new_job, say, save_attempt, srs_add
#   on_state(con, st, now)               retoca el estado del día
#   get(h, path, q) / post(h, path, q)   rutas /api; devuelven True si la han atendido
PLUGIN_NAMES = ('dialog', 'medida', 'igjen', 'oret', 'tur', 'voz')   # medida antes: Hei igjen y Øret le ceden el día
PLUGINS = [importlib.import_module(n) for n in PLUGIN_NAMES if (ROOT / 'server' / f'{n}.py').exists()]
UPLOAD_KINDS = {k: f for p in PLUGINS for k, f in getattr(p, 'UPLOAD_KINDS', {}).items()}
JOB_KINDS = {k: f for p in PLUGINS for k, f in getattr(p, 'JOB_KINDS', {}).items()}
SCHEMA += ''.join(getattr(p, 'SCHEMA', '') for p in PLUGINS)


def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('PRAGMA busy_timeout=30000')
    return con


with db() as _c:
    _c.executescript(SCHEMA)


def now():
    if os.environ.get('SNAKK_NOW'):   # pruebas: fecha fija (p. ej. 2026-11-01T20:00:00+01:00)
        return dt.datetime.fromisoformat(os.environ['SNAKK_NOW'])
    return dt.datetime.now(TZ)


def today():
    return planmod.logical_date(now()).isoformat()


def load_index():
    try:
        return json.loads((WWW / 'data' / 'index.json').read_text())
    except (OSError, ValueError):
        return {'episodes': [], 'diag': []}


def load_data(kind, ref):
    ref = re.sub(r'[^a-z0-9-]', '', ref or '')
    p = WWW / 'data' / kind / f'{ref}.json'
    return json.loads(p.read_text()) if ref and p.exists() else None


def rows(con, sql, *args):
    return [dict(r) for r in con.execute(sql, args)]


# ---------------------------------------------------------------- trabajos en segundo plano
JOB_EVENT = threading.Event()
TRANSCRIBER = {'proc': None}
GENERATOR = {'proc': None}
TLOCK = threading.Lock()


def kick_transcriber():
    """Lanza server/transcribe.py si no está corriendo: vacía la cola y sale (libera la RAM del modelo)."""
    with TLOCK:
        p = TRANSCRIBER['proc']
        if p is not None and p.poll() is None:
            return
        TRANSCRIBER['proc'] = subprocess.Popen(
            [str(VENV_PY), str(ROOT / 'server' / 'transcribe.py')],
            stdout=open(STATE / 'transcribe.log', 'a'), stderr=subprocess.STDOUT,
            env={**os.environ, 'SNAKK_DB': str(DB_PATH)})


def kick_generator():
    """Quedan pocos episodios por delante: escribir los de la semana al nivel actual y ponerles voz."""
    if os.environ.get('SNAKK_NO_GEN') or not grader.claude.available():   # sin el CLI de Claude no hay quien los escriba
        return
    with TLOCK:
        p = GENERATOR['proc']
        if p is not None and p.poll() is None:
            return
        py, b = shlex.quote(str(VENV_PY)), shlex.quote(str(ROOT / 'build'))
        cmd = f'{py} {b}/episodes.py ahead && {py} {b}/build.py'
        GENERATOR['proc'] = subprocess.Popen(['/bin/sh', '-c', cmd], stdout=open(STATE / 'gen-auto.log', 'a'),
                                             stderr=subprocess.STDOUT, cwd=ROOT)


def recording_alive():
    p = TRANSCRIBER['proc']
    return p is not None and p.poll() is None


def next_runnable_job():
    """El trabajo más antiguo que se puede corregir ya (una respuesta espera a su transcripción)."""
    with db() as con:
        for job in rows(con, "SELECT * FROM jobs WHERE status IN ('queued','waiting') ORDER BY ts"):
            inp = json.loads(job['input'])
            if not inp.get('rec'):   # trabajo sin grabación (p. ej. «¿cómo se dice…?», escrito)
                con.execute("UPDATE jobs SET status='running' WHERE id=?", (job['id'],))
                return job, inp
            r = con.execute('SELECT * FROM recordings WHERE id=?', (inp['rec'],)).fetchone()
            if r is None:
                con.execute("UPDATE jobs SET status='error', error='grabación perdida' WHERE id=?", (job['id'],))
                continue
            r = dict(r)
            res = json.loads(r['result']) if r['result'] else {}
            if r['status'] == 'error' and res.get('sin_modelo'):   # no es que no se oyera: no hay reconocedor
                con.execute("UPDATE jobs SET status='error', error=?, finished=? WHERE id=?",
                            (res['error'], now().isoformat(), job['id']))
                continue
            if r['status'] in ('queued', 'running'):
                if job['status'] != 'waiting':
                    con.execute("UPDATE jobs SET status='waiting' WHERE id=?", (job['id'],))
                kick_transcriber()
                continue
            inp['recording'] = {'transcript': r['transcript'] if r['status'] == 'done' else '', 'metrics': res.get('metrics')}
            if job['kind'] in ('speak', 'diag'):
                prev = con.execute("SELECT result FROM jobs WHERE kind IN ('speak','diag') AND status='done'"
                                   " ORDER BY finished DESC LIMIT 1").fetchone()
                if prev:
                    inp['prev_next'] = json.loads(prev['result']).get('next_es')
            con.execute("UPDATE jobs SET status='running' WHERE id=?", (job['id'],))
            return job, inp
    return None, None


def reap_recordings():
    """transcribe.py puede morir a mitad (el servidor anda justo de memoria) o salir justo cuando llega otra. El siguiente que arranca
    recoge lo que dejó el muerto; esto se asegura de que haya uno mientras quede algo pendiente, porque lo de Hei igjen, la medida
    o «volver a decir» no lleva trabajo que lo pida."""
    if recording_alive():
        return
    with db() as con:
        pending = con.execute("SELECT 1 FROM recordings WHERE status IN ('queued','running') LIMIT 1").fetchone()
    if pending:
        kick_transcriber()


def recording_watch():
    while True:
        time.sleep(5)
        try:
            reap_recordings()
        except Exception as e:  # noqa: BLE001 — el hilo no puede morir
            print(f'recording_watch: {type(e).__name__}: {e}', flush=True)


def job_worker():
    while True:
        try:
            JOB_EVENT.wait(timeout=5)
            JOB_EVENT.clear()
            while True:
                job, inp = next_runnable_job()
                if not job:
                    break
                run_job(job, inp)
        except Exception as e:  # noqa: BLE001 — el hilo no puede morir
            print(f'job_worker: {type(e).__name__}: {e}', flush=True)
            time.sleep(5)


def say(text, name):
    """La versión corregida, con la voz del tutor (para oírla y para la tarjeta de Repaso)."""
    import tts
    f = TTS_DIR / f'{name}.mp3'
    if not f.exists():
        tts.to_mp3(tts.synth(text, 'tutor', 1.1), f)
    return f'api/tts/{name}'


def is_echo(transcript, question):
    """Ha repetido la pregunta en vez de contestarla: casi todas sus palabras están en lo que dijo."""
    a = planmod.norsk.align(question or '', transcript or '')
    return bool(a) and sum(x['ok'] or x['near'] for x in a) / len(a) >= 0.6


def run_job(job, inp):
    if job['kind'] in JOB_KINDS:
        try:
            result = JOB_KINDS[job['kind']](job, inp)
            with db() as con:
                con.execute("UPDATE jobs SET status='done', result=?, finished=? WHERE id=?",
                            (json.dumps(result, ensure_ascii=False), now().isoformat(), job['id']))
        except Exception as e:  # noqa: BLE001
            with db() as con:
                con.execute("UPDATE jobs SET status='error', error=?, finished=? WHERE id=?",
                            (f'{type(e).__name__}: {e}'[:2000], now().isoformat(), job['id']))
        return
    try:
        result = grader.grade(inp)
        if not result.get('answered') and not result.get('_silent'):
            result['echo'] = is_echo(inp['recording'].get('transcript'), inp.get('q_no'))
        if result.get('better_no'):
            result['better_audio'] = say(result['better_no'], job['id'])
        with db() as con:
            cards = []
            for k, c in enumerate(result.get('corrections') or []):
                if c.get('original') and c.get('corrected') and c['original'].strip() != c['corrected'].strip():
                    cards.append({'card': f"e:{job['id']}:{k}", 'kind': 'fix', 'payload': {
                        'said': c['original'], 'term': c['corrected'], 'why': c.get('why_es', ''),
                        'audio': say(c['corrected'], f"{job['id']}-{k}")}})
            if cards and not result.get('_silent'):
                srs_add(con, cards, f"{job['kind']}:{job['ref']}")
            con.execute("UPDATE jobs SET status='done', result=?, finished=? WHERE id=?",
                        (json.dumps(result, ensure_ascii=False), now().isoformat(), job['id']))
    except Exception as e:  # noqa: BLE001 — se guarda el error para enseñarlo y reintentar
        with db() as con:
            con.execute("UPDATE jobs SET status='error', error=?, finished=? WHERE id=?",
                        (f'{type(e).__name__}: {e}'[:2000], now().isoformat(), job['id']))


def new_job(kind, ref, inp):
    jid = uuid.uuid4().hex[:12]
    with db() as con:
        con.execute('INSERT INTO jobs(id,ts,kind,ref,status,input) VALUES(?,?,?,?,?,?)',
                    (jid, now().isoformat(), kind, ref, 'queued', json.dumps(inp, ensure_ascii=False)))
    JOB_EVENT.set()
    return jid


def when(at):
    """Cuándo se hizo de verdad: lo que el móvil guardó sin conexión llega horas después y cuenta para el día en que se hizo.
    Con el reloj mal puesto (o de hace demasiado), ahora."""
    n = now()
    try:
        t = dt.datetime.fromisoformat(str(at).replace('Z', '+00:00')).astimezone(TZ)
    except ValueError:
        return n
    return t if n - MAX_LATE <= t <= n else n


def save_attempt(con, a):
    n = when(a['at']) if a.get('at') else now()
    cur = con.execute('INSERT INTO attempts(ts,day,kind,mode,ref,score,max,detail) VALUES(?,?,?,?,?,?,?,?)',
                      (n.isoformat(), planmod.logical_date(n).isoformat(), a['kind'], a.get('mode', 'main'), a.get('ref'),
                       a.get('score'), a.get('max'), json.dumps(a.get('detail') or {}, ensure_ascii=False)))
    return cur.lastrowid


# ---------------------------------------------------------------- SRS (SM-2 simplificado)
def srs_review(con, card, grade):
    """grade: 0 = otra vez, 1 = difícil, 2 = bien, 3 = fácil."""
    r = con.execute('SELECT * FROM srs WHERE card=?', (card,)).fetchone()
    if not r:
        return None
    ef, ivl, reps, lapses = r['ef'], r['ivl'], r['reps'], r['lapses']
    q = {0: 1, 1: 3, 2: 4, 3: 5}[grade]
    if q < 3:
        reps, lapses, ivl = 0, lapses + 1, 0
    else:
        reps += 1
        ivl = 1 if reps == 1 else (3 if reps == 2 else round(ivl * ef))
        if grade == 1:
            ivl = max(1, round(ivl * 0.6))
        elif grade == 3:
            ivl = 4 if reps == 1 else max(8, round(ivl * 1.3))
    ef = max(1.3, ef + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    if ivl == 0:
        due_s = (now() + dt.timedelta(minutes=10)).isoformat()
    else:
        due_s = dt.datetime.combine(planmod.logical_date(now()) + dt.timedelta(days=ivl),
                                    dt.time(planmod.ROLLOVER_H, 0), TZ).isoformat()
    con.execute('UPDATE srs SET ef=?, ivl=?, reps=?, lapses=?, due=?, last=?, first_seen=COALESCE(first_seen, ?)'
                ' WHERE card=?', (ef, ivl, reps, lapses, due_s, now().isoformat(), now().isoformat(), card))
    return {'card': card, 'due': due_s, 'ivl': ivl}


def srs_add(con, cards, source):
    added = 0
    for c in cards:
        cid = c.get('card')
        if not cid:
            continue
        cur = con.execute(
            'INSERT OR IGNORE INTO srs(card,kind,payload,ef,ivl,reps,lapses,due,last,added,first_seen,source)'
            ' VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
            (cid, c.get('kind', 'word'), json.dumps(c.get('payload') or {}, ensure_ascii=False),
             2.5, 0, 0, 0, now().isoformat(), None, now().isoformat(), None, source))
        if cur.rowcount == 0 and c.get('relapse'):
            # la vuelves a tocar en otro episodio: vuelve a hoy
            con.execute('UPDATE srs SET due=?, reps=0, ivl=0, lapses=lapses+1 WHERE card=? AND first_seen IS NOT NULL',
                        (now().isoformat(), cid))
        added += cur.rowcount
    return added


# ---------------------------------------------------------------- HTTP
class BadRequest(ValueError):
    pass


class H(BaseHTTPRequestHandler):
    server_version = 'snakk/1'

    def log_message(self, fmt, *args):
        if os.environ.get('SNAKK_LOG'):
            super().log_message(fmt, *args)

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self, limit=1024 * 1024):
        n = int(self.headers.get('Content-Length') or 0)
        if n > limit:
            raise ValueError('cuerpo demasiado grande')
        return self.rfile.read(n) if n else b''

    def jbody(self):
        raw = self.body()
        try:
            return json.loads(raw) if raw else {}
        except ValueError as e:
            raise BadRequest(f'JSON inválido: {e}') from e

    def send_file(self, f, mime, cache='no-cache'):
        st = f.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.headers.get('If-None-Match') == etag:
            self.send_response(304)
            self.send_header('ETag', etag)
            self.end_headers()
            return
        size, start, end = st.st_size, 0, st.st_size - 1
        rng = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range', '').strip())
        if rng and (rng[1] or rng[2]):
            if rng[1]:
                start = int(rng[1])
                end = min(int(rng[2]), size - 1) if rng[2] else size - 1
            else:
                start = max(size - int(rng[2]), 0)
            if start > end or start >= size:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.end_headers()
                return
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        else:
            self.send_response(200)
        n = end - start + 1
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(n))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('ETag', etag)
        self.send_header('Cache-Control', cache)
        self.end_headers()
        if self.command == 'HEAD':
            return
        with open(f, 'rb') as fh:
            fh.seek(start)
            left = n
            while left > 0:
                chunk = fh.read(min(65536, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def serve_static(self, path):
        rel = path.lstrip('/') or 'index.html'
        f = (WWW / rel).resolve()
        if not str(f).startswith(str(WWW.resolve()) + os.sep) or not f.is_file():
            return self.send_json({'error': 'no encontrado'}, 404)
        return self.send_file(f, MIME.get(f.suffix.lower(), 'application/octet-stream'))

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = u.path.rstrip('/')
        if not path.startswith('/api/'):
            return self.serve_static(u.path)
        try:
            if path == '/api/state':
                index = load_index()
                with db() as con:
                    st = planmod.state(con, index, now())
                    for p in PLUGINS:
                        if hasattr(p, 'on_state'):
                            p.on_state(con, st, now())
                if st['bank']['ahead'] < AHEAD_MIN:
                    kick_generator()
                st['generating'] = GENERATOR['proc'] is not None and GENERATOR['proc'].poll() is None
                return self.send_json(st)
            if path == '/api/attempts':
                sql, args = 'SELECT * FROM attempts', []
                if q.get('kind'):
                    sql += ' WHERE kind=?'
                    args.append(q['kind'])
                sql += ' ORDER BY ts DESC LIMIT ?'
                args.append(min(int(q.get('limit', 200)), 1000))
                with db() as con:
                    out = rows(con, sql, *args)
                for a in out:
                    a['detail'] = json.loads(a['detail'] or '{}')
                return self.send_json(out)
            m = re.fullmatch(r'/api/rec/([0-9a-f]{16})', path)
            if m:
                with db() as con:
                    r = con.execute('SELECT id,kind,ref,idx,status,transcript,result FROM recordings WHERE id=?',
                                    (m[1],)).fetchone()
                if not r:
                    return self.send_json({'error': 'no existe'}, 404)
                r = dict(r)
                r['result'] = json.loads(r['result']) if r['result'] else None
                if r['status'] in ('queued', 'running'):
                    kick_transcriber()
                return self.send_json(r)
            m = re.fullmatch(r'/api/rec/([0-9a-f]{16})/audio', path)
            if m:
                with db() as con:
                    r = con.execute('SELECT path,mime FROM recordings WHERE id=?', (m[1],)).fetchone()
                if not r:
                    return self.send_json({'error': 'no existe'}, 404)
                return self.send_file(Path(r['path']), r['mime'] or 'application/octet-stream', 'private, max-age=86400')
            m = re.fullmatch(r'/api/tts/([0-9a-z][0-9a-z-]{5,40})', path)
            if m:
                f = TTS_DIR / f'{m[1]}.mp3'
                if not f.exists():
                    return self.send_json({'error': 'no existe'}, 404)
                return self.send_file(f, 'audio/mpeg', 'private, max-age=604800')
            m = re.fullmatch(r'/api/jobs/([0-9a-f]{12})', path)
            if m:
                with db() as con:
                    j = con.execute('SELECT * FROM jobs WHERE id=?', (m[1],)).fetchone()
                    if not j:
                        return self.send_json({'error': 'no existe'}, 404)
                    j = dict(j)
                    j['input'] = json.loads(j['input'])
                    j['result'] = json.loads(j['result']) if j['result'] else None
                    r = con.execute('SELECT status, transcript FROM recordings WHERE id=?', (j['input'].get('rec'),)).fetchone()
                    j['rec'] = dict(r) if r else None
                return self.send_json(j)
            if path == '/api/jobs':
                with db() as con:
                    out = rows(con, 'SELECT id,ts,kind,ref,status,finished,error FROM jobs ORDER BY ts DESC LIMIT ?',
                               min(int(q.get('limit', 50)), 500))
                return self.send_json(out)
            if path == '/api/srs/due':
                n = min(int(q.get('n', 30)), 200)
                with db() as con:
                    out, total = planmod.srs_today(con, now(), n)
                for c in out:
                    c['payload'] = json.loads(c['payload'] or '{}')
                return self.send_json({'due': total, 'cards': out})
            if path == '/api/health':
                return self.send_json({'ok': True, 'now': now().isoformat()})
            for p in PLUGINS:
                if hasattr(p, 'get') and p.get(self, path, q):
                    return None
            return self.send_json({'error': 'no encontrado'}, 404)
        except Exception as e:  # noqa: BLE001
            return self.send_json({'error': f'{type(e).__name__}: {e}'}, 500)

    do_HEAD = do_GET

    def do_POST(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = u.path.rstrip('/')
        try:
            if path == '/api/attempts':
                a = self.jbody()
                if a.get('kind') not in ('listen', 'shadow', 'diag'):
                    return self.send_json({'error': 'tipo no válido'}, 400)
                index = load_index()
                with db() as con:
                    if a['kind'] == 'diag':
                        dg = load_data('diag', a.get('ref'))
                        if not dg:
                            return self.send_json({'error': 'prueba desconocida'}, 400)
                        a['detail'] = {**planmod.diag_score(dg, a.get('answers') or {}), 'job': a.get('job'),
                                       'answers': a.get('answers')}
                        # grabar otra vez la presentación sustituye a la prueba de hoy, no suma otra
                        con.execute("DELETE FROM attempts WHERE kind='diag' AND ref=? AND day=?", (a['ref'], today()))
                    aid = save_attempt(con, a)
                    if a.get('srs'):
                        srs_add(con, a['srs'], f"{a['kind']}:{a.get('ref')}")
                    if a['kind'] == 'listen' and a.get('mode', 'main') == 'main':
                        planmod.adjust_level(con, index)
                    out = {'id': aid}
                    if a['kind'] == 'diag':
                        out['detail'] = a['detail']
                return self.send_json(out)
            if path == '/api/warm':
                # al abrir Habla: el reconocedor tarda ~10 s en cargar; así está listo para la primera frase
                kick_transcriber()
                return self.send_json({'ok': True})
            if path == '/api/rec/upload':
                data = self.body(limit=MAX_UPLOAD)
                if len(data) < 500:
                    return self.send_json({'error': 'audio vacío'}, 400)
                kind = q.get('kind')
                if kind not in ('shadow', 'speak', 'diag', *UPLOAD_KINDS):
                    return self.send_json({'error': 'tipo no válido'}, 400)
                mime = (self.headers.get('Content-Type') or 'audio/mp4').split(';')[0]
                ext = {'audio/mp4': 'm4a', 'audio/webm': 'webm', 'audio/ogg': 'ogg', 'audio/wav': 'wav',
                       'audio/mpeg': 'mp3', 'audio/aac': 'aac'}.get(mime, 'bin')
                ref = re.sub(r'[^a-z0-9-]', '', q.get('ref', ''))[:60]
                idx = int(q.get('idx', 0))
                target = None
                if kind == 'shadow':
                    ep = load_data('episodes', ref)
                    if not ep or not 0 <= idx < len(ep['lines']):
                        return self.send_json({'error': 'frase desconocida'}, 400)
                    target = ep['lines'][idx]['no']
                elif kind in UPLOAD_KINDS:
                    try:
                        target = UPLOAD_KINDS[kind](q.get('ref', ''), idx)
                    except ValueError as e:
                        return self.send_json({'error': str(e)}, 400)
                rid = uuid.uuid4().hex[:16]
                d = REC / today()
                d.mkdir(exist_ok=True)
                f = d / f'{kind}-{ref}-{idx}-{rid}.{ext}'
                f.write_bytes(data)
                with db() as con:
                    con.execute('INSERT INTO recordings(id,ts,session,kind,ref,idx,target,path,mime,status)'
                                ' VALUES(?,?,?,?,?,?,?,?,?,?)',
                                (rid, now().isoformat(), q.get('session', '')[:40], kind, ref, idx, target, str(f),
                                 mime, 'queued'))
                kick_transcriber()
                return self.send_json({'id': rid})
            if path == '/api/speak':
                a = self.jbody()
                kind = a.get('kind', 'speak')
                ref = re.sub(r'[^a-z0-9-]', '', a.get('ref', ''))
                if kind == 'speak':
                    ep = load_data('episodes', ref)
                    if not ep:
                        return self.send_json({'error': 'episodio desconocido'}, 400)
                    sp = ep['speak']
                    inp = {'kind': 'speak', 'rec': a.get('rec'), 'q_no': sp['q_no'], 'q_es': sp['q_es'],
                           'model_no': sp['model_no'], 'model_es': sp['model_es'], 'focus': ep.get('focus'),
                           'level': ep.get('level')}
                else:
                    dg = load_data('diag', ref)
                    if not dg:
                        return self.send_json({'error': 'prueba desconocida'}, 400)
                    inp = {'kind': 'diag', 'rec': a.get('rec'), 'q_no': dg['speaking']['q_no'],
                           'q_es': dg['speaking']['q_es'], 'level': 'A1'}
                with db() as con:
                    if not con.execute('SELECT 1 FROM recordings WHERE id=?', (a.get('rec'),)).fetchone():
                        return self.send_json({'error': 'grabación desconocida'}, 400)
                kick_transcriber()
                return self.send_json({'job': new_job(kind, ref, inp)})
            m = re.fullmatch(r'/api/jobs/([0-9a-f]{12})/retry', path)
            if m:
                with db() as con:
                    con.execute("UPDATE jobs SET status='queued', error=NULL WHERE id=? AND status='error'", (m[1],))
                JOB_EVENT.set()
                return self.send_json({'ok': True})
            if path == '/api/srs/review':
                a = self.jbody()
                g = int(a.get('grade', 2))
                if g not in (0, 1, 2, 3):
                    raise BadRequest('grade 0-3')
                with db() as con:
                    r = srs_review(con, a.get('card'), g)
                    if r:
                        save_attempt(con, {'kind': 'srs', 'ref': a.get('card'), 'score': 1 if g >= 2 else 0, 'max': 1})
                return self.send_json(r or {'error': 'no existe'}, 200 if r else 404)
            if path == '/api/srs/add':
                a = self.jbody()
                with db() as con:
                    n = srs_add(con, a.get('cards', []), a.get('source', 'manual'))
                return self.send_json({'added': n})
            for p in PLUGINS:
                if hasattr(p, 'post') and p.post(self, path, q):
                    return None
            return self.send_json({'error': 'no encontrado'}, 404)
        except (BadRequest, ValueError, KeyError) as e:
            return self.send_json({'error': f'{type(e).__name__}: {e}'}, 400)
        except Exception as e:  # noqa: BLE001
            return self.send_json({'error': f'{type(e).__name__}: {e}'}, 500)


BACKUPS = DB_PATH.parent / 'backups'   # junto a la BD (la copia de pruebas no se mezcla con las reales)


def backup_loop():
    """Copia consistente de la BD al arrancar y cada 6 h; guarda las 28 últimas. restic (04:00) recoge state/."""
    BACKUPS.mkdir(exist_ok=True)
    while True:
        try:
            dst = BACKUPS / f"snakk-{now():%Y%m%d-%H%M}.sqlite"
            out = sqlite3.connect(dst)
            with db() as src:
                src.backup(out)
            out.execute('PRAGMA journal_mode=DELETE')
            out.close()
            for old in sorted(BACKUPS.glob('snakk-*.sqlite'))[:-28]:
                old.unlink()
        except Exception as e:  # noqa: BLE001
            print(f'backup: {e}', flush=True)
        time.sleep(6 * 3600)


def recover():
    """Tras un reinicio: lo que se quedó a medias vuelve a la cola."""
    with db() as con:
        con.execute("UPDATE jobs SET status='queued' WHERE status IN ('running','waiting')")
        con.execute("UPDATE recordings SET status='queued' WHERE status='running'")
        pend = con.execute("SELECT 1 FROM recordings WHERE status='queued' LIMIT 1").fetchone()
    if pend:
        kick_transcriber()
    JOB_EVENT.set()


def setup_plugins():
    ctx = types.SimpleNamespace(db=db, now=now, today=today, load_index=load_index, load_data=load_data, rows=rows,
                                new_job=new_job, say=say, save_attempt=save_attempt, when=when, srs_add=srs_add,
                                kick_transcriber=kick_transcriber, TTS_DIR=TTS_DIR, DB_PATH=DB_PATH, WWW=WWW)
    for p in PLUGINS:
        if hasattr(p, 'setup'):
            p.setup(ctx)


if __name__ == '__main__':
    setup_plugins()
    recover()
    threading.Thread(target=job_worker, daemon=True).start()
    threading.Thread(target=recording_watch, daemon=True).start()
    threading.Thread(target=backup_loop, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    srv.daemon_threads = True
    print(f'snakk en http://{HOST}:{PORT}', flush=True)
    srv.serve_forever()
