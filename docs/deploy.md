# Layout on disk

The repository is code. Data and environment live outside it and never enter
git.

## Layout

```
speech-diary/            ← git: code
  pc/
    config.local.json    ← personal settings, not in git
    venv/                ← python environment, not in git
    ui/build/            ← built dashboard, not in git

D:\speech-data\                  ← data, outside the repository
  audio/rec/             ← chunks from the phone (Syncthing)
  transcripts/           ← YYYY-MM-DD.jsonl
  models/                ← campplus.onnx
  state.json
  voice_profile.npy
```

Everything can also live next to the code (`pc/audio/rec`, `pc/transcripts`):
then `config.local.json` is unnecessary, the defaults match.

## Separate code and data

`pc/config.local.json`:

```json
{
  "root": "D:\\speech-data",
  "audio": "D:\\speech-data\\audio\\rec",
  "transcripts": "D:\\speech-data\\transcripts",
  "models": "D:\\speech-data\\models",
  "state": "D:\\speech-data\\state.json",
  "profile": "D:\\speech-data\\voice_profile.npy",
  "phone_offset": "D:\\speech-data\\phone_offset.txt",
  "pipeline_log": "D:\\speech-data\\pipeline.log",
  "ui_build": "D:\\speech-data\\ui\\build",
  "serial": "SERIAL",
  "adb": "C:\\Android\\platform-tools\\adb.exe",
  "syncthing_config": "D:\\syncthing\\config\\config.xml",
  "phone_id": "PHONE-DEVICE-ID"
}
```

Any key can be replaced by an environment variable: `ASR_ROOT`, `ASR_AUDIO`,
`ASR_TRANSCRIPTS`, `ASR_SERIAL`, `ASR_ADB`, `ASR_SYNCTHING_CONFIG`,
`ASR_PHONE_ID`, `ASR_UI_BUILD`, `ASR_ASR_MODEL`, and so on.

## Updating

```bash
cd speech-diary
git pull
cd pc
pip install -r requirements.txt      # if dependencies changed
cd ui && npm install && npm run build && cd ..
```

Restart `web.py`. The pipeline picks up new code on its next scheduled run.

After switching models, reprocess the archive:

```bash
python pipeline.py --all
```

## Moving to another machine

1. Clone the repository.
2. Copy `config.local.json`, plus `audio/`, `transcripts/`, `models/`,
   `state.json`, `diary.db`, `voice_profile.npy`, `voice_pos.npy`,
   `voice_neg.npy`. The `cache/` folder is derived and can be skipped; the
   old `insights/` folder is imported once into `diary.db` and can be skipped.
3. `pip install -r requirements.txt`, `npm ci && npm run build`.
4. Reconnect Syncthing (device IDs change) and fix `phone_id`.

## What must never be committed

`pc/audio`, `pc/transcripts`, `pc/models`, `pc/state.json`, `pc/diary.db*`,
`pc/*.npy` (voice profile, positives, negatives), `pc/config.local.json`,
`pc/*.log`, `pc/venv`, `pc/ui/node_modules`, `pc/ui/build` — all of it is in
`.gitignore`.

Verify before pushing:

```bash
git status --short
git ls-files | grep -E 'jsonl|opus|npy|config.local'
```

The second command must print nothing.
