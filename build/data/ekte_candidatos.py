#!/usr/bin/env python3
"""Paso 1 del banco de habla real: de los 12.080 segmentos de NB Samtale, los que pueden valer. No toca audio.

Fuera: lo escrito en nynorsk (la frecuencia y el léxico son de bokmål), lo solapado con el segmento vecino, otra voz,
risa, titubeos, arranques en falso, letras sueltas, cifras; los nombres que no sean sitios conocidos (no hay manera de
saber si son personas privadas y a un A1 no le sirven); y una lista de palabras de temas que no se quieren en la ruta
(violencia, sexo, muerte, enfermedad, tacos). El repaso final a mano lo hace ekte_selecciona.py con lo elegido.

Escribe data/ekte/candidatos.jsonl con lo que hace falta para puntuar y una línea de recuento por motivo.
"""
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ekte_comun as ec  # noqa: E402
import lex  # noqa: E402

DURACION = (1.5, 8.0)
# Sitios que un alumno debe poder oír aunque NB Uttale los tenga también como apellido
SITIOS_OK = {'norge', 'oslo', 'bergen', 'trondheim', 'stavanger', 'tromsø', 'danmark', 'sverige', 'finland', 'europa',
             'tyskland', 'frankrike', 'england', 'spania', 'italia', 'usa', 'amerika', 'london', 'paris', 'nord-norge',
             'vestlandet', 'østlandet', 'sørlandet', 'trøndelag', 'norden', 'nrk', 'island', 'kina', 'japan', 'russland',
             'grønland', 'sverige', 'afrika', 'asia', 'nordsjøen', 'nasjonalbiblioteket'}
# Por palabra exacta (formas) o por principio de palabra (compuestos). Solo aquí; el resto va a ojo sobre lo elegido.
TEMAS_EXACTO = {'lik', 'liket', 'likene', 'dø', 'døde', 'dødd', 'død', 'døden', 'dødt', 'rus', 'ruset', 'ran', 'pule',
                'puler', 'pulte', 'pikk', 'kuk', 'fitte', 'hore', 'tyv', 'tyver', 'fange', 'fanger', 'kniv', 'kniven',
                'lemlest', 'neger', 'homo', 'hell', 'skutt', 'skyte', 'skyter', 'skjøt', 'fengsel', 'naken', 'nakne',
                'vold', 'volden', 'voldelig', 'voldelige', 'rumpe', 'rumpa', 'angst', 'kreft', 'hiv', 'aids', 'pest', 'sex',
                'blod', 'blodet', 'slakt', 'slakter', 'slakte', 'krig', 'krigen', 'kriger', 'krigene', 'hitler', 'nazi',
                'nazister', 'nazist', 'jøde', 'jøder', 'jødene', 'rase', 'raser'}
TEMAS_PREFIJO = ('drap', 'drep', 'myrd', 'mord', 'voldt', 'overgrep', 'overfall', 'massakr', 'henrett', 'tortur', 'terror',
                 'selvmord', 'selvdrap', 'begrav', 'gravlag', 'bomb', 'våpen', 'pistol', 'gevær', 'holocaust', 'kriminel',
                 'sykdom', 'svulst', 'kolera', 'tuberkul', 'smitt', 'epidemi', 'pandemi', 'abort', 'narkoti', 'heroin',
                 'alkoholi', 'overdose', 'psykiatr', 'depresjon', 'deprimert', 'mobb', 'seksu', 'knull', 'porno', 'pedofil',
                 'prostitu', 'onani', 'samleie', 'faen', 'helvet', 'jævl', 'satan', 'dritt', 'drit', 'idiot', 'hat', 'rasis',
                 'krigs', 'okkupasjon', 'konsentrasjonsleir', 'slave')


def tema_vetado(ws):
    for w in ws:
        k = w.lower()
        if k in TEMAS_EXACTO or k.startswith(TEMAS_PREFIJO):
            # «hat» como prefijo también caza «hatt», «hater», «hatten»: la forma corriente de «ha» se salva
            if k.startswith('hat') and k not in ('hat', 'hater', 'hatet', 'hate', 'hatefull', 'hatefulle'):
                continue
            return k
    return None


def nombre_no_sitio(nombres):
    for n in nombres:
        k = n.lower()
        if k in SITIOS_OK:
            continue
        return n
    return None


def main():
    ec.TRABAJO.mkdir(parents=True, exist_ok=True)
    motivos = collections.Counter()
    salida = []
    for linea in open(ec.META, encoding='utf8'):
        r = json.loads(linea)
        d = r['duration'] or 0
        if r['orthography'] != 'bm':
            motivos['no bokmål (o ruido sin metadatos)'] += 1
        elif not DURACION[0] <= d <= DURACION[1]:
            motivos['duración'] += 1
        elif r['overlap_previous'] or r['overlap_next']:
            motivos['solapado'] += 1
        else:
            t = ec.lee_transcripcion(r['transcription'])
            if t['problemas']:
                motivos['marca de problema (%unint, %foreign…)'] += 1
            elif t['letras']:
                motivos['letras sueltas o siglas'] += 1
            elif t['falsos']:
                motivos['arranque en falso'] += 1
            elif t['titubeos']:
                motivos['titubeos'] += 1
            elif len(t['dicho']) < 2:
                motivos['menos de 2 palabras'] += 1
            elif nombre_no_sitio(t['nombres']):
                motivos['nombre propio'] += 1
            elif tema_vetado(t['dicho'] + t['bokmal']):
                motivos['tema vetado'] += 1
            else:
                motivos['candidato'] += 1
                id_ = f"{r['source_file_id']}_{r['segment_id']}"
                salida.append({'id': id_, 'file': 'nb_samtale/' + r['file_name'], 'transcript': r['transcription'].strip(),
                               'speaker': r['speaker_id'], 'gender': r['gender'], 'dialect': r['dialect'],
                               'source': r['source_file_id'], 'source_type': r['source_type'],
                               'duration': round(d, 3), 'dicho': t['dicho'], 'bokmal': t['bokmal'], 'pares': t['pares']})
    with open(ec.CANDIDATOS, 'w', encoding='utf8') as f:
        for s in salida:
            f.write(json.dumps(s, ensure_ascii=False) + '\n')
    print(dict(motivos))
    por = collections.Counter(s['dialect'] for s in salida)
    print('por dialecto', por.most_common(), 'hablantes', len({s['speaker'] for s in salida}),
          'duración total (min)', round(sum(s['duration'] for s in salida) / 60, 1))
    print(lex.available())


if __name__ == '__main__':
    main()
