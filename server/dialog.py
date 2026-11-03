"""Contesta: notas de voz con Siri, Ingrid y Lars. Es el centro del día.

Un personaje te deja una nota con un objetivo real («pide un café», «entérate del precio»). Contestas de oído y en voz
alta; el servidor te transcribe tal cual; el personaje sigue la conversación usando bien lo que intentaste decir.

Por qué así (del estudio de diseño):
- Diálogo con objetivo g = 1,04 frente a charla reactiva 0,43: siempre hay algo que conseguir.
- Pista y reintento antes del modelo (Lyster & Saito): al primer fallo que impide entenderte, pista; al segundo, modelo.
- Escalera (sí/no → esto o aquello → una palabra → marco → libre): un A1 aún no puede conversar, pero sí contestar; el
  eco (repetir la pregunta) baja un peldaño en vez de contar. Así no hay forma de quedarse sin contestar.
- Asíncrono a propósito: la voz en tiempo real corta a quien se para a pensar, y una nota de voz corre en la CPU del servidor.
- Antes de hablar, sus frases (6-nov): la respuesta a la primera pregunta y una por objetivo, oídas y dichas, y luego de memoria
  desde el español. Se entiende un A1 sin haber dicho nunca esas frases, y ante «Vil du ha kaffe eller te?» no salía nada.
- Durante la conversación, esas frases a mano: veladas las que le salieron de memoria, a la vista las que no, y recogidas
  tras dos conversaciones sin ayuda. «No sé» da una respuesta posible sin tener que fallar antes.

Cada cosa que quiso decir y no le salió se guarda en `intents`: de ahí salen Hei igjen y «ayer quisiste decir…» del Tur.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import zlib
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config   # noqa: E402 — carga el .env
import claude   # noqa: E402
import lex      # noqa: E402
import medida   # noqa: E402
import norsk    # noqa: E402
import perfil   # noqa: E402
import plan     # noqa: E402
import tts      # noqa: E402
import world    # noqa: E402

SCHEMA = """
CREATE TABLE IF NOT EXISTS dialogs(
  id TEXT PRIMARY KEY, day TEXT, ep TEXT, who TEXT, rung INTEGER, status TEXT, created TEXT, finished TEXT, result TEXT);
CREATE INDEX IF NOT EXISTS dialogs_day ON dialogs(day);
CREATE TABLE IF NOT EXISTS dialog_turns(
  id INTEGER PRIMARY KEY, dialog TEXT, role TEXT, no TEXT, es TEXT, audio TEXT, rec TEXT, transcript TEXT, meta TEXT, ts TEXT);
