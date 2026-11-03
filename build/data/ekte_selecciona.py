#!/usr/bin/env python3
"""Paso 3 del banco de habla real: puntúa, elige y publica. Escribe content/ekte/clips.jsonl y www-ekte/<id>.mp3.

    ekte_selecciona.py            elige y escribe; los mp3 que ya estén no se rehacen
    ekte_selecciona.py --sin-audio    solo el JSONL y el resumen (para mirar la lista)

Dificultad: pesa sobre todo que las palabras estén arriba en NoTa, y luego la longitud y la velocidad. Es orden para
empezar, no un nivel medido. `rank` 1 = el más fácil. Los bloques de NoTa bajan un poco la dificultad. Los otros dialectos
suman 1,0: los cupos dejan pasar sus frases más fáciles y, con menos, serían el 40 % de los primeros 100 clips; así los
primeros 50 son todos del este y los demás entran poco a poco.

Cupos (van contra el total final, se repite hasta que encaja): nadie por encima del 8 %, otros dialectos ≤25 %.

Repaso a mano: build/data/ekte_fuera.txt, un id por línea con su motivo. Se leyeron las transcripciones de todos los
candidatos, antes de elegir, buscando lo que la lista de palabras de ekte_candidatos.py no ve: personas, temas
desagradables, frases que no se entienden fuera de contexto.
"""
import argparse
import collections
import contextlib
import json
import math
import re
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comun  # noqa: E402
import ekte_comun as ec  # noqa: E402
import lex  # noqa: E402
import norsk  # noqa: E402

OBJETIVO = 650
CUPO_HABLANTE = 0.08
CUPO_DIALECTO = {'n': 0.11, 't': 0.05, 'sw': 0.05, 'w': 0.03}
TOP_BLOQUES = 1000
# Los bloques de descodificación del informe, estén donde estén en la lista
BLOQUES_ESTUDIO = {'det er', 'er det', 'var det', 'har du', 'er du', 'for det', 'når du', 'jeg er', 'jeg har',
                   'ikke sant', 'vet du', 'tror jeg', 'skal du', 'har jeg'}
ACUERDO_MIN = 0.75          # palabras oídas igual o casi igual
ACUERDO_OK_MIN = 0.60       # palabras oídas exactamente igual
SNR_MIN, RECORTE_MAX, VOZ_MIN, SIL_MAX, CANALES_MAX = 15, 0.001, 0.4, 1.0, 12
RITMO = (2.0, 9.0)
# con una cresta mediana de 17,5 dB, a -18 LUFS un tercio de los clips se queda corto por el pico: -20 los deja más parejos
OBJETIVO_LUFS, PICO_MAX = -20.0, -1.5
PICO_TECHO = -0.5     # el mp3 ya hecho, tras decodificarlo
FUERA = Path(__file__).resolve().parent / 'ekte_fuera.txt'


def lee_frecuencias():
    rank = {}
    with open(comun.CONTENT / 'freq-nota.tsv', encoding='utf8') as f:
        next(f)
        for linea in f:
            w, _, r = linea.rstrip('\n').split('\t')
            rank[w] = int(r)
    return rank


def lee_bloques():
    out = {}
    with open(comun.CONTENT / 'chunks-nota.tsv', encoding='utf8') as f:
        next(f)
        for i, linea in enumerate(f):
            g, c, _, pmi = linea.rstrip('\n').split('\t')
            if g in BLOQUES_ESTUDIO or (i < TOP_BLOQUES and float(pmi) >= 1):
                out[g] = int(c)
    return out


def bloques_en(ws, bloques):
    ws = [w.lower() for w in ws]
    hallados = {' '.join(ws[i:i + n]) for n in (2, 3, 4) for i in range(len(ws) - n + 1)}
    return sorted(hallados & bloques.keys(), key=lambda g: -bloques[g])


def rangos(c, rank):
    """Puesto de cada palabra: el de la forma dicha o, si es mejor, el de la normativa. Los sitios no cuentan."""
    d, b = c['dicho'], c['bokmal']
    pares = zip(d, b) if len(d) == len(b) else ((x, x) for x in d)
    out = []
    for x, y in pares:
        if x[0].isupper():
            continue
        out.append(min(rank.get(x.lower(), 99999), rank.get(y.lower(), 99999)))
    return out


