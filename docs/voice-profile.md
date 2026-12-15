# Voice profile

Why: the phone records more than your voice. A TV, a conversation nearby, a
colleague at the next desk - all of it lands in the transcript. The profile
separates your voice from everyone else's.

## Marking your phrases

1. Open the dashboard on the phone or the computer.
2. Find 2-3 phrases you definitely said (better longer than two seconds).
3. Press "это я" ("this is me") to the right of each phrase.
4. Find 1-2 phrases that are definitely not you (TV, a call, a colleague) and
   press "не я" ("not me").
5. Press the "совет X" button next to the threshold slider, then turn on
   "только мой голос" ("my voice only").

The marks are stored per phrase in `diary.db` and shown on the row: a marked
button stays highlighted after a reload. Pressing the same button again removes
the mark; pressing the other button switches it.

## How it works

- CAM++ (`campplus.onnx` via sherpa-onnx) turns each segment into a 192-number
  embedding and normalises it.
- "это я" appends the vector to `voice_pos.npy`; the profile
  (`voice_profile.npy`) is always the normalised mean of the positive vectors.
- "не я" appends to `voice_neg.npy` and never enters the profile. It only marks
  where foreign voices end.
- `sim` in the JSONL is the cosine between profile and segment: 0 is a different
  voice, 1 is the same one.
- The suggested threshold is the middle between the weakest "это я" vector and
  the strongest "не я" vector; if they overlap it is placed just above the
  strongest foreign one. It is clamped to 0.20-0.90 and the button shows it.

The profile lives in `voice_profile.npy` (plus `voice_pos.npy` and
`voice_neg.npy`) - averaged vectors, not a recording. Speech cannot be
reconstructed from them.

## Scores appear retroactively

The pipeline only writes `sim` for phrases transcribed after the profile exists.
Each phrase's CAM++ vector is cached in `voice_embeddings` in `diary.db` keyed
by chunk and millisecond offsets. Enrolling starts `rerate.py`, which loads
those vectors and only decodes chunks with uncached rows (into temporary files
that are deleted at once), then merges changed `sim` values into the current
transcript files under the pipeline lock. Rows appended by the watcher while it
runs are kept. The first pass over an existing archive embeds the missing
phrases (about a minute and a half for 3500 phrases); after that a mark is just
a dot product per phrase and typically finishes in under a second. The
dashboard shows "считаю близость 120/475" while a pass runs.

After a reset the script removes every stale `sim` value, because no profile
means no score.

The worker refreshes `rerate.lock` on every progress tick. If it is killed
halfway, the dashboard detects the stale state (a fresh lock heartbeat and
progress are both required) and resumes the pass on the next poll, at most once
per ten minutes, so the counter never hangs on "считаю близость 2300/2967".
File swaps retry briefly because Windows refuses to replace a file while the
dashboard is reading it. A mark or reset made while a pass is running writes
`rerate.again`, and the worker makes one more pass with the updated profile as
soon as the current one ends.

You can also run it by hand:

```bash
python rerate.py
```

## Threshold

The "threshold" slider and the "только мой голос" switch:

- 0.45 - soft; keeps your phrases, may let similar voices through;
- 0.55-0.65 - the usual setting in a quiet room;
- 0.7+ - only confident matches.

The dashboard threshold affects display only, never transcription. The LLM
filter is separate: `llm_voice_threshold` (default 0.45) in `config.local.json`
controls which phrases are sent to the model (see
[architecture](architecture.md#search-index-and-caches)).

## If the profile went bad

Symptom: your own phrases score 0.2-0.3 while other voices score 0.7+. That
means a wrong voice got into the profile (a TV, for instance).

Reset it from the dashboard (the reset endpoint) or delete the files:

```bash
rm pc/voice_profile.npy pc/voice_pos.npy pc/voice_neg.npy
python rerate.py     # clears the old scores
```

The reset button in the UI also clears the persisted marks in `diary.db`.
Then mark two or three phrases you are sure about. Transcripts are untouched.

## Limits

- One profile: it cannot separate several people in one room.
- Segments shorter than 0.5 s are not scored - "да", "угу" show a dash.
- A different voice with a similar timbre may pass the threshold.
- Music and several voices at once produce a noisy vector.
- The model expects 16 kHz; in heavy noise the embedding is noisy too.
