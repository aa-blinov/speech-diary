# Phone

## What you need

- Android 7+ (tested on a Pixel 2 XL running Android 11, stock firmware);
- [Termux](https://f-droid.org/packages/com.termux/) from F-Droid — the Play
  Store build is outdated;
- [Termux:API](https://f-droid.org/packages/com.termux.api/) for microphone
  access;
- [Termux:Boot](https://f-droid.org/packages/com.termux.boot/) for autostart;
- Syncthing, installed as a Termux package. A separate app is not needed.

No root and no unlocked bootloader.

## Install

```bash
pkg update
pkg install termux-api ffmpeg python syncthing git
git clone https://github.com/aa-blinov/speech-diary.git
cd speech-diary/phone
bash install.sh
```

`install.sh`:

1. stops an existing recording loop, if any;
2. copies `rec.sh` to `~` and to `~/.termux/boot/00-rec.sh`;
3. starts recording and prints the current `status.json`.

Check that it records:

```bash
ls -la /sdcard/rec_tmp/          # current chunk is growing
cat /sdcard/rec/status.json      # {"ts":...,"chunk":"..."}
ls -la /sdcard/rec/*.opus        # finished chunks
```

## Permissions without which nothing works

1. **Microphone.** The first `termux-microphone-record` triggers an Android
   permission prompt — allow it. If the prompt never appears, check Termux in
   system settings.
2. **Battery.** Settings → Apps → Termux → Battery → "Unrestricted". Otherwise
   Android suspends the recording after a few minutes.
3. **Autostart.** Open Termux:Boot once after installing so it registers as a
   boot receiver; otherwise `~/.termux/boot/00-rec.sh` never runs.
4. **Storage.** On Android 11+ run `termux-setup-storage` once so Termux can
   write to `/sdcard`.

## How recording works

`termux-microphone-record` writes opus at 48 kbit/s mono, in one-minute chunks:

```
/sdcard/rec_tmp/20261214-141230.opus   ← being written
/sdcard/rec/20261214-141230.opus       ← finished
```

The move is a single `mv` after the file is closed. This matters: Syncthing must
never see a half-written file, or it will sync it twice and produce conflict
copies.

The dashboard heartbeat is `status.json`, rewritten every 10 seconds. Its
temporary file is written to `/sdcard/rec_tmp` and renamed into `/sdcard/rec`,
so Syncthing never sees a `status.json.tmp` name. The computer reads the
heartbeat directly over adb, so the page updates in seconds rather than
minutes.

If the dashboard uses `access_token`, put the same value into `~/.diary_token`
on the phone (one line, no spaces). The notification link then opens the
dashboard with `?token=...`. The shell also accepts a custom address through
the `PC_URL` environment variable.

## Syncthing

Inside Termux:

```bash
syncthing serve --home="$HOME/.config/syncthing" --no-browser
```

Open `http://127.0.0.1:8384/` (or the phone's IP from the computer) and create a
folder:

- path: `/sdcard/rec`
- mode: **Send Only**
- share it with the computer, and accept it there as **Receive Only** at
  `pc/audio/rec` (or whatever `config.local.json` says under `audio`).

`rec.sh` starts Syncthing itself if it is not running.

## After a reboot

Termux:Boot runs `~/.termux/boot/00-rec.sh`, which brings up Syncthing and the
recording loop. Chunks recorded while offline stay on the phone and travel when
the network returns.

## Stop and start

```bash
pkill -f rec.sh
pkill -f termux-microphone-record
```

Back on:

```bash
nohup bash ~/rec.sh >/dev/null 2>&1 &
```

Kill the recorder as well: a recorder left over from the old loop keeps the
microphone busy and the new loop only recovers after its first failed start
check. If `rec_tmp` still holds finished-looking `*.opus` files after a manual
restart, start `rec.sh` again - its recovery loop moves complete chunks into
`rec` and drops duplicates.