def acuerdo(c, oido):
    """Parte de palabras que el reconocedor oyó, comparando con lo dicho y con la forma normativa; la mejor de las dos."""
    mejor = (0.0, 0.0)
    for ws in {tuple(c['dicho']), tuple(c['bokmal'])}:
        a = norsk.align(' '.join(ws), oido)
        n = max(1, len(a))
        par = (sum(x['ok'] or x['near'] for x in a) / n, sum(x['ok'] for x in a) / n)
        mejor = max(mejor, par)
    return round(mejor[0], 3), round(mejor[1], 3)


def texto_legible(raw, lado):
    """La transcripción sin marcas, con la forma dicha (lado 0) o la normativa (lado 1) y su puntuación."""
    trozos = []
    for t in raw.split():
        limpio = t.strip(ec.PUNT)
        cola = t[len(t.rstrip(ec.PUNT)):]
        if limpio.startswith('%') or limpio.endswith('£') or not limpio:
            if trozos and cola:
                trozos[-1] += cola
            continue
        partes = limpio.split('\\')
        trozos.append(partes[min(lado, len(partes) - 1)].replace('_', ' ') + cola)
    return ' '.join(trozos)


def puntua(c, m, rank, bloques):
    rs = rangos(c, rank)
    n = max(1, len(rs))
    dur_voz = max(0.3, c['duration'] - (m.get('sil_ini') or 0) - (m.get('sil_fin') or 0))
    sil = sum(lex.syllables(w) for w in c['dicho'])
    bl = bloques_en(c['dicho'], bloques)
    if c['bokmal'] != c['dicho']:
        bl = list(dict.fromkeys(bl + bloques_en(c['bokmal'], bloques)))
    p = {'top500': round(sum(r <= 500 for r in rs) / n, 3), 'top1000': round(sum(r <= 1000 for r in rs) / n, 3),
         'top2000': round(sum(r <= 2000 for r in rs) / n, 3), 'rarest_rank': max(rs, default=0),
         'n_words': len(c['dicho']), 'syllables': sil, 'syll_per_s': round(sil / dur_voz, 2), 'chunks': bl}
    p['difficulty'] = round(3 * (1 - p['top500']) + 2 * (1 - p['top2000']) + 0.08 * p['n_words']
                            + 0.15 * max(0, p['syll_per_s'] - 5) - 0.1 * min(len(bl), 3)
                            + (1.0 if c['dialect'] != 'e' else 0), 3)
    return p


def motivo_fuera(c, m, p, ac):
    if 'error' in m:
        return 'error de lectura'
    if ac[0] < ACUERDO_MIN or ac[1] < ACUERDO_OK_MIN:
        return 'el reconocedor no oye lo mismo'
    if m.get('corto') or m['snr_db'] < SNR_MIN:
        return 'ruido de fondo'
    if m['recorte'] > RECORTE_MAX:
        return 'recortado'
    if m['voz_parte'] < VOZ_MIN or (m['sil_ini'] or 0) > SIL_MAX or (m['sil_fin'] or 0) > SIL_MAX:
        return 'mucho silencio'
    if abs(m['canales_db'][0] - m['canales_db'][-1]) > CANALES_MAX:
        return 'canales desiguales'
    if not RITMO[0] <= p['syll_per_s'] <= RITMO[1]:
        return 'ritmo imposible (mal segmentado)'
    if p['n_words'] == 2 and len(set(w.lower() for w in c['dicho'])) == 1:
        return 'palabra repetida'
    return None