CREATE INDEX IF NOT EXISTS dialog_turns_d ON dialog_turns(dialog, id);
"""
SCENES = Path((os.environ.get('SNAKK_DB') or config.DB)).parent / 'escenas'   # junto a la BD: las pruebas no pisan las de verdad
RUNGS = ['yesno', 'either', 'word', 'frame', 'free']
START_RUNG = 0              # con «¿esto o aquello?» no supo por dónde empezar (5-nov): se empieza por sí/no
UP_AFTER = 2                # conversaciones seguidas sin tropiezos para subir un peldaño
DECK_HIDE_AFTER = 2         # conversaciones seguidas sin ayuda para que sus frases dejen de estar a la vista
PREP_PASS = 0.8             # palabras bien dichas para contar una frase como suya (como Hei igjen)
MAX_EXCHANGES = 4           # tope de idas y vueltas: 15 s por turno, y esto cabe en los 15 minutos del día
MAX_REDO = 2
ANSWER_WORDS = {'jeg', 'ja', 'nei', 'jo', 'takk', 'meg', 'min', 'mitt', 'mi', 'mine'}   # quien pregunta dice «du»; quien contesta, esto
SCENE_RETRY = dt.timedelta(minutes=15)   # una escena que acaba de fallar no se reintenta sola
MODEL = os.environ.get('SNAKK_DIALOG_MODEL', 'opus')
SPEED = 1.1                 # A1: un poco más despacio que la frase leída a ritmo normal
WHO = ['ingrid', 'siri', 'lars', 'andre_m', 'andre_f']
NAMES = {'ingrid': 'Ingrid', 'siri': 'Siri', 'lars': 'Lars', 'andre_m': 'Ola', 'andre_f': 'Kari'}
TAGS = ['word_order', 'verb', 'gender_article', 'definite_form', 'adjective', 'preposition', 'word_choice',
        'missing_word', 'pronunciation', 'spanish_word', 'other']
ctx = None


def setup(c):
    global ctx
    ctx = c


# ---------------------------------------------------------------- escenas (Claude las escribe por adelantado)
LINE = {'type': 'object', 'properties': {'no': {'type': 'string'}, 'es': {'type': 'string'}}, 'required': ['no', 'es']}
ANSWER = {'answer_no': {'type': 'string', 'description': 'what HE could answer to it: the simplest natural reply, at most 6 words, from the episode; true to him if it is about his life'},
          'answer_es': {'type': 'string', 'description': 'exactly what answer_no says, in Spanish'}}
OPENER = {'type': 'object', 'properties': {**LINE['properties'], **ANSWER}, 'required': ['no', 'es', *ANSWER]}
EXAMPLE_ES = {'type': 'string', 'description': 'exactly what example_no says, in Spanish'}
SCENE = {'type': 'object', 'properties': {
    'who': {'type': 'string', 'enum': WHO},
    'place_es': {'type': 'string', 'description': 'where this happens, 1-3 words in Spanish'},
    'goals': {'type': 'array', 'minItems': 1, 'maxItems': 2, 'items': {'type': 'object', 'properties': {
        'id': {'type': 'string', 'enum': ['g1', 'g2']},
        'es': {'type': 'string', 'description': 'an outcome he has to get, in Spanish, at most 4 words, imperative («Pide un café», «Entérate del precio»)'},
        'example_no': {'type': 'string', 'description': 'one way a beginner could achieve it: a short sentence from the episode'},
        'example_es': EXAMPLE_ES},
        'required': ['id', 'es', 'example_no', 'example_es']}},
    'facts': {'type': 'string', 'description': 'in English: what the character knows and will tell him when asked (prices, times, places). Concrete.'},
    'openers': {'type': 'object', 'description': 'The same first question at five levels of help; each one greets him first and is short. It must be answerable by a beginner.', 'properties': {
        'free': {**OPENER, 'description': 'open question'},
        'frame': {**OPENER, 'description': 'open question; the answer can start with the frame'},
        'word': {**OPENER, 'description': 'a question that can be answered with one single word'},
        'either': {**OPENER, 'description': 'this-or-that question: «Vil du ha kaffe eller te?»'},
        'yesno': {**OPENER, 'description': 'yes/no question: «Vil du ha en kaffe?»'}},
        'required': ['free', 'frame', 'word', 'either', 'yesno']},
    'frame_no': {'type': 'string', 'description': 'the frame for the «frame» level: «Jeg vil ha …»'},
    'closing': {**LINE, 'description': 'a warm short goodbye line'}},
    'required': ['who', 'place_es', 'goals', 'facts', 'openers', 'frame_no', 'closing']}

SCENE_SYSTEM = """You write short voice-note role plays for one Spanish-speaking adult beginner of Norwegian (A1). Each one
is built on the episode he has just heard: same situation and same sentence patterns, but now HE is the one who has to
get something done, talking to a character of the series. Characters know him from his profile (given with the episode):
they speak to him directly, and by name when natural.
Natural spoken Bokmål of Oslo, very frequent words, the words and frames of the episode. Lines are read by a speech
synthesiser: numbers as words, no abbreviations, each line at most 12 words. Spanish (Spain). Return only the JSON.
""" + perfil.trato()


def scene_path(ep_id):
    return SCENES / f'{ep_id}.json'


def load_scene(ep_id):
    p = scene_path(ep_id)
    return json.loads(p.read_text()) if p.exists() else None


def render_scene(ep_id, scene):
    """Voz de cada línea fija de la escena, por adelantado: la primera nota y las pistas tienen que ser instantáneas."""
    d = SCENES / ep_id
    who = scene['who']
    for k, line in list(scene['openers'].items()) + [('closing', scene['closing'])]:
        f = d / f'{k}.mp3'
        if not f.exists():
            tts.to_mp3(tts.synth(line['no'], who, SPEED), f)
        line['audio'] = f'api/escena/{ep_id}/{k}.mp3'
    # lo que dirá él, con la voz de «así» (la del tutor): la misma que le corrige en la conversación
    mine = [(f'ans-{k}', line, 'answer_no', 'answer_audio') for k, line in scene['openers'].items()]
    mine += [(g['id'], g, 'example_no', 'audio') for g in scene['goals']]
    for name, obj, text, key in mine:
        if obj.get(text):
            f = d / f'{name}.mp3'
            if not f.exists():
                tts.to_mp3(tts.synth(obj[text], 'tutor', SPEED), f)
            obj[key] = f'api/escena/{ep_id}/{name}.mp3'


def scene_lines(scene):
    return ([line['no'] for line in scene['openers'].values()] + [scene['closing']['no']] + [g['example_no'] for g in scene['goals']]
            + [line['answer_no'] for line in scene['openers'].values() if line.get('answer_no')])


def has_aids(scene):
    return all(o.get('answer_no') for o in scene['openers'].values()) and all(g.get('example_es') for g in scene['goals'])


def scene_problems(scene):
    """Lo que un programa puede comprobar sin fiarse de Claude: líneas cortas y palabras que existen en la Ordbank."""
    out = []
    names = {norsk.norm(n) for n in norsk.SERIE} | perfil.palabras()
    for line in scene_lines(scene):
        ws = norsk.words(line)
        if len(ws) > 12:
            out.append(f'too long (max 12 words): «{line}»')
        if lex.available():
            out += [f'not a Norwegian word: «{w}» in «{line}»' for w in ws if norsk.norm(w) not in names and not lex.known(w)]
    # lo sellado no sale nunca en una lección: si no, la medida (server/medida.py) mediría el currículo
    out += [f'this sentence is not allowed, say it another way: «{x}»' for x in medida.sellada_en(scene_lines(scene))[0]]
    return out


def episode_prompt(ep_id):
    pub = ROOT / 'www' / 'data' / 'episodes' / f'{ep_id}.json'   # el publicado; sin build, el de content/
    ep = json.loads((pub if pub.exists() else ROOT / 'content' / 'episodes' / f'{ep_id}.json').read_text())
    bible = (ROOT / 'content' / 'serie.md').read_text()
    return f"""# Series bible
{bible}

# The learner: who «he» is (his profile)
{perfil.texto()}

# The episode he has just heard ({ep['title_no']} — {ep['title_es']}), level {ep.get('level') or ep.get('meta', {}).get('level')}
Pattern: {ep.get('focus') or ep.get('focus_es')}
{chr(10).join(f"{l['who']}: {l['no']}" for l in ep['lines'])}"""


AIDS = {'type': 'object', 'properties': {
    'answers': {'type': 'object', 'properties': {k: {'type': 'object', 'properties': ANSWER, 'required': list(ANSWER)} for k in RUNGS},
                'required': RUNGS},
    'examples_es': {'type': 'array', 'items': EXAMPLE_ES, 'description': 'one per goal, in the same order'}},
    'required': ['answers', 'examples_es']}


def add_aids(ep_id):
    """Las escenas de antes del 6-nov no traen sus frases: la respuesta a cada primera pregunta y el español de los ejemplos."""
    scene = load_scene(ep_id)
    if not scene or has_aids(scene):
        return scene
    prompt = f"""{episode_prompt(ep_id)}

# The role play, already written
Opening question at each level: {json.dumps({k: o['no'] for k, o in scene['openers'].items()}, ensure_ascii=False)}
His goals, with the sentence he can use: {json.dumps([[g['es'], g['example_no']] for g in scene['goals']], ensure_ascii=False)}

For each opening question, write what HE could answer: the simplest natural reply, from the episode. Then the Spanish of
each goal's sentence."""
    for _ in range(2):
        res = claude.ask(prompt, SCENE_SYSTEM, AIDS)
        new = {**scene, 'openers': {k: {**o, **res['answers'][k]} for k, o in scene['openers'].items()},
               'goals': [{**g, 'example_es': (res['examples_es'][i:i + 1] or [''])[0]} for i, g in enumerate(scene['goals'])]}
        bad = [x for x in scene_problems(new) if x not in scene.get('problems', [])]
        if not bad:
            break
        prompt += '\n\nA first draft was rejected, avoid this:\n' + '\n'.join(bad)
    if medida.sellada_en(scene_lines(new))[0] or not has_aids(new):
        raise ValueError('sin frases válidas para esta escena')
    new['problems'] = scene_problems(new)
    render_scene(ep_id, new)
    SCENES.mkdir(parents=True, exist_ok=True)
    scene_path(ep_id).write_text(json.dumps(new, ensure_ascii=False, indent=1) + '\n')
    return new


