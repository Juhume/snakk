#!/usr/bin/env python3
"""Prueba de punto de partida (~8 min) y sus versiones mensuales: content/diagnostico-N.json.

  diagnostico.py N      escribe la versión N (palabras distintas, audios distintos; mismo formato)

Tres partes:
- Palabras: 30 reales de cinco tramos de frecuencia + 10 inventadas con pinta de noruegas. «¿La conoces?» sí/no.
  Las inventadas corrigen el «sí» por defecto (prueba sí/no de Meara); sale una estimación de vocabulario.
- Escucha: cuatro audios cortos (A1, A1, A2, B1), una pregunta cada uno.
- Habla: presentarte 45 s (lo corrige Claude como cualquier «Habla», con nivel MCER).
"""
import json, random, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import claude   # noqa: E402
import norsk    # noqa: E402

BANDS = [(1, 500), (501, 1500), (1501, 3000), (3001, 6000), (6001, 12000)]
SCHEMA = {'type': 'object', 'properties': {
    'bands': {'type': 'array', 'minItems': 5, 'maxItems': 5, 'items': {'type': 'array', 'minItems': 6, 'maxItems': 6,
              'items': {'type': 'object', 'properties': {'w': {'type': 'string'}, 'es': {'type': 'string'}},
                        'required': ['w', 'es']}},
              'description': 'for each band, 6 words chosen FROM THAT BAND\'S CANDIDATES'},
    'pseudo': {'type': 'array', 'minItems': 12, 'maxItems': 12, 'items': {'type': 'string'},
               'description': 'invented words that look and sound Norwegian but do not exist'},
    'listening': {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'object', 'properties': {
        'level': {'type': 'string', 'enum': ['A1', 'A2', 'B1']},
        'who': {'type': 'string', 'enum': ['tutor', 'ingrid', 'mateo', 'lars', 'siri']},
        'no': {'type': 'string'}, 'es': {'type': 'string'},
        'q_es': {'type': 'string'}, 'options_es': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'string'}},
        'answer': {'type': 'integer', 'minimum': 0, 'maximum': 2}},
        'required': ['level', 'who', 'no', 'es', 'q_es', 'options_es', 'answer']}},
}, 'required': ['bands', 'pseudo', 'listening']}

SYSTEM = """You are a native Norwegian (Bokmål, Oslo) teacher of Norwegian as a second language building a short
placement check for a Spanish adult who says he is around A1. Return only the JSON requested."""


def candidates(seed):
    rank = norsk.freq_rank()
    by = sorted(rank, key=rank.get)
    rnd = random.Random(seed)
    out = []
    for a, b in BANDS:
        pool = [w for w in by[a - 1:b] if w.isalpha() and len(w) > 2]
        out.append(rnd.sample(pool, min(90, len(pool))))
    return out


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    if not norsk.freq_rank():
        sys.exit('falta content/freq-no-50k.txt (las bandas de frecuencia): ver el README, «Rebuilding the open data»')
    cand = candidates(1000 + n)
    prompt = ['Word-frequency bands come from Norwegian subtitles (OpenSubtitles), so they contain names, English words',
              'and odd forms. For EACH band pick 6 words from its candidates that are real, common Norwegian Bokmål words',
              '(prefer dictionary forms; no names, no English, no swear words, no words identical to Spanish),',
              'with their Spanish meaning.\n']
    for (a, b), c in zip(BANDS, cand):
        prompt.append(f'Band {a}-{b}: {", ".join(c)}')
    prompt.append('\nThen 12 pseudowords: invented, pronounceable, Norwegian-looking (like real nouns/verbs/adjectives),'
                  ' that do NOT exist in Norwegian.')
    prompt.append('\nThen four short listening clips read by one voice, about everyday life (not the Mateo story):'
                  ' two A1 (one or two short sentences), one A2 (three sentences), one B1 (four or five natural'
                  ' sentences). Each with one comprehension question in Spanish with 3 options; vary the answer position.'
                  f' This is version {n}: choose topics different from shopping and weather if n > 1.')
    # lo de las versiones anteriores no se repite: si no, el punto de control mide memoria, no avance
    prev = [json.loads(p.read_text()) for p in sorted((ROOT / 'content').glob('diagnostico-*.json'))
            if p.stem != f'diagnostico-{n}']
    if prev:
        used = sorted({w['w'] for d in prev for w in d['words']})
        prompt.append('\nDo NOT reuse any of these words (used in earlier versions): ' + ', '.join(used))
        prompt.append('Do NOT reuse or paraphrase these earlier clips; new situations and new people:\n'
                      + '\n'.join(f"- {c['no']}" for d in prev for c in d['listening']))
    prompt.append('Never use the names Ingrid, Mateo, Siri or Lars (they belong to the course story).')
    res = claude.ask('\n'.join(prompt), SYSTEM, SCHEMA)
    rank = norsk.freq_rank()
    pseudo = [p for p in res['pseudo'] if p.lower() not in rank][:10]   # una «inventada» que existe no vale
    if len(pseudo) < 8:
        sys.exit(f'solo {len(pseudo)} palabras inventadas que no existan')
    words = [{'w': w['w'], 'es': w['es'], 'band': i, 'real': True} for i, b in enumerate(res['bands']) for w in b]
    words += [{'w': p, 'real': False} for p in pseudo]
    random.Random(n).shuffle(words)
    for c in res['listening']:
        c['speed'] = 1.1 if c['level'] == 'A1' else 1.0
    dg = {'id': f'diagnostico-{n}', 'n': n, 'bands': BANDS, 'words': words, 'listening': res['listening'],
          'speaking': {'q_no': 'Hei! Fortell litt om deg selv. Hva heter du, hvor kommer du fra, hvor bor du, og hva jobber du med?',
                       'q_es': 'Cuéntame un poco de ti: cómo te llamas, de dónde eres, dónde vives y en qué trabajas.',
                       'limit': 45}}
    out = ROOT / 'content' / f'diagnostico-{n}.json'
    out.write_text(json.dumps(dg, ensure_ascii=False, indent=1) + '\n')
    print(out, len(words), 'palabras,', len(pseudo), 'inventadas')


if __name__ == '__main__':
    main()
