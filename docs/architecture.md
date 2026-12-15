# Architecture

## Data flow

```mermaid
flowchart LR
    subgraph Phone["📱 Phone — Android / Termux"]
        REC["termux-microphone-record<br/>1-min opus chunks"]
        TMP["/sdcard/rec_tmp<br/>chunk being recorded"]
        REC_DIR["/sdcard/rec/<br/>finished chunks + status.json heartbeat"]
        APK["Android app / /app client<br/>(old WebView)"]
        REC --> TMP --> REC_DIR
    end

    subgraph PC["🖥 Computer"]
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

```
/sdcard/rec_tmp/<TS>.opus     being recorded
        │ closed
        ▼
/sdcard/rec/<TS>.opus         complete file ──Syncthing──▶ pc/audio/rec/<TS>.opus
/sdcard/rec/status.json       heartbeat ──────────────────▶ read over adb or from sync
                                                              │
                                                    pc/pipeline.py --watch
                                                    (new file → transcribe)
                                                              │
                                                    pc/transcripts/YYYY-MM-DD.jsonl
                                                              │
                                                    pc/web.py :8090 → Svelte UI
```

The file name is the chunk start time in the phone's timezone:
`20261214-141230.opus`. Chunks are one minute long: short enough that a phrase
reaches the screen about 80 seconds after it was spoken.

## Why two directories on the phone

`termux-microphone-record` writes a file progressively, and Syncthing on the
other side can start syncing a half-written file, then receive it again after it
changed — that is how conflict copies and broken recordings appear. So a chunk
lives in `rec_tmp` and reaches `rec` only after it is closed, with a single
`mv`. Files in the shared directory never change.

If the script is restarted mid-chunk, `rec.sh` picks up leftovers from `rec_tmp`
at startup; when a file with the same name already exists, the larger one wins.

## Transcript storage

One JSONL per day, one line per segment:

```json
{"file":"20261214-141230.opus","start":"2026-12-14T14:12:58.000",
 "end":"2026-12-14T14:13:04.500","text":"Да-да, там дело было в риалтайм.",
 "sim":0.61}