def write_scene(ep_id):
    prompt = f"""{episode_prompt(ep_id)}

Write the role play. Pick the character from the episode who fits best. One or two goals he can reach in two or three
short turns, using this pattern. Each goal is ONE thing. Real outcomes (he finds something out or gets something), never
«practice X»."""
    scene = claude.ask(prompt, SCENE_SYSTEM, SCENE)
    bad = scene_problems(scene)
    if bad:
        scene = claude.ask(f"{prompt}\n\nA first draft was rejected, avoid this:\n" + '\n'.join(bad), SCENE_SYSTEM, SCENE)
    if medida.sellada_en(scene_lines(scene))[0]:   # se reintenta otro día: esa frase no debe quedar escrita en ningún sitio
        raise ValueError('la escena sigue usando una frase sellada')
    for k in ('_model', '_secs', '_fallback'):
        scene.pop(k, None)
    scene['ep'] = ep_id
    scene['problems'] = scene_problems(scene)
    scene['goals'] = [{**g, 'id': f'g{i + 1}'} for i, g in enumerate(scene['goals'])]
    render_scene(ep_id, scene)
    SCENES.mkdir(parents=True, exist_ok=True)
    scene_path(ep_id).write_text(json.dumps(scene, ensure_ascii=False, indent=1) + '\n')
    return scene


# ---------------------------------------------------------------- un turno
TURN = {'type': 'object', 'properties': {
    'understood': {'type': 'boolean', 'description': 'would a patient native understand what he meant?'},
    'answered': {'type': 'boolean', 'description': 'he really reacted to your last line, however simply (one word counts), or he went for one of his goals (asking its question counts)'},
    'intended_es': {'type': 'string', 'description': 'what he wanted to say, in Spanish, as a short sentence'},
    'goals_done': {'type': 'array', 'items': {'type': 'string', 'enum': ['g1', 'g2']}, 'description': 'goals HE achieved with THIS message (he asked or got that thing). Answering your question about himself does not achieve a goal about you'},
    'feedback_kind': {'type': 'string', 'enum': ['none', 'hint', 'model']},
    'hint_es': {'type': 'string', 'description': 'if hint: at most 8 words in Spanish pointing at the problem WITHOUT giving the Norwegian answer'},
    'better_no': {'type': 'string', 'description': 'what he tried to say, in natural spoken Bokmål at his level, keeping his idea. Empty only if it was already right'},
    'better_es': {'type': 'string'},
    'why_es': {'type': 'string', 'description': 'at most 10 words in Spanish: the one thing that changed. Empty if nothing changed'},
    'tag': {'type': 'string', 'enum': TAGS},
    'reply_no': {'type': 'string', 'description': 'your next voice note, in character: at most 12 words. It naturally reuses the correct form of what he tried to say. One question or next step only. Empty if feedback_kind is hint'},
    'reply_es': {'type': 'string'},
    'remember_es': {'type': 'string', 'description': 'a new fact about his life worth remembering next time, in Spanish. Usually empty'},
    'finished': {'type': 'boolean', 'description': 'all goals are done and your reply closes the conversation warmly'},
    'suggest_no': {'type': 'string', 'description': 'what he could say next, at most 7 words, at his level: an answer to your reply or, if it leaves room, the sentence for his next open goal. True to him when it is about his life. He only sees it if he presses «No sé». Empty if finished or hint'},
    'suggest_es': {'type': 'string', 'description': 'exactly what suggest_no says, in Spanish'},
}, 'required': ['understood', 'answered', 'intended_es', 'goals_done', 'feedback_kind', 'hint_es', 'better_no', 'better_es',
                'why_es', 'tag', 'reply_no', 'reply_es', 'remember_es', 'finished', 'suggest_no', 'suggest_es']}

TURN_SYSTEM = """You are a character of a Norwegian course, in a voice-note conversation with the learner, a Spanish-speaking
adult beginner (A1) whose profile you are given. You stay in character and always talk to him in natural, slow, simple spoken Bokmål of Oslo. Only Norwegian in
reply_no, never Spanish or English. Everything addressed to him as a teacher (hint_es, why_es, better_es) is short Spanish
of Spain, without grammar jargon.

What you receive is the automatic VERBATIM transcription of his voice: it keeps hesitations and it mangles names, Spanish
ones above all{OIDOS}. A strange word may be a recognition error. Never correct spelling, he spoke.

Feedback, in this order:
- none: he got it across and it is fine for his level. better_no empty.
- hint: if you cannot understand what he means, he used a wrong word that blocks understanding, or he did not react to what
  you just asked (he repeats an earlier sentence, for instance), and this is his first try on this exchange. Tell him where
  the problem is («Te ha preguntado si quieres pan») without giving the Norwegian. No reply.
- model: he got it across with mistakes (give better_no and why_es, one thing only), or it is his second try. Then reply.
A small slip (article, ending) is never a hint: reply normally, reuse the right form yourself, and give it in better_no.

Your reply moves the conversation towards the next unmet goal. Reward what he managed by reacting to its content, like a
person would. Do not ask more than one thing. Tell him facts when he asks.
His goals are things HE has to do: never do them for him. If his goal is to find something out, do not tell it or ask him
the same thing before he asks you; leave him room («Og du?» or an easy question about something else). If he asks you one
of his goals instead of answering you, that is a real answer: answer him gladly, answered = true, no hint.
Keep to the ladder level you are given for your next question: yesno = can be answered with ja/nei; either = «X eller Y?»; word = one word is enough; frame = he can start
with the frame; free = open. When all goals are done, set finished and close warmly in one short line.
If he does not know what to say he can press «No sé» and see a sentence (you will be told which): saying it, even word for
word, is a real answer, so answered is true and it never gets a hint.
If it fits in naturally near the end, you may mention something real from today (below). Return only the JSON.
""".replace('{OIDOS}', f" ({', '.join(perfil.oidos())})" if perfil.oidos() else '') + perfil.trato()


def voice_of(rec_result):
    return (rec_result or {}).get('voice') or {}


