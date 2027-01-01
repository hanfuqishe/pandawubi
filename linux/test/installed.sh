#!/bin/bash
# 已安装模式的快速验证（用 /usr/share/ibus/component/panda-wubi.xml 与 /usr/share/panda-wubi）。
set -u
export DISPLAY=:99
export GDK_BACKEND=x11
export GTK_IM_MODULE=ibus
export XMODIFIERS=@im=ibus
unset WUBI_DATA_DIR WUBI_THEME_DIR WUBI_X11_CANDIDATE
export WUBI_USER_DIR=/tmp/pw/iuser
export WUBI_CONFIG_DIR=/tmp/pw/iconfig
export WUBI_LOG=1
export WUBI_LOG_PATH=/tmp/pw/inst_engine.log
export XDG_CACHE_HOME=/tmp/pw/cache
mkdir -p /tmp/pw/iuser /tmp/pw/iconfig /tmp/pw/cache
pkill -f "Xvfb :99" 2>/dev/null
sleep 0.3
Xvfb :99 -screen 0 1280x900x24 >/tmp/pw/xvfb.log 2>&1 &
sleep 1
rm -f /tmp/pw/inst_app.txt /tmp/pw/inst_engine.log
dbus-run-session -- bash -c '
  ibus-daemon --panel disable --xim -r >/tmp/pw/ibusd.log 2>&1 &
  sleep 2
  echo "--- list-engine"
  ibus list-engine 2>&1 | grep -i -E "panda|熊猫" || echo "(no panda engine)"
  ibus engine panda
  sleep 0.6
  python3 "$HOME/pw/gtkapp.py" >/tmp/pw/inst_app.txt 2>/tmp/pw/gtk.err &
  sleep 2
  WID=$(xdotool search --name PandaTest | head -1)
  xdotool windowfocus --sync $WID
  sleep 0.4
  xdotool mousemove 640 450 click 1
  sleep 0.4
  k() { xdotool key --delay 120 "$@"; sleep 0.35; }
  t() { xdotool type --delay 120 "$1"; sleep 0.45; }
  t "wq"; k space
  t "wqv"; k space
  t "zni"; k space
  k ctrl+shift+e; t "hello"; k Return; k ctrl+shift+e
  sleep 0.4
' 2>/tmp/pw/dbus.err
echo "=== app text"
cat /tmp/pw/inst_app.txt 2>/dev/null
echo "=== gtk err"
head -10 /tmp/pw/gtk.err 2>/dev/null
echo "=== engine log"
cat /tmp/pw/inst_engine.log 2>/dev/null | head -20
echo "=== component"
cat /usr/share/ibus/component/panda-wubi.xml | grep exec
pkill -f "Xvfb :99" 2>/dev/null
