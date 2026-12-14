#!/data/data/com.termux/files/usr/bin/bash
# Continuous recording in short chunks plus a heartbeat for the dashboard.
#
# Locations:
#   /sdcard/rec_tmp  — the chunk being recorded and the heartbeat temp file
#   /sdcard/rec      — finished files only (complete chunks, status.json), so
#                      Syncthing never sees a half-written or temporary name
#   /sdcard/rec/status.json — "alive, recording chunk N", rewritten every 10 s
#   ~/.diary_token   — optional dashboard access token (for the notification link)
#
# Install as ~/rec.sh, with a copy at ~/.termux/boot/00-rec.sh for Termux:Boot.

set -u

CHUNK=60           # chunk length in seconds
KEEP_DAYS=${KEEP_DAYS:-30}  # keep 30 days of audio by default; 0 = keep every chunk forever
OUT=/sdcard/rec
TMP=/sdcard/rec_tmp
HOME_DIR="$HOME"

prune_old() {
  [ "$KEEP_DAYS" -gt 0 ] 2>/dev/null || return 0
  find "$OUT" -maxdepth 1 -name '*.opus' -mtime +"$KEEP_DAYS" -delete 2>/dev/null || true
}

termux-wake-lock 2>/dev/null
mkdir -p "$OUT" "$TMP"
rm -f "$OUT/status.json.tmp"
prune_old

# Start Syncthing if it is not running
if ! pgrep -f "syncthing serve" >/dev/null 2>&1; then
  nohup syncthing serve --home="$HOME_DIR/.config/syncthing" --no-browser >/dev/null 2>&1 &
fi

# Recover chunks left over from a previous run instead of losing them
for f in "$TMP"/*.opus; do
  [ -e "$f" ] || continue
  sz=$(stat -c '%s' "$f" 2>/dev/null || echo 0)
  if [ "$sz" -gt 10000 ]; then
    dst="$OUT/$(basename "$f")"
    if [ -e "$dst" ]; then
      # such a chunk already exists: keep the more complete one
      cur=$(stat -c '%s' "$dst" 2>/dev/null || echo 0)
      if [ "$sz" -gt "$cur" ]; then mv -f "$f" "$dst"; else rm -f "$f"; fi
    else
      mv "$f" "$dst"
    fi
  else
    rm -f "$f"
  fi
done

# Heartbeat: the dashboard reads it over adb, or from Syncthing without a cable.
# Every 30 s the same loop updates an ongoing notification, so the phone itself
# shows whether it is recording and whether anything is still waiting to sync.
PC_URL="${PC_URL:-http://192.168.0.100:8090/}"
TOKEN=$(cat "$HOME_DIR/.diary_token" 2>/dev/null || echo "")
[ -n "$TOKEN" ] && PC_URL="${PC_URL}?token=$TOKEN"
(
  STKEY=$(grep -o '<apikey>[^<]*' "$HOME_DIR/.config/syncthing/config.xml" 2>/dev/null | head -1 | cut -d'>' -f2)
  FID=""
  tick=0
  while true; do
    CUR=$(cat "$HOME_DIR/cur_chunk" 2>/dev/null || echo "")
    # the temp file stays outside the synced folder: only the final rename lands in $OUT
    printf '{"ts":%s,"chunk":"%s"}' "$(date +%s)" "$CUR" > "$TMP/status.json.tmp"
    mv -f "$TMP/status.json.tmp" "$OUT/status.json"

    if [ $((tick % 30)) -eq 0 ]; then
      prune_old
    fi

    if [ $((tick % 3)) -eq 0 ]; then
      need=""
      size=$(du -sm "$OUT" 2>/dev/null | cut -f1)
      if [ -n "$STKEY" ]; then
        if [ -z "$FID" ]; then
          FID=$(curl -s -m 3 -H "X-API-Key: $STKEY" \
            "http://127.0.0.1:8384/rest/config/folders" 2>/dev/null \
            | sed -n 's/.*"id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -1)
        fi
        if [ -n "$FID" ]; then
          st=$(curl -s -m 3 -H "X-API-Key: $STKEY" \
            "http://127.0.0.1:8384/rest/db/status?folder=$FID" 2>/dev/null)
          nf=$(echo "$st" | sed -n 's/.*"needFiles":[[:space:]]*\([0-9]*\).*/\1/p' | head -1)
          nb=$(echo "$st" | sed -n 's/.*"needBytes":[[:space:]]*\([0-9]*\).*/\1/p' | head -1)
          [ -n "$nf" ] && need=" · ждёт синка: $nf ($((nb / 1048576)) МБ)"
        fi
      fi
      body="пишу · ${size:-?} МБ$need"
      termux-notification --id diary-status --title "Дневник речи" \
        --content "$body" --priority low --ongoing \
        --action "am start -a android.intent.action.VIEW -d $PC_URL" >/dev/null 2>&1
    fi

    tick=$((tick + 1))
    sleep 10
  done
) >/dev/null 2>&1 &

sleep 2

fails=0
while true; do
  TS=$(date +%Y%m%d-%H%M%S)
  echo "$TS" > "$HOME_DIR/cur_chunk"
  F="$TMP/${TS}.opus"
  termux-microphone-record -f "$F" -e opus -b 48 -l "$CHUNK" >/dev/null 2>&1

  # let the microphone settle, then check that recording actually started
  sleep 15
  SZ=$(stat -c '%s' "$F" 2>/dev/null || echo 0)
  if [ "$SZ" -lt 5000 ]; then
    termux-microphone-record -q >/dev/null 2>&1
    rm -f "$F"
    fails=$((fails+1))
    sleep 30
    continue
  fi
  fails=0

  # wait for the recorder to stop itself at $CHUNK seconds
  sleep $((CHUNK - 15))
  termux-microphone-record -q >/dev/null 2>&1
  sleep 1

  SZ=$(stat -c '%s' "$F" 2>/dev/null || echo 0)
  if [ "$SZ" -gt 10000 ]; then
    mv "$F" "$OUT/${TS}.opus"
    prune_old
  else
    rm -f "$F"
  fi
done