def is_echo(transcript, question):
    """Ha repetido la pregunta en vez de contestarla. Contestar con sus palabras es lo mejor que puede hacer un A1 («Vil du ha
    en kaffe?» → «Jeg vil ha en kaffe»), así que ante la duda no es eco: equivocarse aquí le riñe por hacerlo bien, y al
    revés solo se gasta una vuelta de Claude. Lo que delata el eco es la persona y el orden («Er det fint?» / «Det er fint»)."""
    t = [norsk.norm(w) for w in norsk.words(transcript or '')]
    q = [norsk.norm(w) for w in norsk.words(question or '')]
    if len(q) < 2 or not t:
        return False
    if any(w in ANSWER_WORDS and w not in q for w in t):
        return False
    return SequenceMatcher(None, q, t, autojunk=False).find_longest_match(0, len(q), 0, len(t)).size / len(q) >= 0.7


# Sus primeras palabras útiles son las que le dan el mando (Where Are Your Keys): decirlas repite la nota, sin gastar turno.
CONTROLS = [(re.compile(r'(kan du )?(si det )?(en gang til|igjen)( takk)?'), 1),
            (re.compile(r'(kan du )?(snakke |si det )?(litt |mer )?sakt(e|ere)( takk)?'), 0.75),
            (re.compile(r'(hva|hæ|unnskyld|hva sa du|jeg (forstår|skjønner) ikke)( takk)?'), 0.85)]


def control_rate(transcript):
    said = ' '.join(norsk.norm(w) for w in norsk.words(transcript or ''))
    return next((rate for rx, rate in CONTROLS if rx.fullmatch(said)), None)


def speak_as(who, text, name):
    f = ctx.TTS_DIR / f'{name}.mp3'
    if not f.exists():
        tts.to_mp3(tts.synth(text, who, SPEED), f)
    return f'api/tts/{name}'


def add_turn(con, dialog, role, no=None, es=None, audio=None, rec=None, transcript=None, **meta):
    cur = con.execute('INSERT INTO dialog_turns(dialog,role,no,es,audio,rec,transcript,meta,ts) VALUES(?,?,?,?,?,?,?,?,?)',
                      (dialog, role, no, es, audio, rec, transcript, json.dumps(meta, ensure_ascii=False), ctx.now().isoformat()))
    return cur.lastrowid


def turns_of(con, dialog):
    out = ctx.rows(con, 'SELECT * FROM dialog_turns WHERE dialog=? ORDER BY id', dialog)
    for t in out:
        t['meta'] = json.loads(t['meta'] or '{}')
    return out


def save_intent(con, source, ref, said, es, no, why, tag, name):
    """Lo que quiso decir: si vuelve a aparecer, vuelve a ser de hoy."""
    if not no:
        return None
    n = ctx.now()
    # «Jeg heter Ana» y «jeg heter Ana.» son la misma frase: vuelve a ser de hoy, no otra más que repasar
    no = next((r['no'] for r in con.execute('SELECT no FROM intents') if same_text(r['no'], no)), no)
    audio = speak_as('tutor', no, name)
    con.execute("""INSERT INTO intents(ts,day,source,ref,said,es,no,why_es,tag,audio) VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(no) DO UPDATE SET ts=excluded.ts, day=excluded.day, said=excluded.said, es=excluded.es,
                   why_es=excluded.why_es, tag=excluded.tag, source=excluded.source, ref=excluded.ref""",
                (n.isoformat(), plan.logical_date(n).isoformat(), source, ref, said, es, no, why, tag, audio))
    iid = con.execute('SELECT id FROM intents WHERE no=?', (no,)).fetchone()[0]
    # si ya la repasaba, no espera a su fecha: como un fallo en Hei igjen, mañana y la cuenta vuelve a empezar
    tomorrow = (plan.logical_date(n) + dt.timedelta(days=1)).isoformat()
    con.execute("UPDATE igjen SET reps=0, ivl=1, lapses=lapses+1, due=MIN(due, ?), last_said=COALESCE(NULLIF(?, ''), last_said) WHERE intent=?",
                (tomorrow, said, iid))
    return iid


def memory(con):
    """Lo que los personajes saben de él por lo que ha contado, y lo último que quiso decir."""
    facts = [r['v'] for r in con.execute("SELECT v FROM kv WHERE k LIKE 'recuerda:%' ORDER BY k DESC LIMIT 12")]
    recent = [r['no'] for r in con.execute('SELECT no FROM intents ORDER BY ts DESC LIMIT 8')]
    return facts, recent


def known_lemmas(con):
    """Lemas de los episodios que ya ha oído: de ahí no debería salirse ningún personaje."""
    out = set()
    for ep_id in plan.listened(con):
        d = ctx.load_data('episodes', ep_id)
        if d:
            out |= {g['lemma'] for g in d['glossary']}
    return sorted(out)


def world_text():
    w = world.get()
    bits = []
    if w.get('oslo'):
        bits.append(f"In Oslo now: {w['oslo']['temp']} °C, {w['oslo']['no']}.")
    if w.get('partido'):
        d = w['partido']
        bits.append(f"Last match of {d.get('team') or 'his team'} (his football team): "
                    f"{d['home']} {d['home_goals']}-{d['away_goals']} {d['away']} ({d['date']}).")
    return ' '.join(bits) or '(nothing)'


