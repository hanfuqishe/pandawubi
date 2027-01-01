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
rm -rf /usr/share/gnome-shell/extensions/panda-wubi@hanfu
EXT_NAME=panda-wubi@hanfu
if [ -n "${SUDO_USER:-}" ]; then
    SUID=$(id -u "$SUDO_USER")
    SUHOME=$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6 || true)
    if [ -n "$SUHOME" ]; then
        rm -rf "$SUHOME/.local/share/gnome-shell/extensions/$EXT_NAME"
    fi
    if [ -S "/run/user/$SUID/bus" ] && command -v gsettings >/dev/null 2>&1; then
        GS="DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$SUID/bus XDG_RUNTIME_DIR=/run/user/$SUID gsettings"
        CUR=$(su -s /bin/sh -c "$GS get org.gnome.shell enabled-extensions" "$SUDO_USER" 2>/dev/null || true)
        case "$CUR" in
            *"$EXT_NAME"*)
                NEW=$(printf '%s' "$CUR" | sed -e "s/'$EXT_NAME', //" -e "s/, '$EXT_NAME'//" -e "s/'$EXT_NAME'//")
                case "$NEW" in
                    "[]"|"@as []"|"@as [ ]") NEW="@as []" ;;
                esac
                su -s /bin/sh -c "$GS set org.gnome.shell enabled-extensions \"$NEW\"" "$SUDO_USER" >/dev/null 2>&1 || true
                ;;
        esac
    fi
fi
for sz in 16 24 32 48 64 128; do
    for n in panda cat dog crane en caps trad; do
        rm -f "/usr/share/icons/hicolor/${sz}x${sz}/apps/panda-wubi-$n.png"
    done
    rm -f "/usr/share/icons/hicolor/${sz}x${sz}/apps/panda-wubi.png"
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
