# Телефон

## Что понадобится

- Android 7+ (проверено на Pixel 2 XL, Android 11, стоковая прошивка);
- [Termux](https://f-droid.org/packages/com.termux/) — именно с F-Droid, версия из
  Google Play устарела;
- [Termux:API](https://f-droid.org/packages/com.termux.api/) — доступ к микрофону;
- [Termux:Boot](https://f-droid.org/packages/com.termux.boot/) — автозапуск после
  перезагрузки;
- Syncthing — ставится пакетом внутри Termux, отдельное приложение не нужно.

Root и разблокированный загрузчик **не нужны**.

## Установка

```bash
pkg update
pkg install termux-api ffmpeg python syncthing git
git clone https://github.com/<ваш-логин>/speech-diary.git
cd speech-diary/phone
bash install.sh
```

`install.sh`:

1. останавливает старую запись, если она была;
2. копирует `rec.sh` в `~` и в `~/.termux/boot/00-rec.sh`;
3. запускает запись и печатает текущий `status.json`.

Проверить, что пишет:

```bash
ls -la /sdcard/rec_tmp/          # файл текущего куска растёт
cat /sdcard/rec/status.json      # {"ts":...,"chunk":"..."}
ls -la /sdcard/rec/*.opus        # готовые куски
```

## Разрешения, без которых не работает

1. **Микрофон.** При первом `termux-microphone-record` Android спросит
   разрешение — разрешить. Если запрос не появился, проверить в настройках
   приложения Termux.
2. **Батарея.** Настройки → Приложения → Termux → Батарея → «Без ограничений».
   Иначе система усыпит запись через несколько минут.
3. **Автозапуск.** Открыть Termux:Boot один раз после установки (это регистрирует
   его как получателя загрузки), иначе `~/.termux/boot/00-rec.sh` не выполнится.
4. **Доступ к файлам.** Termux должен иметь доступ к `/sdcard` (на Android 11+
   это выдаётся через `termux-setup-storage`, запустить один раз).

## Как устроена запись

`termux-microphone-record` пишет opus 48 кбит/с моно. Куски по 5 минут:

```
/sdcard/rec_tmp/20261214-141230.opus   ← пишется сейчас
/sdcard/rec/20261214-141230.opus       ← готовый кусок
```

Перенос делается одним `mv` после закрытия файла. Это важно: Syncthing не
должен видеть недописанный файл, иначе получит его дважды и создаст конфликтную
копию.

Heartbeat для дашборда — `status.json`, перезаписывается раз в 10 секунд. Он
лежит в синхронизируемой папке, но компьютер читает его ещё и напрямую по adb,
поэтому статус на странице обновляется за секунды, а не за минуты.

## Syncthing

Внутри Termux:

```bash
syncthing serve --home="$HOME/.config/syncthing" --no-browser
```

Открыть `http://127.0.0.1:8384/` (или с компьютера по IP телефона), создать
папку:

- путь: `/sdcard/rec`
- режим: **Send Only**
- подключить к компьютеру, на компьютере принять папку в режиме
  **Receive Only** с путём `pc/audio/rec` (или тем, что указан в
  `config.local.json` → `audio`).

`rec.sh` сам поднимает Syncthing, если тот не запущен.

## Если телефон перезагрузился

Termux:Boot запускает `~/.termux/boot/00-rec.sh`, тот поднимает Syncthing и
запись. Пропущенные куски остаются на телефоне и уезжают, когда появится сеть.

## Выключить запись

```bash
pkill -f rec.sh
termux-microphone-record -q
```

Включить обратно:

```bash
nohup bash ~/rec.sh >/dev/null 2>&1 &
```