def run_turn(job, inp):
    """Una nota de voz del alumno → lo que sigue en la conversación."""
    did, rec = inp['dialog'], inp['recording']
    transcript = (rec.get('transcript') or '').strip()
    with ctx.db() as con:
        d = dict(con.execute('SELECT * FROM dialogs WHERE id=?', (did,)).fetchone())
        r = con.execute('SELECT ts, result FROM recordings WHERE id=?', (inp['rec'],)).fetchone()
        rec_res = json.loads(r['result']) if r and r['result'] else {}
        inp['rec_ts'] = r['ts'] if r else None
        voice = voice_of(rec_res)
        turns = turns_of(con, did)
        # recover() vuelve a poner en cola lo que un reinicio dejó a medias: lo ya contestado no se repite
        mine = [t for t in turns if t['rec'] == inp['rec']]
        if any(t['role'] != 'me' or 'feedback' in t['meta'] for t in mine):
            return {'kind': mine[0]['meta'].get('kind') or 'reply'}
        turns = [t for t in turns if t['rec'] != inp['rec']]
        if not norsk.words(transcript) or voice.get('speech_s', 1) < 0.3:
            add_turn(con, did, 'note', kind='silent', rec=inp['rec'])
            return {'kind': 'silent'}
        rate = control_rate(transcript)
        if rate:
            add_turn(con, did, 'note', kind='control', rate=rate, said=transcript, rec=inp['rec'])
            return {'kind': 'control', 'rate': rate}
        scene = load_scene(d['ep'])
        last_them = next((t for t in reversed(turns) if t['role'] == 'them'), None)
        me = mine[0]['id'] if mine else add_turn(con, did, 'me', rec=inp['rec'], transcript=transcript, voice=voice,
                                                 peeked=inp.get('peeked') or [])
        if last_them and is_echo(transcript, last_them['no']):
            con.execute("UPDATE dialog_turns SET meta=json_set(meta, '$.feedback', 'echo') WHERE id=?", (me,))
            return echo_turn(con, d, scene, turns)
        prompt_parts = turn_prompt(con, d, scene, turns, transcript, voice)
    try:
        res = call_turn(prompt_parts)
        if medida.sellada_en([res.get('reply_no') or '', res.get('better_no') or ''])[0]:   # lo sellado no sale nunca: mediría lo que se ha enseñado
            res = call_turn(prompt_parts + '\n\nDo not use the sentence you were about to say: say it another way.')
    except Exception:
        with ctx.db() as con:   # sin respuesta no ha habido turno: no gasta uno de los cuatro
            con.execute('DELETE FROM dialog_turns WHERE id=?', (me,))
        raise
    with ctx.db() as con:
        return apply_turn(con, d, scene, turns_of(con, did), inp, transcript, res, job)


def echo_turn(con, d, scene, turns):
    """Repitió la pregunta: se lo decimos y baja un peldaño, sin gastar a Claude ni hacerle esperar."""
    rung = max(0, min((t['meta'].get('rung', d['rung']) for t in turns if t['role'] == 'them'), default=d['rung']) - 1)
    line = scene['openers'][RUNGS[rung]]
    add_turn(con, d['id'], 'note', kind='echo')
    add_turn(con, d['id'], 'them', no=line['no'], es=line['es'], audio=line['audio'], rung=rung, frame=None, suggest=opener_answer(line))
    return {'kind': 'echo', 'rung': rung}


def opener_answer(line):
    """Lo que puede contestar a una primera pregunta (las escenas de antes del 6-nov pueden no traerlo)."""
    return {'no': line['answer_no'], 'es': line.get('answer_es', ''), 'audio': line.get('answer_audio')} if line.get('answer_no') else None


def turn_prompt(con, d, scene, turns, transcript, voice):
    done = {g for t in turns for g in t['meta'].get('goals_done', [])}
    open_goals = [g for g in scene['goals'] if g['id'] not in done]
    history = []
    for t in turns:
        if t['role'] == 'them':
            history.append(f"{NAMES.get(d['who'], d['who'])}: {t['no']}")
        elif t['role'] == 'me':
            history.append(f"Learner: {t['transcript']}")
    tries = 0
    for t in reversed(turns):
        if t['role'] == 'them':
            break
        tries += t['meta'].get('kind') == 'hint'
    facts, recent = memory(con)
    known = known_lemmas(con)
    rung = next((t['meta'].get('rung') for t in reversed(turns) if t['role'] == 'them' and t['meta'].get('rung') is not None), d['rung'])
    shown = nose_shown(turns)
    goals = [{k: g[k] for k in ('id', 'es', 'example_no')} for g in scene['goals']]
    return f"""You are {NAMES.get(d['who'], d['who'])} ({d['who']}), in {scene['place_es']}.
The learner («Learner» below): {perfil.texto()}
What you know: {scene['facts']}
Goals he has to reach: {json.dumps(goals, ensure_ascii=False)}
Still open: {json.dumps([g['id'] for g in open_goals])}
Ladder level for your next question: {RUNGS[rung]}{f" (frame: {scene['frame_no']})" if RUNGS[rung] == 'frame' else ''}
Tries on this exchange so far: {tries}{' (so no more hints: use model)' if tries else ''}
{f"He pressed «No sé» and was shown: «{shown['no']}» ({shown['es']})" if shown else ''}

Words he has met: {', '.join(known) or '(few)'}
What he has told us about himself: {'; '.join(facts) or '(nothing yet)'}
Things he has recently tried to say, in good Norwegian: {'; '.join(recent) or '(nothing yet)'}
Real today: {world_text()}

Conversation so far:
{chr(10).join(history)}

His new voice note (verbatim ASR): «{transcript}»
Measured: {voice.get('speech_s')} s of voice, {voice.get('pauses')} pauses."""


def call_turn(prompt):
    try:
        return claude.call(prompt, TURN_SYSTEM, TURN, model=MODEL, effort='low', timeout=90)
    except Exception as e:  # noqa: BLE001
        time.sleep(1)
        res = claude.call(prompt, TURN_SYSTEM, TURN, model=claude.FALLBACK, effort='low', timeout=120)
        res['_fallback'] = f'{type(e).__name__}: {str(e)[:200]}'
        return res


def same_text(a, b):
    return [norsk.norm(w) for w in norsk.words(a)] == [norsk.norm(w) for w in norsk.words(b)]


