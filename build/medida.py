#!/usr/bin/env python3
"""Las formas de la medida sellada: Claude escribe, otro Claude revisa como editor nativo, el script comprueba y
nb-whisper oye la voz. Todo lo que ya está bien se queda como está.

  medida.py build [--forma A] [--no-voz]   escribe lo que falte y le pone voz (repetible; lo pesado va bajo heavy.lock)
  medida.py check                          solo las comprobaciones y la tabla de paridad entre formas
  medida.py audit <sesión> [--db ruta]     objetivo frente a transcripción, ítem a ítem, con la ruta de cada audio

Salida: content/medida/forma-{A,B,C,D}.json, content/medida/sealed.txt y www/audio/medida/. El borrador (candidatos,
ya revisados, que no se han usado o que el reconocedor rechazó) queda en data/medida-build/ (SNAKK_MEDIDA_OBRA), fuera de
git, para no volver a pedirlos si algo se corta.

Las palabras se muestrean del léxico oral (NoTa, top 2.000) con un reparto al azar por forma, sin mirar lo que Snakk ya
ha enseñado: si no, el test mediría el currículo. Para comprobar la voz se usa el MISMO reconocedor y los mismos
parámetros que puntúan al alumno (nb-whisper small verbatim): lo que importa es que una repetición perfecta salga
perfecta en el instrumento, no que se entienda en general.
"""
import argparse, contextlib, fcntl, gc, glob, hashlib, json, os, random, re, sqlite3, statistics, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config    # noqa: E402
import norsk     # noqa: E402
import medida as M   # noqa: E402

try:
    import lex   # noqa: E402
    LEX = lex if lex.available() else None
except ImportError:
    LEX = None

CONTENT = M.CONTENT
AUDIO = M.AUDIO
OBRA = Path(config.env('SNAKK_MEDIDA_OBRA', config.DATA / 'medida-build'))
HEAVY = config.HEAVY_LOCK
WHO, SPEED = 'tutor', 1.0        # talesyntese, siempre igual y nunca despacio
QA_MIN = 0.9
EKTE_RARA = 5000                 # habla real: ninguna palabra más rara que esto (rango oral)
PAD_INI, PAD_FIN = 0.35, 0.25    # silencio alrededor de cada frase: en iPhone el cambio de ruta se come los primeros ms
PAUSA_CLIP = 0.7
CLIP_DUR = (40.0, 50.0)
MUESTRA = 'Hei, jeg heter Kari.'
# palabras por frase de dictado (la misma pauta en todas las formas: 42 palabras) y qué ranura es pregunta
DICT_PALABRAS = (5, 6, 7, 7, 8, 9)
DICT_PREGUNTA = 3
CLIP_MAL = {'mateo', 'ingrid', 'siri', 'lars'}   # los personajes de la serie
# una prueba que se hace una y otra vez no tiene por qué hablar de muertes, enfermedades ni divorcios
DUROS = {'død', 'døde', 'dødd', 'dør', 'skilt', 'skilte', 'skilles', 'skilsmisse', 'kreft', 'syk', 'syke', 'begravelse', 'selvmord'}
# En la imitación, ningún número: nb-whisper escribe a veces «18» por «atten» y norsk.words se lo come, un fallo para quien
# lo ha dicho bien (visto con la propia voz de Piper). En el dictado da igual: lo oye el alumno y lo teclea él.
TALL = set('to tre fire fem seks sju syv åtte ni ti elleve tolv tretten fjorten femten seksten sytten atten nitten tjue tretti '
           'førti femti seksti sytti åtti nitti hundre tusen'.split())
RELLENOS = {'altså', 'liksom', 'eh', 'ehe', 'ææ', 'derre', 'hæ', 'mm', 'òg', 'n', 'a', 'e'}
TEMAS = {   # un tema de la vida diaria por forma, lejos de la historia de Mateo; siempre una persona que habla sola
    'A': 'a voice message from a friend about changing weekend plans',
    'B': 'a woman telling a colleague about her first week living in a new flat',
    'C': 'a man telling what happened on a train trip with his small children',
    'D': 'a neighbour explaining why she has started going for a walk every morning before work',
}

EI_ITEM = {'type': 'object', 'properties': {'no': {'type': 'string'}, 'es': {'type': 'string'}}, 'required': ['no', 'es']}
CANDIDATOS = {'type': 'object', 'properties': {'ei': {'type': 'array', 'items': EI_ITEM},
                                               'dictado': {'type': 'array', 'items': EI_ITEM}},
              'required': ['ei', 'dictado']}
REVISION = {'type': 'object', 'properties': {'items': {'type': 'array', 'items': {'type': 'object', 'properties': {
    'id': {'type': 'integer'},
    'no': {'type': 'string', 'description': 'the sentence, corrected only if it needs it'},
    'es': {'type': 'string', 'description': 'natural Spanish (Spain) translation'},
    'natural': {'type': 'integer', 'minimum': 1, 'maximum': 5,
                'description': '5 = a native would say exactly this; 3 = correct but stiff; 1 = nobody says this'},
    'note': {'type': 'string'}}, 'required': ['id', 'no', 'es', 'natural']}}}, 'required': ['items']}
CLIP = {'type': 'object', 'properties': {
    'topic_es': {'type': 'string'},
    'lines': {'type': 'array', 'items': EI_ITEM},
    'names': {'type': 'array', 'items': {'type': 'string'}, 'description': 'proper nouns used in the lines'},
    'questions': {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'object', 'properties': {
        'type': {'type': 'string', 'enum': ['gist', 'detail']},
        'q_es': {'type': 'string'},
        'options_es': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'string'}},
        'answer': {'type': 'integer', 'minimum': 0, 'maximum': 2},
        'why_es': {'type': 'string', 'description': 'the Norwegian words that give the answer'}},
        'required': ['type', 'q_es', 'options_es', 'answer', 'why_es']}}},
    'required': ['topic_es', 'lines', 'names', 'questions']}

