#!/bin/bash
# 设置/短语/托盘界面在 Xvfb 下的冒烟测试 + 截图
set -u
export DISPLAY=:99
export GDK_BACKEND=x11
export WUBI_DATA_DIR="$HOME/panda-wubi/data"
export WUBI_CONFIG_DIR=/tmp/pw/config
export WUBI_USER_DIR=/tmp/pw/user
mkdir -p /tmp/pw/user /tmp/pw/config
pkill -f "Xvfb :99" 2>/dev/null
sleep 0.3
Xvfb :99 -screen 0 1280x900x24 >/tmp/pw/xvfb_ui.log 2>&1 &
sleep 1
rm -f /tmp/pw/set.png /tmp/pw/phrase.png /tmp/pw/tray.png /tmp/pw/settings.log /tmp/pw/phrase.log /tmp/pw/tray.log /tmp/pw/config/config.ini
python3 "$HOME/panda-wubi/src/ui/panda_settings.py" >/tmp/pw/settings.log 2>&1 &
S=$!
sleep 2
WID=$(xdotool search --name "熊猫五笔 设置" | head -1)
echo "settings wid=$WID"
import -window root /tmp/pw/set.png 2>/dev/null || true
if [ -n "$WID" ]; then
  xdotool windowfocus --sync "$WID"; sleep 0.3
  eval $(xdotool getwindowgeometry --shell "$WID")
  echo "geometry: $X,$Y ${WIDTH}x${HEIGHT}"
  xdotool mousemove $((X + WIDTH - 118)) $((Y + HEIGHT - 32)) click 1; sleep 0.8
fi
echo "config exists: $(test -f /tmp/pw/config/config.ini && echo yes || echo no)"
kill $S 2>/dev/null
sleep 0.4
python3 "$HOME/panda-wubi/src/ui/panda_phrase.py" >/tmp/pw/phrase.log 2>&1 &
P=$!
sleep 1.5
PW=$(xdotool search --name "自定义短语" | head -1)
echo "phrase wid=$PW"
import -window root /tmp/pw/phrase.png 2>/dev/null || true
if [ -n "$PW" ]; then
  xdotool windowfocus --sync "$PW"; sleep 0.3
  xdotool mousemove 100 100 click 1; sleep 0.2
  xdotool type --delay 120 "foo"; sleep 0.2
  xdotool key Tab; sleep 0.2
  xdotool type --delay 120 "test phrase"; sleep 0.2
  xdotool key Return; sleep 0.5
fi
echo "user.tsv:"; cat /tmp/pw/user/user.tsv 2>/dev/null
kill $P 2>/dev/null
sleep 0.4
dbus-run-session -- bash -c '
  python3 "$HOME/panda-wubi/src/ui/panda_tray.py" >/tmp/pw/tray.log 2>&1 &
  T=$!
  sleep 2
  import -window root /tmp/pw/tray.png 2>/dev/null || true
  kill $T 2>/dev/null
  wait 2>/dev/null
' 2>/tmp/pw/tray_dbus.err
echo "=== settings log"; head -20 /tmp/pw/settings.log
echo "=== phrase log"; head -20 /tmp/pw/phrase.log
echo "=== tray log"; head -20 /tmp/pw/tray.log
cat /tmp/pw/tray_dbus.err | head -5
pkill -f "Xvfb :99" 2>/dev/null
