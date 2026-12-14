# Как разложить на диске

Репозиторий — это код. Данные и окружение лежат отдельно и в git не попадают.

## Раскладка

```
speech-diary/            ← git: код
  pc/
    config.local.json    ← личные настройки, в git не идёт
    venv/                ← python-окружение, в git не идёт
    ui/build/            ← собранный дашборд, в git не идёт

D:\asr\                  ← данные, вне репозитория
  audio/rec/             ← куски с телефона (Syncthing)
  transcripts/           ← YYYY-MM-DD.jsonl
  models/                ← campplus.onnx
  state.json
  voice_profile.npy
```

Можно и всё вместе — данные рядом с кодом (`pc/audio/rec`, `pc/transcripts`):
тогда `config.local.json` не нужен совсем, пути по умолчанию совпадут.

## Разнести код и данные

`pc/config.local.json`:

```json
{
  "root": "D:\\asr",
  "audio": "D:\\asr\\audio\\rec",
  "transcripts": "D:\\asr\\transcripts",
  "models": "D:\\asr\\models",
  "state": "D:\\asr\\state.json",
  "profile": "D:\\asr\\voice_profile.npy",
  "phone_offset": "D:\\asr\\phone_offset.txt",
  "pipeline_log": "D:\\asr\\pipeline.log",
  "ui_build": "D:\\asr\\ui\\build",
  "serial": "СЕРИЙНИК",
  "adb": "C:\\Android\\platform-tools\\adb.exe",
  "syncthing_config": "D:\\syncthing\\config\\config.xml",
  "phone_id": "ID-ТЕЛЕФОНА-В-SYNCTHING"
}
```

Любой ключ можно заменить переменной окружения: `ASR_ROOT`, `ASR_AUDIO`,
`ASR_TRANSCRIPTS`, `ASR_SERIAL`, `ASR_ADB`, `ASR_SYNCTHING_CONFIG`,
`ASR_PHONE_ID`, `ASR_UI_BUILD`, `ASR_ASR_MODEL` и так далее.

## Обновление

```bash
cd speech-diary
git pull
cd pc
pip install -r requirements.txt      # если менялись зависимости
cd ui && npm install && npm run build && cd ..
```

Перезапустить `web.py`. Пайплайн подхватит новый код на следующем запуске по
расписанию.

После смены модели расшифровки стоит перегнать:

```bash
python pipeline.py --all
```

## Перенос на другую машину

1. Клонировать репозиторий.
2. Скопировать `config.local.json`, каталоги `audio/`, `transcripts/`, `models/`,
   `state.json`, `voice_profile.npy`.
3. `pip install -r requirements.txt`, `npm ci && npm run build`.
4. Заново подключить Syncthing (ID устройства меняется) и поправить
   `phone_id`.

## Что складывать в git не нужно

`pc/audio`, `pc/transcripts`, `pc/models`, `pc/state.json`,
`pc/voice_profile.npy`, `pc/config.local.json`, `pc/*.log`, `pc/venv`,
`pc/ui/node_modules`, `pc/ui/build` — всё это в `.gitignore`.

Проверить, что ничего лишнего не уходит:

```bash
git status --short
git ls-files | grep -E 'jsonl|opus|npy|config.local'
```

Вторая команда должна быть пустой.
