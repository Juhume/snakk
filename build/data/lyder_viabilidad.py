#!/usr/bin/env python3
"""¿Da NB Tale para un banco HVPT? Cuenta, por contraste, los pares mínimos reales con tokens de ≥4 lectores nativos del
este en CADA miembro. Solo mira la anotación (nbtale_tokens.jsonl, de lyder_anota.py); no toca audio.

Los pares salen de dos sitios: la lista pedida (y los pares filtrados de las notas del estudio) y, sin lista, de
NB Uttale: dos palabras presentes en el corpus con la misma pronunciación del este salvo un fonema del contraste.
«--todos» repite el recuento con los 260 nativos de todo el país: otra zona, otras vocales, pero da la medida de lo que
se pierde por exigir el este.

Escribe lyder_viabilidad.json en data/ y una tabla por la salida estándar.
"""
import argparse
import collections
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'server'))
import comun  # noqa: E402
import lex  # noqa: E402

TOK = comun.NORSK / 'nbtale_tokens.jsonl'
SALIDA = comun.NORSK / 'lyder_viabilidad.json'
UMBRAL = 4

# clase: lo que se sustituye; dos fonemas de la misma tupla forman contraste
CONTRASTES = {
    'i/y/ʉ': [('II', 'YY', 'UU'), ('IH', 'YH', 'UH')],
    'o/å/ø': [('OO', 'OA', 'OE'), ('OH', 'OAH', 'OEH')],
    'æ/ɛ/a': [('AE', 'EE', 'AA'), ('AEH', 'EH', 'AH')],
    'duración': [('AA', 'AH'), ('EE', 'EH'), ('II', 'IH'), ('OO', 'OH'), ('UU', 'UH'), ('YY', 'YH'), ('OA', 'OAH'),
                 ('OE', 'OEH'), ('AE', 'AEH')],
    'aspiración': [('T', 'D'), ('K', 'G'), ('P', 'B')],
    'h': [('H', None)],
    'v/b': [('V', 'B')],
}
# Los ejemplos del encargo y las listas filtradas de noruego_para_hispanohablantes.md
PEDIDOS = {
    'i/y/ʉ': ['ti ty tu', 'lire lyre', 'kyss kiss', 'sy si su', 'ni ny', 'by bi bu', 'bitte bytte', 'stikker stykker',
              'trikk trykk', 'gitt gutt', 'sikker sukker', 'sint sunt', 'full fyll', 'lukke lykke', 'lus lys', 'tur tyr',
              'sur syr'],
    'o/å/ø': ['sto stå', 'slo slå', 'lo lå', 'stor står', 'bot båt', 'for får', 'før får', 'møte måte', 'møtte måtte',
              'rød råd', 'sønn sånn', 'hør hår', 'øret året', 'sør sår', 'løs lås', 'bor bør', 'ost øst', 'do dø', 'spor spør',
              'for før', 'fort ført', 'bo bå bø', 'to tå tø'],
    'æ/ɛ/a': ['vær var', 'klær klar', 'svær svar', 'være vare', 'bære bare', 'svært svart', 'der dør', 'her hør', 'ser sør',
              'hest høst', 'lese løse', 'sa så', 'la lå', 'ga gå', 'sær ser sar', 'bær ber bar'],
    'duración': ['tak takk', 'måte måtte', 'tale talle', 'hat hatt', 'lege legge', 'vin vinn', 'fine finne', 'mine minne',
                 'møte møtte', 'hvit hvitt', 'søt søtt', 'dit ditt', 'sum summ', 'bil bill', 'ris riss', 'lese lesse'],
    'aspiración': ['da ta', 'gul kul', 'bil pil', 'dår tår', 'dro tro', 'di ti', 'do to', 'dør tør', 'datt tatt', 'hende hente',
                   'gult kult', 'gikk kikk', 'lege leke', 'bar par', 'gå kå', 'bære pære'],
    'h': ['er her', 'år hår', 'eller heller', 'øre høre', 'øy høy', 'ånd hånd', 'ei hei', 'oppe hoppe', 'opp hopp',
          'året håret', 'ender hender', 'ar har', 'ver her'],
    'v/b': ['vil bil', 'var bar', 'vest best', 'vare bare', 'vi bi', 'være bære', 'vær bær', 'vite bite', 'vakt bakt',
            'voksen boksen', 'vet bet'],
}


