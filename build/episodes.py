#!/usr/bin/env python3
"""Generador de episodios de la serie (Claude escribe, otro Claude revisa como editor nativo, el script comprueba).

  episodes.py gen --from 1 --to 10 --level A1   escribe content/episodes/ep-NNN.json (uno detrás de otro:
                                                cada episodio conoce los anteriores)
  episodes.py ahead                             mantiene AHEAD episodios por delante del que toca, al nivel actual
                                                (lo lanza snakk-semana.timer y app.py cuando quedan pocos)
  episodes.py check [N…]                        solo las comprobaciones

Después de generar, `build/build.py` pone las voces y publica en www/.
"""
import argparse, datetime as dt, json, sqlite3, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import claude    # noqa: E402
import config    # noqa: E402
import lex       # noqa: E402
import norsk     # noqa: E402
import medida    # noqa: E402
import perfil    # noqa: E402

EPS = ROOT / 'content' / 'episodes'
EPS.mkdir(parents=True, exist_ok=True)
BIBLE = (ROOT / 'content' / 'serie.md').read_text()
LOG = config.STATE / 'gen.log'
AHEAD = 7
SPEAKERS = ['forteller', 'mateo', 'ingrid', 'siri', 'lars', 'andre_m', 'andre_f']
NAMES = list(dict.fromkeys(norsk.SERIE + [w for n in perfil.NOMBRES for w in n.split()]))   # palabra a palabra

POS = ['sust.', 'verbo', 'adj.', 'adv.', 'prep.', 'pron.', 'conj.', 'det.', 'núm.', 'interj.', 'nombre', 'expr.']
EPISODE = {
    'type': 'object',
    'properties': {
        'title_no': {'type': 'string'},
        'title_es': {'type': 'string'},
        'summary_es': {'type': 'string', 'description': 'one sentence in Spanish: what happens'},
        'lines': {'type': 'array', 'items': {'type': 'object', 'properties': {
            'who': {'type': 'string', 'enum': SPEAKERS},
            'no': {'type': 'string', 'description': 'the line in Norwegian Bokmål'},
            'es': {'type': 'string', 'description': 'natural Spanish (Spain) translation'}},
            'required': ['who', 'no', 'es']}},
        'glossary': {'type': 'array', 'description': 'EVERY distinct word form that appears in the lines', 'items': {
            'type': 'object', 'properties': {
                'w': {'type': 'string', 'description': 'the word form exactly as written in the lines, lowercase unless proper noun'},
                'lemma': {'type': 'string', 'description': 'dictionary form; nouns with gender article: "en butikk", "ei/en jente", "et hus"; verbs with å: "å gå"'},
                'es': {'type': 'string', 'description': 'meaning IN THIS CONTEXT in Spanish, 1-4 words'},
                'pos': {'type': 'string', 'enum': POS}},
            'required': ['w', 'lemma', 'es', 'pos']}},
        'questions': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'object', 'properties': {
            'q_es': {'type': 'string'},
            'options_es': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'string'}},
            'answer': {'type': 'integer', 'minimum': 0, 'maximum': 2},
            'why_es': {'type': 'string', 'description': 'one line in Spanish quoting the Norwegian words that give the answer'}},
            'required': ['q_es', 'options_es', 'answer', 'why_es']}},
        'phrases': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'integer'},
                    'description': 'indices of the 3 lines with the most reusable chunks (they become listening flashcards)'},
        'shadow': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'integer'},
                   'description': 'indices of 3 SHORT lines (<= 8 words) to repeat aloud, with sounds worth practising'},
        'speak': {'type': 'object', 'properties': {
            'q_no': {'type': 'string', 'description': 'a question in Norwegian to the learner about HIS life, using the pattern of the episode'},
            'q_es': {'type': 'string'},
            'hint_es': {'type': 'string', 'description': 'a starter in Spanish with the Norwegian frame, e.g. «Empieza con: Jeg liker…»'},
            'model_no': {'type': 'string', 'description': 'a model answer the learner could give (from his profile), 1-3 sentences at the level'},
            'model_es': {'type': 'string'}},
            'required': ['q_no', 'q_es', 'hint_es', 'model_no', 'model_es']},
        'focus_es': {'type': 'string', 'description': 'ONE short line: the pattern of the episode shown with its Norwegian frames, no grammar lecture. E.g. «Presentarte: Jeg heter… · Jeg kommer fra… · Jeg bor i…»'},
        'new_words': {'type': 'array', 'items': {'type': 'string'}, 'description': 'lemmas that are new in this episode (not in the known list)'},
    },
    'required': ['title_no', 'title_es', 'summary_es', 'lines', 'glossary', 'questions', 'phrases', 'shadow', 'speak',
                 'focus_es', 'new_words'],
}
EDITED = {'type': 'object', 'properties': {
    'episode': EPISODE,
    'changes': {'type': 'array', 'items': {'type': 'string'}, 'description': 'what you changed and why, in Spanish, one line each'}},
    'required': ['episode', 'changes']}