```

- `start`/`end` are in the phone's timezone (naive local time), because the
  chunk is stamped by the phone clock;
- `sim` is the cosine similarity to the voice profile, present only when a
  profile exists at transcription time.

The day is decided by the chunk start time, so a night recording does not get
split across two dates.

## Timezones

The phone and the computer may live in different timezones. The server keeps
times in the phone's zone and applies an offset for the client:

- the browser sends `?tz=<minutes from UTC>`;
- `web.py` shifts timestamps by `tz − phone offset`;
- `pipeline.py` refreshes the phone offset itself through
  `adb shell date +%z` (stored in `phone_offset.txt`).

The same phrase therefore shows local time on both devices. The phone screen
`/app` is rendered by the server in the phone's own timezone (its clock), while
the full dashboard shifts times to the browser's timezone; on the phone both
show the same hour.

The diary day follows the phone's clock: `/api/state.today` is the date in the
phone's timezone and the dashboard uses it as its "today". When the phone
crosses midnight before the computer, a reader who was on the old "today" is
moved to the new day automatically (and the next-day arrow and calendar allow
it), so the live feed keeps updating instead of looking stuck on yesterday. A
fresh page opened on yesterday's hash (an old bookmark or a restored tab) is
also moved to today; any older day stays open and shows a notice with an
"Открыть сегодня" button. A time deep link or a search filter is never moved.
`index.html` is served with `Cache-Control: no-cache` and hashed `_app` assets
with `immutable`, so a deploy never leaves a browser on an old bundle.

For enrollment the API receives `a`/`b` offsets inside the file, not shifted
timestamps: otherwise a client in another timezone would cut the wrong fragment.

## Heartbeat

`rec.sh` rewrites `status.json` every 10 seconds:

```json
{"ts":1797235861,"chunk":"20261214-141230"}
```

`web.py` reads it through two paths:

1. **over adb** — 2–9 seconds old, drives "recording now" and the current chunk
   progress;
2. **from Syncthing** — when no cable is attached; the "alive" threshold widens
   to 90 seconds because delivery lags.

If neither works, the page says "offline".

## Transcription

`onnx-asr` with `gigaam-v4-e2e-rnnt` (int8). The VAD is Silero with
`min_silence_duration_ms=450` and `speech_pad_ms=30`: pauses shorter than 450 ms
do not split a phrase, so the model sees a whole utterance instead of two words
without context.

Segments without Cyrillic but with Latin letters are dropped: on noise and TV
the model sometimes emits English words that have no place in a Russian diary.
Empty recognition results are not written at all. A chunk already present in
the day file is skipped by name, so a crash between appending and saving
`state.json` does not duplicate rows.

`pipeline.lock` is created with `O_CREAT|O_EXCL`; the watcher refreshes
`watch.lock` from a heartbeat thread while a long run is in progress, so a
second watcher does not steal the lock. `state.json` is replaced atomically.

## Voice profile and recompute

CAM++ (`campplus.onnx`, sherpa-onnx) computes a 192-float embedding per
segment. Vectors are stored in `voice_embeddings` in `diary.db`, keyed by
`(file, start_ms, end_ms)` relative to the chunk (`voicecache.py`), for every
phrase the pipeline or rerate embeds. "это я" appends the vector to
`voice_pos.npy`; the profile is the normalised mean of those vectors. "не я"
appends to `voice_neg.npy` and only informs the suggested threshold. Similarity
is the cosine between profile and segment; `speaker.load_profile()` and
`suggest_threshold()` are cached by file mtime/size.

The pipeline can only write `sim` for segments it transcribes *after* the
profile exists. `rerate.py` fills in the rest: it loads cached vectors, decodes
only chunks that still have uncached rows (into a temporary folder, removed at
once), embeds the missing phrases, then merges only changed `sim` fields into
the current day file while holding `pipeline.lock`. Rows appended by the
watcher during the run are kept. When no profile exists, rerate removes all
`sim` values instead. `web.py` starts it in a background process after each
enrollment and exposes progress in the API (`rating`); marking a phrase uses
the cached vector too, so no WAV cache is needed.

## Search index and caches

FTS5's `unicode61` tokenizer has no Russian stemming, so `searchindex.py`
stores each row as space-joined stems (`textsearch.stem`) in `search_fts` and
queries each stem as a prefix token (`"stem"*`), which is the same rule as the
linear scanner. `search_days` keeps each transcript file's `(mtime_ns, size)`;
only changed files are re-indexed, so pipeline appends, text edits and hidden
rows are reflected on the next query. `web.search_transcripts` falls back to
the old scan when FTS5 is unavailable. Archive Q&A retrieves candidates with
an OR query ordered by BM25 before applying the stem-count score.

`/api/state` polls every 5 seconds, so parsed day rows are cached per file
`(mtime_ns, size)`, `state.json` and the pipeline log tail by mtime/size, and
the chunk list for one second. `pipeline.py` keeps a live chunk in-process and
uses `ProcessPoolExecutor` workers (up to 3, `asr_workers=0` auto) only for a
backlog of 6+ waiting chunks.

LLM input is filtered to the diarist's voice (`insights.my_voice_only`,
`llm_only_my` on by default): explicit "не я" marks are excluded, explicit
"это я" marks are kept, and other rows need `sim >= llm_voice_threshold`
(default 0.45, matching the feed's default voice filter). Rows without a score
(too short to embed) stay, hidden rows never reach the LLM, and without a voice
profile nothing is filtered. The same filter applies to day summaries, the
digest/covered counts and archive Q&A context. The dashboard's local slider is
not uploaded; change `llm_voice_threshold` in `config.local.json` and restart
the watcher/dashboard, then rebuild the day to apply it immediately.

LLM calls fall back model-to-model without sleeping inside a round, wait once
between rounds (honouring `Retry-After`, capped, plus jitter), and keep
`llm_ranking` in `settings`: last successful model first, fresh models in
configured order, recently failed ones last. Before a day is sent to the
model, `compact_lines` drops filler-only lines and glues a short (<=2 words)
reply to its neighbour within two minutes; raw lines and `covered` counts stay
unchanged so incremental builds remain anchored to the raw day.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state?date=YYYY-MM-DD&tz=300` | day state: feed, hours, statuses, profanity counts |
| GET | `/api/day?date=YYYY-MM-DD&offset=0&limit=200` | paged feed of a day (`around=HH:MM[:SS]` jumps to a time) |
| POST | `/api/enroll` | `{file, a, b, negative?}` — add "это я" / "не я"; same mark again removes it; `{"action":"unmark"}` or `{"action":"reset"}` |
| GET | `/api/insights?date=YYYY-MM-DD` | cached day insights or their status |
| POST | `/api/insights` | `{date, force?, full?}` — start a background build |
| GET | `/api/versions?date=YYYY-MM-DD` | stored insight versions |
| GET | `/api/builds?date=YYYY-MM-DD` | build log for the day |
| GET | `/api/tasks?date=YYYY-MM-DD` | task checkboxes |
| POST | `/api/tasks` | `{date, text, done}` — tick a task; `{text, done, global:true}` ticks every day with that task |
| GET | `/api/tasks/all` | open/closed tasks across all days, deduplicated by text |
| GET | `/api/review?days=7&end=YYYY-MM-DD` | local 7/30-day review from the latest insights (mood, people, places, money, tasks …) |
| GET | `/api/settings` | insights structure and prompt templates, defaults, assembled preview |
| POST | `/api/settings` | `{config}` saves and validates them, `{action:"preview", config}` assembles prompts without saving, `{action:"reset"}` restores defaults |
| POST | `/api/segment` | `{file, start, end, text?, hidden?}` — edit or hide one phrase under the pipeline lock |
| GET | `/api/search?q=...&days=N&offset=0&limit=50` | word search with Russian endings (AND over words), optional last-N-days limit, newest first |
| POST | `/api/ask` | `{q}` — answer a question from matching phrases and day summaries; returns `answer`, `sources`, `usedLlm` |
| GET | `/audio/<file>.opus` | serve today's original chunk with HTTP Range (206) for seeking; any chunk not recorded today returns 404 |

