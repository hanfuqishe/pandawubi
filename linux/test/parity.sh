#!/bin/bash
# 功能对照测试（Xvfb + 独立 dbus/ibus 会话）。
set -u
MODE="${1:-custom}"
export DISPLAY=:99
export GDK_BACKEND=x11
export GTK_IM_MODULE=ibus
export XMODIFIERS=@im=ibus
export WUBI_DATA_DIR="$HOME/panda-wubi/data"
if [ "$MODE" = "custom" ]; then
  export WUBI_X11_CANDIDATE=1
else
  export WUBI_X11_CANDIDATE=0
fi
export WUBI_USER_DIR=/tmp/pw/user
export WUBI_CONFIG_DIR=/tmp/pw/config
export WUBI_LOG=1
export WUBI_LOG_PATH=/tmp/pw/engine.log
export IBUS_COMPONENT_PATH="$HOME/pw/comp:$HOME/.local/share/ibus/component:/usr/share/ibus/component"
export XDG_CACHE_HOME=/tmp/pw/cache
mkdir -p /tmp/pw/user /tmp/pw/config /tmp/pw/cache
pkill -f "Xvfb :99" 2>/dev/null
sleep 0.3
Xvfb :99 -screen 0 1280x900x24 >/tmp/pw/xvfb.log 2>&1 &
sleep 1
rm -f /tmp/pw/parity_app.txt /tmp/pw/engine.log /tmp/pw/parity_*.png /tmp/pw/ibusd.log
rm -rf /tmp/pw/config/* /tmp/pw/user/*
dbus-run-session -- bash -c '
  ibus-daemon --panel disable --xim -r >/tmp/pw/ibusd.log 2>&1 &
  sleep 2
  ibus engine panda
  sleep 0.6
  python3 "$HOME/pw/gtkapp.py" >/tmp/pw/parity_app.txt 2>/tmp/pw/gtk.err &
  sleep 2
  WID=$(xdotool search --name PandaTest | head -1)
  xdotool windowfocus --sync $WID
  sleep 0.4
  xdotool mousemove 640 450 click 1
  sleep 0.4
  k() { xdotool key --delay 120 "$@"; sleep 0.35; }
  t() { xdotool type --delay 120 "$1"; sleep 0.45; }
  mark() { echo "=== $1" >> /tmp/pw/parity_steps.txt; }
  clearall() { k ctrl+a; k BackSpace; sleep 0.2; }

  : > /tmp/pw/parity_steps.txt

  mark "01 Z list (z+space)"
  t "z"; k space; sleep 0.3
  clearall

  mark "02 date (date+space)"
  t "date"; k space; sleep 0.3
  clearall

  mark "03 time (time+space)"
  t "time"; k space; sleep 0.3
  clearall

  mark "04 week (week+space)"
  t "week"; k space; sleep 0.3
  clearall

  mark "05 trad on: wu -> 們"
  k ctrl+j; sleep 0.3
  t "wu"; k space; sleep 0.3
  clearall

  mark "06 trad off: wu -> 们"
  k ctrl+j; sleep 0.3
  t "wu"; k space; sleep 0.3
  clearall

  mark "07 pinyin page: commit 你, then zni, =, space"
  # 先上屏一个词让 Z 进入拼音（需要最近上屏列表非空）
  t "wq"; k space; sleep 0.3
  clearall
  t "zni"; sleep 0.4
  k equal; sleep 0.4
  import -window root /tmp/pw/parity_py2.png 2>/dev/null || true
  k space; sleep 0.3
  clearall

  mark "08 pinyin exact: znihao+space"
  t "znihao"; sleep 0.5
  k space; sleep 0.3
  clearall

  mark "09 custom word: 一 工 -> ctrl+= -> enter -> ggaa"
  t "g"; k space; sleep 0.3
  t "a"; k space; sleep 0.3
  k ctrl+equal; sleep 0.6
  import -window root /tmp/pw/parity_custom.png 2>/dev/null || true
  k Return; sleep 0.6
  clearall
  t "ggaa"; sleep 0.4
  k space; sleep 0.3
  clearall

  mark "10 session word: 你 + 好"
  t "wqiy"; k space; sleep 0.3
  t "vbg"; k space; sleep 0.4
  clearall

  mark "11 punctuation: comma -> ，"
  k comma; sleep 0.3
  clearall

  mark "12 quotes toggle"
  k apostrophe; sleep 0.2
  k apostrophe; sleep 0.2
  k apostrophe; sleep 0.3
  clearall

  mark "13 quick ;123; (semicolon) -> 100+23? raw? "
  k semicolon; t "123"; k semicolon; sleep 0.4
  k Return; sleep 0.3
  clearall

  mark "14 quick ;1.5 + space"
  k semicolon; t "1"; k period; t "5"; k space; sleep 0.4
  clearall

  mark "15 native lookup mode smoke: wq+space"
  t "wq"; k space; sleep 0.3

  sleep 0.5
  import -window root /tmp/pw/parity_final.png 2>/dev/null || true
' 2>/tmp/pw/dbus.err
echo "=== steps"
cat /tmp/pw/parity_steps.txt 2>/dev/null
echo "=== app text"
cat /tmp/pw/parity_app.txt 2>/dev/null
echo "=== gtk err"
head -20 /tmp/pw/gtk.err 2>/dev/null
echo "=== engine log"
grep -E "engine init|custom word|session word|pinyin|toggle trad|request applied|error|Traceback" /tmp/pw/engine.log 2>/dev/null | head -40
pkill -f "Xvfb :99" 2>/dev/null