SYS_FRASES = """You are a native Norwegian (Bokmål, Oslo) applied linguist writing items for an oral proficiency test:
elicited imitation (listen once, wait two seconds, repeat) and dictation. The items sample spoken Norwegian by
frequency; they are not adapted to the test taker and not part of any course.

Every sentence must be:
- What a native Oslo speaker would really say out loud in everyday life: natural, spoken Bokmål, complete on its own,
  understandable with no context. No textbook prose, no proverbs, no slogans, no news style.
- Made of very frequent spoken words. No names of people or places, no digits, no abbreviations, no English words, no
  dialect spellings (ikke, not itte; jeg, not æ), no fillers (altså, liksom, eh). Standard 2005 spelling. Prefer words
  with one accepted spelling.
- Varied in grammar across the set: subject first, time or place first (inversion), questions, negation, modal +
  infinitive, past and future, and a subordinate clause in the longer ones. Vary the first word: do not start most of
  them with «Jeg» or «Det». Vary the topics, and stay away from death, illness, divorce and other painful subjects.
Return only the JSON requested."""

SYS_EDITOR = """You are a native Norwegian language editor from Oslo and an experienced tester of Norwegian as a second
language. You review items of an oral proficiency test, written by someone else. Judge each sentence as speech: would a
native Oslo speaker say exactly this, in everyday life, out loud? Correct grammar, Bokmål spelling (2005 norm), V2 word
order, inversion, placement of ikke and idiomaticity. Change as little as possible, and keep the same length: the
number of vowel groups and of words must stay the same whenever you can. Give the honest rating: most of the value of
this review is throwing out what sounds stiff. Return only the JSON requested."""

SYS_CLIP = """You write the listening clip of an oral proficiency test of Norwegian (Bokmål, Oslo): one person speaking
alone, in a natural spoken style, at CEFR A1-A2: frequent words, short clear sentences, concrete everyday content, some
repetition of the key ideas. It is read by a speech synthesiser at normal speed, sentence by sentence.
Never use the names Mateo, Ingrid, Siri or Lars. Numbers as words. No abbreviations. Standard 2005 spelling.
Four comprehension questions in Spanish (Spain) with three options each: exactly two of type "gist" (what the message
is about, why the person is calling, how the person feels overall) and exactly two of type "detail" (one concrete fact
said once). Exactly one option is right; the wrong ones are plausible and do not repeat words from the audio in a way
that gives them away. Vary the position of the right answer. Return only the JSON requested."""

SYS_CLIP_ED = """You are a native Norwegian language editor from Oslo and an experienced tester of Norwegian as a second
language. Review this listening test item. Check grammar, Bokmål spelling, V2, idiomaticity (would a native say exactly
this, out loud?), that the level is A1-A2, that each question can be answered from the audio alone and has exactly one
right option, that exactly two are "gist" and two "detail", and that the options are natural Spanish (Spain).
Keep the length of the text within a few words. Return the full corrected item."""


def log(msg):
    print(f'{time.strftime("%H:%M:%S")} {msg}', flush=True)