GLOSS_FIX = {'type': 'object', 'properties': {'glossary': EPISODE['properties']['glossary']}, 'required': ['glossary']}

WRITER = """You write a serialized audio course of Norwegian (Bokmål) for one Spanish adult learner.
He listens to one short episode a day (about a minute), answers 3 questions, then reads the text, repeats lines
aloud and answers one question about his own life. You follow the series bible exactly.

Language rules:
- Standard modern Bokmål as spoken in Oslo and written by NRK. Feminine nouns in -a where it is usual in Oslo speech
  (jenta, boka, klokka, hytta, kona), weak verbs in -et/-te in the past (snakket, kjøpte). Be consistent.
- Natural spoken Norwegian that a native would really say in that situation: everyday words, short sentences,
  greetings and fillers people use (ja, nei, takk, hei, ok, altså, liksom only if natural). Never stiff textbook prose.
- Write numbers as words. No abbreviations. Each line is read aloud by a speech synthesiser: punctuation matters.
- Comprehensible input at the learner's level: mostly very frequent words, each new word used at least twice,
  meaning clear from the situation. Recycle words from previous episodes, especially the ones listed as hard for him.
- Spanish (Spain) for everything addressed to the learner. Translations natural, not literal.
Return only the JSON requested.""" + ('\n' + perfil.trato() if perfil.trato() else '')

EDITOR = """You are a native Norwegian language editor from Oslo and an experienced teacher of Norwegian as a second
language (norsk som andrespråk, the CEFR levels used by Kompetanse Norge / Norskprøven). You review an episode
of a beginner audio course written by someone else, for one Spanish adult learner.
Check and fix: grammar, Bokmål spelling (2005 norm, consistent forms), word order (V2, inversion, ikke placement),
idiomaticity (would a native say exactly this, here?), whether the level matches the spec, the Spanish
translations, the glossary (every word form present, lemma with gender, meaning in context), whether each question
can be answered from the audio and has exactly one right option, and the model answer. Keep the story, the
speakers and the indices unless something is wrong. Return the full corrected episode and a list of changes."""


def log(msg):
    line = f'{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}'
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, 'a') as f:
        f.write(line + '\n')


def path(n):
    return EPS / f'ep-{n:03d}.json'


def load(n):
    p = path(n)
    return json.loads(p.read_text()) if p.exists() else None


def known_lemmas(upto):
    out = []
    for n in range(1, upto):
        e = load(n)
        if e:
            out += [g['lemma'] for g in e['glossary']]
    return sorted(set(out))


def hard_words(limit=25):
    """Palabras que el alumno tocó en el texto o falla en Repaso: el generador las recicla."""
    db = config.DB
    if not db.exists():
        return []
    con = sqlite3.connect(db)
    try:
        rows = con.execute("SELECT payload FROM srs WHERE kind='word' ORDER BY lapses DESC, added DESC LIMIT ?",
                           (limit,)).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return [json.loads(r[0]).get('lemma') for r in rows if r[0]]


def spec_text(level, n):
    s = norsk.LEVELS[level]
    past = 'Present tense only (no past tense yet).' if level == 'A1' and n < 15 else 'Past tense allowed.'
    return (f"Level {level}. {s['lines'][0]}-{s['lines'][1]} lines, {s['words'][0]}-{s['words'][1]} words in total, "
            f"at most {s['max_line']} words per line, at most {s['new']} new lemmas. {past} "
            'Two or three speakers plus the narrator; the narrator only sets the scene in a few short lines.')


def prev_context(n):
    out = []
    for k in range(max(1, n - 6), n):
        e = load(k)
        if e:
            out.append(f"- Episode {k} «{e['title_no']}» ({e['meta']['level']}): {e['summary_es']}")
    last = load(n - 1)
    full = '\n'.join(f"{l['who']}: {l['no']}" for l in last['lines']) if last else '(none: this is the first episode)'
    return '\n'.join(out) or '(none)', full


