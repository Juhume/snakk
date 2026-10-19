"""Corrección de lo que dice el alumno en noruego (Claude) a partir de la transcripción literal de nb-whisper.

- `speak`: la respuesta a la pregunta del episodio. Lo que dijiste → mejor así (con audio) → 1-3 correcciones →
  lo que salió bien y una sola cosa para la próxima vez.
- `diag`: lo mismo para la presentación del punto de partida, con el nivel MCER más afinado.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import claude   # noqa: E402
import perfil   # noqa: E402

TAGS = ['word_order', 'verb', 'gender_article', 'definite_form', 'adjective', 'preposition', 'word_choice',
        'missing_word', 'pronunciation', 'spanish_word', 'other']
SCHEMA = {'type': 'object', 'properties': {
    'answered': {'type': 'boolean', 'description': 'whether he actually answered the question (even very simply)'},
    'cefr': {'type': 'string', 'enum': ['A0', 'A1', 'A1+', 'A2', 'A2+', 'B1', 'B1+', 'B2'],
             'description': 'CEFR spoken production shown by THIS answer'},
    'better_no': {'type': 'string', 'description': "his own answer corrected into natural spoken Bokmål at his level (one small step above at most), keeping his ideas; at most one short extra sentence"},
    'better_es': {'type': 'string'},
    'corrections': {'type': 'array', 'maxItems': 3, 'items': {'type': 'object', 'properties': {
        'original': {'type': 'string', 'description': 'what he said (as transcribed)'},
        'corrected': {'type': 'string'},
        'why_es': {'type': 'string', 'description': 'one short line in Spanish, no grammar jargon unless needed'},
        'tag': {'type': 'string', 'enum': TAGS}}, 'required': ['original', 'corrected', 'why_es', 'tag']}},
    'good_es': {'type': 'string', 'description': 'one concrete line in Spanish: what he did well (a word, a structure), no empty praise'},
    'next_es': {'type': 'string', 'description': 'ONE thing to try next time, in Spanish, with the Norwegian words'},
    'pron_es': {'type': 'string', 'description': 'only if the transcript clearly shows a word the recogniser heard as a different word (likely mispronounced): the word and a hint how it sounds, in Spanish. Otherwise empty string'},
}, 'required': ['answered', 'cefr', 'better_no', 'better_es', 'corrections', 'good_es', 'next_es', 'pron_es']}

SYSTEM = """You are a warm but honest teacher of Norwegian (Bokmål, Oslo) for one Spanish-speaking adult. He is a
beginner who now wants to speak and understand (his profile is below). You receive the automatic
VERBATIM transcription of his spoken answer (nb-whisper verbatim, Norwegian National Library): it keeps
hesitations; a word that makes no sense may be a mispronunciation or a recognition error, so be careful before
blaming him, and never correct spelling (he spoke, he did not write).
Correct what matters most for being understood: at most three corrections, the most useful ones. Praise only
something concrete. Everything addressed to him is in Spanish (Spain), short. Norwegian stays Norwegian.
Return only the JSON requested.
""" + perfil.trato() + '\n\nHis profile:\n' + perfil.texto()

DIAG_NOTE = """This is his placement check (first day). Rate the CEFR level carefully with the CEFR spoken production
descriptors: A0 = nothing intelligible or only isolated words; A1 = simple phrases about himself (name, origin,
home) with pauses; A1+ = several simple sentences joined with og/men; A2 = a short connected description with
basic connectors and some detail; B1 = connected, fairly fluent talk."""


def grade(inp):
    rec = inp['recording']
    m = rec.get('metrics') or {}
    text = (rec.get('transcript') or '').strip()
    if not text or m.get('words', 0) == 0:
        return {'answered': False, 'cefr': 'A0', 'better_no': inp.get('model_no', ''), 'better_es': inp.get('model_es', ''),
                'corrections': [], 'good_es': '', 'next_es': 'No se oyó nada: comprueba el micro y vuelve a probar.',
                'pron_es': '', '_silent': True}
    prompt = f"""Question he answered (Norwegian): {inp['q_no']}
(Spanish: {inp.get('q_es', '')})
His level now: {inp.get('level', 'A1')}. Pattern of today's episode: {inp.get('focus', '-')}
A model answer at his level (do not require it, it is only a reference): {inp.get('model_no', '-')}

Transcript of what he said (verbatim ASR):
«{text}»
Timing: {m.get('words')} words in {m.get('speech_span')} s of speech ({m.get('wpm')} words/min), {m.get('pauses_1s')} pauses over 1 s, longest pause {m.get('longest_pause')} s.
"""
    if inp.get('prev_next'):
        prompt += f"\nLast time he was told to try: {inp['prev_next']}. If he did, say so in good_es.\n"
    if inp.get('kind') == 'diag':
        prompt += '\n' + DIAG_NOTE
    return claude.ask(prompt, SYSTEM, SCHEMA)
