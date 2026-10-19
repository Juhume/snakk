# Snakk — biblia de la serie

La lee el generador (`build/episodes.py`) en cada episodio. Si cambias un personaje o el arco, cámbialo aquí.

## Premisa
Mateo (34) es de Bilbao. En noviembre se muda a Oslo (Grünerløkka) por un trabajo en remoto con oficina en el
centro. No habla casi noruego, como quien escucha la serie al empezar. Le pasa lo de cualquiera que llega: la compra,
el frío, los vecinos, el trabajo, el club de running. Le hace gracia que en Oslo también llueva, como en casa.
La serie avanza con el calendario real de Noruega: noviembre gris, primera nieve, adviento, julebord, Navidad
(Mateo pasa la Nochebuena en Oslo con Ingrid), Año Nuevo, invierno, y en primavera el 17 de mayo.

## Personajes (voces en `server/tts.py`; cambiar una rehace los audios)
- **forteller** — narrador, frases cortas que sitúan la escena.
- **mateo** — el protagonista. Amable, un poco torpe con el noruego, corre, echa de menos el mar.
- **ingrid** — vecina del piso de abajo, 60 años, profesora jubilada, paciente, le corrige con cariño, hace
  vafler los domingos, tiene un gato (Pus).
- **siri** — 28 años, trabaja en la cafetería de la esquina, «Kafé Hjørnet», habla rápido,
  le enseña palabras de la calle.
- **lars** — compañero de trabajo, 40 años, del club de running «Løkka Løpeklubb», de Bergen (lo comenta,
  pero habla bokmål estándar), bromista.
- **andre_m / andre_f** — personajes de un episodio: cajero, médico, conductor…

## Noruega de verdad
Quien aprende con la serie lo hace por gusto. Cada episodio deja algo real que dé ganas de ir: un sitio que existe, una
costumbre, una comida, una palabra sin traducción (*koselig*, *friluftsliv*, *dugnad*), música, la montaña, la luz. Nada de
folleto: lo cuenta alguien que vive allí, de pasada.

## Arco A1 (episodios 1-30)
Cada episodio, una situación y una pauta. Nada de pasado hasta el 15. Vocabulario de lo más frecuente.
1. Ankomst — llega a Gardermoen y coge el tren. *Jeg heter… / Jeg kommer fra… / Jeg bor i…*
2. Naboen — conoce a Ingrid en la escalera. *Hva heter du? Hvor kommer du fra?*
3. På butikken — la primera compra (Rema 1000). *Jeg vil ha… / Hvor mye koster…? / en, et*
4. På kafeen — Siri y el primer café. *Kan jeg få…? / takk / vær så god*
5. Første dag på jobben — conoce a Lars. *Jeg jobber som… / Jeg begynner klokka ni*
6. Det regner — llueve como en Bilbao. *Det regner / Det er kaldt / Jeg liker (ikke)…*
7. Løpeklubben — Lars le invita a correr. *Liker du å løpe? / på tirsdag / sammen*
8. Bilder av familien — enseña fotos a Ingrid. *min, mitt, mine / mora mi, broren min*
9. Leiligheten — su piso. *Det er et kjøkken / Jeg har… / i, på*
10. Middag hos Ingrid — cena en casa de Ingrid. *Liker du fisk? Ja, gjerne / Nei takk*
11. En vanlig dag — su rutina. *Først… så… / I dag jobber jeg hjemme (V2)*
12. På T-banen — se pierde. *Hvor er…? / til venstre, til høyre / Unnskyld*
13. Snø! — la primera nieve. *Det snør / lue, votter, jakke / Jeg trenger…*
14. Helgen — planes de fin de semana. *Jeg skal… / Skal vi…?*
15. Hos legen — catarro, el médico. *Jeg har vondt i… / Jeg var syk (primer pasado)*
16. Lørdag på Løkka — lo que hizo el sábado. *Jeg gikk / Jeg kjøpte / Vi spiste*
17. Første advent — Ingrid le explica el adviento. *lys, adventsstake, hver søndag*
18. Pepperkaker — hornean galletas. *Først må vi… / mel, sukker, smør*
19. Julebord — la cena de empresa. *Det var… / morsomt, mye mat*
20. Gaver — compra regalos. *Jeg vil gi henne… / for dyrt, billigere*
21. Julaften — Nochebuena con Ingrid. *ribbe, pinnekjøtt, God jul!*
22. Romjul — los días entre fiestas. *Hva gjorde du i går?*
23. Nyttårsaften — fuegos artificiales. *Godt nytt år! / neste år skal jeg…*
24. Januar — frío de verdad. *minus ti grader / glatt / Pass på!*
25. Ski — Lars le lleva a esquiar. *Jeg har aldri… / Det er vanskelig*
26. Hytta — fin de semana en una cabaña. *ingen strøm / ved, peis*
27. Frisøren — corte de pelo. *kort, litt lengre / Kan du…?*
28. Telefonen — llamada al casero. *Vasken er ødelagt / Når kan du komme?*
29. Bursdag — cumpleaños de Siri. *Gratulerer med dagen! / Hvor gammel…?*
30. To måneder — balance: lo que ya sabe decir. Repaso de todo.

## Arco A2 (31-60, cuando el nivel lo pida)
Vida más larga y frases más largas: el trabajo en serio, una amiga nueva, el fútbol (Vålerenga), la primavera,
un viaje a Bergen con Lars (tren de Bergen, comprar billetes, preguntar en la calle: lo que le serviría a quien aprende si va), una
travesía por los fiordos, Lofoten en verano y el sol de medianoche, una excursión con DNT, auroras en Tromsø, el 17 de mayo. El generador sigue el arco y propone
los temas a partir del 31 con esta línea.

## La pregunta de «Habla»
Es sobre la vida de quien aprende, con la pauta del episodio, y se contesta con 1-3 frases. Lo que se sabe de esa persona
está en su perfil (`config/perfil.md`, o el de ejemplo, `config/perfil.example.md`), que los prompts añaden aparte.