def elige(validos):
    """Del más fácil al más difícil, respetando cupos; se repite con el total real hasta que los cupos encajan."""
    total = OBJETIVO
    for _ in range(8):
        cupo_h = max(1, math.floor(CUPO_HABLANTE * total))
        cupos = {d: max(1, math.floor(f * total)) for d, f in CUPO_DIALECTO.items()}
        por_h, por_d, vistos, elegidos = collections.Counter(), collections.Counter(), set(), []
        for c in validos:
            clave = ' '.join(w.lower() for w in c['dicho'])
            if clave in vistos or por_h[c['speaker']] >= cupo_h:
                continue
            if c['dialect'] in cupos and por_d[c['dialect']] >= cupos[c['dialect']]:
                continue
            elegidos.append(c)
            vistos.add(clave)
            por_h[c['speaker']] += 1
            por_d[c['dialect']] += 1
            if len(elegidos) >= OBJETIVO:
                break
        if len(elegidos) == total:
            break
        total = len(elegidos)
    return elegidos


def mide_volumen(entrada, datos=None):
    """(LUFS, pico en dBFS) tras pasar a mono. El mono va DENTRO del filtro: con `-ac 1` fuera, ebur128 mide el estéreo y
    el pico sale 3 dB por debajo del real, porque ffmpeg suma los dos canales iguales a 0,707 cada uno."""
    med = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', entrada, '-af',
                          'aformat=channel_layouts=mono,ebur128=peak=sample', '-f', 'null', '-'],
                         input=datos, capture_output=True, check=True).stderr.decode('utf8', 'replace')
    return float(re.findall(r'I:\s+(-?[\d.]+) LUFS', med)[-1]), float(re.findall(r'Peak:\s+(-?[\d.]+) dBFS', med)[-1])


