#!/usr/bin/env python3
"""Pruebas de la hora del aviso (server/aviso.py), sin red.   venv/bin/python build/test_aviso.py"""
import datetime as dt, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
# las horas por defecto, aunque el .env diga otras
os.environ.update(SNAKK_AVISO_ANTES='75', SNAKK_AVISO_HORA='22:30', SNAKK_AVISO_DESDE='20:30', SNAKK_AVISO_HASTA='23:00')
import aviso   # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok ' if ok else 'MAL'} {name}: {got!r}" + ('' if ok else f' (esperaba {want!r})'))


def at(h, m=0):
    return dt.datetime(2026, 11, 5 if h > 4 else 6, h, m)


def habit(h, m):
    return (h - 4) % 24 * 60 + m


DAY = {'date': '2026-11-05'}
med = {**DAY, 'habit_min': habit(0, 10)}
check('costumbre 00:10 → antes de las 22:55, nada', aviso.toca(med, at(22, 45), {}), None)
check('costumbre 00:10 → a las 22:55, la nota', aviso.toca(med, at(22, 55), {}), 'first')
check('…una sola vez', aviso.toca(med, at(23, 15), {'day': '2026-11-05', 'first': 'x'}), None)
check('una hora después, el último', aviso.toca(med, at(23, 55), {'day': '2026-11-05', 'first': 'x'}), 'last')
check('…y ya no más', aviso.toca(med, at(0, 30), {'day': '2026-11-05', 'first': 'x', 'last': 'y'}), None)
check('lo mandado ayer no cuenta hoy', aviso.toca(med, at(22, 55), {'day': '2026-11-04', 'first': 'x', 'last': 'y'}), 'first')
check('sin costumbre → 22:30', aviso.toca({**DAY, 'habit_min': None}, at(22, 30), {}), 'first')
check('sin costumbre → no antes', aviso.toca({**DAY, 'habit_min': None}, at(22, 15), {}), None)
early = {**DAY, 'habit_min': habit(18, 0)}
check('quien practica pronto: no antes de las 20:30', aviso.toca(early, at(20, 15), {}), None)
check('…a las 20:30, sí', aviso.toca(early, at(20, 30), {}), 'first')
late = {**DAY, 'habit_min': habit(2, 0)}
check('quien practica tarde: como muy tarde a las 23:00', aviso.toca(late, at(23, 0), {}), 'first')
check('a las 03:00 todavía el mismo día, sin perderlo', aviso.toca(late, at(3, 0), {}), 'last')
print('FALLOS:', fails)
sys.exit(1 if fails else 0)