def fonemas(nofabet):
    return [p.rstrip('0123') for p in nofabet.split()]


def pares_de_contraste(palabras, grupos):
    """Pares (a, b) de `palabras` con una sola diferencia entre dos fonemas de un mismo grupo, en la pronunciación del este."""
    prons = {}
    for w in palabras:
        ps = {tuple(fonemas(p['nofabet'])) for p in lex.pron(w) if not p['pos'].startswith('PM')}
        if ps:
            prons[w] = ps
    # índice: pronunciación con un hueco → [(palabra, fonema)]
    huecos = collections.defaultdict(set)
    fon_clase = collections.defaultdict(set)
    for ci, g in enumerate(grupos):
        for f in g:
            if f:
                fon_clase[f].add(ci)
    for w, ps in prons.items():
        for pr in ps:
            for i, f in enumerate(pr):
                for ci in fon_clase.get(f, ()):
                    huecos[(ci, pr[:i], pr[i + 1:])].add((w, f))
            # contraste con cero: solo al principio de palabra (er/her)
            for ci, g in enumerate(grupos):
                if None in g:
                    huecos[(ci, (), pr)].add((w, None))
    fuera = set()
    for grupo in huecos.values():
        for (a, fa), (b, fb) in itertools.combinations(sorted(grupo, key=str), 2):
            if fa != fb and a != b:
                fuera.add(tuple(sorted((a, b))))
    return fuera


def carga(solo_este=True):
    f = open(TOK, encoding='utf8')
    habl = json.loads(f.readline())['hablantes']
    pal = collections.defaultdict(set)
    for linea in f:
        t = json.loads(linea)
        if habl[t['sp']]['este'] or not solo_este:
            pal[t['w']].add(t['sp'])
    return pal, habl


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--todos', action='store_true', help='cuenta también los nativos de todo el país')
    a = ap.parse_args()
    este, _ = carga(True)
    todos, _ = carga(False)
    n_este = {w: len(v) for w, v in este.items()}
    n_todos = {w: len(v) for w, v in todos.items()}
    con4 = [w for w, n in n_este.items() if n >= UMBRAL]
    con1 = list(n_este)
    print(f'palabras con tokens del este: {len(con1)}; con ≥{UMBRAL} hablantes: {len(con4)}')
    res = {}
    for c, grupos in CONTRASTES.items():
        pares4 = sorted(pares_de_contraste(con4, grupos),
                        key=lambda p: -min(n_este[p[0]], n_este[p[1]]))
        pares_debil = sorted(p for p in pares_de_contraste(con1, grupos) if p not in pares4)
        pedidos = []
        for s in PEDIDOS[c]:
            ws = s.split()
            pedidos.append({'set': s, 'este': [n_este.get(w, 0) for w in ws], 'todos': [n_todos.get(w, 0) for w in ws],
                            'cumple': all(n_este.get(w, 0) >= UMBRAL for w in ws)})
        res[c] = {'pares_uttale_con4': [{'a': p[0], 'b': p[1], 'este': [n_este[p[0]], n_este[p[1]]],
                                         'todos': [n_todos[p[0]], n_todos[p[1]]]} for p in pares4],
                  'pares_uttale_algun_token': len(pares_debil), 'pedidos': pedidos}
        print(f'\n== {c}: {sum(x["cumple"] for x in pedidos)}/{len(pedidos)} de los pedidos con ≥{UMBRAL} del este; '
              f'{len(pares4)} pares de NB Uttale con ≥{UMBRAL}')
        print('  pedidos (hablantes del este/nativos de todo el país por miembro):')
        print('   ', '; '.join(f"{x['set']} {'/'.join(map(str, x['este']))} [{'/'.join(map(str, x['todos']))}]"
                               for x in pedidos))
        print('  NB Uttale ≥4:', ', '.join(f"{p[0]}/{p[1]} {n_este[p[0]]}/{n_este[p[1]]}" for p in pares4[:40]))
    SALIDA.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf8')


if __name__ == '__main__':
    main()
