#!/bin/sh
# 熊猫五笔 Linux 卸载脚本。用法：sudo sh linux/uninstall.sh [--purge]
set -eu

if [ "$(id -u)" != "0" ]; then
    echo "请用管理员权限运行：sudo sh linux/uninstall.sh"
    exit 1
fi
PURGE=0
[ "${1:-}" = "--purge" ] && PURGE=1

echo "==> 卸载程序文件"
rm -rf /usr/lib/panda-wubi /usr/share/panda-wubi
rm -f /usr/share/ibus/component/panda-wubi.xml
rm -f /usr/bin/panda-wubi-settings /usr/bin/panda-wubi-phrase /usr/bin/panda-wubi-tray
rm -f /usr/share/applications/panda-wubi-settings.desktop \
      /usr/share/applications/panda-wubi-phrase.desktop \
      /etc/xdg/autostart/panda-wubi-tray.desktop
for n in panda cat dog crane en caps trad; do
    rm -f "/usr/share/icons/hicolor/128x128/apps/panda-wubi-$n.png"
done
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
fi
if [ "$PURGE" = "1" ]; then
    if [ -n "${SUDO_USER:-}" ]; then
        H=$(getent passwd "$SUDO_USER" | cut -d: -f6)
    else
        H=${HOME:-/root}
    fi
    if [ -n "$H" ]; then
        rm -rf "$H/.config/panda-wubi" "$H/.local/share/panda-wubi"
        echo "==> 已删除用户数据：$H/.config/panda-wubi、$H/.local/share/panda-wubi"
    fi
fi
echo "卸载完成。卸载时请在 GNOME 输入源里先切换走或移除「熊猫五笔」。"
