# Datos abiertos de Snakk: licencias y atribución

Comprobado el 2026-11-03 en cada ficha del catálogo de Språkbanken y en los ficheros descargados. Estos datos no van en
el repositorio: cada cual los descarga y construye para su propio uso, y ninguna de estas licencias limita eso. Lo que
importa si redistribuyes algo hecho con ellos está en la columna «Si se comparte». El texto de atribución de cada fuente va abajo, listo para una página de créditos.

| Fuente | Versión y enlace | Licencia | Dónde se usa | Si se comparte |
|---|---|---|---|---|
| Norsk Ordbank bokmål 2026 | `20260915_norsk_ordbank_nob`, [sbr-110](https://www.nb.no/sprakbanken/ressurskatalog/oai-nb-no-sbr-110/), hdl:21.11146/110 | CC BY 4.0 | `lex.sqlite` | Citar |
| Norsk Ordbank bokmål 2005 | `20220201_norsk_ordbank_nob_2005`, [sbr-5](https://www.nb.no/sprakbanken/ressurskatalog/oai-nb-no-sbr-5/), hdl:21.11146/5 | CC BY 4.0 | `lex.sqlite`, solo palabras gramaticales (`src='ordbank2005'`) | Citar |
| NB Uttale 1.0 | `e_spoken` y `e_written`, [sbr-79](https://www.nb.no/sprakbanken/ressurskatalog/oai-nb-no-sbr-79/), hdl:21.11146/79 | CC0 | `lex.sqlite` | Libre |
| NoTa-Oslo, transcripciones | [GitHub](https://github.com/humit-oslo/spoken_norwegian_resources/tree/master/transcriptions/NOTA), [ficha](http://www.tekstlab.uio.no/nota/oslo/english.html) | CC BY-NC-SA 4.0 | `freq-nota.tsv`, `chunks-nota.tsv`, `lemmas-nota.tsv`, `lemma_freq` de `lex.sqlite`, y `top500/1000/2000`, `chunks`, `rank` de `ekte/clips.jsonl` | Citar, sin fines comerciales y con la misma licencia |
| NB Samtale | `nb_samtale.zip`, [sbr-85](https://www.nb.no/sprakbanken/ressurskatalog/oai-nb-no-sbr-85/), hdl:21.11146/85 | CC0 | `ekte/clips.jsonl`, `www-ekte/*.mp3` | Libre según la ficha; ver la nota 1 |
| NB Tale | `Annotation.zip`, [sbr-31](https://www.nb.no/sprakbanken/ressurskatalog/oai-nb-no-sbr-31/), hdl:21.11146/31 | CC0 | Solo recuentos de viabilidad; audio sin bajar | Libre |
| NST ATG-database, metadatos | `metadata_no_csv.zip`, [sbr-54](https://www.nb.no/sprakbanken/ressurskatalog/oai-nb-no-sbr-54/), hdl:21.11146/54 | CC0 | Solo recuentos de viabilidad; audio sin bajar | Libre; ver la nota 2 |
| Ordbøkene | [API](https://ord.uib.no/ord_2_API.html) | CC BY 4.0 | Aún no se usa aquí | Citar |
| FrequencyWords | `content/freq-no-50k.txt`, [GitHub](https://github.com/hermitdave/FrequencyWords) | Datos CC BY-SA 4.0 (código MIT) | Bandas de frecuencia (diagnóstico, cobertura) | Citar y misma licencia |

## Texto de atribución

- **Norsk Ordbank**: «Norsk Ordbank bokmål, Språkbanken, Nasjonalbiblioteket. CC BY 4.0. hdl:21.11146/110 y hdl:21.11146/5.»
- **NB Uttale**: «NB Uttale, Språkbanken, Nasjonalbiblioteket. CC0. hdl:21.11146/79.»
- **NoTa-Oslo**: «NoTa-Oslo (Norsk talespråkskorpus, Oslo-delen), Tekstlaboratoriet, Institutt for lingvistiske og nordiske studier, Universitetet i Oslo. Transcripciones bajo CC BY-NC-SA 4.0. Las listas de frecuencia son un cálculo propio de Snakk.»
- **NB Samtale**: «NB Samtale, Språkbanken, Nasjonalbiblioteket. CC0. hdl:21.11146/85.» No es obligatorio con CC0; se deja por honestidad con quien grabó.
- **NB Tale**: «NB Tale, Lingit AS y NTNU, Språkbanken, Nasjonalbiblioteket. CC0. hdl:21.11146/31.»
- **Ordbøkene**: «Bokmålsordboka/Nynorskordboka, Universitetet i Bergen og Språkrådet, ordbøkene.no, CC-BY 4.0.»
- **FrequencyWords**: «FrequencyWords, Hermit Dave, datos de OpenSubtitles 2018. CC BY-SA 4.0.»

## Notas

1. **NB Samtale son personas con nombre.** La ficha declara CC0, pero no rellena «Rettighetshaver» (titular) como otras fichas, y el material viene de pódcast, radio y actos públicos. La licencia alcanza a lo que el Nasjonalbiblioteket puede ceder; para un uso personal no cambia nada. Si publicas estos clips, relee esto antes.
2. **NST: el «conflicto de licencia» de las notas no es tal.** Språkbanken, con el Nasjonalbiblioteket como titular, da CC Zero. META-SHARE tiene una ficha con «Licence: Other», y en la misma línea pone «Available - Unrestricted Use» y «Academic, Commercial». Es una etiqueta de otro catálogo, no una restricción. Lo único cerrado es otra parte de NST, las grabaciones de telefonía (`ADB_T_Nor.NOR`), que aquí no se usan.
3. **FrequencyWords no es solo MIT**: eso es el código; los datos son CC BY-SA 4.0.
4. **La ficha sbr-110 se titula «bokmål 2005»**, aunque es el fichero de 2026. Probablemente por la norma ortográfica, no por la fecha. Sus dos enlaces de descarga dan 404 (`2260915…`); el fichero real es `20260915_norsk_ordbank_nob.zip`, y es lo que hay en `lex.sqlite`.
