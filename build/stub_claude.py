#!/usr/bin/env python3
"""Claude de mentira para las pruebas (SNAKK_CLAUDE=build/stub_claude.py): contesta según el esquema que le piden, al
momento y sin gastar nada. Hace lo mínimo para recorrer el camino, no para que suene bien."""
import json, os, sys

if os.path.exists(os.environ.get('SNAKK_STUB_FALLA', '/nonexistent')):   # para probar qué pasa cuando Claude no contesta
    sys.exit('stub: Claude no contesta')
args = sys.argv[1:]
schema = json.loads(args[args.index('--json-schema') + 1])
props = schema.get('properties', {})
prompt = sys.stdin.read()
if 'openers' in props:
    line = lambda no: {'no': no, 'es': '(es) ' + no}  # noqa: E731
    out = {'who': 'siri', 'place_es': 'Kafé Hjørnet',
           'goals': [{'id': 'g1', 'es': 'Pide un café', 'example_no': 'Kan jeg få en kaffe?'},
                     {'id': 'g2', 'es': 'Entérate del precio', 'example_no': 'Hvor mye koster det?'}],
           'facts': 'A coffee costs twenty kroner.', 'frame_no': 'Jeg vil ha …',
           'openers': {'free': line('Hei! Hva vil du ha?'), 'frame': line('Hei! Hva vil du ha?'),
                       'word': line('Hei! Kaffe?'), 'either': line('Hei! Vil du ha kaffe eller te?'),
                       'yesno': line('Hei! Vil du ha en kaffe?')},
           'closing': line('Ha det bra!')}
elif 'feedback_kind' in props:
    first = prompt.count('\nLearner: ') == 0   # el historial de la conversación (dialog.turn_prompt)
    hint = 'Tries on this exchange so far: 0' in prompt and 'blabla' in prompt
    out = {'understood': not hint, 'answered': not hint, 'intended_es': 'Quiero un café', 'goals_done': [] if hint else (['g1'] if first else ['g2']),
           'feedback_kind': 'hint' if hint else 'model', 'hint_es': 'Eso no lo entiendo: ¿café o té?' if hint else '',
           'better_no': 'Kan jeg få en kaffe, takk?', 'better_es': '¿Me pones un café, por favor?', 'why_es': 'Falta «en»', 'tag': 'gender_article',
           'reply_no': '' if hint else ('En kaffe, ja! Vil du ha noe mer?' if first else 'Det koster tjue. Ha det!'), 'reply_es': '' if hint else '(es)',
           'remember_es': '', 'finished': not first and not hint,
           'suggest_no': '' if hint or not first else 'Hva koster det?', 'suggest_es': '' if hint or not first else '¿Cuánto cuesta?'}
elif 'no' in props and 'es' in props:
    out = {'no': 'en kaffe med melk', 'es': 'un café con leche'}
else:
    out = {}
print(json.dumps({'structured_output': out, 'duration_ms': 10, 'modelUsage': {'stub': {}}}))