def codifica(z, c, destino):
    """Mide y aplica una ganancia fija, sin compresor: es habla real, no se toca la dinámica. Manda el pico si la frase
    no llega al objetivo sin pasarse. Se vuelve a medir el mp3 ya hecho, porque el códec también puede subir el pico.
    Fundidos mínimos para que no haya clic."""
    wav = z.read(c['file'])
    i, pico = mide_volumen('pipe:0', wav)
    g = min(OBJETIVO_LUFS - i, PICO_MAX - pico)
    d = c['duration']
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix('.tmp.mp3')
    for _ in range(4):
        af = (f'aformat=channel_layouts=mono,volume={g:.2f}dB,afade=t=in:d=0.015,'
              f'afade=t=out:st={max(0, d - 0.03):.3f}:d=0.03')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', 'pipe:0', '-af', af, '-b:a', '64k', str(tmp)],
                       input=wav, check=True)
        _, salida = mide_volumen(str(tmp))
        if salida <= PICO_TECHO:
            break
        g -= salida - PICO_TECHO + 0.1
    tmp.replace(destino)
    return round(i, 1), round(g, 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--sin-audio', action='store_true')
    a = ap.parse_args()
    rank, bloques = lee_frecuencias(), lee_bloques()
    candidatos = {}
    for linea in open(ec.CANDIDATOS, encoding='utf8'):
        c = json.loads(linea)
        candidatos[c['id']] = c
    asr = {json.loads(x)['id']: json.loads(x) for x in open(ec.ASR, encoding='utf8')}
    fuera_mano, fuera_prefijos = {}, {}
    if FUERA.exists():
        for linea in FUERA.read_text(encoding='utf8').splitlines():
            if linea.strip() and not linea.startswith('#'):
                id_, _, motivo = linea.partition(' ')
                if id_.endswith('*'):
                    fuera_prefijos[id_[:-1]] = motivo.strip()
                else:
                    fuera_mano[id_] = motivo.strip()
    for id_ in candidatos:
        for prefijo, motivo in fuera_prefijos.items():
            if id_.startswith(prefijo):
                fuera_mano[id_] = motivo
    motivos, validos, acuerdos = collections.Counter(), [], {}
    for id_, c in candidatos.items():
        m = asr.get(id_)
        if m is None:
            motivos['sin oír todavía'] += 1
            continue
        p = puntua(c, m, rank, bloques)
        ac = acuerdo(c, m.get('asr', ''))
        acuerdos[id_] = ac
        mot = 'a mano: ' + fuera_mano[id_] if id_ in fuera_mano else motivo_fuera(c, m, p, ac)
        if mot:
            motivos[mot.split(':')[0]] += 1
            continue
        validos.append({**c, **p, 'medida': m, 'acuerdo': ac})
    validos.sort(key=lambda c: (c['difficulty'], c['id']))
    elegidos = elige(validos)
    elegidos.sort(key=lambda c: (c['difficulty'], c['id']))
    ec.SALIDA.parent.mkdir(parents=True, exist_ok=True)
    z = None if a.sin_audio else zipfile.ZipFile(ec.ZIP)
    es = {}
    if ec.ES.exists():
        es = {x['id']: x['es'] for x in map(json.loads, open(ec.ES, encoding='utf8'))}
    with (ec.pesado() if z else contextlib.nullcontext()), open(ec.SALIDA, 'w', encoding='utf8') as f:
        for i, c in enumerate(elegidos, 1):
            m = c['medida']
            mp3 = ec.AUDIO / f"{c['id']}.mp3"
            lufs = None
            if z and not (mp3.exists() and mp3.stat().st_size):
                lufs, _ = codifica(z, c, mp3)
            r = {'id': c['id'], 'rank': i, 'difficulty': c['difficulty'],
                 'transcript': c['transcript'],                     # tal cual el corpus, con «dokker\dere»
                 'spoken': texto_legible(c['transcript'], 0),       # lo dicho, con la forma de dialecto
                 'bokmal': texto_legible(c['transcript'], 1),       # lo mismo en bokmål normativo
                 'es': es.get(c['id'], ''),                         # ekte_traduce.py; vacío si aún no se ha hecho
                 'dialect_forms': [{'spoken': x, 'bokmal': y} for x, y in c['pares']],
                 'speaker': c['speaker'], 'gender': c['gender'], 'dialect': c['dialect'],
                 'source': c['source'], 'source_type': c['source_type'], 'duration': c['duration'],
                 'n_words': c['n_words'], 'syllables': c['syllables'], 'syll_per_s': c['syll_per_s'],
                 'top500': c['top500'], 'top1000': c['top1000'], 'top2000': c['top2000'],
                 'rarest_rank': c['rarest_rank'], 'chunks': c['chunks'],
                 'asr_text': m.get('asr', ''), 'asr_match': c['acuerdo'][0], 'asr_exact': c['acuerdo'][1],
                 'asr_pass': True,
                 # palabras de `bokmal` (por posición) que el reconocedor no oyó igual: no son buena respuesta de un dictado
                 'asr_doubt': [n for n, x in enumerate(norsk.align(texto_legible(c['transcript'], 1), m.get('asr', '')))
                               if not x['ok']],
                 'snr_db': m['snr_db'], 'audio': f"www-ekte/{c['id']}.mp3"}
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    if z:
        # Los mp3 de clips que ya no están en la lista sobran: el repaso a mano y los cupos pueden cambiarla.
        vivos = {f"{c['id']}.mp3" for c in elegidos}
        for sobra in ec.AUDIO.glob('*.mp3'):
            if sobra.name not in vivos:
                sobra.unlink()
    print('sin traducir:', sum(c['id'] not in es for c in elegidos))
    print(f'{len(candidatos)} candidatos, {len(asr)} oídos; válidos {len(validos)}; elegidos {len(elegidos)}')
    print('fuera por:', dict(motivos))
    por_d = collections.Counter(c['dialect'] for c in elegidos)
    por_h = collections.Counter(c['speaker'] for c in elegidos)
    total = max(1, len(elegidos))
    print('por dialecto:', {k: f'{v} ({100 * v / total:.0f} %)' for k, v in por_d.most_common()})
    print(f'{len(por_h)} hablantes; los que más:', [(k, f'{100 * v / total:.1f} %') for k, v in por_h.most_common(5)])
    print('género:', collections.Counter(c['gender'] for c in elegidos).most_common())
    print('duración total (min):', round(sum(c['duration'] for c in elegidos) / 60, 1))
    if asr:
        vals = sorted(a[0] for a in acuerdos.values())
        print('acuerdo con el reconocedor en los oídos: mediana', vals[len(vals) // 2], '; ≥0,75:',
              f'{100 * sum(v >= 0.75 for v in vals) / len(vals):.0f} %')


if __name__ == '__main__':
    main()
