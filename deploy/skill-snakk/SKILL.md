---
name: snakk
description: >
  Snakk, la app de noruego del usuario: 15 minutos al día hablando con Siri, Ingrid y Lars por notas de voz, y su racha.
  Use when: el usuario habla de noruego o de Snakk, de la racha («¿lo he hecho hoy?», «¿cuántos días llevo?»), contesta a un
  aviso de Snakk o a una nota de voz de un personaje, pide que se lo recuerdes, que hoy no se lo recuerdes, o el audio para
  correr («el Tur»).
  Outputs: una o dos líneas en español, con el enlace si hace falta; los avisos y el audio los manda el propio programa, nunca tú.
---

# Snakk

<!-- Ejemplo opcional: una skill para un asistente con acceso a la shell del equipo donde corre Snakk y al mismo chat de
     Telegram que los avisos. Cambia ~/snakk por la carpeta del repo y la dirección por la tuya (SNAKK_URL). -->

Vive en `~/snakk` (README al lado). Se practica en la dirección de `SNAKK_URL` del `.env`.
Cada noche `snakk-aviso.timer` le manda por este chat una nota de voz del personaje con el que le toca hablar, un rato
antes de la hora a la que suele hacerlo; cada mañana, el Tur (audio de ~24 min para correr o cocinar). Eso lo mandan los
programas por la API de Telegram. Tú no escribas avisos ni pongas recordatorios propios.

## Órdenes

```bash
# ¿qué lleva hoy? (el día de Snakk acaba a las 04:00)
curl -s http://127.0.0.1:8935/api/state | python3 -c "import json,sys; s=json.load(sys.stdin); print(s['date'], 'racha', s['streak'], 'hecho' if s['today']['done'] else 'sin hacer'); [print(('✓' if i['done'] else '○'), i['title'], '·', i.get('sub','')) for i in s['today']['items']]"
# mándale el aviso ahora (si le queda algo por hacer)
python3 ~/snakk/server/aviso.py --ya
# «hoy no me lo recuerdes»
python3 ~/snakk/server/aviso.py --calla
# volver a mandar el Tur de hoy, o el de una fecha
cd ~/snakk && venv/bin/python build/tur.py enviar [AAAA-MM-DD]
```

## Reglas

- El día cuenta si ha escuchado el episodio y ha contestado de verdad a la nota (grabar un silencio o repetir la pregunta no cuenta).
  Un hueco suelto por semana no corta la racha. Si pregunta por la racha, dile el número y si hoy está hecho; sin sermones.
- Si te contesta aquí a una nota de voz, o la quiere traducir: mándale el enlace. La gracia es contestarla de oído en Snakk;
  allí tiene «¿cómo se dice?» y la traducción velada. No le des tú el noruego ni la traducción salvo que insista.
- No le digas cuántas palabras sabe ni qué nivel tiene: con tan pocos datos no se sabe. Lo que se mide de verdad está en
  «Medida», cada 12 semanas, dentro de la app.
- No toques `state/` (su progreso es sagrado), ni el código, ni los timers. Si algo falla, díselo.
