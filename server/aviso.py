#!/usr/bin/env python3
"""Avisos de Snakk por Telegram, con la API de bots directamente (TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID). Opcional.

  aviso.py            cada 15 min (deploy/systemd/snakk-aviso.timer): decide si toca
  aviso.py --ya       lo manda ahora si queda algo por hacer, sin mirar la hora (pruebas, o un asistente que lo pida)
  aviso.py --calla    hoy ya no avisa más («hoy no me lo recuerdes»)
  aviso.py --abre     mensaje de bienvenida: ya está abierta, empieza por el punto de partida
  aviso.py --dry      lo imprime sin mandarlo

Por qué así (del estudio de diseño): un aviso que llega 60-90 min antes de la hora a la que sueles hacerlo funciona
mejor que uno fijo, y llega en forma de nota de voz del personaje con el que te toca hablar: oírla ya es noruego. Si aún no
hay costumbre, a SNAKK_AVISO_HORA. Si a la hora siguiente sigue sin hacer, un recordatorio último; antes de las 8, en
silencio. Las horas se cambian en el .env (ver .env.example).
"""
import datetime as dt, html, json, os, subprocess, sys, tempfile, urllib.parse, urllib.request, uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config   # noqa: E402 — carga el .env

ROOT = config.ROOT
BASE = config.env('SNAKK_API', f"http://127.0.0.1:{config.env('SNAKK_PORT', '8935')}/api/state").rsplit('/api/', 1)[0]
URL = config.env('SNAKK_URL', 'http://127.0.0.1:8935')   # dirección de la app tal y como la abres en el móvil (el botón)
CHAT_ID = config.env('TELEGRAM_CHAT_ID')                   # chat de Telegram al que llegan los avisos
SENT = Path((os.environ.get('SNAKK_DB') or config.DB)).parent / 'aviso.json'
ROLLOVER_H = 4


def _hora(k, default):
    """«HH:MM» → minutos desde las 04:00 del día de Snakk."""
    h, m = (int(x) for x in config.env(k, default).split(':'))
    return (h - ROLLOVER_H) % 24 * 60 + m


BEFORE_MIN = int(config.env('SNAKK_AVISO_ANTES', '75'))   # minutos antes de la hora a la que sueles practicar
DEFAULT_MIN = _hora('SNAKK_AVISO_HORA', '22:30')           # sin costumbre aún
EARLIEST, LATEST = _hora('SNAKK_AVISO_DESDE', '20:30'), _hora('SNAKK_AVISO_HASTA', '23:00')   # nunca fuera de esto
SECOND_AFTER = 60


def state():
    with urllib.request.urlopen(BASE + '/api/state', timeout=20) as r:
        return json.load(r)


def pendiente(st):
    if not st['open'] or st['today']['done']:
        return []
    falta = [it for it in st['today']['items'] if not it['done'] and not it.get('optional') and it['k'] != 'review']
    return [it for it in falta if it['k'] == 'medida'] or falta   # la medida va en lugar de lo de hoy


def minutos(now):
    return (now.hour - ROLLOVER_H) % 24 * 60 + now.minute


def toca(st, now, sent):
    """'first', 'last' o None según la hora y lo ya mandado hoy."""
    habit = st.get('habit_min')
    objetivo = DEFAULT_MIN if habit is None else max(EARLIEST, min(LATEST, habit - BEFORE_MIN))
    m = minutos(now)
    if sent.get('day') != st['date']:
        sent = {}
    if m >= objetivo + SECOND_AFTER and not sent.get('last'):
        return 'last'
    if m >= objetivo and not sent.get('first'):
        return 'first'
    return None


def texto_pendiente(st, cual):
    e = html.escape
    ep = st['today']['ep']
    lineas = [f"○ {e(it['title'])}{' — ' + e(it['sub']) if it.get('sub') else ''} · {it['min']}′" for it in pendiente(st)]
    cab = f"<b>Snakk · {e(ep['title_no'])}</b>" if ep else '<b>Snakk</b>'
    if cual == 'last':
        cab += '\nHoy cuenta hasta las 4:00.'
    extra = [racha(st)] if st.get('streak', 0) >= 2 else []
    return '\n'.join([cab, ''] + lineas + ([''] + extra if extra else []))


def racha(st):
    return f"{st['streak']} días" + (', sin reservas: si hoy no, se corta' if st.get('streak_at_risk') else '')


def boton(href=''):
    return json.dumps({'inline_keyboard': [[{'text': 'Abrir Snakk', 'url': f'{URL}/#/{href}' if href else URL}]]})


