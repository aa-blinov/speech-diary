# Computer

## What you need

- Python 3.10+;
- [ffmpeg](https://ffmpeg.org/) on `PATH` (`ffmpeg -version` must work);
- Node.js 20+ — only to build the dashboard;
- ~1 GB for models, downloaded on first use;
- Syncthing, the same one as on the phone.

## Install

```bash
git clone https://github.com/aa-blinov/speech-diary.git
cd speech-diary/pc

python -m venv venv
venv\Scripts\activate            # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
```

`onnx-asr` downloads ASR models itself on first recognition. Only the voice
model needs to be fetched by hand:

```bash
# put campplus.onnx into pc/models/
# source: https://github.com/k2-fsa/sherpa-onnx/releases
#         (3dspeaker_speech_campplus_sv_zh-cn_16k-common)
```

Without it everything works except the voice mark: `sim` stays empty.

## Configuration

```bash
cp config.example.json config.local.json
```

At minimum check:

- `audio` — where Syncthing delivers chunks;
- `transcripts` — where transcripts go;
- `serial` — phone serial from `adb devices`, if several are attached;
- `syncthing_config` and `phone_id` — for the "synced" indicator in the header.
  The phone's ID is visible in Syncthing under device properties.

Paths are optional: by default everything lives next to the code
(`pc/audio/rec`, `pc/transcripts`, ...).

## First run

```bash
# pull chunks over USB and transcribe
python pipeline.py --pull
```

After a few minutes a day file appears in `transcripts/`. Check it:

```bash
python report.py             # today
python report.py 2026-12-14  # a specific day
```

## Dashboard

```bash
cd ui
npm install
npm run build          # writes ui/build
cd ..

python web.py --port 8090
```

Open `http://127.0.0.1:8090/`. From the phone use
`http://<computer-ip>:8090/` if the firewall allows inbound traffic on the port
(Windows asks on first launch).

Protect the diary with a shared secret in `config.local.json`:

```json
{ "access_token": "a-long-random-string" }
```

Then open `http://<computer-ip>:8090/?token=a-long-random-string` once; the
server sets an HttpOnly cookie for a year, so bookmarks without the token keep
working after that. API clients can send `Authorization: Bearer <token>`. If the
token is empty, the dashboard trusts the whole local network. Plain HTTP is
still readable by anyone sniffing the LAN - do not expose the port to the
internet; use a VPN or a TLS reverse proxy for remote access.

For UI work: `npm run dev` in `ui/` — Vite proxies `/api` and `/audio` to
`127.0.0.1:8090`.

## Automation

The primary mode is **watch**: `run_watch.bat` keeps `pipeline.py --watch`
alive, and it transcribes a chunk a few seconds after the file appears. The
cost is one resident process holding the ASR model (~1 GB).

### Windows

Put a shortcut to `windows/start-watcher.vbs` into
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`, fix the path inside
the `.vbs`, and the watcher starts at logon and restarts itself on failure.

The scheduled task is optional, as a safety net when the watcher is not
running:

```bat
schtasks /create /tn "ASR Pipeline" /tr "C:\speech-diary\pc\run_pipeline.bat" /sc minute /mo 10 /f
```

The task writes to its own `pipeline-task.log`: on Windows a second process
cannot append to `pipeline.log` while the watcher holds it open, which made the
task exit with code 1. The pipeline lock is created atomically, so the task and
the watcher never transcribe the same chunk twice; a chunk already present in
the transcript is also skipped by name. Keep `*.bat` files with CRLF line
endings (`.gitattributes` does this on checkout).

Decoding now happens in temporary folders that are deleted immediately, so
`cache/` should stay empty; any old WAVs there are pruned by `config.prune_cache`
(older than a day or over 150 MB). Recordings, transcripts and `diary.db` are
never pruned automatically. Once a day the watcher also writes a backup zip
with `diary.db`, transcripts and voice vectors to `backups/` (keeps the last
`backup_keep`, default 10). Audio on the phone is cleaned by `KEEP_DAYS` in
`rec.sh` (default 30 days; `KEEP_DAYS=0` keeps everything); transcripts and the
search index stay. The dashboard shows a watcher heartbeat in the status
popover and can send a browser notification when recording or the watcher
stops (notifications need localhost or HTTPS). Before shutting down the PC,
`python health.py` checks watcher heartbeat, API, Syncthing pending files,
transcription queue, backup age and disk space in one command.

Launchers are single-instance: `web.py` exits with code 3 when another
dashboard holds `web.lock` (or the port is busy) and `pipeline.py --watch`
exits with code 3 when another watcher is alive; `run_web.bat` and
`run_watch.bat` exit on 3 instead of starting another restart loop, so logging
in twice or running the startup shortcut again does not pile up processes.

Offsite backup: add `s3_endpoint`, `s3_region`, `s3_bucket`, `s3_key_id` and
`s3_secret_key` to `config.local.json` (boto3 is in `requirements.txt`).
`python s3backup.py` uploads a fresh snapshot zip and the text export; audio
upload is off by default (`s3_audio: false`), set `s3_audio: true` only if
you really want audio offsite. Register `run_s3.bat` hourly with "Run task as
soon as possible after a missed start" (the watcher also spawns a background
sync when the last one is older than `s3_sync_hours`). `python export.py`
writes `backups/diary-text-latest.txt` locally.

Dashboard at logon: the same, with `windows/start-dashboard.vbs`.

After a reboot everything returns once the Windows user logs in: the Startup
folder launches `dashboard.vbs`, `watcher.vbs` and `syncthing.vbs`; the two
scheduled tasks run in the interactive session as well. At the lock screen
nothing runs on the PC, but the phone keeps recording and Syncthing delivers
the queued chunks afterwards, so no speech is lost. Lock files carry the
owner's PID: a lock left behind by a crashed or rebooted process is reclaimed
at once by the next watcher, pipeline, insights or rerate start instead of
blocking updates for hours.

### Linux / macOS

A systemd unit running `pipeline.py --watch` with `Restart=always`, plus one for
`web.py`. The ten-minute cron entry is the fallback, not the main path.

## What happens step by step

1. Chunks arrive in `audio/rec` from Syncthing.
2. `pipeline.py` takes files not modified for the last 2 minutes (so it never
   grabs a half-delivered chunk) and not listed in `state.json`.
3. Each chunk: ffmpeg → 16 kHz mono WAV → Silero VAD → GigaAM v4 e2e RNNT.
4. Segments are appended to `transcripts/YYYY-MM-DD.jsonl`, with `sim` when a
   voice profile exists.
5. `state.json` remembers processed files, so reruns do not duplicate rows.

`--all` reprocesses everything: it clears day files and `state.json`. Useful
after switching models.

## Cost

- A one-minute chunk: ~400 KB opus, 5–10 seconds to transcribe on CPU (int8, RNNT);
- a full day: ~600 MB of audio at 48 kbit/s;
- RAM: about 1 GB while recognising.
