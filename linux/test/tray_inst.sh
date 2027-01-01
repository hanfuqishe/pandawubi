#!/bin/bash
# 已安装的托盘入口存活检查。
set -u
export DISPLAY=:99
export WUBI_USER_DIR=/tmp/pw/iuser
export WUBI_CONFIG_DIR=/tmp/pw/iconfig
mkdir -p /tmp/pw/iuser /tmp/pw/iconfig
pkill -f "Xvfb :99" 2>/dev/null
sleep 0.3
Xvfb :99 -screen 0 1280x900x24 >/tmp/pw/xvfb.log 2>&1 &
sleep 1
dbus-run-session -- bash -c '
  panda-wubi-tray >/tmp/pw/tray_out.log 2>&1 &
  TP=$!
  sleep 2.5
  if kill -0 $TP 2>/dev/null; then
    echo TRAY_ALIVE
    kill $TP
  else
    echo TRAY_DIED
    cat /tmp/pw/tray_out.log
  fi
' 2>/dev/null
echo "=== tray log"
cat /tmp/pw/tray_out.log 2>/dev/null
pkill -f "Xvfb :99" 2>/dev/null
