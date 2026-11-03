#!/usr/bin/env python3
"""Prueba server/lex.py con palabras reales contra la base de verdad. No escribe nada.

Las comprobaciones son lingüísticas, no de esquema: si un día se reconstruye la base con otra fuente, «gikk» tiene que
seguir viniendo de «gå» y «boka» tener tono 1.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'server'))
import lex  # noqa: E402

FALLOS = []


def ok(cond, msg):
    print(('  ok  ' if cond else 'FALLO ') + msg)
    if not cond:
        FALLOS.append(msg)


def ensena(form):
    print(f'{form}:')
    for r in lex.lemmas(form)[:6]:
        print(f"    lema {r['lemma']:<12} {r['pos']:<6} {r['feats']:<28} [{r['src']}]")
    for r in lex.pron(form)[:4]:
        print(f"    /{r['ipa']}/  {r['nofabet']:<24} tono {r['tone']}, {r['syllables']} síl.  {r['pos']} ({r['style']})")


def main():
    if not lex.available():
        print(f'se salta: no está la base ({lex.PATH}); se construye con build/data/lex_build.py (ver el README)')
        return
    for w in ('boka', 'gikk', 'kjøkken', 'bønner', 'hva', 'ikke', 'var', 'det', 'jeg', 'Han', 'Oslo'):
        ensena(w)
    print()
    lem = lambda w: {r['lemma'] for r in lex.lemmas(w)}
    ok('bok' in lem('boka'), 'boka → bok')
    ok(lex.lemmas('gikk')[0]['lemma'] == 'gå' and lex.lemmas('gikk')[0]['pos'] == 'VERB', 'gikk → gå, verbo')
    ok(lem('kjøkken') == {'kjøkken'}, 'kjøkken → kjøkken')
    ok('bønne' in lem('bønner') and 'bonde' not in lem('bønner'), 'bønner → bønne, no bonde')
    ok('bonde' in lem('bønder'), 'bønder → bonde')
    ok(lex.lemmas('hva')[0]['pos'] == 'PRON', 'hva: pronombre (falta en la Ordbank 2026, viene de la de 2005)')
    ok(lex.lemmas('ikke')[0]['pos'] == 'ADV', 'ikke: adverbio, no el sustantivo «ikke» de la Ordbank 2026')
    ok(lex.lemmas('var')[0]['lemma'] == 'være', 'var → være primero')
    ok(lex.lemmas('på')[0]['pos'] == 'ADP', 'på: preposición')
    ok(lex.lemmas('litt')[0]['lemma'] == 'litt', 'litt: adverbio primero, no el participio de «lite»')
    ok(lex.lemmas('skjønner')[0]['pos'] == 'VERB', 'skjønner: presente antes que el nombre de agente')
    ok(lex.lemmas('i')[0]['pos'] == 'ADP', 'i minúscula: preposición, no el pronombre antiguo «I»')
    ok(lex.pron('boka')[0]['tone'] == 1, 'boka: tono 1 (la entrada vieja con tono 2 va detrás)')
    ok(lex.pron('bønner')[0]['tone'] == 2, 'bønner: tono 2')
    ok(lex.pron('bønder')[0]['tone'] == 1, 'bønder: tono 1 (el par de tono con bønner)')
    ok(lex.pron('gikk')[0]['nofabet'] == 'J IH1 K', 'gikk: empieza por /j/')
    ok(lex.pron('kjøkken')[0]['nofabet'].startswith('KJ '), 'kjøkken: empieza por /ç/')
    ok(lex.pron('hva')[0]['nofabet'].startswith('V '), 'hva: empieza por /v/, la h no suena')
    ok(lex.pron('bilen')[0]['syllables'] == 2, 'bilen: 2 sílabas con la n silábica')
    ok(lex.syllables('hva') == 1, 'syllables(hva) = 1')
    ok(lex.syllables('Det er boka mi.') == 5, 'syllables(Det er boka mi.) = 5')
    ok(lex.syllables('xqzblorfa') == 2, 'palabra inventada: 2 por grupos de vocales')
    ok(lex.syllables('e-post') == 2, 'e-post: 2')
    ok(lex.known('boka') and lex.known('gikk') and lex.known('og') and lex.known('kjøkken'), 'known: palabras reales')
    ok(not lex.known('xqzblorfa'), 'known: inventada no')
    ok(not lex.known('ogvår'), 'known: errata de NB Uttale (fila sin categoría) no')
    ok(lex.known('Oslo') and not lex.known('Oslo', names=False), 'known: Oslo es nombre; con names=False no cuenta')
    ok(lex.is_name('Oslo') and not lex.is_name('boka'), 'is_name')
    ok(lex.lemmas('xqzblorfa') == [] and lex.pron('xqzblorfa') == [], 'desconocida: listas vacías')
    print(f'\n{len(FALLOS)} fallos' if FALLOS else '\nTodo bien')
    sys.exit(1 if FALLOS else 0)


if __name__ == '__main__':
    main()
