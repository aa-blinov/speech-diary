#!/data/data/com.termux/files/usr/bin/bash
# Устанавливает rec.sh и автозапуск при загрузке.
# Запускать из Termux, находясь в каталоге, куда скопирован этот файл:
#   bash install.sh
set -u

DIR=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$HOME/.termux/boot"

pkill -f "rec.sh" >/dev/null 2>&1
sleep 1
termux-microphone-record -q >/dev/null 2>&1
sleep 2

cp "$DIR/rec.sh" "$HOME/rec.sh"
cp "$HOME/rec.sh" "$HOME/.termux/boot/00-rec.sh"
chmod +x "$HOME/rec.sh" "$HOME/.termux/boot/00-rec.sh"

nohup bash "$HOME/rec.sh" >/dev/null 2>&1 &
sleep 8

echo "готово"
cat /sdcard/rec/status.json 2>/dev/null
echo
pgrep -af "rec.sh" | head -2