def problems(ep, level):
    """Comprobaciones mecánicas. Devuelve (errores que bloquean, avisos)."""
    errs, warns = [], []
    s = norsk.LEVELS[level]
    lines = ep['lines']
    gl = {g['w'].lower() for g in ep['glossary']}
    missing = sorted({norsk.norm(w) for l in lines for w in norsk.words(l['no'])} - gl)
    if missing:
        errs.append(f'glosario sin: {", ".join(missing)}')
    for k in ep['phrases'] + ep['shadow']:
        if not 0 <= k < len(lines):
            errs.append(f'índice {k} fuera del texto')
    if len(set(ep['shadow'])) < 3 or len(set(ep['phrases'])) < 3:
        errs.append('phrases/shadow repetidos')
    for q in ep['questions']:
        if len(q['options_es']) != 3 or not 0 <= q['answer'] <= 2:
            errs.append(f"pregunta mal formada: {q['q_es']}")
    nw = sum(len(norsk.words(l['no'])) for l in lines)
    if not s['words'][0] * 0.8 <= nw <= s['words'][1] * 1.2:
        warns.append(f'{nw} palabras (pide {s["words"][0]}-{s["words"][1]})')
    if not s['lines'][0] <= len(lines) <= s['lines'][1] + 2:
        warns.append(f'{len(lines)} líneas')
    for k in ep['shadow']:
        if 0 <= k < len(lines) and len(norsk.words(lines[k]['no'])) > 9:
            warns.append(f'shadow {k} largo')
    if len({q['answer'] for q in ep['questions']}) == 1:
        warns.append('las tres respuestas en la misma posición')
    # lo sellado no sale nunca en una lección: si no, la medida (server/medida.py) mediría el currículo
    enteras, grams = medida.sellada_en([l['no'] for l in lines] + [ep['speak']['q_no'], ep['speak']['model_no']])
    errs += [f'frase sellada: {x}' for x in enteras]
    if grams:
        warns.append(f"comparte {len(grams)} 4-gramas con lo sellado: {', '.join(' '.join(g) for g in sorted(grams)[:3])}")
    return errs, warns


COVER_N = 500        # lo que damos por sabido al empezar (un A1 que ya tocó el idioma): los 500 lemas más frecuentes al hablar (NoTa)
COVER_MIN = 0.85     # estudio: 95 % de objetivo y 90 % de suelo al escuchar; aquí, sin contar los nombres. Solo avisa: ep 13 da 0,81 y se entiende


def lemma_ranks():
    src = ROOT / 'content' / 'lemmas-nota.tsv'   # de build/data/nota_lemas.py; sin él, cuenta solo lo ya oído
    if not src.exists():
        return {}
    with open(src, encoding='utf-8') as f:
        next(f)
        return {c[0].lower(): int(c[3]) for c in (line.split('\t') for line in f)}


def lex_warnings(ep, n):
    """Lo que se comprueba sin fiarse de Claude: que las palabras existen y que cubre lo que ya ha oído o es muy frecuente."""
    if not lex.available():
        return [], None
    forms = lambda w: {x['lemma'].lower() for x in lex.lemmas(w)} or {w.lower()}  # noqa: E731
    names = {x.lower() for x in NAMES}
    gl = {g['w'].lower(): g for g in ep['glossary']}
    toks = [norsk.norm(w) for l in ep['lines'] for w in norsk.words(l['no'])]
    toks = [t for t in toks if t not in names and gl.get(t, {}).get('pos') != 'nombre']
    seen = set()
    for k in range(1, n):
        e = load(k)
        if e:
            seen |= {x for line in e['lines'] for w in norsk.words(line['no']) for x in forms(norsk.norm(w))}
    rank = lemma_ranks()
    miss = [t for t in toks if not forms(t) & seen and not any(rank.get(x, 99999) <= COVER_N for x in forms(t))]
    cover = round(1 - len(miss) / max(1, len(toks)), 3)
    warns = [f'no está en la Ordbank: {w}' for w in sorted(set(toks)) if not lex.known(w)]
    if cover < COVER_MIN:
        warns.append(f'cobertura {cover} (nuevas: {", ".join(sorted(set(miss))[:8])})')
    return warns, cover


def fix_glossary(ep, missing):
    prompt = ('Add glossary entries for these word forms that appear in the episode but are missing from its glossary.\n'
              f'Missing: {", ".join(missing)}\n\nEpisode lines:\n' +
              '\n'.join(f"{l['who']}: {l['no']}" for l in ep['lines']))
    res = claude.ask(prompt, EDITOR, GLOSS_FIX, effort='low')
    have = {g['w'].lower() for g in ep['glossary']}
    ep['glossary'] += [g for g in res['glossary'] if g['w'].lower() not in have]