def apply_turn(con, d, scene, turns, inp, transcript, res, job):
    did = d['id']
    tries = 0
    for t in reversed(turns):
        if t['role'] == 'them':
            break
        tries += t['meta'].get('kind') == 'hint'
    kind = res['feedback_kind']
    if kind == 'none' and not res['answered'] and res.get('hint_es') and not tries:   # no ha contestado a lo que le preguntan
        kind = 'hint'
    if kind == 'hint' and tries:   # una pista por vuelta: a la segunda, el modelo
        kind = 'model'
    if not res.get('reply_no') and kind != 'hint':
        kind = 'hint'
    done_before = {g for t in turns for g in t['meta'].get('goals_done', [])}
    goal_try = any(norsk.parecida(transcript, g['example_no']) for g in scene['goals'] if g['id'] not in done_before)
    if goal_try:   # fue a por su objetivo con su frase (la tiene a mano): eso es contestar
        res['answered'] = True
    if kind == 'hint' and (nose_shown(turns) or goal_try) and res.get('reply_no'):   # una pista sería reñirle por hacerlo bien
        kind = 'model'
    me = next(t for t in reversed(turns) if t['role'] == 'me')
    me['meta'].update(answered=res['answered'], understood=res['understood'], feedback=kind, secs=res.get('_secs'))
    con.execute('UPDATE dialog_turns SET meta=? WHERE id=?', (json.dumps(me['meta'], ensure_ascii=False), me['id']))
    if res['answered'] and not any(t['meta'].get('answered') for t in turns if t['id'] != me['id']):
        # el día queda hecho (plan.spoken), el día en que lo dijo: la nota de las 03:59 puede corregirse pasadas las 04:00
        ctx.save_attempt(con, {'kind': 'dialog', 'mode': 'main', 'ref': d['ep'], 'detail': {'dialog': did}, 'at': inp.get('rec_ts')})
    if kind == 'hint':
        add_turn(con, did, 'note', kind='hint', hint_es=res.get('hint_es') or 'Otra vez, con calma.', rec=inp['rec'])
        return {'kind': 'hint', 'answered': res['answered']}
    better = (res.get('better_no') or '').strip()
    if better and not same_text(better, transcript):
        iid = save_intent(con, 'dialog', d['ep'], transcript, res.get('better_es') or res.get('intended_es'), better,
                          res.get('why_es'), res.get('tag'), f"i{job['id']}")
        add_turn(con, did, 'note', no=better, es=res.get('better_es'), kind='better', why_es=res.get('why_es'),
                 audio=speak_as('tutor', better, f"i{job['id']}"), rec=inp['rec'], intent=iid)
    if res.get('remember_es'):
        plan.kv_set(con, f"recuerda:{ctx.now().isoformat()}", res['remember_es'])
    done_now = [g for g in res.get('goals_done', []) if g not in done_before]
    done_all = done_before | set(done_now)
    exchanges = sum(t['role'] == 'me' for t in turns)
    finished = res.get('finished') or done_all >= {g['id'] for g in scene['goals']} or exchanges >= MAX_EXCHANGES
    rung = next((t['meta'].get('rung') for t in reversed(turns) if t['role'] == 'them' and t['meta'].get('rung') is not None), d['rung'])
    reply = res['reply_no'] if res.get('finished') or not finished else scene['closing']['no']
    reply_es = res['reply_es'] if res.get('finished') or not finished else scene['closing']['es']
    audio = speak_as(d['who'], reply, f"t{job['id']}")
    unknown = [w for w in norsk.words(reply) if lex.available() and not lex.known(w)]
    suggest = {'no': res['suggest_no'].strip(), 'es': res.get('suggest_es') or ''} if not finished and (res.get('suggest_no') or '').strip() else None
    add_turn(con, did, 'them', no=reply, es=reply_es, audio=audio, rung=rung, goals_done=done_now, suggest=suggest,
             **({'unknown': unknown} if unknown else {}))
    if finished:
        finish_talk(con, d, scene, turns_of(con, did))
    return {'kind': 'reply', 'answered': res['answered'], 'goals_done': done_now, 'finished': finished, 'secs': res.get('_secs')}


def finish_talk(con, d, scene, turns):
    """Fin de la conversación: se decide el peldaño de mañana y queda volver a decir lo que no salió."""
    me = [t for t in turns if t['role'] == 'me']
    echoes = sum(t['meta'].get('kind') == 'echo' for t in turns)
    hints = sum(t['meta'].get('kind') == 'hint' for t in turns)
    answered = sum(bool(t['meta'].get('answered')) for t in me)
    noses = sum(t['meta'].get('kind') == 'nose' for t in turns)
    peeks = sum(len(t['meta'].get('peeked') or []) for t in me)
    done = {g for t in turns for g in t['meta'].get('goals_done', [])}
    clean = answered and not echoes and not noses and hints <= 1 and done >= {g['id'] for g in scene['goals']}
    # sus frases se recogen tras dos conversaciones así sin mirarlas; mirarlas o pedir «No sé» las vuelve a sacar
    plan.kv_set(con, 'deck-clean', str(int(plan.kv_get(con, 'deck-clean') or 0) + 1 if clean and not peeks else 0))
    streak = int(plan.kv_get(con, 'rung-clean') or 0)
    rung = current_rung(con)
    if clean:
        streak += 1
        if streak >= UP_AFTER and rung < len(RUNGS) - 1:
            rung, streak = rung + 1, 0
    else:
        streak = 0
        if echoes or not answered:
            rung = max(0, rung - 1)
    plan.kv_set(con, 'rung-clean', str(streak))
    plan.kv_set(con, 'rung', str(rung))
    result = {'answered': bool(answered), 'echoes': echoes, 'hints': hints, 'noses': noses, 'peeks': peeks, 'goals_done': sorted(done),
              'speech_s': round(sum((t['meta'].get('voice') or {}).get('speech_s') or 0 for t in me), 1), 'rung_next': rung}
    status = 'redo' if redo_items(turns) else 'done'
    con.execute('UPDATE dialogs SET status=?, finished=?, result=? WHERE id=?',
                (status, ctx.now().isoformat(), json.dumps(result, ensure_ascii=False), d['id']))


def redo_items(turns):
    """Las últimas cosas que no le salieron, para volver a decirlas con el sándwich (modelo, su toma, modelo)."""
    notes = [t for t in turns if t['role'] == 'note' and t['meta'].get('kind') == 'better']
    return [{'intent': t['meta'].get('intent'), 'no': t['no'], 'es': t['es'], 'audio': t['audio'],
             'take': f"api/rec/{t['rec']}/audio"} for t in notes[-MAX_REDO:]]


def current_rung(con):
    v = plan.kv_get(con, 'rung')
    return int(v) if v is not None else START_RUNG


# ---------------------------------------------------------------- sus frases: antes de hablar, a mano y «No sé»
def phrases(scene, rung):
    """Lo que va a decir: la respuesta a la primera nota (la del peldaño con que se abrió) y una frase por objetivo."""
    op = scene['openers'][RUNGS[rung]]
    out = []
    if op.get('answer_no'):
        out.append({'k': 'answer', 'ctx': op['es'], 'no': op['answer_no'], 'es': op.get('answer_es', ''), 'audio': op.get('answer_audio')})
    out += [{'k': 'goal', 'ctx': g['es'], 'no': g['example_no'], 'es': g.get('example_es', ''), 'audio': g.get('audio')} for g in scene['goals']]
    return [{**p, 'i': i} for i, p in enumerate(out)]


