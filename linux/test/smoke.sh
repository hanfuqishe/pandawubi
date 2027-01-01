#!/bin/bash
# Xvfb + 独立 dbus/ibus 会话下的冒烟测试。
set -u
export DISPLAY=:99
export GDK_BACKEND=x11
export GTK_IM_MODULE=ibus
export XMODIFIERS=@im=ibus
export WUBI_DATA_DIR="$HOME/panda-wubi/data"
export WUBI_X11_CANDIDATE=1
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
rm -f /tmp/pw/app.txt /tmp/pw/engine.log /tmp/pw/shot*.png /tmp/pw/ibusd.log
dbus-run-session -- bash -c '
  ibus-daemon --panel disable --xim -r >/tmp/pw/ibusd.log 2>&1 &
  sleep 2
  echo "--- engines"
  ibus list-engine 2>/dev/null | grep -i -E "panda|Panda" || echo "(no panda engine)"
  ibus engine panda
  sleep 0.6
  python3 "$HOME/pw/gtkapp.py" >/tmp/pw/app.txt 2>/tmp/pw/gtk.err &
  sleep 2
  WID=$(xdotool search --name PandaTest | head -1)
  echo "WID=$WID"
  xdotool windowfocus --sync $WID
  sleep 0.4
  xdotool mousemove 640 450 click 1
  sleep 0.4
  k() { xdotool key --delay 130 "$@"; sleep 0.35; }
  t() { xdotool type --delay 130 "$1"; sleep 0.5; }

  # 1) 组码 wq + 空格
  t "wq"; k space
  echo "step1"; sleep 0.4
  # 2) wqv + 空格（词）
  t "wqv"; k space
  echo "step2"; sleep 0.4
  # 3) Z 拼音反查 ni
  t "zni"; sleep 0.6
  import -window root /tmp/pw/shot_py.png 2>/dev/null || true
  k space
  echo "step3"; sleep 0.4
  # 4) 便捷输入 ;123 + 空格
  k semicolon; t "123"; k space
  echo "step4"; sleep 0.4
  # 5) 便捷输入 ;abc + 回车
  k semicolon; t "abc"; k Return
  echo "step5"; sleep 0.4
  # 6) 便捷输入 ; 后直接空格 -> ；
  k semicolon; k space
  echo "step6"; sleep 0.4
  # 7) 标点 .
  k period
  echo "step7"; sleep 0.4
  # 8) 英文补全 Shift+a b c -> ab? 用大写 A 触发
  k shift+a; t "b"; t "c"; sleep 0.5
  k Return
  echo "step8"; sleep 0.4
  # 9) 中文组码并截候选窗
  t "w"
  sleep 0.6
  import -window root /tmp/pw/shot_w.png 2>/dev/null || true
  t "q"
  sleep 0.6
  import -window root /tmp/pw/shot_wq.png 2>/dev/null || true
  k space
  echo "step9"; sleep 0.4
  # 10) 切英文再切回
  k ctrl+shift+e
  t "hello"
  k Return
  echo "step10"; sleep 0.4
  k ctrl+shift+e
  # 11) 数字后半角句号
  t "12"; k period
  echo "step11"; sleep 0.4
  xdotool key --delay 120 ctrl+a; sleep 0.2
  import -window root /tmp/pw/shot_final.png 2>/dev/null || true
' 2>/tmp/pw/dbus.err
echo "=== app text"
cat /tmp/pw/app.txt 2>/dev/null
echo "=== gtk err"
head -20 /tmp/pw/gtk.err 2>/dev/null
echo "=== engine log"
tail -60 /tmp/pw/engine.log 2>/dev/null
echo "=== ibusd log"
tail -15 /tmp/pw/ibusd.log 2>/dev/null
pkill -f "Xvfb :99" 2>/dev/null