Every `date` is validated as `YYYY-MM-DD`; `tz` must be an integer in
`-720..840`; unknown `/api/*` paths return JSON 404. When `access_token` is
configured, every page and endpoint requires it via `?token=`, `Authorization:
Bearer` or the `diary_token` HttpOnly cookie. POSTs require
`Content-Type: application/json`, a same-origin `Origin` (when the browser sends
one), and a local/LAN `Host` header; `HEAD` is supported like `GET` without a
body. Static files are resolved with a real-path boundary check.

Insights, the build log, task checkboxes, versions and voice marks live in
`diary.db` (SQLite, WAL), not in loose files: a crash costs at most the last
transaction. Legacy `insights/*.json` files are imported once and the folder is
renamed to `insights.imported`.

Insights structure and prompts are a JSON document stored in the `settings`
table (`key = insights_config`). `insights.py` validates it, builds the three
prompts by replacing `{fields}` (enabled sections with hints and limits) and
`{schema}` (the JSON schema example), and includes a hash of the settings in
the day digest. The result cleaner and the merge fallback are driven by the same
section list, so a custom section is parsed, merged and rendered like a
built-in one; adding a section the previous result does not have forces a full
build instead of an incremental update. `summary` is required and has the long
text limit; `mood`, `quote` and `tasks` keep their special rendering (chips,
blockquote, checkboxes); other list and text sections render as headed blocks,
either in the main column or under `прочее`.

Static dashboard files are served from `pc/ui/build`: `index.html` and other
non-hashed files go out with `Cache-Control: no-cache`, hashed `_app/immutable`
assets with a one-year `immutable` cache. `/app` is served by `pc/mobile.py`
(vanilla JS, ES2017) with `no-store`.

Editing a phrase (`segments.py`) rewrites its transcript row under
`pipeline.lock` with a temp file + retried replace; `hidden: true` rows are
skipped by the feed totals, profanity counts, search and insight builds, while
the raw text stays in the JSONL until the row is restored. `junk.py` learns
frequent 1–2 word garbage from the history (`junk_filter` setting), hides
matches with `hidden: true, junk: "short"` (never touching user-hidden rows or
rows already tagged, so manual un-hiding sticks), and the pipeline tags new
short garbage the same way. `junk.py --restore` un-hides only tagged rows. Search and archive
questions share `textsearch.py` (a small Russian ending stripper; question
retrieval scores phrases by matched stems instead of requiring every word).
`backup.py` makes a consistent SQLite copy plus transcripts and voice vectors
into `backups/diary-*.zip` once a day, keeping `backup_keep` archives; the same
`snapshot_zip()` helper is used by `s3backup.py` for hourly offsite snapshots.

`export.py` renders the text extract: a brief per-day section from the latest
successful insight (summary, mood, tasks with checkboxes, lists) followed by
all visible phrases. `s3backup.py` uploads a fresh snapshot zip and the text
export to an S3-compatible bucket under `diary/backups/` and `diary/text/`
(with `latest.txt`), pruning snapshots and dated text older than `s3_keep`
days. Audio upload is optional and off by default (`s3_audio`), so offsite
storage holds text only. The watcher spawns a background sync when stale
(`s3backup.lock`/`s3backup.state.json`, interval `s3_sync_hours`); the hourly
`ASR S3 Backup` task runs the same `s3backup.py`. S3 credentials live only in
`config.local.json` or environment variables; `health.py` checks the last sync
state.
