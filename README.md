# Speech Diary

A private, always-on speech diary. A phone records around the clock, a computer
transcribes it locally, and a web page shows what you said today — with
timestamps, a feed you can scan in seconds, and a "this is my voice" mark that
separates you from the TV in the background.

Nothing leaves your devices by default: audio, transcripts and the voice
profile stay local. Optional outs: the LLM gateway (only your phrases, see
[Day insights](#day-insights)) and a text-only S3/B2 backup
(`s3backup.py`, off for audio by default).

```mermaid
flowchart LR
    subgraph Phone["📱 Phone — Android / Termux"]
        REC["termux-microphone-record<br/>1-min opus chunks"]
        TMP["/sdcard/rec_tmp<br/>chunk being recorded"]
        REC_DIR["/sdcard/rec/<br/>finished chunks + status.json heartbeat"]
        APK["Android app / /app client<br/>(old WebView)"]
        REC --> TMP --> REC_DIR
    end

    subgraph PC["🖥 Computer — Windows / Linux / macOS"]
        SYN["Syncthing<br/>receive-only folder"]
        PIPE["pipeline.py --watch<br/>ffmpeg → (optional denoise) → GigaAM v4 + Silero VAD<br/>CAM++ voice embeddings"]
        TRANS[("transcripts/<br/>YYYY-MM-DD.jsonl")]
        DB[("diary.db<br/>insights · marks · tasks · settings<br/>voice vectors · FTS5 index")]
        WEB["web.py :8090<br/>Svelte dashboard + /app<br/>today-only audio playback"]
        INS["insights.py + LLM gateway<br/>your voice only · 7/30-day review"]
        BAK["backup.py + s3backup.py<br/>daily zip + hourly text snapshot"]
        REC_DIR -->|Syncthing| SYN --> PIPE --> TRANS
        REC_DIR -.->|heartbeat| WEB
        PIPE --> DB
        TRANS --> WEB
        DB --> WEB
        WEB --> INS
        INS --> DB
        DB --> BAK
        TRANS --> BAK
    end

    LLM["☁ OpenCode Go gateway<br/>(optional, my-voice phrases only)"]
    S3[("☁ S3 / Backblaze B2 bucket<br/>diary/backups/*.zip<br/>diary/text/*.txt — no audio")]
    INS -.->|my voice only| LLM
    BAK --> S3
    APK --> WEB
```

Details: [docs/architecture.md](docs/architecture.md).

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
| грубая анатомия | vulgar names for body parts |
| грубая лексика | vulgar verbs and derivatives |
| междометия | emotional interjections |
| оскорбления | abusive names and insults |
| физиология | coarse names for natural processes |

On the page the same legend is behind "что сюда попадает" under the counter,
and each row carries it as a tooltip. Matching is word-level with letter
guards, so innocent words containing the same letters are not miscounted, and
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
   port 8090. The page polls every 5 seconds (30 seconds while the tab is
   hidden), refreshes at once when the tab wakes up, becomes visible again, or
   the network returns, and shows whether recording is happening *right now*
   (a heartbeat from the phone), not "the last file was a minute ago".

## Requirements

**Phone:** Android, [Termux](https://termux.dev),
[Termux:API](https://wiki.termux.com/wiki/Termux:API) and
[Termux:Boot](https://wiki.termux.com/wiki/Termux:Boot) for survival across
reboots, Syncthing (installed inside Termux). No root, no unlocked bootloader —
this works on a stock Android phone.

**Computer:** Python 3.10+, ffmpeg on `PATH`, Node.js (to build the dashboard),
~1 GB for models, Windows, Linux or macOS.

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
| `asr_workers` | backlog worker processes; 0 (default) auto: up to 3 for 6+ waiting chunks, 1 for a live chunk |
| `denoise` | temp ASR copy denoising: `off` (default), `rnnoise` (needs `models/sh.rnnn`, see `denoise.py --fetch-model`) or `gentle` (highpass + afftdn) |
| `denoise_mix` | RNNoise blend 0..1, default 0.8; raw audio still feeds voice embeddings and is never changed |
| `llm_key` | OpenCode Go API key for day insights (empty: insights off); the dashboard can also save it to `diary.db` |
| `llm_models` | comma-separated model list, free ones by default |
| `llm_only_my` | send only the diarist's voice to the LLM (default `true`; needs a voice profile) |
| `llm_voice_threshold` | minimum voice similarity for LLM rows (default `0.45`, same default as the feed's voice filter) |
| `llm_base` | gateway URL, default `https://opencode.ai/inference/go/openai/v1` |
| `access_token` | optional shared secret; when set, every page and API call needs it |
| `backup_keep` | how many daily backup zips to keep in `backups/` (default 10) |
| `s3_endpoint`, `s3_region`, `s3_bucket` | S3-compatible offsite backup target (Backblaze B2) |
| `s3_key_id`, `s3_secret_key` | S3 credentials; keep them only in `config.local.json` or `ASR_S3_*` env vars |
| `s3_prefix` | key prefix in the bucket (default `diary`) |
| `s3_keep` | days of snapshot zips and dated text files kept remotely (default 30) |
| `s3_audio` | optional audio upload, `false` by default: offsite backup is text only |
| `s3_sync_hours` | minimum interval between automatic syncs (default 1 hour) |

On the phone, `rec.sh` accepts `KEEP_DAYS` (default 30): chunks older than 30
days are really deleted from `/sdcard/rec` (prune runs after every finished
chunk and every 5 minutes); Syncthing then deletes them on the computer too,
while transcripts, `diary.db` and search stay. This was verified with an old
test chunk: it synced to the PC and disappeared from both sides after pruning.
Set `KEEP_DAYS=0` to keep every recording forever. Backups are made by the
watcher once a day into `backups/diary-*.zip`: a consistent copy of `diary.db`,
all transcript files and the voice vectors (audio is not included).

### Offsite backup and text export

`export.py` writes a plain UTF-8 text extract of the diary
(`backups/diary-text-YYYY-MM-DD.txt` and `backups/diary-text-latest.txt`):
first a short summary per day from the latest successful insights (summary,
mood, topics, tasks with `[ ]`/`[x]`, promises, decisions, ideas, people,
places, money, health, open questions), then every visible phrase by day.
It opens in any editor and survives even if SQLite or JSONL tooling is lost.

`s3backup.py` uploads to the dedicated bucket (Backblaze B2 in this install):
a fresh snapshot zip `diary/backups/diary-YYYYMMDD-HHMMSS.zip` (same content as
the local backup: `diary.db`, transcripts, voice vectors), the text export
`diary/text/diary-text-YYYY-MM-DD.txt` and `diary/text/latest.txt`. **Audio is
not uploaded**: text backups only by default; `s3_audio: true` (or
`s3backup.py --audio`) enables the optional incremental `diary/audio/` upload.
Snapshot zips and dated text older than `s3_keep` days are pruned remotely;
snapshots are tiny and refreshed hourly. The watcher spawns a background sync
when the last one is older than `s3_sync_hours`, and the Windows task
`ASR S3 Backup` (`run_s3.bat`) repeats it hourly with catch-up; `health.py`
reports the last S3 sync. Restoring: download the latest zip, unpack
`diary.db`, `transcripts/` and `voice_*.npy` into the data root (or just read
the text file). S3 keys are stored only in `config.local.json` and are ignored
by git.

`python health.py` is a one-command check before shutting the PC down or
leaving home: watcher heartbeat, dashboard API, Syncthing connection and
pending files, transcription queue, latest backup age and free disk space;
it exits non-zero if something needs attention.

Short-garbage filter (`junk.py`): history is scanned for 1–2 word phrases;
single words up to 3 letters or from the filler lexicon, known two-word fillers
and short phrases repeated at least 3 times are treated as short garbage. The
learned list is stored in the `junk_filter` setting of `diary.db`. Matching rows
are not deleted: they get `hidden: true` and `junk: "short"`, so they disappear
from the feed, counts, search, insights and text export while staying in the
raw JSONL and under the dashboard's "скрытые" toggle. The pipeline applies the
same rules to new phrases automatically. Commands: `python junk.py --list`,
`python junk.py --apply --dry-run`, `python junk.py --apply`,
`python junk.py --restore`. In the first pass 1193 of 3561 rows were marked,
leaving 2368 visible.

Performance notes: voice vectors (192 float32 per phrase) are cached in
`diary.db` (`voice_embeddings`), so recomputing scores after a mark only does
dot products and never re-decodes audio; transcription of a backlog of 6+
chunks fans out to up to three worker processes; search and archive questions
use an SQLite FTS5 index over pre-stemmed words (`search_days` tracks file
mtime/size); `/api/state` caches parsed day files, `state.json`, the chunk list
and the pipeline log tail by mtime/size. Decoded WAVs are written to temporary
folders and removed at once (the old `cache/` WAVs are pruned automatically).

With `access_token` set, open the dashboard once as
`http://<computer-ip>:8090/?token=<token>`: the server stores it in an HttpOnly
cookie for a year. Scripts can send `Authorization: Bearer <token>` instead.
The phone app takes the token in its start address (`/app?token=<token>`).

### Automation

- **Windows:** the Startup folder launches `dashboard.vbs`, `watcher.vbs` and
  `syncthing.vbs` at logon; the scheduled tasks `ASR Pipeline` (10 min),
  `ASR Insights` (6 h) and `ASR S3 Backup` (1 h) run in the interactive
  session. `windows/start-dashboard.vbs` / `start-watcher.vbs` start without a
  console window. Launchers are single-instance (`web.lock` / `watch.lock`).
- **Linux/macOS:** cron for the pipeline, systemd units for `web.py` and
  `pipeline.py --watch` with `Restart=always`.

## Dashboard

One page per day, addressed as `#/YYYY-MM-DD`:

- header: `‹ дата ›`, a month calendar with minutes per day, global search, the
  recording dot with its status sheet;
- day strip: minutes, phrases, profanity, plus a 24-hour ruler that jumps the
  feed to an hour;
- feed: the day's phrases, paged in both directions, with the voice filter;
  "это я" and "не я" marks stay visible on the row and are saved in the
  database, so a reload keeps them; clicking the same mark again removes it,
  clicking the other one switches it. In today's day the time plays just that
  phrase from the chunk (Range requests make seeking instant); for past days
  the time is plain text without a play button, and `/audio/<file>` returns
  404 for any chunk not recorded today. On desktop the feed and the insights
  panel are two independently scrolling columns — the page itself does not
  scroll. The menu on the row edits the text or hides the phrase from the feed,
  counts, search and insights (the "скрытые" toggle shows hidden rows and lets
  you bring them back);
- insights panel (right on desktop, an "Итоги" tab on the phone):
  summary, topics as separate lines, tasks with checkboxes, promises,
  decisions, ideas, "необычное", the quote of the day, mood, extra groups
  (people, places, money, health, open questions), versions, rebuild and the
  build log; the "обзор" button aggregates 7 or 30 days: mood and energy,
  topics, people, places, money, health, promises, open questions and tasks;
- tasks button in the header: one list of open tasks across all days,
  deduplicated by text; ticking one there ticks every day it appears in;
- search: word search with Russian endings ("Караганда" finds "Караганду"),
  a period filter (all time / today / 7 / 30 days), results grouped by day; a
  hit opens the day at that phrase and highlights it; "Спросить архив" asks the
  LLM gateway to answer the question from the best-matching phrases and day
  summaries and lists the sources (falls back to the matching phrases if the
  model is unavailable).

`/app` (and the Android APK, which opens it) is a separate, framework-free
client for the phone. It exists because Chrome 83 and the old Android WebView
on the test phone cannot run the SvelteKit bundle. Written in plain ES2017 with
no build step, it covers the same ground on the phone: date navigation and live
feed with voice marks, per-phrase playback, text edits and hiding, day insights
with versions and tasks, word search with period filter and "ask the archive",
the 7/30-day review, cross-day tasks and the insights settings (fields and
prompts). The page is served with `Cache-Control: no-store`, so the phone picks
up updates on the next load.

## Day insights

The dashboard can turn a day of speech into a short summary plus lists of
topics, tasks, promises, decisions and ideas. It also pulls out people, places,
money, health, open questions, one striking quote, the day's mood with an
energy score, and "необычное" — odd, funny or surprising things that were said.
It runs on the OpenCode Go gateway with free models and retries. Only your
voice reaches the model: phrases marked "не я" are always excluded, phrases
marked "это я" are always kept, unmarked phrases need
`sim >= llm_voice_threshold` (default 0.45); rows without a score and days
without a voice profile are not filtered.

Get a key at [opencode.ai/console](https://opencode.ai/console) and put it into
`pc/config.local.json`:

```json
{ "llm_key": "sk-..." }
```

or into `OPENCODE_GO_KEY`. Check it before relying on it:

```bash
python insights.py --probe
```

The default model chain is `subq-savant-1.4-free`, `muse-ember-1.1`,
`iceman-contributor-free`, but the order adapts: the model that last
answered successfully is tried first next time, models with no history keep
the configured order, and a model that just failed (429, 5xx, timeout, empty
answer) moves to the back (`llm_ranking` in `diary.db`). Within a round each
model gets one try and a failure falls through to the next model immediately
instead of sleeping through the slow model's backoff. Only after the whole
chain failed is there one backoff wait (honouring `Retry-After` when the
gateway sent one, plus jitter) before a second pass. 401/403 stops at once and
tells the dashboard that the key is not accepted; re-create the key in the
OpenCode console if it reports `api_key_expired`. `llm_models` overrides the
chain.

Before sending a day to the model, `insights.py` drops filler-only lines
("Ок.", "Угу.", "Да." …) and glues a very short reply to its neighbour within
two minutes (keeping the earlier timestamp); the raw lines, digest and
covered-line count stay untouched. On a full day this halves the number of
lines and cuts the payload by roughly a tenth.

A day is split into ~9k-character chunks, each extracted separately and then
reduced into one answer, because free models dislike long contexts. The final
merge is checked field by field: if a field the chunks did find comes back
empty from the merge call, the local merge fills it in, so details are not lost
to one weak answer. Chunks are processed in one batch with pauses between
calls: free models are slow and quota-bound, so bursts only produce 429s.
`run_insights.bat` runs the batch, and a scheduled task repeats it every six
hours; a day is rebuilt at most once per `llm_refresh_hours` (6) unless
"пересобрать" forces it.

Results are stored in `diary.db` (SQLite, WAL), not in loose JSON: the day
result, every build attempt and the task checkboxes. A crash costs at most the
last transaction, and the build log is append-only, so each attempt keeps its
time, status, model and duration under "история сборок". The key never reaches
the browser.

The gear button in the header opens the insights settings. **Структура и
вывод** edits the sections: rename them, change the hint for the model, the
max number of items, the order, enable or disable a section, move it between
the main block and the collapsed "прочее" block, or add your own section (for
example "Благодарность"). **Промпты** edits the three templates (full build,
incremental update, merge of chunks). Templates use `{fields}` and
`{schema}`, which are filled from the structure, so the prompt and the JSON
schema always match the enabled sections. "Сохранить и пересобрать" stores
the settings and starts a full rebuild of the open day; the structure and
prompts live in `diary.db` under the `insights_config` key, and changing them
changes the day digest, so the scheduled batch also picks the new settings up.
The panel renders whatever sections the structure returns, in its order.
**Модель и токен** lets you paste an OpenCode Go token (saved in `diary.db`
under `llm_key`; it is never sent back to the browser, only its source is
shown) and fetch the model list from the gateway (`POST /api/llm/models`).
The chosen model is stored under `llm_model` and tried first; the rest of the
default chain stays as a fallback. Clearing the token falls back to
`config.local.json`, `OPENCODE_GO_KEY` or the OpenCode login store.
"Проверить LLM" sends a tiny JSON request with the selected model and the
current token (saved or just typed) through `POST /api/llm/check`, so you can
see whether the key is accepted and the model actually answers.

Free models spend their budget on reasoning before answering, so `llm_max_tokens`
defaults to 6000; an empty answer counts as a failure and the next model is
tried. 401/403 stops the batch and the dashboard says the key is not accepted.

## Voice profile

The "это я" button on a phrase adds its CAM++ embedding to the profile
(average of `voice_pos.npy`); "не я" keeps the vector separately, only to
calibrate the threshold. After two or three own phrases and one or two foreign
ones (TV, a voice next to you), press "совет" to take the suggested threshold
and turn on "только мой голос": every row shows a similarity score and the
filter keeps the rows above the threshold. Marks are persisted per phrase, so
they survive reloads and can be toggled off or switched.

Enrolling triggers a background recompute that merges new `sim` values into
the current transcript files under the pipeline lock, so rows appended by the
watcher at the same time are never overwritten. When the profile is reset all
stale scores are removed.

The profile is an averaged vector, not a recording — speech cannot be
reconstructed from it. Reset clears the profile and all marks.

## Privacy

- Audio never leaves your devices by default, and transcripts stay local
  except for two opt-ins: the diarist's phrases sent to the configured LLM
  gateway when you build insights (voice-filtered, see above), and the
  text-only S3/B2 backup (snapshot zip + text export; audio upload is off
  unless `s3_audio: true`). The network is used by Syncthing between phone and
  computer, plus one-time model downloads.
- Set `access_token` so every page and API call needs the secret, sent once as
  `?token=` or as a Bearer header. State-changing POSTs require JSON, a
  same-origin `Origin` header and a local/LAN `Host` name. Responses carry
  `X-Frame-Options: DENY`, `nosniff` and a no-referrer policy.
- The dashboard still speaks plain HTTP on the home network: anyone who can
  sniff the LAN could read traffic. Do not expose port 8090 to the internet;
  for remote access put it behind a VPN such as WireGuard or Tailscale, or a
  TLS reverse proxy. The Android app allows cleartext traffic only for this
  LAN address.
- On the phone, chunks and `status.json` live in Android shared storage
  (`/sdcard/rec`) so Syncthing can read them; another app with storage
  permission could read them. The Termux script and the voice files stay in
  Termux's private home. `status.json` contains only a timestamp and a chunk
  name.
- The repository contains code only — no recordings, transcripts or voice
  profiles. `config.local.json`, `diary.db` and every `*.npy` are ignored.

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
  seconds of transcription. If the PC was off, Syncthing catches up first and
  the backlog transcribes in parallel (up to 3 workers).
- **No root required** — and none of the tricks here depend on it.

## Layout

```
pc/
  config.py          paths and identifiers
  pipeline.py        transcribe new chunks (--watch: as they arrive; pool for backlog)
  rerate.py          recompute voice similarity after enrollment (cached vectors)
  voicecache.py      CAM++ vector cache in diary.db (chunk + ms offsets)
  insights.py        day summary and lists through OpenCode Go
  searchindex.py     SQLite FTS5 index over stemmed words
  export.py          human-readable text export of the diary (summary + phrases)
  s3backup.py        offsite S3/B2 backup: snapshot zip + text export (audio opt-in, off)
  denoise.py         non-destructive cleaned listening copies (RNNoise/gentle), originals untouched
  junk.py            learn short-garbage phrases from history and hide/restore them
  health.py          one-command status check (watcher, sync, backup, disk, S3)
  run_insights.bat   batch run for the scheduler
  store.py           SQLite: insights, build log, tasks, vectors, search index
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
