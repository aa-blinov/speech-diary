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

Decoded WAVs in `cache/` are a derived cache: `pipeline.py` and `rerate.py`
delete WAVs older than three days and prune the oldest further if the cache
grows past about 1.2 GB. Recordings, transcripts and `diary.db` are never
pruned automatically. Once a day the watcher also writes a backup zip with
`diary.db`, transcripts and voice vectors to `backups/` (keeps the last
`backup_keep`, default 10). For audio cleanup set `KEEP_DAYS` in the phone's
`rec.sh` (0 keeps everything). The dashboard shows a watcher heartbeat in the
status popover and can send a browser notification when recording or the
watcher stops (notifications need localhost or HTTPS).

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
