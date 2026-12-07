"""El perfil del alumno: lo único de Snakk que habla de una persona concreta.

Lo leen los prompts (episodios, conversaciones, el Tur, el corrector) para que los personajes pregunten por TU vida, y el
reconocedor y las voces para no destrozar tus nombres. Vive en `config/perfil.md` (fuera de git); si no existe, se usa
`config/perfil.example.md`. SNAKK_PERFIL apunta a otro fichero. Se lee al arrancar: tras cambiarlo, reinicia el servidor.

Formato: unas líneas «clave: valor» y, tras «## Sobre mí», texto libre en tercera persona.
  nombre:     cómo te llaman los personajes
  nombres:    nombres propios de tu vida (ciudad, barrio, equipo…), separados por comas; el comprobador de vocabulario
              los acepta aunque no estén en el diccionario noruego
  pronuncia:  cómo los dice bien una voz noruega, «Jorge=Horhe, Cáceres=Kaseres»; el reconocedor suele escribirlos así
  trato:      masculino, femenino o neutro: la concordancia del español que se te dirige
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'server'))
import config  # noqa: E402 — carga el .env (SNAKK_PERFIL puede venir de ahí)
_CAMPO = re.compile(r'^(nombre|nombres|pronuncia|trato)\s*:[ \t]*(.*)$', re.M)


def ruta():
    if config.env('SNAKK_PERFIL'):
        return Path(config.env('SNAKK_PERFIL'))
    propio = ROOT / 'config' / 'perfil.md'
    return propio if propio.exists() else ROOT / 'config' / 'perfil.example.md'


def _lee():
    try:
        txt = ruta().read_text(encoding='utf-8')
    except OSError:
        txt = ''
    cabeza, _, cuerpo = txt.partition('## Sobre mí')
    campos = {k: v.strip() for k, v in _CAMPO.findall(cabeza)}
    return campos, cuerpo.strip()


_campos, SOBRE = _lee()
NOMBRE = _campos.get('nombre', '')
NOMBRES = list(dict.fromkeys(n for n in [NOMBRE] + [x.strip() for x in _campos.get('nombres', '').split(',')] if n))
PRONUNCIA = dict(p.split('=', 1) for p in (x.strip() for x in _campos.get('pronuncia', '').split(',')) if '=' in p)
PRONUNCIA = {k.strip(): v.strip() for k, v in PRONUNCIA.items() if k.strip() and v.strip()}
TRATO = _campos.get('trato', 'masculino').lower()


def palabras():
    """Cada palabra de tus nombres, en minúsculas («Las Palmas» → las, palmas): las que el comprobador deja pasar."""
    return {w.lower() for n in NOMBRES for w in n.split()}


def texto():
    """El perfil para un prompt."""
    cab = f'Name: {NOMBRE}' if NOMBRE else 'Name: (not given)'
    return f'{cab}\n{SOBRE}' if SOBRE else cab


def trato():
    """Una línea para los prompts, que dicen «he» por abreviar."""
    if TRATO.startswith('fem'):
        return ('The learner is a woman: these instructions say «he» for short. In Spanish, address her with feminine '
                'agreement.')
    if TRATO.startswith('neu'):
        return ('These instructions say «he» for short. The learner prefers gender-neutral Spanish: avoid gendered '
                'adjectives and participles when addressing them.')
    return ''


def oidos():
    """Cómo puede escribir el reconocedor tus nombres: «horhe» = Jorge."""
    return [f'«{v.lower()}» = {k}' for k, v in PRONUNCIA.items()]