def token():
    if not CHAT_ID:
        raise SystemExit('Falta TELEGRAM_CHAT_ID: el chat de Telegram al que van los avisos (ver .env.example)')
    if not config.env('TELEGRAM_BOT_TOKEN'):
        raise SystemExit('Falta TELEGRAM_BOT_TOKEN: el token del bot que manda los avisos (ver .env.example)')
    return config.env('TELEGRAM_BOT_TOKEN')


def enviar(texto, href='', silent=False):
    data = urllib.parse.urlencode({
        'chat_id': CHAT_ID, 'text': texto, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true',
        'disable_notification': 'true' if silent else 'false', 'reply_markup': boton(href)}).encode()
    with urllib.request.urlopen(urllib.request.Request(f'https://api.telegram.org/bot{token()}/sendMessage', data=data),
                                timeout=20) as r:
        res = json.load(r)
    if not res.get('ok'):
        raise SystemExit(f'Telegram: {res}')


def nota_ogg(it):
    """La nota que abre la conversación de hoy, en el formato de las notas de voz de Telegram (ogg/opus)."""
    with urllib.request.urlopen(f"{BASE}/{it['note']}", timeout=20) as r:
        mp3 = r.read()
    p = subprocess.run(['ffmpeg', '-v', 'error', '-i', 'pipe:0', '-ac', '1', '-c:a', 'libopus', '-b:a', '32k', '-f', 'ogg', 'pipe:1'],
                       input=mp3, capture_output=True, check=True)
    return p.stdout


def enviar_voz(ogg, caption, href, silent=False):
    b = uuid.uuid4().hex
    fields = {'chat_id': CHAT_ID, 'caption': caption, 'parse_mode': 'HTML', 'reply_markup': boton(href),
              'disable_notification': 'true' if silent else 'false'}
    body = b''.join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
    body += f'--{b}\r\nContent-Disposition: form-data; name="voice"; filename="snakk.ogg"\r\nContent-Type: audio/ogg\r\n\r\n'.encode()
    body += ogg + f'\r\n--{b}--\r\n'.encode()
    req = urllib.request.Request(f'https://api.telegram.org/bot{token()}/sendVoice', data=body,
                                 headers={'Content-Type': f'multipart/form-data; boundary={b}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.load(r)
    if not res.get('ok'):
        raise SystemExit(f'Telegram: {res}')


def mandar(st, cual, dry, silent):
    habla = next((it for it in pendiente(st) if it['k'] == 'speak' and it.get('note')), None)
    if cual == 'first' and habla:
        e = html.escape
        caption = f"<b>{e(habla['title'])}</b>{' · ' + e(habla['place']) if habla.get('place') else ''}\n{e(habla['sub'])}"
        if st.get('streak_at_risk'):   # solo cuando importa: el resto de los días, la nota basta
            caption += '\n\n' + racha(st)
        ogg = nota_ogg(habla)
        if dry:
            print(f"[voz {len(ogg)} B]", habla['note'], '\n' + caption)
            return
        enviar_voz(ogg, caption, '' if any(i['k'] == 'listen' for i in pendiente(st)) else habla['href'], silent)
    else:
        txt = texto_pendiente(st, cual)
        if dry:
            print(txt)
            return
        enviar(txt, silent=silent)
    print('enviado', cual)


def guarda(sent):
    with tempfile.NamedTemporaryFile('w', dir=SENT.parent, delete=False) as f:
        json.dump(sent, f)
    os.replace(f.name, SENT)


def main():
    dry = '--dry' in sys.argv
    if '--abre' in sys.argv:
        txt = ('<b>Snakk ya está abierta</b> 🇳🇴\nNoruego para hablar y entender, 15 minutos al día.\n\n'
               'Hoy, solo el punto de partida (8 min): qué palabras sabes, cuatro audios y presentarte en voz alta. '
               'Dentro de un mes lo repites y ves la diferencia.')
        print(txt) if dry else enviar(txt)
        return
    st = state()
    now = dt.datetime.fromisoformat(st['now'])
    sent = json.loads(SENT.read_text()) if SENT.exists() else {}
    if sent.get('day') != st['date']:
        sent = {'day': st['date']}
    if '--calla' in sys.argv:
        sent.update(first=now.isoformat(), last=now.isoformat())
        guarda(sent)
        print('hoy ya no aviso')
        return
    if not pendiente(st):
        print('nada que avisar')
        return
    cual = 'first' if '--ya' in sys.argv else toca(st, now, sent)
    if not cual:
        print('aún no toca')
        return
    mandar(st, cual, dry, silent=now.hour < 8)
    if not dry and '--ya' not in sys.argv:
        sent[cual] = now.isoformat()
        if cual == 'last':
            sent['first'] = sent.get('first') or now.isoformat()
        guarda(sent)


if __name__ == '__main__':
    main()
