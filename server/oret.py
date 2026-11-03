"""Øret: el oído para el noruego de verdad. Trozos de 1,5-8 s de gente real hablando (NB Samtale) con un hueco en lo que no se
oye bien: las palabras pequeñas que en la frase se funden.

Quien lee bien no descodifica porque unas pocas palabras se deshacen al hablar; ninguna estrategia rescata un flujo que no se
sabe trocear. En el estudio, el dictado parcial de formas débiles fue lo que más correlacionó con la escucha. Los personajes
de la serie (Piper, despacio y sin titubeos) no entrenan esto.

Empieza por lo más fácil (`rank`), y lo fallado vuelve a los 3 días, hasta 3 veces.
"""
import json
import random
import re
from pathlib import Path

import norsk
import plan

ROOT = Path(__file__).resolve().parent.parent
CLIPS = ROOT / 'content' / 'ekte' / 'clips.jsonl'
SEALED = ROOT / 'content' / 'medida' / 'sealed-clips.txt'   # los que entran en la medida: si los ha practicado, ya no miden
AUDIO = ROOT / 'www-ekte'
SCHEMA = """
CREATE TABLE IF NOT EXISTS oret(
  clip TEXT PRIMARY KEY, tries INTEGER DEFAULT 0, ok INTEGER DEFAULT 0, due TEXT, last TEXT);
"""
PER_DAY = 5
RETRY_DAYS = 3
MAX_TRIES = 3
# Sale cuando Contesta llega a la pauta (dos conversaciones limpias por peldaño desde el sí/no). El 5-nov acertó tres de cinco a la
# segunda: gente de verdad a velocidad real va por encima de alguien que aún no dice una frase entera.
DESDE = 'frame'
# palabras que en la frase se deshacen, con las que se confunden al oído; de más a menos útil
SETS = [['det', 'de', 'der', 'den'], ['er', 'har', 'var'], ['jeg', 'vi', 'du', 'han', 'hun'], ['ikke', 'jo', 'nå', 'så'],
        ['på', 'til', 'i', 'av', 'med', 'for'], ['kan', 'skal', 'må', 'vil'], ['en', 'et', 'ei'], ['meg', 'deg', 'seg', 'oss'],
        ['hva', 'hvor', 'hvem', 'når'], ['som', 'men', 'at']]
MAX_GAPS = 2
ctx = None
_clips = None


def setup(c):
    global ctx
    ctx = c


def clips():
    global _clips
    if _clips is None:
        sealed = set(SEALED.read_text().split()) if SEALED.exists() else set()
        _clips = [json.loads(x) for x in CLIPS.read_text().splitlines() if x.strip()] if CLIPS.exists() else []
        _clips = [c for c in _clips if c['id'] not in sealed]
        _clips.sort(key=lambda c: c['rank'])
    return _clips


def gaps(clip):
    """Dónde va el hueco y con qué opciones. Determinista por clip: una vuelta a los 3 días es el mismo ejercicio."""
    rng = random.Random(clip['id'])
    text = clip.get('bokmal') or clip['transcript']
    tokens = [(m.start(), m.group()) for m in re.finditer(r"[^\W\d_]+(?:[-'][^\W\d_]+)*", text)]
    doubt = set(clip.get('asr_doubt') or [])   # palabras que el reconocedor no confirma: no se puede preguntar por ellas
    cands = []
    for i, (pos, w) in enumerate(tokens):
        if i in doubt:
            continue
        for prio, group in enumerate(SETS):
            if w.lower() in group:
                cands.append((prio, i, pos, w, group))
                break
    # no el primero de la frase si hay otro: la primera palabra se oye mejor y dice menos
    cands.sort(key=lambda c: (c[1] == 0, c[0], c[1]))
    chosen, used = [], set()
    for _, i, pos, w, group in cands:
        if len(chosen) == MAX_GAPS:
            break
        if used & {i - 1, i, i + 1}:   # dos huecos seguidos no se pueden pensar
            continue
        used.add(i)
        wrong = rng.sample([x for x in group if x != w.lower()], k=min(2, len(group) - 1))
        opts = [w.lower(), *wrong]
        rng.shuffle(opts)
        chosen.append({'pos': pos, 'len': len(w), 'word': w, 'options': opts})
    chosen.sort(key=lambda g: g['pos'])
    return chosen, text


