# Voice profile

Why: the phone records more than your voice. A TV, a conversation nearby, a
colleague at the next desk — all of it lands in the transcript. The profile
separates your voice from everyone else's.

## Marking your phrases

1. Open the dashboard on the phone or the computer.
2. Find a phrase you definitely said.
3. Press "это я" ("this is me") to the right of the phrase.

Two or three phrases of a couple of seconds are enough. After each mark the
profile is recalculated and rows start showing a number — similarity to the
profile.

## How it works

- CAM++ (`campplus.onnx` via sherpa-onnx) turns each segment into a 192-number
  embedding.
- A mark averages the phrase vector into the profile and normalises it:
  `profile = normalize(profile + embedding)`.
- `sim` in the JSONL is the cosine between profile and segment: 0 is a different
  voice, 1 is the same one.

The profile lives in `voice_profile.npy` — an averaged vector, not a recording.
Speech cannot be reconstructed from it.

## Scores appear retroactively

The pipeline only writes `sim` for phrases transcribed after the profile exists.
Enrolling therefore starts `rerate.py`, which walks every transcript file,
decodes each chunk once and rewrites the rows with fresh scores. A day of speech
takes about 30 seconds; the dashboard shows "считаю близость 120/475" while it
runs.

You can also run it by hand:

```bash
python rerate.py
```

## Threshold

The "threshold" slider and the "my voice only" switch:

- 0.45 — soft; keeps your phrases, may let similar voices through;
- 0.55–0.65 — the usual setting in a quiet room;
- 0.7+ — only confident matches.

The threshold affects display only, never transcription.

## If the profile went bad

Symptom: your own phrases score 0.2–0.3 while other voices score 0.7+. That
means a wrong voice got into the profile (a TV, for instance).

```bash
rm pc/voice_profile.npy
python rerate.py     # optional: clears the old scores
```

Then mark two or three phrases you are sure about. Transcripts are untouched.

## Limits

- One profile: it cannot separate several people in one room.
- Very short phrases ("да", "угу") give unstable scores — do not judge by them.
- A different voice with a similar timbre may pass the threshold.
- The model expects 16 kHz; in heavy noise the embedding is noisy too.
