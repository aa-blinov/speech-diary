#!/data/data/com.termux/files/usr/bin/bash
# Непрерывная запись с телефона кусками по 5 минут + heartbeat для дашборда.
#
# Куда пишет:
#   /sdcard/rec_tmp  — кусок, который пишется сейчас
#   /sdcard/rec      — готовые куски (только целые файлы, чтобы Syncthing не рвал их)
#   /sdcard/rec/status.json — отметка «жив, пишу кусок N» раз в 10 секунд
#
# Ставится в ~/rec.sh, копия в ~/.termux/boot/00-rec.sh для Termux:Boot.

set -u

CHUNK=300          # длина куска в секундах
OUT=/sdcard/rec
TMP=/sdcard/rec_tmp
HOME_DIR="$HOME"

termux-wake-lock 2>/dev/null
mkdir -p "$OUT" "$TMP"

# Syncthing поднимаем сами, если он не запущен
if ! pgrep -f "syncthing serve" >/dev/null 2>&1; then
  nohup syncthing serve --home="$HOME_DIR/.config/syncthing" --no-browser >/dev/null 2>&1 &
fi

# Куски, оставшиеся от предыдущего запуска, возвращаем в дело, чтобы не потерялись
for f in "$TMP"/*.opus; do
  [ -e "$f" ] || continue
  sz=$(stat -c '%s' "$f" 2>/dev/null || echo 0)
  if [ "$sz" -gt 10000 ]; then
    dst="$OUT/$(basename "$f")"
    if [ -e "$dst" ]; then
      # такой кусок уже есть: оставляем более полный, второй убираем
      cur=$(stat -c '%s' "$dst" 2>/dev/null || echo 0)
      if [ "$sz" -gt "$cur" ]; then mv -f "$f" "$dst"; else rm -f "$f"; fi
    else
      mv "$f" "$dst"
    fi
  else
    rm -f "$f"
  fi
done

# Heartbeat: дашборд читает его по adb (или из синка, если кабеля нет)
(
  while true; do
    CUR=$(cat "$HOME_DIR/cur_chunk" 2>/dev/null || echo "")
    printf '{"ts":%s,"chunk":"%s"}' "$(date +%s)" "$CUR" > "$OUT/status.json.tmp"
    mv "$OUT/status.json.tmp" "$OUT/status.json"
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

  # даём микрофону выйти на режим и проверяем, что запись реально идёт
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

  # ждём конца куска; рекордер останавливается сам на $CHUNK секунде
  sleep $((CHUNK - 15))
  termux-microphone-record -q >/dev/null 2>&1
  sleep 1

  SZ=$(stat -c '%s' "$F" 2>/dev/null || echo 0)
  if [ "$SZ" -gt 10000 ]; then
    mv "$F" "$OUT/${TS}.opus"
  else
    rm -f "$F"
  fi
done
