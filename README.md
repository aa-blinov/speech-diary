# Speech Diary

A private, always-on speech diary. A phone records around the clock, a computer
transcribes it locally, and a web page shows what you said today — with
timestamps, a feed you can scan in seconds, and a "this is my voice" mark that
separates you from the TV in the background.

Nothing leaves your devices: audio, transcripts and the voice profile stay
local.

```
 phone (Android, Termux)                        computer (Windows/Linux/macOS)
┌──────────────────────────┐                 ┌──────────────────────────────────┐
│ termux-microphone-record │  5-min chunks   │ pipeline.py                      │
│        ↓                 │  ──Syncthing──▶ │  ffmpeg → GigaAM v4 + Silero VAD │
│ /sdcard/rec_tmp → rec    │                 │  → transcripts/YYYY-MM-DD.jsonl  │
│        ↓                 │                 │        ↓                         │
│ status.json (heartbeat)  │  ──Syncthing──▶ │ web.py  +  Svelte dashboard :8090│
└──────────────────────────┘                 └──────────────────────────────────┘
```

## Why

The idea came from the **Plaud** voice recorder: a small device that is always
recording, so you never have to press "record" before saying something
important. You put it on the desk or clip it to a pocket, forget about it, and
read the transcript later.

That is the part worth copying. The part worth changing is that the audio is
uploaded to someone else's servers and locked behind a subscription. This
project keeps the always-on habit and moves the whole pipeline onto your own
hardware: your phone records, your computer transcribes, your browser reads.

Not affiliated with Plaud — just inspired by the idea.

The page exists to answer one question: **"what did I say?"** Hence the shape:
a dense feed with the time in the left gutter, the latest phrase large at the
top, the voice score in the right margin.

The side column also counts profanity for the day and groups it by class:

| Class | What lands there |
| --- | --- |
| анатомия | хуй, хуйня, нахуй, похуй, пизда, пиздец, распиздяй |
| ебать | ебать, ебал, заебал, ёбнутый, долбоёб |
| бля | бля, блядь, блять |
| оскорбления | сука, сучка, мудак, гандон, ублюдок |
| физиология | говно, срать, жопа |

On the page the same legend is behind "что считается" under the counter, and
each row carries it as a tooltip. Matching is word-level with letter guards, so
"хлеб", "сразу" and "сукно" are not miscounted, and
`pc/tests/test_profanity.py` pins those cases.

## How it works

1. **Recording.** `phone/rec.sh` writes one-minute chunks to `/sdcard/rec_tmp` and
   moves a chunk to `/sdcard/rec` only after it is closed. Syncthing therefore
   never sees a half-written file.
2. **Delivery.** Syncthing runs send-only on the phone and receive-only on the
   computer. The phone may be offline for hours — files arrive when it is back.
3. **Transcription.** `pc/pipeline.py` converts new chunks to 16 kHz WAV, splits
   them on silence (Silero VAD) and recognises speech with GigaAM v4 e2e RNNT
   through `onnx-asr`. Output is `transcripts/YYYY-MM-DD.jsonl` with absolute
   timestamps and the cosine similarity to your voice profile.
4. **Dashboard.** `pc/web.py` serves the built Svelte frontend and a JSON API on
   port 8090. The page refreshes every 2 seconds and shows whether recording is
   happening *right now* (a heartbeat from the phone), not "the last file was
   a minute ago".

## Requirements