def prep_key(d):
    return f"prep:{d['day']}:{d['ep']}"   # una vez por episodio y día: otra conversación del mismo día no la repite


def prep_state(con, d):
    v = plan.kv_get(con, prep_key(d))
    return json.loads(v) if v else None


def deck(con, d, scene):
    """Sus frases durante la conversación: veladas las que dijo bien de memoria, y recogidas si ya no las necesita."""
    scores = (prep_state(con, d) or {}).get('scores') or []
    items = [{**p, 'veil': (scores[p['i']] if p['i'] < len(scores) else None) is not None and scores[p['i']] >= PREP_PASS}
             for p in phrases(scene, d['rung'])]
    return {'items': items, 'collapsed': int(plan.kv_get(con, 'deck-clean') or 0) >= DECK_HIDE_AFTER}


def nose_shown(turns):
    """La frase que le dio «No sé» para contestar a la última nota del personaje, si la pidió."""
    for t in reversed(turns):
        if t['role'] == 'them':
            return None
        if t['meta'].get('kind') == 'nose':
            return {'no': t['no'], 'es': t['es']}
    return None


def nose(con, d, scene):
    """«No sé»: una respuesta posible a la última nota, sin tener que fallar antes. Una por nota."""
    turns = turns_of(con, d['id'])
    them = next((t for t in reversed(turns) if t['role'] == 'them'), None)
    if not them or nose_shown(turns):
        return
    sug = them['meta'].get('suggest')
    if not sug:   # escena vieja o turno sin propuesta: la frase del siguiente objetivo
        done = {g for t in turns for g in t['meta'].get('goals_done', [])}
        g = next((g for g in scene['goals'] if g['id'] not in done), scene['goals'][-1])
        sug = {'no': g['example_no'], 'es': g.get('example_es') or g['es'], 'audio': g.get('audio')}
    audio = sug.get('audio') or speak_as('tutor', sug['no'], f"nose-{them['id']}-{zlib.crc32(sug['no'].encode()):08x}")
    add_turn(con, d['id'], 'note', no=sug['no'], es=sug.get('es', ''), audio=audio, kind='nose')


def prep_target(ref, idx):
    with ctx.db() as con:
        d = con.execute('SELECT * FROM dialogs WHERE id=?', (ref,)).fetchone()
    scene = d and load_scene(d['ep'])
    ps = phrases(scene, d['rung']) if scene else []
    if not 0 <= idx < len(ps):
        raise ValueError('frase desconocida')
    return ps[idx]['no']


# ---------------------------------------------------------------- «¿cómo se dice…?» (escrito: nb-whisper no oye español)
HOW = {'type': 'object', 'properties': {
    'no': {'type': 'string', 'description': 'how to say it in natural spoken Bokmål of Oslo, as simply as possible'},
    'es': {'type': 'string', 'description': 'exactly what that says, in Spanish'}}, 'required': ['no', 'es']}


def run_how(job, inp):
    res = claude.call(f"He wants to say this in the conversation (at {inp.get('place', 'a café')}): «{inp['es']}»",
                      'You give a Spanish beginner of Norwegian (A1) the natural spoken Bokmål of Oslo for what he wants to say. '
                      'As simple as a native would say it to a friend. Return only the JSON.',
                      HOW, model=MODEL, effort='low', timeout=90)
    with ctx.db() as con:
        iid = save_intent(con, 'how', inp.get('ep'), '', inp['es'], res['no'], '', 'other', f"h{job['id']}")
        add_turn(con, inp['dialog'], 'note', no=res['no'], es=inp['es'], kind='how',
                 audio=speak_as('tutor', res['no'], f"h{job['id']}"), intent=iid)
    return {'kind': 'how', 'no': res['no']}


def run_scene(job, inp):
    return {'kind': 'scene', 'who': write_scene(inp['ep'])['who']}


JOB_KINDS = {'dialog': run_turn, 'how': run_how, 'scene': run_scene}


def redo_target(ref, idx):
    with ctx.db() as con:
        r = con.execute('SELECT no FROM intents WHERE id=?', (idx,)).fetchone()
    if not r:
        raise ValueError('frase desconocida')
    return r['no']


UPLOAD_KINDS = {'dialog': lambda ref, idx: None, 'redo': redo_target, 'prep': prep_target}


# ---------------------------------------------------------------- el diálogo de hoy
def today_dialog(con, ep_id):
    day = ctx.today()
    r = con.execute('SELECT * FROM dialogs WHERE day=? AND ep=? ORDER BY created DESC, rowid DESC LIMIT 1', (day, ep_id)).fetchone()
    return dict(r) if r else None


def fresh_or_today(con, ep_id, scene):
    """La conversación de hoy. Si acabó sin llegar a contestar, el día sigue sin hacer: otra, un peldaño más abajo (finish_talk)."""
    d = today_dialog(con, ep_id)
    return d if d and (d['status'] == 'open' or plan.spoken(con).get(ep_id)) else open_dialog(con, ep_id, scene)


def open_dialog(con, ep_id, scene):
    n = con.execute('SELECT COUNT(*) FROM dialogs WHERE day=? AND ep=?', (ctx.today(), ep_id)).fetchone()[0]
    did = f"d{ctx.today().replace('-', '')}{ep_id.replace('-', '')}" + (f'r{n}' if n else '')
    rung = current_rung(con)
    con.execute('INSERT OR IGNORE INTO dialogs(id,day,ep,who,rung,status,created) VALUES(?,?,?,?,?,?,?)',
                (did, ctx.today(), ep_id, scene['who'], rung, 'open', ctx.now().isoformat()))
    line = scene['openers'][RUNGS[rung]]
    add_turn(con, did, 'them', no=line['no'], es=line['es'], audio=line['audio'], rung=rung,
             frame=scene['frame_no'] if RUNGS[rung] == 'frame' else None, suggest=opener_answer(line))
    return dict(con.execute('SELECT * FROM dialogs WHERE id=?', (did,)).fetchone())


