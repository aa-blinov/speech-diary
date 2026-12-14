# Компьютер

## Что понадобится

- Python 3.10+;
- [ffmpeg](https://ffmpeg.org/) в `PATH` (`ffmpeg -version` должен работать);
- Node.js 20+ — только чтобы собрать дашборд;
- ~1 ГБ на модели, которые скачаются при первом запуске;
- Syncthing — тот же, что на телефоне.

## Установка

```bash
git clone https://github.com/<ваш-логин>/speech-diary.git
cd speech-diary/pc

python -m venv venv
venv\Scripts\activate            # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
```

Модели `onnx-asr` скачивает сам при первом распознавании. Отдельно нужен только
голосовой профиль:

```bash
# положить campplus.onnx в pc/models/
# скачать: https://github.com/k2-fsa/sherpa-onnx/releases (3dspeaker_speech_campplus_sv_zh-cn_16k-common)
```

Без этой модели всё работает, кроме отметки «это я»: `sim` будет пустым.

## Настройка

```bash
cp config.example.json config.local.json
```

Минимум, что стоит проверить:

- `audio` — куда Syncthing складывает куски с телефона;
- `transcripts` — куда писать расшифровки;
- `serial` — серийник телефона (`adb devices`), если подключено несколько;
- `syncthing_config` и `phone_id` — для индикатора «синхронизировано» в шапке.
  `phone_id` виден в Syncthing в свойствах телефона.

Пути можно не писать: по умолчанию всё лежит рядом с кодом
(`pc/audio/rec`, `pc/transcripts`, ...).

## Первый запуск

```bash
# забрать куски с телефона по кабелю и расшифровать
python pipeline.py --pull
```

Через несколько минут в `transcripts/` появится файл дня. Проверить:

```bash
python report.py             # сводка за сегодня
python report.py 2026-12-14  # за конкретный день
```

## Дашборд

```bash
cd ui
npm install
npm run build          # соберёт ui/build
cd ..

python web.py --port 8090
```

Открыть `http://127.0.0.1:8090/`. С телефона — `http://<ip-компьютера>:8090/`,
если разрешён входящий трафик на порт (брандмауэр Windows спросит при первом
запуске).

Для разработки интерфейса: `npm run dev` в `ui/` — Vite проксирует `/api` и
`/audio` на `127.0.0.1:8090`.

## Автоматизация

### Windows

Пайплайн каждые 10 минут:

```bat
schtasks /create /tn "ASR Pipeline" /tr "C:\speech-diary\pc\run_pipeline.bat" /sc minute /mo 10 /f
```

Дашборд при входе — положить ярлык на `windows/start-dashboard.vbs` в
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`. Путь внутри `.vbs`
поправить на свой.

### Linux / macOS

```cron
*/10 * * * * cd /opt/speech-diary/pc && ./venv/bin/python pipeline.py >> pipeline.log 2>&1
```

Дашборд — systemd-юнит на `web.py --port 8090` с `Restart=always`.

## Как это работает по шагам

1. Куски приезжают в `audio/rec` от Syncthing.
2. `pipeline.py` берёт файлы, которые не менялись последние 2 минуты (чтобы не
   схватить недоехавший кусок), и которых нет в `state.json`.
3. Каждый кусок: ffmpeg → WAV 16 кГц моно → Silero VAD → GigaAM v4 e2e RNNT.
4. Сегменты пишутся в `transcripts/YYYY-MM-DD.jsonl`; если есть голосовой
   профиль — с `sim`.
5. `state.json` запоминает обработанные файлы, поэтому повторный запуск ничего
   не дублирует.

Флаг `--all` перегоняет всё заново: чистит файлы расшифровок и `state.json`.
Полезно после смены модели.

## Сколько это ест

- 5-минутный кусок: ~2 МБ opus, расшифровка 5–30 секунд на CPU (int8, RNNT);
- сутки записи: ~600 МБ аудио (48 кбит/с);
- RAM: около 1 ГБ на процесс распознавания.