def generate(n, level):
    t0 = time.time()
    summaries, last = prev_context(n)
    known = known_lemmas(n)
    hard = hard_words()
    prompt = f"""# Series bible
{BIBLE}

# This episode
Episode number {n}. Follow the arc in the bible (if the number is beyond the listed arc, continue the story along
the arc line for the next level). Situation and pattern come from the arc.
{spec_text(level, n)}

# Previous episodes
{summaries}

Full text of the previous episode:
{last}

# The learner (his profile: the speak question and its model answer are about him)
{perfil.texto()}

# Lemmas he has already met ({len(known)})
{', '.join(known) if known else '(none yet)'}

# Words he found hard (recycle a few naturally if they fit)
{', '.join(w for w in hard if w) or '(no data yet)'}
"""
    ep = claude.ask(prompt, WRITER, EPISODE)
    w_model, w_secs = ep.pop('_model', None), ep.pop('_secs', None)
    ep.pop('_fallback', None)
    edit_prompt = (f"Spec: {spec_text(level, n)}\nKnown lemmas before this episode: {', '.join(known) or '(none)'}\n\n"
                   f"Learner profile:\n{perfil.texto()}\n\nSeries bible:\n{BIBLE}\n\nEpisode to review (JSON):\n"
                   + json.dumps(ep, ensure_ascii=False, indent=1))
    ed = claude.ask(edit_prompt, EDITOR, EDITED)
    ep2, changes = ed['episode'], ed['changes']
    errs, warns = problems(ep2, level)
    missing = [e for e in errs if e.startswith('glosario sin: ')]
    if missing:
        fix_glossary(ep2, missing[0][len('glosario sin: '):].split(', '))
        errs, warns = problems(ep2, level)
    if errs:
        raise RuntimeError(f'ep {n}: {errs}')
    lex_warns, cover = lex_warnings(ep2, n)
    warns += lex_warns
    ep2['id'] = f'ep-{n:03d}'
    ep2['n'] = n
    ep2['meta'] = {'level': level, 'ts': dt.datetime.now().isoformat(timespec='seconds'),
                   'writer': w_model, 'editor': ed.get('_model'), 'secs': (w_secs or 0) + (ed.get('_secs') or 0),
                   'changes': changes, 'warnings': warns,
                   'coverage': norsk.coverage([l['no'] for l in ep2['lines']], NAMES), 'cobertura': cover}
    path(n).write_text(json.dumps(ep2, ensure_ascii=False, indent=1) + '\n')
    log(f"ep {n} «{ep2['title_no']}» {level}: {len(ep2['lines'])} líneas, "
        f"{sum(len(norsk.words(l['no'])) for l in ep2['lines'])} palabras, top1k {ep2['meta']['coverage']['top1k']}, "
        f"{len(changes)} cambios del editor, {warns or 'sin avisos'} ({time.time() - t0:.0f}s)")
    return ep2


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    g = sub.add_parser('gen')
    g.add_argument('--from', dest='a', type=int, required=True)
    g.add_argument('--to', dest='b', type=int, required=True)
    g.add_argument('--level', default='A1', choices=norsk.ORDER)
    g.add_argument('--force', action='store_true')
    sub.add_parser('ahead')
    c = sub.add_parser('check')
    c.add_argument('n', nargs='*', type=int)
    a = ap.parse_args()
    if a.cmd == 'gen':
        for n in range(a.a, a.b + 1):
            if path(n).exists() and not a.force:
                log(f'ep {n} ya existe, lo salto')
                continue
            for intento in range(2):
                try:
                    generate(n, a.level)
                    break
                except Exception as e:  # noqa: BLE001
                    log(f'ep {n} intento {intento + 1} falló: {type(e).__name__}: {str(e)[:300]}')
            else:
                sys.exit(1)
    elif a.cmd == 'ahead':
        import plan    # noqa: E402 — el nivel y el episodio que toca salen de la BD
        nxt, level = plan.generation_target()
        last = max([int(p.stem[3:]) for p in EPS.glob('ep-*.json')] or [0])
        for n in range(last + 1, nxt + AHEAD):
            generate(n, level)
    else:
        for p in sorted(EPS.glob('ep-*.json')):
            e = json.loads(p.read_text())
            if a.n and e['n'] not in a.n:
                continue
            errs, warns = problems(e, e['meta']['level'])
            print(p.name, errs or 'ok', warns)


if __name__ == '__main__':
    main()