def public(con, d, scene):
    turns = turns_of(con, d['id'])
    done = {g for t in turns for g in t['meta'].get('goals_done', [])}
    out = {'id': d['id'], 'ep': d['ep'], 'who': d['who'], 'name': NAMES.get(d['who'], d['who']), 'place': scene['place_es'],
           'status': d['status'], 'rung': RUNGS[d['rung']], 'goals': [{'id': g['id'], 'es': g['es'], 'done': g['id'] in done} for g in scene['goals']],
           'turns': turns, 'result': json.loads(d['result']) if d['result'] else None}
    out['redo'] = redo_items(turns) if d['status'] == 'redo' else []
    out['deck'] = deck(con, d, scene)
    out['prep'] = {'items': phrases(scene, d['rung']), 'done': prep_state(con, d) is not None}
    out['nose'] = d['status'] == 'open' and any(t['role'] == 'them' for t in turns) and not nose_shown(turns)
    pending = con.execute("SELECT id, kind FROM jobs WHERE status IN ('queued','waiting','running') AND json_extract(input,'$.dialog')=? ORDER BY ts DESC LIMIT 1",
                          (d['id'],)).fetchone()
    out['job'] = dict(pending) if pending else None
    return out


def get(h, path, q):
    m = re.fullmatch(r'/api/escena/(ep-[0-9]+)/([a-z0-9-]+)\.mp3', path)
    if m:
        f = SCENES / m[1] / f'{m[2]}.mp3'
        if f.exists():
            h.send_file(f, 'audio/mpeg', 'private, max-age=604800')
        else:
            h.send_json({'error': 'no existe'}, 404)
        return True
    m = re.fullmatch(r'/api/dialog/(ep-[0-9]+)', path)
    if not m:
        return False
    ep_id = m[1]
    if not ctx.load_data('episodes', ep_id):
        h.send_json({'error': 'episodio desconocido'}, 404)
        return True
    with ctx.db() as con:
        scene = load_scene(ep_id)
        if not scene:   # lo normal es que esté escrita de noche; si no, se escribe ahora y la pantalla espera
            r = con.execute("SELECT id FROM jobs WHERE kind='scene' AND ref=? AND status IN ('queued','running')", (ep_id,)).fetchone()
            bad = con.execute("SELECT finished FROM jobs WHERE kind='scene' AND ref=? AND status='error' ORDER BY finished DESC LIMIT 1", (ep_id,)).fetchone()
            if not r and bad and bad['finished'] and ctx.now() - dt.datetime.fromisoformat(bad['finished']) < SCENE_RETRY:
                # cada intento es una llamada a Claude, y la pantalla la vuelve a pedir en cuanto falla
                h.send_json({'error': 'Hoy no he podido preparar esta conversación. Vuelve en un rato.'}, 503)
                return True
            jid = r['id'] if r else ctx.new_job('scene', ep_id, {'ep': ep_id})
            h.send_json({'preparing': True, 'job': jid})
            return True
        h.send_json(public(con, fresh_or_today(con, ep_id, scene), scene))
    return True


def post(h, path, q):
    m = re.fullmatch(r'/api/dialog/(d[0-9a-z]+)/(say|how|finish|nose|prep)', path)
    if not m:
        return False
    did, verb = m[1], m[2]
    a = h.jbody()
    with ctx.db() as con:
        d = con.execute('SELECT * FROM dialogs WHERE id=?', (did,)).fetchone()
    if not d:
        h.send_json({'error': 'conversación desconocida'}, 404)
        return True
    d = dict(d)
    if verb == 'say':
        ctx.kick_transcriber()
        peeked = [int(x) for x in (a.get('peeked') or [])][:10]   # sus frases que miró antes de contestar
        h.send_json({'job': ctx.new_job('dialog', d['ep'], {'kind': 'dialog', 'dialog': did, 'rec': a.get('rec'), 'peeked': peeked})})
    elif verb == 'how':
        es = (a.get('es') or '').strip()[:200]
        if not es:
            h.send_json({'error': 'vacío'}, 400)
            return True
        scene = load_scene(d['ep'])
        h.send_json({'job': ctx.new_job('how', d['ep'], {'kind': 'how', 'dialog': did, 'es': es, 'ep': d['ep'], 'place': scene['place_es']})})
    elif verb == 'nose':
        scene = load_scene(d['ep'])
        with ctx.db() as con:
            if d['status'] == 'open':
                nose(con, d, scene)
            h.send_json(public(con, d, scene))
    elif verb == 'prep':
        # lo que dijo de memoria, frase a frase (None = no se le oyó); saltárselo también cuenta como hecho, sin puntos
        scores = [None if x is None else max(0.0, min(1.0, float(x))) for x in (a.get('scores') or [])][:4]
        got = [x for x in scores if x is not None]
        with ctx.db() as con:
            plan.kv_set(con, prep_key(d), json.dumps({'scores': scores, 'skip': bool(a.get('skip')), 'at': ctx.now().isoformat()}))
            ctx.save_attempt(con, {'kind': 'prep', 'mode': 'main', 'ref': d['ep'], 'score': round(sum(got) / len(got), 2) if got else None,
                                   'max': 1, 'detail': {'dialog': did, 'scores': scores, 'skip': bool(a.get('skip'))}})
        h.send_json({'ok': True})
    else:
        with ctx.db() as con:
            res = json.loads(d['result'] or '{}')
            res['redo'] = a.get('redo') or []
            con.execute("UPDATE dialogs SET status='done', result=? WHERE id=?", (json.dumps(res, ensure_ascii=False), did))
        h.send_json({'ok': True})
    return True


def on_state(con, st, now):
    """La tarea de hablar es ahora la conversación con el personaje del episodio."""
    ep = st['today']['ep']
    for it in st['today']['items']:
        if it['k'] != 'speak' or not ep:
            continue
        scene = load_scene(ep['id'])
        it.update(k='speak', href=f"conversa/{ep['id']}", min=8)   # 2 de sus frases + 6 de conversación
        if scene:
            it['title'] = NAMES.get(scene['who'], scene['who'])
            it['who'] = scene['who']
            it['sub'] = ' · '.join(g['es'] for g in scene['goals'])
            it['place'] = scene['place_es']
            it['note'] = scene['openers'][RUNGS[current_rung(con)]]['audio']   # la nota que abre: el aviso de Telegram la manda tal cual
        else:
            it['title'] = 'Contesta'
            it['sub'] = 'una nota de voz'
        it['done'] = plan.spoken(con).get(ep['id']) is not None   # lo mismo que cuenta para la racha: cerrar sin contestar no es hacerlo
    st['world'] = world.get()
