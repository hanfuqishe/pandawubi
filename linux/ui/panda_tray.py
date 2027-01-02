#!/usr/bin/env python3
"""熊猫五笔（Linux）托盘图标 — Ayatana AppIndicator（GNOME 需要 AppIndicator 扩展）。"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator3
except Exception:
    AppIndicator3 = None
from gi.repository import Gdk, Gio, GLib, Gtk

from panda_wubi import config
from panda_wubi import __version__ as VERSION

STATE_NAME = "state.json"
REQUEST_NAME = "requests.json"
LEGACY_REQUEST = "request.json"
THEMES = [("panda", "熊猫（默认）"), ("cat", "狸花猫"),
          ("dog", "中华田园犬"), ("crane", "丹顶鹤")]

# ---------------------------------------------------------------- CapsLock
_X11 = None
_DPY = None


def _init_x11():
    global _X11, _DPY
    if _DPY is not None:
        return _DPY
    try:
        import ctypes
        import ctypes.util
        name = ctypes.util.find_library("X11") or "libX11.so.6"
        x11 = ctypes.CDLL(name)
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return None
        X11 = x11
        _DPY = dpy
        return dpy
    except Exception:
        return None


def caps_on():
    try:
        import ctypes
        dpy = _init_x11()
        if dpy is None:
            return False
        state = ctypes.c_uint(0)
        X11.XkbGetIndicatorState.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                             ctypes.POINTER(ctypes.c_uint)]
        X11.XkbGetIndicatorState.restype = ctypes.c_int
        X11.XkbGetIndicatorState(dpy, 0x0100, ctypes.byref(state))  # XkbUseCoreKbd
        return bool(state.value & 1)
    except Exception:
        return False


class TrayApp:
    def __init__(self):
        self.settings = config.Settings().load()
        self._config_mtime = self._mtime(config.config_path())
        self.english = False
        self.trad = bool(self.settings.TradChinese)
        self.theme = self.settings.Theme
        self.caps = False
        self._last_state_key = None
        self._last_caps = None
        self._pending = {}
        self._pending_until = 0.0
        self._menu = None
        self._input_settings = None
        try:
            self._input_settings = Gio.Settings.new("org.gnome.desktop.input-sources")
        except Exception:
            self._input_settings = None
        self._visible = None
        self._read_state()
        self._build()

    @staticmethod
    def _mtime(path):
        try:
            return os.stat(path).st_mtime_ns
        except OSError:
            return -1

    # ------------------------------------------------------------ 状态
    def _read_state(self):
        p = os.path.join(config.config_dir(), STATE_NAME)
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            file_en = bool(d.get("english", False))
            file_tr = bool(d.get("trad", self.trad))
            if self._pending and time.monotonic() < self._pending_until:
                pe = self._pending.get("english")
                pt = self._pending.get("trad")
                # 引擎还没写回新状态时保留本地目标值，避免菜单闪烁
                self.english = file_en if (pe is None or file_en == pe) else bool(pe)
                self.trad = file_tr if (pt is None or file_tr == pt) else bool(pt)
                if (pe is None or file_en == pe) and (pt is None or file_tr == pt):
                    self._pending = {}
            else:
                self._pending = {}
                self.english = file_en
                self.trad = file_tr
            t = d.get("theme", self.theme)
            if t in [x[0] for x in THEMES]:
                self.theme = t
        except (OSError, ValueError):
            pass

    def _write_request(self, english=None, trad=None):
        p = os.path.join(config.config_dir(), REQUEST_NAME)
        seq = 1
        try:
            with open(p, "r", encoding="utf-8") as f:
                seq = int(json.load(f).get("seq", 0)) + 1
        except Exception:
            pass
        try:
            os.makedirs(config.config_dir(), exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"seq": seq, "english": english, "trad": trad}, f)
            os.replace(tmp, p)
        except OSError:
            pass
        if english is not None:
            self.english = bool(english)
        if trad is not None:
            self.trad = bool(trad)
        self._pending = {"english": english, "trad": trad}
        self._pending_until = time.monotonic() + 2.0
        self.refresh()

    def _reload_config(self):
        m = self._mtime(config.config_path())
        if m != self._config_mtime:
            self._config_mtime = m
            self.settings = config.Settings().load()
            if self.settings.Theme in [x[0] for x in THEMES]:
                self.theme = self.settings.Theme
            # 主题/颜色/热键改动立即刷新
            self.refresh()

    # ------------------------------------------------------------ 外观
    def _state_text(self):
        if self.caps:
            return "大写锁定"
        if self.english:
            return "英文"
        if self.trad:
            return "繁体"
        return "中文（简体）"

    def _panda_source_active(self):
        """当前 GNOME 输入源是不是熊猫五笔；不是时托盘图标隐藏。"""
        s = self._input_settings
        if s is None:
            return True
        try:
            sources = s.get_value("sources").unpack()
            current = s.get_uint("current")
            for i, (typ, ident) in enumerate(sources):
                if typ == "ibus" and ident == "panda":
                    return i == current
        except Exception:
            pass
        return True

    def _apply_visibility(self):
        visible = self._panda_source_active()
        if visible == self._visible:
            return
        self._visible = visible
        try:
            if self._ind is not None:
                self._ind.set_status(
                    AppIndicator3.IndicatorStatus.ACTIVE if visible
                    else AppIndicator3.IndicatorStatus.PASSIVE)
            elif hasattr(self, "_status_icon"):
                self._status_icon.set_visible(visible)
        except Exception:
            pass

    def _icon_name(self):
        if self.caps:
            return "panda-wubi-caps"
        if self.english:
            return "panda-wubi-en"
        if self.trad:
            return "panda-wubi-trad"
        return "panda-wubi-" + (self.theme if self.theme in ("panda", "cat", "dog", "crane") else "panda")

    def refresh(self):
        if self._ind is None:
            return
        key = (self._icon_name(), self._state_text())
        if key != self._last_state_key:
            self._last_state_key = key
            try:
                self._ind.set_icon_full(self._icon_name(), "熊猫五笔 · " + self._state_text())
            except Exception:
                pass
            self._rebuild_menu()

    # ------------------------------------------------------------ 菜单
    def _build(self):
        if AppIndicator3 is None:
            # 无 Ayatana：退回 Gtk.StatusIcon（仅 X11 / 传统托盘）
            self._ind = None
            self._status_icon = Gtk.StatusIcon()
            self._status_icon.set_name("熊猫五笔")
            self._status_icon.connect("activate", lambda _i: self._open_settings())
            self._status_icon.connect("popup-menu", lambda _i, b, t: self._popup())
            self._rebuild_status_menu()
            self.refresh_status_icon()
            return
        self._ind = AppIndicator3.Indicator.new(
            "panda-wubi", "panda-wubi-panda",
            AppIndicator3.IndicatorCategory.APPLICATION_STATUS)
        self._ind.set_status(AppIndicator3.IndicatorStatus.ACTIVE)
        self._rebuild_menu()
        self.refresh()

    def _popup(self):
        if self._menu is not None:
            try:
                from gi.repository import Gtk as _Gtk
                self._menu.popup_at_pointer(None)
            except Exception:
                pass

    def _rebuild_status_menu(self):
        self._menu = self._make_menu()
        if hasattr(self, "_status_icon"):
            self._status_icon.set_tooltip_text("熊猫五笔 · " + self._state_text())

    def _rebuild_menu(self):
        self._menu = self._make_menu()
        if self._ind is not None:
            try:
                self._ind.set_menu(self._menu)
            except Exception:
                pass

    def refresh_status_icon(self):
        if self._ind is not None:
            return
        try:
            self._status_icon.set_tooltip_text("熊猫五笔 · " + self._state_text())
        except Exception:
            pass

    def _make_menu(self):
        menu = Gtk.Menu()

        state_text = self._state_text()
        st = Gtk.MenuItem(label="熊猫五笔 v%s · %s" % (VERSION, state_text))
        st.set_sensitive(False)
        menu.append(st)
        menu.append(Gtk.SeparatorMenuItem())

        en = Gtk.CheckMenuItem(label="中文输入")
        en.set_active(not self.english)
        en.connect("toggled", self._on_cn_toggled)
        menu.append(en)

        tr = Gtk.CheckMenuItem(label="简繁输出")
        tr.set_active(self.trad)
        tr.connect("toggled", self._on_trad_toggled)
        menu.append(tr)

        # 主题子菜单
        th = Gtk.MenuItem(label="主题")
        sub = Gtk.Menu()
        group = None
        self._theme_group = []
        for tid, label in THEMES:
            it = Gtk.RadioMenuItem.new_with_label_from_widget(group, label)
            group = it
            it.set_active(tid == self.theme)
            it.connect("toggled", self._on_theme_toggled, tid)
            self._theme_group.append(it)
            sub.append(it)
        th.set_submenu(sub)
        menu.append(th)

        menu.append(Gtk.SeparatorMenuItem())

        it = Gtk.MenuItem(label="设置...")
        it.connect("activate", lambda _w: self._open_settings())
        menu.append(it)

        it = Gtk.MenuItem(label="自定义短语...")
        it.connect("activate", lambda _w: self._launch_ui("panda_phrase.py"))
        menu.append(it)

        it = Gtk.MenuItem(label="关于熊猫五笔 v" + VERSION)
        it.connect("activate", lambda _w: self._about())
        menu.append(it)

        menu.append(Gtk.SeparatorMenuItem())
        it = Gtk.MenuItem(label="退出")
        it.connect("activate", lambda _w: self._quit())
        menu.append(it)

        menu.show_all()
        return menu

    # ------------------------------------------------------------ 动作
    def _on_cn_toggled(self, item):
        # 勾选=中文；取消勾选=英文
        want_english = not item.get_active()
        if want_english == self.english:
            return
        self._write_request(english=want_english)

    def _on_trad_toggled(self, item):
        want = bool(item.get_active())
        if want == self.trad:
            return
        self._write_request(trad=want)

    def _on_theme_toggled(self, item, tid):
        if not item.get_active():
            return
        if tid == self.theme:
            return
        self.settings.Theme = tid
        self.settings.save()
        self._config_mtime = self._mtime(config.config_path())
        self.theme = tid
        self.refresh()

    def _launch_ui(self, name):
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        p = os.path.join(here, name)
        if os.path.isfile(p):
            subprocess.Popen([sys.executable, p], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)

    def _open_settings(self):
        self._launch_ui("panda_settings.py")

    def _about(self):
        dlg = Gtk.MessageDialog(message_type=Gtk.MessageType.INFO,
                                buttons=Gtk.ButtonsType.OK,
                                text="熊猫五笔 v" + VERSION)
        dlg.format_secondary_text(
            "Linux 版（IBus 引擎）\n\n"
            "五笔86输入法：四码出词、一级简码、Z 拼音反查、便捷输入、简繁切换、\n"
            "用户词与会话学习、英文补全、候选窗主题。\n\n"
            "切换中/英：单击 Shift、Ctrl+Shift+E 或托盘菜单；简繁：Ctrl+J。\n"
            "右键候选窗：菜单。")
        dlg.set_title("关于 熊猫五笔")
        dlg.connect("response", lambda d, r: d.destroy())
        dlg.show_all()

    def _quit(self):
        Gtk.main_quit()

    def _tick(self):
        self._reload_config()
        self._read_state()
        self._apply_visibility()
        self.caps = caps_on()
        self.refresh()
        if self._ind is None:
            self.refresh_status_icon()
        return True


def main():
    # 单实例锁
    lockpath = os.path.join(config.config_dir(), "tray.lock")
    try:
        os.makedirs(config.config_dir(), exist_ok=True)
        import fcntl
        global _LOCK_FP
        _LOCK_FP = open(lockpath, "w")
        fcntl.flock(_LOCK_FP.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    app = TrayApp()
    GLib.timeout_add(300, app._tick)
    Gtk.main()


if __name__ == "__main__":
    main()
