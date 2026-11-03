#!/usr/bin/env python3
"""Las conversaciones de Contesta, escritas de noche (snakk-semana.timer): la primera nota tiene que estar lista al abrir.

  escenas.py ahead [--n 3]   las del episodio que toca y los siguientes, si faltan (y sus frases, si no las traen)
  escenas.py frases <ep>     añade sus frases a una escena que no las traiga (la respuesta a cada primera nota)
  escenas.py ver <ep>        imprime una escena

Se guardan junto a la BD (state/escenas, o junto a SNAKK_DB en una copia). Una que falle no para las demás: si falta
alguna, la app la escribe al abrirla, con un minuto de espera.
"""
import argparse, json, os, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config   # noqa: E402
import dialog   # noqa: E402
import plan     # noqa: E402


def ahead(n):
    db = os.environ.get('SNAKK_DB') or config.DB
    first, _ = plan.generation_target(db)
    fails = 0
    for k in range(first, first + n):
        ep = f'ep-{k:03d}'
        old = dialog.load_scene(ep)
        if old and dialog.has_aids(old):
            continue
        if old:
            fails += not frases(ep)
            continue
        if not (ROOT / 'www' / 'data' / 'episodes' / f'{ep}.json').exists():
            print(ep, 'sin episodio todavía')
            continue
        t = time.time()
        try:
            s = dialog.write_scene(ep)
            print(ep, s['who'], ' · '.join(g['es'] for g in s['goals']), f'({time.time() - t:.0f} s)', s['problems'] or '', flush=True)
        except Exception as e:  # noqa: BLE001
            fails += 1
            print(ep, 'ERROR', type(e).__name__, str(e)[:300], flush=True)
    return fails


def frases(ep):
    t = time.time()
    try:
        s = dialog.add_aids(ep)
        print(ep, 'frases:', ' · '.join(o['answer_no'] for o in s['openers'].values()), f'({time.time() - t:.0f} s)', s['problems'] or '', flush=True)
        return True
    except Exception as e:  # noqa: BLE001
        print(ep, 'ERROR frases', type(e).__name__, str(e)[:300], flush=True)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['ahead', 'ver', 'frases'])
    ap.add_argument('ep', nargs='?')
    ap.add_argument('--n', type=int, default=3)
    a = ap.parse_args()
    if a.cmd == 'ver':
        print(json.dumps(dialog.load_scene(a.ep), ensure_ascii=False, indent=1))
    elif a.cmd == 'frases':
        sys.exit(0 if frases(a.ep) else 1)
    else:
        sys.exit(1 if ahead(a.n) else 0)


if __name__ == '__main__':
    main()