**Phone:** Android, [Termux](https://termux.dev),
[Termux:API](https://wiki.termux.com/wiki/Termux:API) and
[Termux:Boot](https://wiki.termux.com/wiki/Termux:Boot) for survival across
reboots, Syncthing (installed inside Termux). No root, no unlocked bootloader —
this works on a stock Android phone.

**Computer:** Python 3.10+, ffmpeg on `PATH`, ~1 GB for models, Windows, Linux
or macOS.

## Phone setup

```bash
# inside Termux
pkg update && pkg install termux-api ffmpeg python syncthing git

git clone https://github.com/aa-blinov/speech-diary.git
cd speech-diary/phone
bash install.sh
```

`install.sh` puts `rec.sh` in the home directory, copies it to
`~/.termux/boot/00-rec.sh` and starts recording. Then:

- allow the microphone permission Termux asks for;
- open Termux:Boot once so it registers as a boot receiver;
- set Termux battery usage to "unrestricted", otherwise Android kills the
  recording after a few minutes;
- in Syncthing, share `/sdcard/rec` as **Send Only** and accept it on the
  computer as **Receive Only**.

Details and failure modes: [docs/install-phone.md](docs/install-phone.md).

## Computer setup

```bash
git clone https://github.com/aa-blinov/speech-diary.git
cd speech-diary/pc

python -m venv venv
venv\Scripts\activate          # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt

python pipeline.py --pull      # pull chunks from the phone and transcribe
```

Build and start the dashboard:

```bash
cd ui
npm install
npm run build
cd ..
python web.py --port 8090
```

Open `http://127.0.0.1:8090/` or `http://<computer-ip>:8090/` from the phone.

### Configuration

Paths and identifiers come from `pc/config.local.json` (git-ignored) or from
`ASR_*` environment variables:

```bash
cp config.example.json config.local.json
```

| Key | Meaning |
|---|---|
| `root` | data directory; defaults to the code directory |
| `audio` | where Syncthing puts chunks (`root/audio/rec`) |
| `transcripts` | where transcripts go (`root/transcripts`) |
| `models` | `campplus.onnx` for the voice profile |
| `serial` | phone serial for `adb` (empty: the only attached device) |
| `adb` | path to `adb` if it is not on `PATH` |
| `syncthing_config` | Syncthing `config.xml`, for the "synced" indicator |
| `phone_id` | the phone's Syncthing device ID, same indicator |
| `asr_model` | `onnx-asr` model name, default `gigaam-v4-e2e-rnnt` |
| `llm_key` | OpenCode Go API key for day insights (empty: insights off) |
| `llm_models` | comma-separated model list, free ones by default |
| `llm_base` | gateway URL, default `https://opencode.ai/inference/go/openai/v1` |

### Automation

- **Windows:** register `run_pipeline.bat` in Task Scheduler every 10 minutes
  and `run_web.bat` at logon. `windows/start-dashboard.vbs` starts the dashboard
  without a console window.
- **Linux/macOS:** cron for the pipeline, a systemd unit for `web.py` with
  `Restart=always`.

## Dashboard

Three sections, one job each, addressable by hash:

- **сейчас** — what is happening right now: recording state, the latest phrase,
  today's feed, the voice filter. The date picker is hidden here on purpose. The
  live feed carries the last 80 phrases, then a button to the full day.
- **история** — any day, plus search across every transcript. A day is paged
  200 at a time ("показано 200 из 1714", "показать ещё"), so nothing is cut off.
  A query scans the JSONL files server-side and returns matches with date and time.
- **итоги** — the day in a paragraph, then topics, tasks, promises, decisions and
  ideas; tasks are checkboxes that persist, and every build attempt is listed
  under "история сборок" with time, status, model and duration.

## Day insights

The dashboard can turn a day of speech into a short summary plus lists of
topics, tasks, promises, decisions and ideas. It runs on the OpenCode Go
gateway with free models and retries.

Get a key at [opencode.ai/console](https://opencode.ai/console) and put it into
`pc/config.local.json`:

```json
{ "llm_key": "sk-..." }
```

or into `OPENCODE_GO_KEY`. Check it before relying on it:

```bash
python insights.py --probe
```

The default model chain is `subq-savant-1.4-free`, `muse-ember-1.1-free`,
`muse-spark-1.3-contributor`. Every model is tried in order, then the whole chain
is retried with backoff; 429 waits, 5xx retries, 401/403 stops and tells the
dashboard that the key is not accepted. `llm_models` overrides the chain.

A day is split into ~9k-character chunks, each extracted separately and then
reduced into one answer, because free models dislike long contexts. Chunks are
processed in one batch with pauses between calls: free models are slow and
quota-bound, so bursts only produce 429s. `run_insights.bat` runs the batch, and
a scheduled task repeats it every six hours; a day is rebuilt at most once per
`llm_refresh_hours` (6) unless "пересобрать" forces it.

Results are stored in `diary.db` (SQLite, WAL), not in loose JSON: the day
result, every build attempt and the task checkboxes. A crash costs at most the
last transaction, and the build log is append-only, so each attempt keeps its
time, status, model and duration under "история сборок". The key never reaches
the browser.

Free models spend their budget on reasoning before answering, so `llm_max_tokens`
defaults to 6000; an empty answer counts as a failure and the next model is
tried. 401/403 stops the batch and the dashboard says the key is not accepted.

## Voice profile

The "this is my voice" button on a phrase adds its CAM++ embedding to
`voice_profile.npy`. After two or three phrases the profile is good enough to
use the "my voice only" filter: every row shows a similarity score and you can
move the threshold.

Enrolling triggers a background recompute, so phrases transcribed before the
profile existed get their scores too (about 30 seconds for a day of speech).

The profile is an averaged vector, not a recording — speech cannot be
reconstructed from it. Delete the file to start over.

## Privacy

- Audio and text never leave your devices. The network is used only by
  Syncthing between phone and computer, plus one-time model downloads.
- The dashboard has no authentication: it is meant for a trusted home network.
  Do not expose port 8090 to the internet.
- The repository contains code only — no recordings, transcripts or voice
  profiles. `config.local.json` and every data directory are in `.gitignore`.

## Limitations

- **Russian speech.** GigaAM is a Russian model; other languages produce
  nonsense. The interface is in Russian for the same reason — the diary is
  Russian.
- **The microphone matters more than the model.** A phone in a pocket or far
  across the desk gives a quiet recording (peak around −12 dB) and quality
  drops more than any model swap would fix. Keep it closer.
- **Other voices.** A TV or a conversation nearby ends up in the transcript.
  The voice profile helps, but it is not magic.
- **Chunk seams.** Recording goes in one-minute chunks with about a second of
  silence between them. A word spoken exactly across the seam may be split.
- **Latency.** About 80 seconds from speech to the feed: one chunk plus a few
  seconds of transcription.
- **No root required** — and none of the tricks here depend on it.

## Layout

```
pc/
  config.py          paths and identifiers
  pipeline.py        transcribe new chunks (--watch: as they arrive)
  rerate.py          recompute voice similarity after enrollment
  insights.py        day summary and lists through OpenCode Go
  run_insights.bat   batch run for the scheduler
  store.py           SQLite: insights, build log, task checkboxes
  web.py             HTTP API and static dashboard
  speaker.py         CAM++ embeddings and the voice profile
  report.py          plain-text daily summary
  ui/                SvelteKit + Tailwind 4 + bits-ui
phone/
  rec.sh             chunked recording and heartbeat
  install.sh         install and autostart
windows/             startup helpers for the dashboard and the watcher
docs/                architecture, setup, voice profile, troubleshooting
```

## License

MIT — see [LICENSE](LICENSE).
