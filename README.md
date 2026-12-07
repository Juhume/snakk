# Snakk

Learn Norwegian by speaking, 15 minutes a day: a small self-hosted web app for one learner.

*Snakk* means "talk" in Norwegian.

Every day you listen to a one-minute episode of an audio series, then answer one of its characters out loud, through voice notes. Speech recognition runs on your own machine, Claude corrects what you said and writes the character's reply, and the level adjusts itself to what you understand. At night it builds a ~24-minute audio lesson from what you tried to say, for running or cooking.

The UI and code comments are in Spanish (the prompts to Claude are in English): Snakk teaches Norwegian to a Spanish speaker.

## Why I built it

After years of Duolingo streaks I still could not say a single sentence in Norwegian: the minutes added up to over a hundred hours, almost all of them spent recognizing written words. Snakk is built on two ideas I kept after reading about how languages are learned: **retrieve from memory** and **speak with a goal**. It reuses the engine of [Aptis Prep](https://github.com/Juhume/aptis-prep), an app I built to prepare for an English exam. I made it for myself; this repository is the same app with everything personal moved into configuration, so anyone can run it for their own learning.

## Architecture

```mermaid
flowchart LR
    subgraph phone["Phone or browser"]
        PWA["PWA<br/>Preact + htm, no build step"]
    end

    subgraph host["Your machine (localhost or a private network)"]
        API["server/app.py<br/>Python, http.server"]
        DB[("SQLite<br/>progress, recordings,<br/>intents, review")]
        ASR["nb-whisper small verbatim<br/>CTranslate2 int8 on CPU"]
        PIPER["Piper<br/>local Norwegian voices"]
        LEX[("Ordbank lexicon<br/>lex.sqlite, optional")]
        BUILD["build/<br/>episodes, voices,<br/>nightly Tur audio"]
        PROFILE["config/perfil.md<br/>who you are"]
    end

    CLAUDE["Claude<br/>claude -p, text only"]
    CLOUD["Cloud voice (edge-tts)<br/>series lines only"]
    TG["Telegram<br/>optional"]

    PWA -- "voice note" --> API
    API <--> DB
    API -- "audio" --> ASR
    ASR -- "verbatim transcript" --> API
    API -- "transcript + scene + goals" --> CLAUDE
    CLAUDE -- "feedback + next line" --> API
    API --> PIPER
    PIPER -- "character's reply" --> PWA
    PROFILE --> API
    PROFILE --> BUILD
    BUILD --> CLAUDE
    BUILD --> CLOUD
    BUILD --> PIPER
    BUILD --> LEX
    API -- "reminders, morning audio" --> TG
```

**Your audio stays on your machine; Claude only gets text.** Recordings are transcribed locally. Anything about your own life (conversations, corrections, the nightly audio) is voiced locally with Piper; the cloud voice is used only for the fictional series, unless you opt in with `SNAKK_NUBE_PERSONAL=1`.

### One conversation turn

```mermaid
sequenceDiagram
    participant L as Learner (PWA)
    participant S as server
    participant W as nb-whisper (local)
    participant C as Claude
    S-->>L: character's voice note with two goals
    L->>S: the answer, as a voice note
    S->>W: audio (never leaves the machine)
    W-->>S: transcript, exactly as said
    S->>C: transcript, scene, goals and profile (text only)
    C-->>S: correction and the character's next line
    S-->>L: feedback + reply voiced with Piper
    Note over S,C: Claude answers in about 5–11 s per turn
```

## How the day works

| Step | Time | What happens |
|------|------|--------------|
| **Listen** | ~4 min | An episode without text → three questions → the text, where you tap the words you don't know → once more without text |
| **Answer** | ~8 min | A voice-note conversation with Siri, Ingrid or Lars, with two goals to meet ("order a coffee", "find out the price") |
| **Review** | ~2 min | The episode's sentences and the words you tapped |
| Hei igjen *(optional)* | ~2 min | Things you wanted to say and couldn't, said again from memory on a spaced schedule |
| Øret *(optional)* | ~2 min | Short clips of real Norwegian speech with a gap where words blend together |

The first day is a placement test (about 8 minutes). Before a conversation you practise the sentences you'll need; during it they stay at hand, and an "I don't know" button gives a possible answer without having to fail first. Conversations start with yes/no questions and climb a ladder (either/or, a pattern, free answer) depending on what comes out. The Snakk day ends at 04:00, not at midnight.

Every night a ~24-minute audio, the **Tur**, is built from what you tried to say that day (backwards build-up, recombination, role play, natural speed). It can arrive on Telegram in the morning. A reminder can arrive too, as a voice note from the character of the day, a while before the time you usually practise.

### The series and your profile

The episodes tell one story with recurring characters: Mateo, from Bilbao, moves to Oslo; Ingrid is his neighbour, Siri works at the café and Lars is a colleague from work and the running club. It follows the real calendar, so December brings Advent and office Christmas dinners. The series bible is [`content/serie.md`](content/serie.md). The repository ships the first 14 episodes (A1).

The characters also ask about *your* life. That comes from a short profile: copy [`config/perfil.example.md`](config/perfil.example.md) to `config/perfil.md` (git-ignored) and write your name, a few proper nouns from your life and a paragraph about yourself. Prompts, the vocabulary checker, the speech recognizer hints and the voices all read it. Without it, the example profile (a nurse from Seville called Ana) is used.

Each episode is written by one model and reviewed by another acting as a native editor. A script then checks the glossary, length, coverage of frequent vocabulary and, with the lexicon, that every word exists in the Norwegian dictionary (Ordbank), without trusting the LLM.

### Voice and level

Every sentence of the series is synthesized three times and nb-whisper picks the clearest. The same recognizer transcribes what you say *verbatim*: it keeps hesitations and never gets the expected sentence as a hint. It only starts when there are recordings, and exits after two minutes without work.

| Rule | Value |
|------|-------|
| Level up | ≥ 80% understood in five episodes in a row, with ≤ 6% of words tapped and at least seven episodes at that level |
| Level down | < 45% understood in the last three episodes |
| Episode length | A1 50–90 words (read 15% slower) · A2 110–170 · B1 180–260 |
| Level test | Every 84 days, 14 minutes: imitation, dictation, a real clip and a monologue. Its text never reaches the browser |

## Quick start

You need Python 3.11+, `ffmpeg` and about 140 MB for two Piper voices. This gets the app running with the included episodes; the pieces that need heavier models or Claude come after.

```bash
git clone https://github.com/Juhume/snakk.git && cd snakk
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# the two Norwegian Piper voices
mkdir -p models
for v in talesyntese nvcc; do
  for ext in onnx onnx.json; do
    curl -fL -o models/no_NO-$v-medium.$ext \
      https://huggingface.co/rhasspy/piper-voices/resolve/main/no/no_NO/$v/medium/no_NO-$v-medium.$ext
  done
done

# voice the included episodes and placement tests → www/audio, www/data
venv/bin/python build/build.py --no-qa

# start the server
venv/bin/python server/app.py
```

Open <http://127.0.0.1:8935>. `curl http://127.0.0.1:8935/api/state` returns the day as JSON.

`build.py` voices the series lines with the free Microsoft voices through edge-tts and everything else with Piper. If edge-tts doesn't answer (no network, or Microsoft rate-limits your IP), it publishes the next few episodes with Piper and leaves the rest for a later run; `build.py --piper` voices everything locally right away, and a later run without the flag upgrades what it can.

### Speech recognition (to answer out loud)

Answering needs nb-whisper small verbatim from the National Library of Norway (a ~1 GB download; it runs on CPU, int8):

```bash
venv/bin/python -c "from huggingface_hub import snapshot_download as d; \
  d('NbAiLab/nb-whisper-small-verbatim', allow_patterns='ct2/*', local_dir='models/nb-whisper-small-verbatim')"
```

Without it, recordings are marked with the error «falta el modelo del reconocedor» and nothing else breaks. If it is present, `build.py` without `--no-qa` also uses it to check that every synthesized sentence is intelligible (`models/nb-whisper-small/ct2`, the non-verbatim model, is preferred for that if you download it too).

### Claude (corrections, conversations, new episodes, the Tur)

Snakk calls Claude through the [Claude Code](https://docs.claude.com/en/docs/claude-code) CLI (`claude -p`, no tools, JSON-schema output), so it runs on your own Claude subscription with no API key in the app. Install it and log in once; `SNAKK_CLAUDE` points to the binary if it is not on `PATH`. Without it, listening, review and the placement test work; corrections and conversations fail with «no encuentro el CLI de Claude», and no new episodes are written.

To try the whole flow without Claude, there is a stub that returns canned answers:

```bash
SNAKK_CLAUDE=$PWD/build/stub_claude.py SNAKK_DB=/tmp/snakk-test.sqlite venv/bin/python server/app.py
```

More episodes, once Claude works:

```bash
venv/bin/python build/episodes.py gen --from 15 --to 16 --level A1   # write and review
venv/bin/python build/build.py                                      # voice and publish
```

When no episode is left ahead, the server writes the next week by itself (`SNAKK_NO_GEN=1` turns that off); in a deployment, `snakk-semana.timer` does it at night.

## Configuration

Everything is optional. Copy [`.env.example`](.env.example) to `.env` and uncomment what you need; variables already in the environment win. Relative paths are relative to the repository.

| Variable | Default | Purpose |
|----------|---------|---------|
| `SNAKK_HOST` | `127.0.0.1` | Address the server listens on |
| `SNAKK_PORT` | `8935` | Port |
| `SNAKK_URL` | `http://127.0.0.1:8935` | How you open the app from your phone; the button in Telegram messages |
| `SNAKK_TZ` | `Europe/Madrid` | Your time zone; the Snakk day ends at 04:00 local time |
| `SNAKK_DB` | `state/snakk.sqlite` | Progress database; recordings, conversations and the Tur live next to it |
| `SNAKK_DATA` | `data/` | Downloaded open data and what is built from it |
| `SNAKK_LEX` | `data/lex.sqlite` | Lexicon (Ordbank + NB Uttale), optional |
| `SNAKK_MODELS` | `models/` | Piper voices |
| `SNAKK_WHISPER` | `models/nb-whisper-small-verbatim/ct2` | Recognizer for what you say |
| `SNAKK_WHISPER_QA` | `models/nb-whisper-small/ct2`, else `SNAKK_WHISPER` | Recognizer that checks the synthesized voices |
| `SNAKK_PERFIL` | `config/perfil.md`, else `config/perfil.example.md` | Your profile |
| `SNAKK_CLAUDE` | `claude` on `PATH` | Claude Code CLI (`build/stub_claude.py` for tests) |
| `SNAKK_MODEL` / `SNAKK_MODEL_FALLBACK` | `opus` / `sonnet` | Models for corrections and writing |
| `SNAKK_DIALOG_MODEL` | `opus` | Model for conversations |
| `SNAKK_NO_GEN` | unset | `1`: never write new episodes automatically |
| `SNAKK_START` | first day you practise | First day of the calendar (`YYYY-MM-DD`); before it, the app shows a countdown |
| `SNAKK_RACHA_PREVIA` | `0` | Streak days carried over from another app |
| `SNAKK_NUBE_PERSONAL` | unset | `1`: personal sentences also use the cloud voice (their text goes to Microsoft) |
| `SNAKK_EQUIPO` | unset | Your football team as ESPN `league/id` (e.g. `esp.1/86`), so characters can mention the last match |
| `TELEGRAM_BOT_TOKEN` | unset | Bot token from @BotFather, for reminders and the Tur |
| `TELEGRAM_CHAT_ID` | unset | Your chat with that bot |
| `SNAKK_AVISO_HORA` | `22:30` | Reminder time until Snakk learns when you usually practise |
| `SNAKK_AVISO_ANTES` | `75` | Then, minutes before your usual time |
| `SNAKK_AVISO_DESDE` / `SNAKK_AVISO_HASTA` | `20:30` / `23:00` | Never remind earlier or later than this |

Testing aids: `SNAKK_NOW` (fixed clock, ISO 8601), `SNAKK_NO_WORLD` (no weather or football requests), `SNAKK_LOG` (log every request), `SNAKK_STUB_FALLA` (make the stub fail), `SNAKK_MEDIDA_CONTENT` and `SNAKK_MEDIDA_OBRA` (level-test folders).

## Rebuilding the open data

Some parts need open Norwegian datasets that are not in the repository (see [What is not included](#what-is-not-included)). Sources, versions and licences are in [`content/LICENCIAS.md`](content/LICENCIAS.md). The scripts in `build/data/` use only the standard library and read raw downloads from `data/raw/`.

| What | Enables | How |
|------|---------|-----|
| `content/freq-no-50k.txt` | Frequency bands for new placement tests (`build/diagnostico.py`) and coverage figures | Download `content/2018/no/no_50k.txt` from [FrequencyWords](https://github.com/hermitdave/FrequencyWords) |
| `data/lex.sqlite` | Word checks for episodes, conversations and the Tur; new inflections count as known | Download Norsk Ordbank bokmål 2026 and 2005 and NB Uttale from Språkbanken into `data/raw/{ordbank,ordbank2005,uttale}/`, then `python3 build/data/lex_build.py` |
| `content/*-nota.tsv` | Spoken frequency, lemma ranks and chunks (episode coverage, Tur hints) | `python3 build/data/nota_baja.py`, then `nota_freq.py` and, after the lexicon, `nota_lemas.py` (NoTa-Oslo transcriptions, CC BY-NC-SA) |
| `content/ekte/`, `www-ekte/` | Øret (real speech clips) | `build/data/ekte_candidatos.py`, `ekte_asr.py`, `ekte_selecciona.py`, `ekte_traduce.py` (NB Samtale; needs nb-whisper and Claude) |
| `content/medida/` | The sealed level test | `venv/bin/python build/medida.py build` (needs Claude, the lexicon, NoTa and nb-whisper) |

The exact file names each script expects are at the top of the script. Without these banks the server simply hides what depends on them: Øret and the level test don't appear.

## Deployment (optional)

Snakk is a single-user app; keep it on `127.0.0.1` or a private network. It has no login.

- **systemd**: [`deploy/systemd/`](deploy/systemd) has user units, written for a clone in `~/snakk`: the server, nightly episodes (02:30), the Tur (03:10) and its delivery (07:30), and the reminder check (every 15 minutes). Copy them to `~/.config/systemd/user/`, edit paths and times, then `systemctl --user daemon-reload && systemctl --user enable --now snakk.service snakk-semana.timer snakk-tur.timer snakk-tur-envio.timer snakk-aviso.timer`. Use `loginctl enable-linger` so they run without a session.
- **Phone access**: browsers only allow the microphone on HTTPS or localhost. Any HTTPS reverse proxy in front of `127.0.0.1:8935` works; with [Tailscale](https://tailscale.com), `tailscale serve --bg --https=443 http://127.0.0.1:8935` gives a private HTTPS address on your tailnet. Put that address in `SNAKK_URL`, open it on the phone and add it to the home screen.
- **Telegram**: create a bot with @BotFather, write to it once, get your chat ID from `https://api.telegram.org/bot<token>/getUpdates`, and set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. `python3 server/aviso.py --dry` prints the reminder without sending it.
- [`deploy/skill-snakk/`](deploy/skill-snakk) is an example skill for a chat assistant that can read your streak and send or silence reminders.

## Tests

```bash
for t in build/test_*.py; do venv/bin/python "$t" || echo "FAILED: $t"; done
```

They use temporary databases and never touch `state/`. `test_lex` is skipped without the lexicon and `test_tur` without published episodes. Browser checks (`build/e2e*.mjs`, Playwright) run against a copy of the database on another port: `npm install --no-save playwright && npx playwright install chromium`, then start a test server with `SNAKK_DB=<copy> SNAKK_PORT=8939 SNAKK_CLAUDE=$PWD/build/stub_claude.py` and see the header of each script.

## Repository structure

```
server/            HTTP server and API (app.py) plus one module per part of the day
  app.py           static files + /api/*, background jobs
  config.py        environment and .env, default paths
  perfil.py        the learner profile read by prompts, checker and voices
  plan.py          the day, streak, level, today's cards
  dialog.py        voice-note conversations (scenes, turns, hints, the question ladder)
  transcribe.py    nb-whisper worker, started on demand
  grader.py        correction prompt and schema
  claude.py        the single wrapper around `claude -p`
  tts.py           cloud voice for the series, Piper for everything personal
  igjen.py, oret.py, medida.py, lex.py, norsk.py, tur.py, voz.py, world.py, aviso.py
build/             content and audio generation, tests and browser checks
  episodes.py      writes and reviews episodes with Claude
  build.py         synthesizes voices (best of three) and publishes www/data
  escenas.py       writes the conversations ahead of time
  tur.py           the nightly ~24-minute audio
  medida.py        builds the four parallel level-test forms
  diagnostico.py   writes new versions of the placement test
  data/            scripts that turn open Norwegian datasets into frequency lists and the lexicon
  test_*.py        unit tests · e2e*.mjs: browser tests · stub_claude.py: Claude stand-in
config/            perfil.example.md (your perfil.md goes here, git-ignored)
content/           series bible, episodes, placement tests, data licences
www/               the PWA (Preact views, styles, icons); vendor/ holds Preact + htm
deploy/            systemd unit templates and an example assistant skill
```

## What is not included

| Left out | Why |
|----------|-----|
| `state/` (database, recordings, logs) | Your own progress and voice; created on first run |
| `.env`, `config/perfil.md` | Your configuration and profile |
| Generated audio and `www/data/` | Build output (`build/build.py`) |
| Models (`models/`) | Large downloads; see Quick start |
| `content/freq-no-50k.txt`, `data/lex.sqlite`, `content/*-nota.tsv` | Third-party data, some under share-alike or non-commercial licences; rebuilt as above |
| `content/ekte/` and its audio | Clips of real speakers from NB Samtale: people with names, better rebuilt than redistributed |
| `content/medida/` | The sealed level-test forms: their text must stay unseen by the learner |
| The design study | A research report written about one learner's own data |

## License

MIT, see [LICENSE](LICENSE). Built by Julio Huerta.

Third-party parts keep their licences: Preact (MIT) and htm (Apache-2.0), vendored in `www/vendor/` with their licence texts; the open datasets as listed in [`content/LICENCIAS.md`](content/LICENCIAS.md); models and voices under the terms of their own repositories.
