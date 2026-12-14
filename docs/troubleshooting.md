# Troubleshooting

## The dashboard says "offline"

Check in order:

1. Is the phone recording at all?
   ```bash
   adb shell 'ls -la /sdcard/rec_tmp/'
   adb shell 'cat /sdcard/rec/status.json'
   ```
   The chunk file must grow and `ts` must be recent.
2. Is the loop still alive?
   ```bash
   adb shell 'pgrep -af rec.sh'
   ```
   If empty, run `bash ~/rec.sh` in Termux.
3. Cable and adb:
   ```bash
   adb devices
   ```
   Without a device the status falls back to Syncthing and lags up to a minute —
   that is expected, the "alive" threshold simply widens.
4. Syncthing:
   ```bash
   curl -s -H "X-API-Key: <key>" http://127.0.0.1:8384/rest/system/connections
   ```

## Chunks never reach the computer

- `/sdcard/rec` must be **Send Only** on the phone and **Receive Only** on the
  computer. Two send-only folders never sync.
- Make sure Termux was not killed: `pgrep -af syncthing`.
- In Syncthing, look at "Out of Sync Items". If a file is marked as locally
  changed on the receive-only side, press "Revert Local Changes".

## The feed is empty although files exist

```bash
python pipeline.py --pull
python report.py
```
If `state.json` considers a file processed but there are no rows, the chunk was
silence. To reprocess a day:

```bash
python pipeline.py --all
```

## The transcript is nonsense

- Check the level: `ffmpeg -i chunk.opus -af volumedetect -f null -`. A peak
  around −30 dB means the microphone is too far; every model degrades there.
- A phone in a pocket sounds muffled; keep it on the desk or on a stand.
- A TV or a conversation nearby is not separated by the model — that is what the
  voice profile is for.
- Make sure the model really is `gigaam-v4-e2e-rnnt` (see `config.py`,
  `asr_model`).

## "Recording" is shown but no new phrases appear

Expected: a chunk closes every minute and the watcher transcribes it a few
seconds later. The delay between saying something and seeing it is about a
minute and a half. To hurry:
run `python pipeline.py` by hand.

## The dashboard does not open from the phone

- Port 8090 must be allowed through the computer's firewall.
- Both devices must be on the same network.
- `python web.py --port 8090` must listen on `0.0.0.0`, not only localhost.

## Every page returns 401 Unauthorized

`access_token` is set in `config.local.json`, but the browser or app has no
cookie yet. Open the dashboard once with the token:
`http://<computer-ip>:8090/?token=<token>`. The Android app has to be rebuilt
with `-DefaultUrl "http://192.168.0.100:8090/app?token=<token>"` (or the address
edited through the long-press dialog), and the phone's `~/.diary_token` must
contain the same token for the notification link. If the phone's address bar
reports a 403 instead, the server rejected the `Host` name: use an IP address
on the local network or a `.local`/plain hostname.

## The transcription task fails with "The process cannot access the file"

On Windows the watcher keeps `pipeline.log` open; a second process cannot
append to it. `run_pipeline.bat` writes to `pipeline-task.log` instead. If you
edit the `.bat` files, keep CRLF line endings, otherwise `cmd.exe` fails with a
"file not found" error and the scheduled task returns code 1.

## Recording stops when the screen locks

Android kills background processes. You need:

- Termux → Battery → "Unrestricted";
- `termux-wake-lock` (already called by `rec.sh`);
- disable battery optimisation for Termux in developer settings if available.

## Conflict copies in the audio folder

Files like `....sync-conflict-....opus` appear when the same file changed on both
sides. The scheme here prevents it (a chunk enters `rec` only when complete). If
it still happens, delete the conflict copy: the original is in place, and
transcription only looks at `YYYYMMDD-HHMMSS.opus` names.

## Background noise

Measured on a one-minute chunk: room/fan noise sits around -48 dBFS RMS and is
dominated by 100–300 Hz; active speech frames are about -30 dBFS, so SNR is
roughly 15 dB. Original `.opus` files are never altered. Before applying any
software filter, move the phone closer (30–50 cm), away from PC fans and off
hard surfaces; that buys more than any denoiser. A gentle
`highpass=f=80,afftdn=nr=8:nf=-48:tn=1` or RNNoise (`arnndn`, 48 kHz, `mix`
around 0.8) can clean a copy for listening. Measured on a noisy empty chunk,
RNNoise dropped RMS from -50.7 to -62.5 dB (about 12 dB) while speech chunks
lost only 0.5–1 dB; ASR text on speech changed on quiet phrases (similarity
0.84–0.96), and public comparisons report denoisers before ASR can raise WER,
so transcription stays on the raw audio. `pc/denoise.py` writes non-destructive
cleaned copies to `<root>/clean/`:

```bash
python denoise.py --fetch-model      # one-time RNNoise model sh.rnnn
python denoise.py 20261215-034521.opus
python denoise.py --all              # or --mode gentle (no model)
```

The original `.opus` in `audio/rec` is never overwritten. The ASR pipeline can
use the same filters on its temporary copy by setting `denoise` to `rnnoise`
or `gentle` in `config.local.json` (`off` by default; `denoise_mix` defaults to
0.8). If the `sh.rnnn` model is missing, the pipeline logs a warning and falls
back to raw audio; voice embeddings are always computed from the raw decode.

## Start over

```bash
rm pc/state.json
rm pc/transcripts/*.jsonl
python pipeline.py --all
```

Audio and the voice profile stay.