@contextlib.contextmanager
def pesado():
    """Lo que come CPU o RAM (síntesis en masa, whisper), de uno en uno con el resto del servidor."""
    HEAVY.parent.mkdir(parents=True, exist_ok=True)
    with open(HEAVY, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            Asr.model = None
            import tts
            tts._voice.cache_clear()
            gc.collect()


# ---------------------------------------------------------------- léxico
def rangos_orales():
    p = ROOT / 'content' / 'freq-nota.tsv'
    if p.exists():
        out = {}
        for i, line in enumerate(p.read_text().splitlines()):
            if i:
                f, _, r = line.split('\t')
                out[f] = int(r)
        return out
    return norsk.freq_rank()


RANK = rangos_orales()
SUBS = norsk.freq_rank()


def semillas(letra):
    """Palabras llenas del top 2.000 oral, repartidas al azar entre las formas sin mirar lo enseñado."""
    top = [w for w, r in sorted(RANK.items(), key=lambda x: x[1]) if 120 < r <= 2000 and len(w) >= 3 and w.isalpha()
           and w not in RELLENOS and (not LEX or (LEX.known(w, names=False) and not LEX.is_name(w)))]
    random.Random(20261103).shuffle(top)
    return top[M.FORMAS.index(letra)::len(M.FORMAS)]


def problemas_frase(no, prohibidos):
    errs = []
    ws = norsk.words(no)
    if re.search(r'\d', no):
        errs.append('dígitos')
    if any(w[0].isupper() for w in ws[1:]):
        errs.append('nombre propio')
    toks = [norsk.norm(w) for w in ws]
    if set(toks) & RELLENOS:
        errs.append('relleno')
    if set(toks) & DUROS:
        errs.append('tema duro')
    fuera = [t for t in toks if RANK.get(t, 10 ** 6) > 2000]
    if len(fuera) > 1:
        errs.append(f'más de una palabra fuera del top 2.000: {fuera}')
    elif fuera and RANK.get(fuera[0], 10 ** 6) > 8000 and SUBS.get(fuera[0], 10 ** 6) > 5000:
        errs.append(f'palabra rara: {fuera[0]}')
    if LEX:
        rara = [t for t in toks if not LEX.known(t, names=False)]
        if rara:
            errs.append(f'no está en el diccionario: {rara}')
    if M.cuatrigramas(no) & prohibidos:
        errs.append('comparte un 4-grama')
    return errs


def con_numero(no):
    return sorted({norsk.norm(w) for w in norsk.words(no)} & TALL)


def banda_frase(no):
    """Banda de sílabas por grupos de vocales. Si la pronunciación del este dice otra banda, la frase no vale:
    el span tiene que ser verdad contado de las dos maneras."""
    b = M.banda_de(M.silabas(no))
    if b is not None and LEX and M.banda_de(LEX.syllables(no)) != b:
        return None
    return b


def prohibidos(letra=None):
    """4-gramas que no se pueden usar: los de las lecciones (episodios y diagnósticos) y los de las demás formas."""
    out = set()
    for p in sorted(glob.glob(str(ROOT / 'content' / 'episodes' / '*.json'))):
        for t in textos_episodio(json.loads(Path(p).read_text())):
            out |= M.cuatrigramas(t)
    for p in sorted(glob.glob(str(ROOT / 'content' / 'diagnostico-*.json'))):
        for c in json.loads(Path(p).read_text())['listening']:
            out |= M.cuatrigramas(c['no'])
    for x in M.FORMAS:
        if x != letra:
            f = carga(x)
            if f:
                for t in textos_forma(f):
                    out |= M.cuatrigramas(t)
    return out


def textos_episodio(e):
    sp = e.get('speak') or {}
    return [l['no'] for l in e['lines']] + [sp.get('q_no', ''), sp.get('model_no', '')]


def textos_forma(f):
    out = [i['no'] for i in f.get('ei', []) if i] + [i['no'] for i in f.get('dictado', []) if i]
    out += [i['no'] for i in f.get('ekte') or []]
    if f.get('clip'):
        out += [l['no'] for l in f['clip']['lines']]
    return out


# ---------------------------------------------------------------- ficheros
def ruta(letra):
    return CONTENT / f'forma-{letra}.json'


def carga(letra):
    p = ruta(letra)
    return json.loads(p.read_text()) if p.exists() else None


def guarda(f):
    CONTENT.mkdir(parents=True, exist_ok=True)
    tmp = ruta(f['forma']).with_suffix('.tmp')
    tmp.write_text(json.dumps(f, ensure_ascii=False, indent=1) + '\n')
    tmp.replace(ruta(f['forma']))


def carga_pool(letra):
    p = OBRA / f'pool-{letra}.json'
    return json.loads(p.read_text()) if p.exists() else {'ei': [], 'dictado': [], 'malas': []}


def guarda_pool(letra, pool):
    OBRA.mkdir(parents=True, exist_ok=True)
    (OBRA / f'pool-{letra}.json').write_text(json.dumps(pool, ensure_ascii=False, indent=1))


def clave(texto):
    import tts
    return hashlib.sha1(json.dumps([texto, tts.VOICES[WHO], SPEED], ensure_ascii=False).encode()).hexdigest()[:10]


# ---------------------------------------------------------------- escribir
def _usadas(f, pool):
    return {norsk.norm(' '.join(norsk.words(i['no']))) for i in f['ei'] + f['dictado'] if i} | \
           {norsk.norm(' '.join(norsk.words(x))) for x in pool['malas']}


def elige(f, pool, ban):
    """Rellena las ranuras vacías con lo mejor del borrador. Devuelve qué ranuras siguen vacías."""
    ban = set(ban)
    for t in textos_forma(f):
        ban |= M.cuatrigramas(t)
    usadas = _usadas(f, pool)
    primeras = [norsk.norm(norsk.words(i['no'])[0]) for i in f['ei'] + f['dictado'] if i]

    def mejor(cands):
        cands = sorted(cands, key=lambda c: (-c['natural'], primeras.count(norsk.norm(norsk.words(c['no'])[0]))))
        return cands[0] if cands else None

    sem = set(semillas(f['forma']))

    def libres(lista):
        return [c for c in lista if c.get('natural', 0) >= 4 and norsk.norm(' '.join(norsk.words(c['no']))) not in usadas
                and not problemas_frase(c['no'], ban) and sem & {norsk.norm(w) for w in norsk.words(c['no'])}]

    for slot in range(len(f['ei'])):
        if f['ei'][slot]:
            continue
        b, pregunta = slot // 2, slot % 2 == 1 and slot // 2 % 2 == 1
        c = mejor([x for x in libres(pool['ei']) if banda_frase(x['no']) == b and x['no'].endswith('?') == pregunta and not con_numero(x['no'])])
        if c:
            f['ei'][slot] = {'idx': slot, 'no': c['no'], 'es': c['es'], 'band': b, 'syll': M.silabas(c['no']),
                             'natural': c['natural'], 'q': pregunta}
            ban |= M.cuatrigramas(c['no'])
            usadas.add(norsk.norm(' '.join(norsk.words(c['no']))))
            primeras.append(norsk.norm(norsk.words(c['no'])[0]))
    for slot, npal in enumerate(DICT_PALABRAS):
        if f['dictado'][slot]:
            continue
        pregunta = slot == DICT_PREGUNTA
        c = mejor([x for x in libres(pool['dictado']) if len(norsk.words(x['no'])) == npal and x['no'].endswith('?') == pregunta])
        if c:
            f['dictado'][slot] = {'idx': slot, 'no': c['no'], 'es': c['es'], 'words': npal, 'natural': c['natural'], 'q': pregunta}
            ban |= M.cuatrigramas(c['no'])
            usadas.add(norsk.norm(' '.join(norsk.words(c['no']))))
            primeras.append(norsk.norm(norsk.words(c['no'])[0]))
    return [i for i, x in enumerate(f['ei']) if not x], [i for i, x in enumerate(f['dictado']) if not x]


def escribe_candidatos(letra, f, huecos_ei, huecos_dic, ronda):
    """Una ronda de Claude: pide lo que falta, con semillas de esa forma; el editor revisa; el script filtra."""
    import claude
    sem = semillas(letra)
    rnd = random.Random(f'{letra}-{ronda}')
    rnd.shuffle(sem)
    bandas = sorted({s // 2 for s in huecos_ei})
    peticion = []
    k = 0
    for b in bandas:
        lo, hi = M.BANDAS[b]
        preg = any(s % 2 == 1 and b % 2 == 1 for s in huecos_ei if s // 2 == b)
        lista = sem[k:k + 14]
        k += 14
        peticion.append(f'- EI, {lo}-{hi} vowel groups: 8 sentences'
                        + (' (at least 4 of them questions)' if preg else ' (statements, not questions)')
                        + f'. Each uses at least one of: {", ".join(lista)}')
    for s in huecos_dic:
        n = DICT_PALABRAS[s]
        lista = sem[k:k + 8]
        k += 8
        peticion.append(f'- Dictation, exactly {n} words: 3 sentences' + (' (questions)' if s == DICT_PREGUNTA else ' (statements)')
                        + f'. Each uses at least one of: {", ".join(lista)}')
    otras = [t for x in M.FORMAS if x != letra and carga(x) for t in textos_forma(carga(x))]
    prompt = ('A "vowel group" is a run of consecutive vowels (a e i o u y æ ø å): hva = 1, ikke = 2, vanligvis = 3, '
              'hei = 1, kanskje = 2. Count them carefully for the whole sentence; it is what makes a sentence valid.\n'
              'Every word except at most one must be among the 2,000 most frequent words of spoken Norwegian: think of '
              'det, ikke, skal, hjem, bare, litt, sammen, tror, huske… and put inflected forms only if they are common.\n\n'
              'Write:\n' + '\n'.join(peticion) + '\n\nFor dictation, words that are easy to spell from the sound are not '
              'required, but avoid homophones that make the sentence ambiguous and avoid words with two accepted '
              'spellings (for example -a/-en feminine endings).\nThe EI sentences must not contain any number word '
              '(to, tre, åtte, tolv, atten, tjue, hundre…), not even in the time of day: the speech recognizer writes them as digits.\n'
              + ('\nDo not reuse wording from these other test items:\n' + '\n'.join(otras[:120]) if otras else ''))
    res = claude.ask(prompt, SYS_FRASES, CANDIDATOS)
    todas = [('ei', c) for c in res['ei']] + [('dictado', c) for c in res['dictado']]
    if not todas:
        return []
    listado = '\n'.join(f'{i}: [{M.silabas(c["no"])} vowel groups, {len(norsk.words(c["no"]))} words] {c["no"]}'
                        for i, (_, c) in enumerate(todas))
    rev = claude.ask('Review these test sentences. Return one entry for every id.\n\n' + listado, SYS_EDITOR, REVISION)
    out = []
    for r in rev['items']:
        if 0 <= r['id'] < len(todas):
            parte, c = todas[r['id']]
            out.append({'parte': parte, 'no': r['no'].strip(), 'es': r['es'], 'natural': r['natural'],
                        'orig': c['no'], 'note': r.get('note', '')})
    log(f'{letra}: ronda {ronda}: {len(todas)} candidatos, {sum(x["natural"] >= 4 for x in out)} con natural ≥ 4')
    ban = prohibidos(letra)
    for x in out:
        if x['natural'] < 4:
            log(f'  fuera (natural {x["natural"]}): {x["no"]}')
        elif x['parte'] == 'ei' and banda_frase(x['no']) is None:
            log(f'  fuera ({M.silabas(x["no"])} síl.): {x["no"]}')
        elif problemas_frase(x['no'], ban):
            log(f'  fuera {problemas_frase(x["no"], ban)}: {x["no"]}')
    return out


def escribe_clip(letra, palabras=150, previo=None, dur=None):
    """Claude escribe el clip y otro Claude lo revisa. Con `previo`, ajusta su longitud."""
    import claude
    objetivo = f'About {palabras} words in total, in 13-17 sentences of at most 13 words.'
    if previo:
        prompt = (f'This clip lasts {dur:.0f} s when read aloud and it has to last about 45 s. Rewrite it to about {palabras} '
                  'words, keeping the story, and keep the questions valid. Return the full item.\n\n'
                  + json.dumps(previo, ensure_ascii=False, indent=1))
        return claude.ask(prompt, SYS_CLIP, CLIP)
    otras = [carga(x)['clip']['lines'] for x in M.FORMAS if x != letra and carga(x) and carga(x).get('clip')]
    prompt = (f'Situation: {TEMAS[letra]}. {objetivo}\n'
              'Mostly the most frequent words of spoken Norwegian; at least 85 % of the words among the 2,000 most frequent.\n'
              + ('Different wording from these other clips:\n' + '\n'.join(l['no'] for c in otras for l in c) if otras else ''))
    item = claude.ask(prompt, SYS_CLIP, CLIP)
    for k in ('_model', '_secs', '_fallback'):
        item.pop(k, None)
    ed = claude.ask('Listening test item to review (JSON):\n' + json.dumps(item, ensure_ascii=False, indent=1),
                    SYS_CLIP_ED, CLIP)
    return ed


def repara_clip(c, grams):
    """Solo cambia las frases que comparten una secuencia de cuatro palabras con otra parte de Snakk."""
    import claude
    prompt = ('In this listening item, rephrase the sentences that contain any of these exact word sequences, with '
              'really different words (another verb, another activity if needed) and not just a reordering: none of '
              'the sequences may appear anywhere in the text. Keep everything else unchanged, the same length, and the '
              'questions valid. Return the full item.\n\nSequences to avoid: ' + '; '.join(grams) + '\n\n'
              + json.dumps(c, ensure_ascii=False, indent=1))
    return {k: v for k, v in claude.ask(prompt, SYS_CLIP_ED, CLIP).items() if not k.startswith('_')}


def problemas_clip(c, ban):
    errs = []
    if [q['type'] for q in c['questions']].count('gist') != 2:
        errs.append('no hay 2 preguntas de idea general y 2 de detalle')
    if len({q['answer'] for q in c['questions']}) == 1:
        errs.append('todas las respuestas en la misma posición')
    nombres = {norsk.norm(n) for n in c.get('names', [])}
    toks = [norsk.norm(w) for l in c['lines'] for w in norsk.words(l['no'])]
    if set(toks) & CLIP_MAL:
        errs.append('usa un personaje de la serie')
    base = [t for t in toks if t not in nombres]
    dentro = sum(RANK.get(t, 10 ** 6) <= 2000 for t in base) / max(1, len(base))
    if dentro < 0.85:
        errs.append(f'solo {dentro:.0%} en el top 2.000')
    for l in c['lines']:
        if M.cuatrigramas(l['no']) & ban:
            errs.append(f'comparte un 4-grama: {l["no"]}')
    return errs


# ---------------------------------------------------------------- voz
class Asr:
    model = None

    @classmethod
    def oye(cls, wav):
        import transcribe
        if cls.model is None:
            from faster_whisper import WhisperModel
            cls.model = WhisperModel(transcribe.MODEL, device='cpu', compute_type='int8', cpu_threads=4)
        segs, _ = cls.model.transcribe(str(wav), language='no', task='transcribe', vad_filter=True,
                                       vad_parameters={'min_silence_duration_ms': 700},
                                       condition_on_previous_text=False, beam_size=5)
        return ' '.join(s.text.strip() for s in segs).strip()


def nota_qa(texto, oido, ignora=()):
    skip = {norsk.norm(x) for x in ignora}
    a = [x for x in norsk.align(texto, oido) if norsk.norm(x['w']) not in skip]
    return sum(x['ok'] for x in a) / max(1, len(a))


def sintetiza(texto, ignora=(), intentos=3):
    """La mejor de varias síntesis según el reconocedor que puntúa. → (nota, muestras, oído). Piper varía en cada pasada."""
    import tts
    OBRA.mkdir(parents=True, exist_ok=True)
    wav = OBRA / 'qa.wav'
    mejor = None
    for k in range(6):
        x = tts.piper(texto, WHO, SPEED)   # siempre la misma voz: medir, no estrenar voces
        tts.to_wav(x, wav)
        oido = Asr.oye(wav)
        nota = nota_qa(texto, oido, ignora)
        if mejor is None or nota > mejor[0]:
            mejor = (nota, x, oido)
        if nota >= 1 or (k + 1 >= intentos and mejor[0] >= QA_MIN):
            break
    return mejor


def pon_voz_frase(item, destino):
    """Voz de una frase con su silencio alrededor. True si el reconocedor la oye al ≥ 90 %."""
    import numpy as np
    import tts
    k = clave(item['no'])
    if item.get('k') == k and item.get('qa', {}).get('ok', 0) >= QA_MIN and (AUDIO / destino).exists():
        return True
    nota, x, oido = sintetiza(item['no'])
    item['qa'] = {'ok': round(nota, 3), 'heard': oido}
    if nota < QA_MIN:
        return False
    y = np.concatenate([tts.silence(PAD_INI), x, tts.silence(PAD_FIN)])
    item['dur'] = tts.to_mp3(y, AUDIO / destino)
    item['audio'], item['k'] = destino, k
    return True


def voz_frases(f, pool):
    """Pone voz a lo que le falte. Lo que nb-whisper no oye bien sale de la ranura y no vuelve."""
    letra = f['forma'].lower()
    malas = 0
    for parte, pref in (('ei', 'ei'), ('dictado', 'dic')):
        for i, item in enumerate(f[parte]):
            if not item:
                continue
            if not pon_voz_frase(item, f'{letra}/{pref}-{i:02d}.mp3'):
                log(f'{f["forma"]} {parte} {i}: el reconocedor no la oye ({item["qa"]["ok"]:.0%}): «{item["no"]}» → «{item["qa"]["heard"]}»')
                pool['malas'].append(item['no'])
                f[parte][i] = None
                malas += 1
            guarda(f)
    guarda_pool(f['forma'], pool)
    return malas


def monta_clip(c, letra):
    """Cada frase, la mejor de varias síntesis (caché por texto en OBRA); el clip las une con pausas."""
    import numpy as np
    import tts
    d = OBRA / 'clip' / letra
    d.mkdir(parents=True, exist_ok=True)
    trozos, notas, oidos = [], [], []
    nombres = c.get('names', [])
    for l in c['lines']:
        p = d / f'{clave(l["no"])}.json'
        wav = p.with_suffix('.npy')
        if p.exists() and wav.exists():
            m = json.loads(p.read_text())
            x = np.load(wav)
        else:
            nota, x, oido = sintetiza(l['no'], nombres)
            m = {'ok': nota, 'heard': oido}
            np.save(wav, x)
            p.write_text(json.dumps(m, ensure_ascii=False))
        trozos.append(x)
        notas.append(m['ok'] * len(norsk.words(l['no'])))
        oidos.append(m['heard'])
    total = sum(len(norsk.words(l['no'])) for l in c['lines'])
    return trozos, sum(notas) / max(1, total), oidos


def voz_clip(f, c):
    """Devuelve (ok, duración) y deja el audio y sus datos en la forma si el clip cabe en 40-50 s y se oye bien."""
    import numpy as np
    import tts
    letra = f['forma'].lower()
    trozos, nota, oidos = monta_clip(c, letra)
    voz = sum(len(x) for x in trozos) / tts.SR
    huecos = len(trozos) - 1
    # la pausa entre frases puede ajustarse un poco antes de pedirle a Claude que reescriba
    pausa = min(0.9, max(0.5, (45.0 - voz - 0.7) / max(1, huecos)))
    dur = voz + pausa * huecos + 0.7
    if not CLIP_DUR[0] <= dur <= CLIP_DUR[1] or nota < QA_MIN:
        return False, dur, nota, voz
    xs = [tts.silence(0.3)]
    for i, x in enumerate(trozos):
        xs += [x] + ([tts.silence(pausa)] if i < huecos else [])
    xs.append(tts.silence(0.4))
    dest = f'{letra}/clip.mp3'
    real = tts.to_mp3(np.concatenate(xs), AUDIO / dest)
    f['clip'] = {**c, 'audio': dest, 'dur': real, 'k': clave(' '.join(l['no'] for l in c['lines'])),
                 'qa': {'ok': round(nota, 3), 'heard': oidos}, 'pausa': round(pausa, 2), 'voz_s': round(voz, 1)}
    guarda(f)
    return True, real, nota, voz


def construye_clip(f, voz):
    letra = f['forma']
    if f.get('clip') and (AUDIO / f['clip']['audio']).exists():
        return True
    ban = prohibidos(letra)
    for t in [i['no'] for i in f['ei'] + f['dictado'] if i]:
        ban |= M.cuatrigramas(t)
    p = OBRA / f'clip-{letra}.json'
    c = json.loads(p.read_text()) if p.exists() else None
    OBRA.mkdir(parents=True, exist_ok=True)
    evitar = set()
    for intento in range(8):
        if c is None:
            c = {k: v for k, v in escribe_clip(letra).items() if not k.startswith('_')}
            p.write_text(json.dumps(c, ensure_ascii=False, indent=1))
        malos = problemas_clip(c, ban)
        if malos:
            log(f'{letra}: clip rechazado: {malos}')
            grams = {' '.join(g) for l in c['lines'] for g in M.cuatrigramas(l['no']) & ban}
            if grams and all('4-grama' in m for m in malos):
                evitar |= grams      # se acumulan: si no, la reparación va y viene entre dos frases prohibidas
                c = repara_clip(c, sorted(evitar))
                p.write_text(json.dumps(c, ensure_ascii=False, indent=1))
            else:
                c = None
            continue
        if not voz:
            return False
        with pesado():
            ok, dur, nota, habla = voz_clip(f, c)
        log(f'{letra}: clip {sum(len(norsk.words(l["no"])) for l in c["lines"])} palabras, voz {habla:.1f} s, total {dur:.1f} s, reconocedor {nota:.0%}')
        if ok:
            return True
        palabras = sum(len(norsk.words(l['no'])) for l in c['lines'])
        if not CLIP_DUR[0] <= dur <= CLIP_DUR[1]:
            nuevo = round(palabras * 32.5 / max(1, habla))    # ~32,5 s de voz + pausas de 0,9 s = ~45 s
            c = {k: v for k, v in escribe_clip(letra, nuevo, c, dur).items() if not k.startswith('_')}
            p.write_text(json.dumps(c, ensure_ascii=False, indent=1))
        else:
            c = None
    return False


def construye_forma(letra, voz=True):
    f = carga(letra) or {'id': M.ref_de(letra), 'forma': letra, 'ei': [None] * 12, 'dictado': [None] * 6, 'clip': None}
    pool = carga_pool(letra)
    ban = prohibidos(letra)
    for i, it in enumerate(f['ei']):
        if it and con_numero(it['no']):
            log(f'{letra}: fuera de la imitación por llevar un número: {it["no"]}')
            pool['malas'].append(it['no'])
            f['ei'][i] = None
    for ronda in range(1, 12):
        huecos_ei, huecos_dic = elige(f, pool, ban)
        guarda(f)
        if huecos_ei or huecos_dic:
            log(f'{letra}: huecos EI {huecos_ei}, dictado {huecos_dic}')
            nuevos = escribe_candidatos(letra, f, huecos_ei, huecos_dic, ronda + len(pool['malas']))
            pool['ei'] += [c for c in nuevos if c['parte'] == 'ei']
            pool['dictado'] += [c for c in nuevos if c['parte'] == 'dictado']
            guarda_pool(letra, pool)
            continue
        if not voz:
            break
        with pesado():
            malas = voz_frases(f, pool)
        if not malas:
            break
    else:
        raise SystemExit(f'{letra}: no consigo llenar la forma')
    if not construye_clip(f, voz) and voz:
        raise SystemExit(f'{letra}: no consigo un clip que valga')
    return f


def tartamudea(no):
    """«hva hva hva»: al dictado, quien lo entiende escribe una y le contarían dos palabras mal."""
    t = [norsk.norm(w) for w in norsk.words(no)]
    return any(x == y for x, y in zip(t, t[1:]))


def reparte_ekte(usables):
    """16 a lo largo del tramo más fácil (un tercio, o lo que haga falta), cada uno de una persona y sin 4-gramas en común."""
    for tope in range(max(16, len(usables) // 3), len(usables) + 1):
        tramo = usables[:tope]
        elegidos, oidas, vistos = [], set(), set()
        for i in range(16):
            desde = round(i * (len(tramo) - 1) / 15)
            c = next((x for x in tramo[desde:] + tramo[:desde][::-1] if x['speaker'] not in oidas and not M.cuatrigramas(x['bokmal']) & vistos), None)
            if not c:
                break
            oidas.add(c['speaker'])
            vistos |= M.cuatrigramas(c['bokmal'])
            elegidos.append(c)
        else:
            return sorted(elegidos, key=lambda c: c['difficulty'])
    return None


def habla_real():
    """Si ya está el banco de habla real (content/ekte/clips.jsonl), 4 fragmentos por forma al final del dictado.

    Del tercio más fácil del banco, repartidos en zigzag para que las formas queden iguales de difíciles y cada uno de una
    persona distinta. Solo vale lo que el reconocedor oye exactamente como dice la transcripción (si no, se puntuaría
    contra un texto dudoso) y sin palabras raras (al dictado, «skumringsløfter» solo mide esa palabra). Solo cuando se
    pueden repartir los 16 de una vez; una forma que ya los tiene no se vuelve a tocar. Sus ids van a sealed-clips.txt.
    """
    p = ROOT / 'content' / 'ekte' / 'clips.jsonl'
    formas = {x: carga(x) for x in M.FORMAS}
    if not p.exists() or not all(formas.values()) or any(f.get('ekte') for f in formas.values()):
        return False
    ban = prohibidos()
    usables = []
    for line in p.read_text().splitlines():
        try:
            c = json.loads(line)
        except ValueError:
            continue
        audio = ROOT / c['audio']
        if (c.get('asr_pass') and c.get('asr_exact', 0) >= 1 and c.get('rarest_rank', 10 ** 6) <= EKTE_RARA and not c.get('dialect_forms')
                and 5 <= c['n_words'] <= 12 and 1.5 <= c['duration'] <= 6 and audio.exists() and not M.cuatrigramas(c['bokmal']) & ban
                and not any(w[0].isupper() for w in norsk.words(c['bokmal'])[1:])
                and not tartamudea(c['bokmal'])):
            usables.append(c)
    usables.sort(key=lambda c: c['difficulty'])
    elegidos = reparte_ekte(usables)
    if not elegidos:
        log(f'habla real: de {len(usables)} fragmentos no salen 16 de personas distintas y sin 4-gramas compartidos; las formas siguen sin ellos')
        return False
    orden = 'ABCD' 'DCBA' 'ABCD' 'DCBA'
    for k, c in enumerate(elegidos):
        f = formas[orden[k]]
        destino = f"{f['forma'].lower()}/ekte-{len(f.setdefault('ekte', []))}.mp3"
        (AUDIO / destino).parent.mkdir(parents=True, exist_ok=True)
        (AUDIO / destino).write_bytes((ROOT / c['audio']).read_bytes())
        f['ekte'].append({'idx': len(f['dictado']) + len(f['ekte']), 'no': c['bokmal'], 'clip': c['id'], 'audio': destino,
                          'dur': c['duration'], 'k': c['id'][-8:], 'difficulty': c['difficulty'], 'heard_asr': c.get('asr_text')})
    for f in formas.values():
        guarda(f)
    (CONTENT / 'sealed-clips.txt').write_text('\n'.join(c['id'] for c in elegidos) + '\n')
    log('habla real: 4 fragmentos en cada forma; ids en sealed-clips.txt')
    return True


def sella():
    """sealed.txt: toda frase de las formas construidas (si alguna falta, se reescribe al construirla)."""
    frases = []
    for letra in M.FORMAS:
        f = carga(letra)
        if f:
            frases += textos_forma(f)
    (CONTENT / 'sealed.txt').write_text('\n'.join(sorted(set(frases))) + '\n')
    log(f'sealed.txt: {len(set(frases))} frases')


def muestra():
    """La frase de prueba del micro y del volumen: la misma siempre, sin puntuar y no sellada."""
    import tts
    import numpy as np
    dst = AUDIO / 'comun' / 'muestra.mp3'
    if not dst.exists():
        tts.to_mp3(np.concatenate([tts.silence(PAD_INI), tts.piper(MUESTRA, WHO, SPEED), tts.silence(PAD_FIN)]), dst)


# ---------------------------------------------------------------- comprobar
def comprueba(formas=None):
    """Lo que tiene que ser verdad en las formas. → lista de errores (vacía = bien)."""
    errs = []
    formas = formas if formas is not None else {x: carga(x) for x in M.FORMAS}
    vistos = {}
    lecc = set()
    for p in sorted(glob.glob(str(ROOT / 'content' / 'episodes' / '*.json'))):
        for t in textos_episodio(json.loads(Path(p).read_text())):
            lecc |= M.cuatrigramas(t)
    for p in sorted(glob.glob(str(ROOT / 'content' / 'diagnostico-*.json'))):
        for c in json.loads(Path(p).read_text())['listening']:
            lecc |= M.cuatrigramas(c['no'])
    sellado = set(M.sellado())
    for letra, f in formas.items():
        if not f:
            errs.append(f'{letra}: falta la forma')
            continue
        if len(f['ei']) != 12 or any(not i for i in f['ei']):
            errs.append(f'{letra}: EI incompleta')
            continue
        if len(f['dictado']) != 6 or any(not i for i in f['dictado']) or not f.get('clip'):
            errs.append(f'{letra}: dictado o clip incompletos')
            continue
        for b in range(len(M.BANDAS)):
            n = [i for i in f['ei'] if M.banda_de(M.silabas(i['no'])) == b]
            if len(n) != 2:
                errs.append(f'{letra}: banda {M.BANDAS[b]} con {len(n)} frases')
        for i in f['ei']:
            if con_numero(i['no']):
                errs.append(f'{letra}: número en la imitación: {i["no"]}')
            if M.silabas(i['no']) != i['syll'] or M.banda_de(i['syll']) != i['band']:
                errs.append(f'{letra}: sílabas mal guardadas: {i["no"]}')
            if i.get('qa', {}).get('ok', 0) < QA_MIN:
                errs.append(f'{letra}: voz sin comprobar o por debajo del 90 %: {i["no"]}')
            if not (AUDIO / i['audio']).exists():
                errs.append(f'{letra}: falta {i["audio"]}')
        for i in f['dictado']:
            n = len(norsk.words(i['no']))
            if not 5 <= n <= 9:
                errs.append(f'{letra}: dictado de {n} palabras: {i["no"]}')
            if i.get('qa', {}).get('ok', 0) < QA_MIN or not (AUDIO / i['audio']).exists():
                errs.append(f'{letra}: voz de dictado mal: {i["no"]}')
        for i in f.get('ekte') or []:
            if not (AUDIO / i['audio']).exists():
                errs.append(f'{letra}: falta {i["audio"]}')
        c = f['clip']
        if not CLIP_DUR[0] <= c['dur'] <= CLIP_DUR[1]:
            errs.append(f'{letra}: el clip dura {c["dur"]} s')
        tipos = [q['type'] for q in c['questions']]
        if len(tipos) != 4 or tipos.count('gist') != 2:
            errs.append(f'{letra}: preguntas del clip: {tipos}')
        for q in c['questions']:
            if len(q['options_es']) != 3 or q['answer'] not in (0, 1, 2):
                errs.append(f'{letra}: pregunta mal formada: {q["q_es"]}')
        for t in textos_forma(f):
            g = M.cuatrigramas(t)
            if g & lecc:
                errs.append(f'{letra}: comparte 4-grama con las lecciones: {t} ({sorted(g & lecc)[:2]})')
            for x, otras in vistos.items():
                if g & otras:
                    errs.append(f'{letra}: comparte 4-grama con la forma {x}: {t} ({sorted(g & otras)[:2]})')
            if sellado and t not in sellado:
                errs.append(f'{letra}: falta en sealed.txt: {t}')
        vistos[letra] = set().union(*(M.cuatrigramas(t) for t in textos_forma(f)))
    return errs


def tabla():
    print('forma | sílabas EI | dur EI | rango oral medio (log) | top 1.000 | dict pal | clip: pal, s, voz, reconocedor')
    for letra in M.FORMAS:
        f = carga(letra)
        if not f or any(not i for i in f['ei']):
            print(letra, 'sin terminar')
            continue
        import math
        toks = [norsk.norm(w) for t in textos_forma(f)[:18] for w in norsk.words(t)]
        logr = statistics.mean(math.log(RANK.get(t, 12000)) for t in toks)
        top1 = sum(RANK.get(t, 10 ** 6) <= 1000 for t in toks) / len(toks)
        c = f.get('clip') or {}
        print(letra, [i['syll'] for i in f['ei']], f"{sum(i.get('dur', 0) for i in f['ei']):.1f}s", f'{logr:.2f}', f'{top1:.0%}',
              sum(len(norsk.words(i['no'])) for i in f['dictado'] if i),
              sum(len(norsk.words(l['no'])) for l in c.get('lines', [])), c.get('dur'), c.get('voz_s'), (c.get('qa') or {}).get('ok'))


# ---------------------------------------------------------------- auditar
def audita(sid, db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    s = con.execute('SELECT * FROM medida_session WHERE id=?', (sid,)).fetchone()
    if not s:
        raise SystemExit(f'no existe la sesión {sid}')
    s = dict(s)
    f = carga(s['forma'])
    items = M._items(con, sid)
    recs = M.grabaciones(con, sid)
    print(f"Sesión {sid}, forma {s['forma']}, empezada {s['started']}, terminada {s['finished'] or '—'} en {db_path}")
    print('\n== Imitación diferida (el reconocedor puede mentir a favor: oír, sobre todo, lo que sale bien) ==')
    for it in f['ei']:
        r = recs.get(('ei', it['idx']))
        p = M.puntua_ei(r)
        marcas = [m for m, si in (('SILENCIO', p['silent']), ('ERROR', p['error']),
                                  ('OÍDA DE MÁS', items.get(('ei', it['idx']), {}).get('plays', 0) > 1)) if si]
        res = json.loads(r['result']) if r and r.get('result') else {}
        v = res.get('voice') or {}
        print(f"\n{it['idx'] + 1:2}. {it['syll']} síl. estricta {p['strict']:.0%} amable {p['kind']:.0%} Ortega {p['ortega']} {' '.join(marcas)}")
        print(f"    objetivo: {it['no']}")
        print(f"    oído:     {(r or {}).get('transcript') or '—'}")
        if res.get('words'):
            print('    palabras: ' + ' '.join({'ok': w['w'], 'casi': f"~{w['w']}", 'miss': f"[{w['w']}]"}[w['s']] for w in res['words']))
        if v:
            print(f"    voz {v.get('speech_s')} s, primera voz {v.get('first_voice_s')} s, pico {v.get('peak_db')} dB")
        print(f"    audio:    {(r or {}).get('path') or '—'}")
    print('\n== Dictado ==')
    for it in f['dictado']:
        row = items.get(('dictado', it['idx']), {})
        esc = json.loads(row['answer']) if row.get('answer') else ''
        p = M.puntua_dictado(it['no'], esc)
        print(f"{it['idx'] + 1}. {p['ok']}/{p['n']} ({row.get('plays', 0)} escuchas)\n   objetivo: {it['no']}\n   escrito:  {esc}")
    print('\n== Clip ==')
    print(f"{items.get(('clip', 0), {}).get('plays', 0)} escuchas · {f['clip']['topic_es']}")
    for i, q in enumerate(f['clip']['questions']):
        row = items.get(('pregunta', i), {})
        e = json.loads(row['answer']) if row.get('answer') else None
        print(f"{i + 1}. [{q['type']}] {q['q_es']}\n   correcta: {q['options_es'][q['answer']]}\n   elegida:  {'no lo sé' if e is None else q['options_es'][e]}")
    print('\n== Monólogo ==')
    r = recs.get(('monologo', 0))
    if r:
        res = json.loads(r['result']) if r.get('result') else {}
        print(f"oído: {r.get('transcript')}\nvoz: {json.dumps(res.get('voice'), ensure_ascii=False)}\naudio: {r['path']}")
    print('\n== Cifras ==')
    print(json.dumps(M.publico(M.calcula(con, s)), ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build')
    b.add_argument('--forma', choices=M.FORMAS)
    b.add_argument('--no-voz', action='store_true')
    sub.add_parser('check')
    a = sub.add_parser('audit')
    a.add_argument('session', type=int)
    a.add_argument('--db', default=str(config.DB))
    x = ap.parse_args()
    if x.cmd == 'build':
        t0 = time.time()
        for letra in ([x.forma] if x.forma else M.FORMAS):
            construye_forma(letra, not x.no_voz)
            log(f'{letra}: terminada ({time.time() - t0:.0f} s)')
        if not x.forma:
            habla_real()
        sella()
        if not x.no_voz:
            with pesado():
                muestra()
    if x.cmd in ('build', 'check'):
        errs = comprueba()
        tabla()
        print('\n'.join(errs) or 'formas: sin errores')
        sys.exit(1 if errs else 0)
    if x.cmd == 'audit':
        audita(x.session, x.db)


if __name__ == '__main__':
    main()
