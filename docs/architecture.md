# Architecture

## Data flow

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

The same phrase therefore shows local time on both devices.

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

## Voice profile and recompute

CAM++ (`campplus.onnx`, sherpa-onnx) computes an embedding per segment. The
"this is my voice" button averages the phrase vector into the profile and
normalises it. Similarity is the cosine between profile and segment.

The pipeline can only write `sim` for segments it transcribes *after* the
profile exists. `rerate.py` fills in the rest: it walks every transcript file,
decodes each chunk once, and rewrites rows with fresh scores. `web.py` starts it
in a background process after each enrollment and exposes progress in the API
(`rating`).

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state?date=YYYY-MM-DD&tz=300` | day state: feed, hours, statuses, profanity counts |
| GET | `/api/day?date=YYYY-MM-DD&offset=0&limit=200` | paged feed of a day |
| POST | `/api/enroll` | `{file, a, b}` — add a fragment to the profile |
| GET | `/api/insights?date=YYYY-MM-DD` | cached day insights or their status |
| POST | `/api/insights` | `{date, force}` — start a background build |
| GET | `/api/builds?date=YYYY-MM-DD` | build log for the day |
| GET | `/api/tasks?date=YYYY-MM-DD` | task checkboxes |
| POST | `/api/tasks` | `{date, text, done}` — tick a task |
| GET | `/api/search?q=...` | substring search across all transcripts |
| GET | `/audio/<file>.opus` | serve the original chunk |

Insights, the build log and the checkboxes live in `diary.db` (SQLite, WAL),
not in loose files: a crash costs at most the last transaction.

Static dashboard files are served from `pc/ui/build`.
