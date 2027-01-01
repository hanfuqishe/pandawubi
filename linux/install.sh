#!/bin/sh
# 熊猫五笔 Linux 安装脚本（IBus 引擎 + 设置/短语/托盘）。
# 用法：sudo sh linux/install.sh
set -eu

if [ "$(id -u)" != "0" ]; then
    echo "请用管理员权限运行：sudo sh linux/install.sh"
    exit 1
fi

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/.." && pwd)
if [ -n "${WUBI_SRC_DATA:-}" ]; then
    DATA_SRC=$WUBI_SRC_DATA
elif [ -f "$ROOT/data/dict-rime.bin" ]; then
    DATA_SRC=$ROOT/data
elif [ -f "$HERE/data/dict-rime.bin" ]; then
    DATA_SRC=$HERE/data
else
    echo "找不到词库目录（需要 data/dict-rime.bin）。" >&2
    exit 1
fi

LIB=/usr/lib/panda-wubi
SHARE=/usr/share/panda-wubi
ICONS=/usr/share/icons/hicolor/128x128/apps
COMPONENT=/usr/share/ibus/component
APPS=/usr/share/applications
AUTOSTART=/etc/xdg/autostart

echo "==> 安装文件到 $LIB"
rm -rf "$LIB"
install -d "$LIB" "$SHARE/themes" "$ICONS" "$COMPONENT" "$APPS" "$AUTOSTART"
cp -r "$HERE/panda_wubi" "$HERE/ui" "$HERE/icons" "$HERE/themes" "$LIB/"
find "$LIB" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
chmod 644 "$LIB"/panda_wubi/*.py "$LIB"/ui/*.py
chmod 755 "$LIB/panda_wubi/engine.py"

echo "==> 安装数据到 $SHARE"
for f in dict-rime.bin dict-qq.bin qqwubi86.dict.tsv pinyin.tsv punc.ini simp2trad.dat eng_words.txt; do
    if [ -f "$DATA_SRC/$f" ]; then
        cp -f "$DATA_SRC/$f" "$SHARE/$f"
    fi
done
cp -f "$HERE"/themes/*.png "$SHARE/themes/"
cp -f "$HERE"/icons/*.png "$SHARE/"
# 应用图标（设置/短语/托盘用）
for n in panda cat dog crane en caps trad; do
    if [ -f "$HERE/icons/$n.png" ]; then
        cp -f "$HERE/icons/$n.png" "$ICONS/panda-wubi-$n.png"
    fi
done
cp -f "$HERE/icons/panda.png" "$ICONS/panda-wubi.png"

echo "==> 注册 IBus 组件"
cp -f "$HERE/panda-wubi.xml" "$COMPONENT/panda-wubi.xml"
chmod 644 "$COMPONENT/panda-wubi.xml"
sed -i "s#/usr/lib/panda-wubi/panda_wubi/engine.py#$LIB/panda_wubi/engine.py#" "$COMPONENT/panda-wubi.xml"

echo "==> 安装命令行入口"
for pair in "settings:panda_settings.py" "phrase:panda_phrase.py" "tray:panda_tray.py"; do
    name=${pair%%:*}
    script=${pair#*:}
    cat > "/usr/bin/panda-wubi-$name" <<EOF
#!/bin/sh
exec /usr/bin/python3 "$LIB/ui/$script" "\$@"
EOF
    chmod 755 "/usr/bin/panda-wubi-$name"
done

echo "==> 安装桌面项与自启动"
cp -f "$HERE/apps/panda-wubi-settings.desktop" "$APPS/panda-wubi-settings.desktop"
cp -f "$HERE/apps/panda-wubi-phrase.desktop" "$APPS/panda-wubi-phrase.desktop"
cp -f "$HERE/apps/panda-wubi-tray.desktop" "$AUTOSTART/panda-wubi-tray.desktop"
chmod 644 "$APPS/panda-wubi-settings.desktop" "$APPS/panda-wubi-phrase.desktop" "$AUTOSTART/panda-wubi-tray.desktop"

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q "$APPS" >/dev/null 2>&1 || true
fi
if command -v ibus >/dev/null 2>&1; then
    ibus write-cache >/dev/null 2>&1 || true
fi

cat <<'EOF'

安装完成。接下来：
  1. 在 GNOME「设置 → 键盘 → 输入源」里点 +，添加「熊猫五笔」；
     或者注销重新登录后，在输入源列表里选择它。
  2. 若需要托盘图标，请确认已启用 AppIndicator 扩展（Ubuntu 默认自带
     ubuntu-appindicators@ubuntu.com）；托盘会在下次登录时自启动，
     也可手动运行：panda-wubi-tray &
  3. 设置窗口：panda-wubi-settings（或桌面菜单里的「熊猫五笔设置」）。
  4. 默认配置与会话状态会保存到 ~/.config/panda-wubi/，
     用户词组 ~/.local/share/panda-wubi/user.tsv，英文学习词
     ~/.local/share/panda-wubi/eng_user.txt。
  5. 如果正在运行的 ibus-daemon 没有加载新组件，可执行：
       ibus restart
     然后重新选择一次输入源。
  说明：Wayland 会话下使用 GNOME 原生候选窗（IBus 外观）；X11 会话下
  使用自绘的熊猫主题候选窗（与 Windows 版一致）。Shift 单击切换中/英在
  IBus 下不可用，默认快捷键为 Ctrl+Shift+E，可在设置里修改。
EOF