def public(clip):
    gs, text = gaps(clip)
    parts, last = [], 0
    for k, g in enumerate(gs):
        parts.append(text[last:g['pos']])
        parts.append({'gap': k})
        last = g['pos'] + g['len']
    parts.append(text[last:])
    return {'id': clip['id'], 'parts': parts, 'gaps': [{'word': g['word'], 'options': g['options']} for g in gs],
            'es': clip.get('es') or '', 'audio': f"api/ekte/{clip['id']}.mp3", 'secs': clip['duration'], 'text': text}


def usable(clip):
    return bool(gaps(clip)[0])


def due_today(con, day):
    done = {r['clip']: dict(r) for r in con.execute('SELECT * FROM oret')}
    again = [c for c in clips() if c['id'] in done and done[c['id']]['due'] and done[c['id']]['due'] <= day
             and not done[c['id']]['ok'] and done[c['id']]['tries'] < MAX_TRIES]
    fresh = [c for c in clips() if c['id'] not in done and usable(c)]
    seen_today = done_today(con, day)
    return (again + fresh)[:max(0, PER_DAY - seen_today)]


def done_today(con, day):
    return con.execute("SELECT COUNT(*) FROM attempts WHERE kind='oret' AND mode='main' AND day=?", (day,)).fetchone()[0]


def get(h, path, q):
    m = re.fullmatch(r'/api/ekte/([0-9a-zA-Z_-]+)\.mp3', path)
    if m:
        f = AUDIO / f'{m[1]}.mp3'
        if f.exists():
            h.send_file(f, 'audio/mpeg', 'private, max-age=2592000')
        else:
            h.send_json({'error': 'no existe'}, 404)
        return True
    if path != '/api/oret':
        return False
    with ctx.db() as con:
        day = ctx.today()
        h.send_json({'items': [public(c) for c in due_today(con, day)], 'done': done_today(con, day)})
    return True


def post(h, path, q):
    m = re.fullmatch(r'/api/oret/([0-9a-zA-Z_-]+)/done', path)
    if not m:
        return False
    if not any(c['id'] == m[1] for c in clips()):
        h.send_json({'error': 'desconocido'}, 404)
        return True
    a = h.jbody()
    score, n = int(a.get('score') or 0), int(a.get('max') or 0)
    with ctx.db() as con:
        h.send_json(grade(con, m[1], score, n, a.get('plays') or 1, a.get('chose') or [], a.get('at')))
    return True


def grade(con, clip, score, n, plays, chose, at=None):
    today = plan.logical_date(ctx.when(at)) if at else plan.dt.date.fromisoformat(ctx.today())
    ok = bool(n) and score == n
    r = con.execute('SELECT tries FROM oret WHERE clip=?', (clip,)).fetchone()
    tries = (r['tries'] if r else 0) + 1
    due = None if ok else (today + plan.dt.timedelta(days=RETRY_DAYS)).isoformat()
    con.execute('INSERT OR REPLACE INTO oret(clip,tries,ok,due,last) VALUES(?,?,?,?,?)', (clip, tries, ok, due, ctx.now().isoformat()))
    ctx.save_attempt(con, {'kind': 'oret', 'mode': 'main', 'ref': clip, 'score': score, 'max': n, 'detail': {'plays': plays, 'chose': chose}, 'at': at})
    return {'ok': ok, 'due': due}


def on_state(con, st, now):
    day = st['date']
    items = st['today']['items']
    if not st['today']['ep'] or any(it['k'] == 'medida' and not it.get('done') for it in items):
        return
    import dialog   # el peldaño de Contesta
    if dialog.current_rung(con) < dialog.RUNGS.index(DESDE):
        return
    left, did = due_today(con, day), done_today(con, day)
    if not left and not did:
        return
    # después de Escucha: hay algo que afinar antes de hablar
    at = next((i + 1 for i, it in enumerate(items) if it['k'] == 'listen'), len(items))
    items.insert(at, {'k': 'oret', 'title': 'Øret', 'sub': f"{len(left)} voces de verdad" if left else f"{did} voces", 'min': 2,
                      'done': not left, 'href': 'oret', 'optional': True})
