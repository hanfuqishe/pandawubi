#!/bin/bash
# 回归测试：
#   1) 繁体模式下候选上屏也要是繁体（CommitText 转换）
#   2) 组码/拼音反查中按标点（含全角标点）时，候选先自动上屏再输出标点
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
rm -f /tmp/pw/app.txt /tmp/pw/engine.log /tmp/pw/ibusd.log
rm -rf /tmp/pw/config/* /tmp/pw/user/*
dbus-run-session -- bash -c '
  ibus-daemon --panel disable --xim -r >/tmp/pw/ibusd.log 2>&1 &
  sleep 2
  ibus engine panda
  sleep 0.6
  python3 "$HOME/pw/gtkapp.py" >/tmp/pw/app.txt 2>/tmp/pw/gtk.err &
  sleep 2
  WID=$(xdotool search --name PandaTest | head -1)
  xdotool windowfocus --sync $WID
  sleep 0.4
  xdotool mousemove 640 450 click 1
  sleep 0.4
  k() { xdotool key --delay 130 "$@"; sleep 0.35; }
  t() { xdotool type --delay 130 "$1"; sleep 0.5; }
  P=0; F=0
  expect_tail() {
    local tailtxt
    tailtxt=$(tail -1 /tmp/pw/app.txt)
    case "$tailtxt" in
      *"$1"*) echo "PASS: $2 -> $tailtxt"; P=$((P+1)) ;;
      *) echo "FAIL: $2 -> $tailtxt (want tail $1)"; F=$((F+1)) ;;
    esac
  }
  # 1 组码 + 逗号
  t "wq"; k comma; sleep 0.4
  expect_tail "你，" "wq+comma"
  # 2 组码 + 句号
  t "wq"; k period; sleep 0.4
  expect_tail "你，你。" "wq+period"
  # 3 繁体：候选上屏为繁体
  k ctrl+j; sleep 0.3
  t "wu"; k space; sleep 0.4
  expect_tail "們" "trad wu+space"
  # 4 繁体：标点自动上屏繁体候选
  t "wu"; k period; sleep 0.4
  expect_tail "們們。" "trad wu+period"
  # 5 关闭繁体
  k ctrl+j; sleep 0.3
  # 6 全角逗号（中文键盘直接给出全角标点）
  t "wq"; xdotool key UFF0C; sleep 0.4
  expect_tail "你，" "wq+fullwidth comma"
  # 7 Z 拼音反查 + 逗号
  t "wq"; k space; sleep 0.4
  t "zni"; k comma; sleep 0.4
  expect_tail "你，" "zni+comma"
  echo "PASS=$P FAIL=$F"
' 2>/tmp/pw/dbus.err
echo "=== engine log (tail)"
tail -15 /tmp/pw/engine.log 2>/dev/null
pkill -f "Xvfb :99" 2>/dev/null
