#!/usr/bin/env python3
"""熊猫五笔（Linux）设置窗口 — GTK3。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gtk, Pango

from panda_wubi import config
from panda_wubi import __version__ as VERSION

THEME_LABELS = [("panda", "熊猫（默认）"), ("cat", "狸花猫"),
                ("dog", "中华田园犬"), ("crane", "丹顶鹤")]

_MOD_KEYS = {
    Gdk.KEY_Control_L: "ctrl", Gdk.KEY_Control_R: "ctrl",
    Gdk.KEY_Alt_L: "alt", Gdk.KEY_Alt_R: "alt",
    Gdk.KEY_Shift_L: "shift", Gdk.KEY_Shift_R: "shift",
    Gdk.KEY_Super_L: "super", Gdk.KEY_Super_R: "super",
    Gdk.KEY_ISO_Left_Tab: "tab",
}
_MOD_NAMES = ["ctrl", "alt", "shift", "win"]


def _key_name(keyval, state):
    name = Gdk.keyval_name(keyval) or ""
    special = {
        "Return": "Enter", "KP_Enter": "Enter", "Escape": "Esc",
        "space": "Space", "BackSpace": "Backspace", "Delete": "Delete",
        "Tab": "Tab", "ISO_Left_Tab": "Tab", "minus": "-", "equal": "=",
        "bracketleft": "[", "bracketright": "]", "semicolon": ";",
        "apostrophe": "'", "comma": ",", "period": ".", "slash": "/",
        "backslash": "\\", "grave": "`", "Prior": "PageUp", "Next": "PageDown",
        "Home": "Home", "End": "End",
    }
    if name in special:
        return special[name]
    if name.startswith("F") and name[1:].isdigit():
        return name
    if len(name) == 1:
        return name.upper()
    return name


class HotkeyButton(Gtk.Button):
    """点一下，再按组合键录制。"""

    def __init__(self, text, on_done):
        super().__init__(label=text)
        self.set_size_request(180, -1)
        self._recording = False
        self._on_done = on_done
        self._orig = text
        self.connect("clicked", self._start)
        self.connect("key-press-event", self._key)

    def _start(self, _w):
        self._recording = True
        self.set_label("请按组合键…（Esc 取消）")

    def _key(self, _w, event):
        if not self._recording:
            return False
        kv = event.keyval
        st = event.state
        mods = set()
        if st & Gdk.ModifierType.CONTROL_MASK:
            mods.add("ctrl")
        if st & Gdk.ModifierType.MOD1_MASK:
            mods.add("alt")
        if st & Gdk.ModifierType.SHIFT_MASK:
            mods.add("shift")
        if st & Gdk.ModifierType.SUPER_MASK:
            mods.add("win")
        if kv == Gdk.KEY_Escape:
            self._recording = False
            self.set_label(self._orig)
            return True
        if kv in _MOD_KEYS:
            return True
        if not mods:
            return True
        parts = [m for m in ("Ctrl", "Alt", "Shift", "Win")
                 if {"Ctrl": "ctrl", "Alt": "alt", "Shift": "shift", "Win": "win"}[m] in mods]
        key = _key_name(kv, st)
        if key in ("Ctrl", "Alt", "Shift", "Win", "Super_L", "Super_R"):
            return True
        text = "+".join(parts + [key])
        self._orig = text
        self._recording = False
        self.set_label(text)
        if self._on_done:
            self._on_done(text)
        return True


class SettingsWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="熊猫五笔 设置")
        self.set_default_size(620, 460)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.s = config.Settings().load()
        self._build()

    # ------------------------------------------------------------ 控件
    def _section(self, box, text):
        lbl = Gtk.Label(xalign=0.0)
        lbl.set_markup("<b>%s</b>" % text)
        lbl.set_margin_top(14)
        lbl.set_margin_bottom(4)
        box.pack_start(lbl, False, False, 0)

    def _row(self, box, label, widget):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lb = Gtk.Label(label=label, xalign=0.0)
        lb.set_size_request(96, -1)
        row.pack_start(lb, False, False, 0)
        row.pack_start(widget, False, False, 0)
        box.pack_start(row, False, False, 4)

    def _build(self):
        head = Gtk.HeaderBar()
        head.set_show_close_button(True)
        head.set_title("熊猫五笔 设置")
        self.set_titlebar(head)

        self.nb = Gtk.Notebook()

        # ---------------- 输入 ----------------
        p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        p.set_margin_start(22); p.set_margin_end(22)
        p.set_margin_top(10); p.set_margin_bottom(10)
        self._section(p, "一级简码")
        hint = Gtk.Label(label="输入多个键时如何处理", xalign=0.0)
        hint.set_margin_start(10)
        p.pack_start(hint, False, False, 0)
        self.l1_0 = Gtk.RadioButton.new_with_label_from_widget(None, "不处理：长码候选里照常出现")
        self.l1_1 = Gtk.RadioButton.new_with_label_from_widget(self.l1_0, "隐藏：彻底不出现在候选里")
        self.l1_2 = Gtk.RadioButton.new_with_label_from_widget(self.l1_0, "沉底：放到最后，仍可选中（默认）")
        for r in (self.l1_0, self.l1_1, self.l1_2):
            r.set_margin_start(10)
            p.pack_start(r, False, False, 3)
        {0: self.l1_0, 1: self.l1_1, 2: self.l1_2}.get(int(self.s.Level1Mode), self.l1_2).set_active(True)

        self._section(p, "候选排序")
        self.sm_0 = Gtk.RadioButton.new_with_label_from_widget(None, "码短优先（默认，与 QQ五笔 接近）")
        self.sm_1 = Gtk.RadioButton.new_with_label_from_widget(self.sm_0, "纯词频优先")
        for r in (self.sm_0, self.sm_1):
            r.set_margin_start(10)
            p.pack_start(r, False, False, 3)
        (self.sm_1 if int(self.s.SortMode) == 1 else self.sm_0).set_active(True)

        self.trad = Gtk.CheckButton(label="输出繁体（%s 可临时切换）" % self.s.HotkeyTrad)
        self.trad.set_margin_top(12); self.trad.set_margin_start(10)
        self.trad.set_active(bool(self.s.TradChinese))
        p.pack_start(self.trad, False, False, 0)
        self.nb.append_page(p, Gtk.Label(label="输入"))

        # ---------------- 外观 ----------------
        p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        p.set_margin_start(22); p.set_margin_end(22)
        p.set_margin_top(10); p.set_margin_bottom(10)
        self._section(p, "候选窗")
        row = Gtk.Box(spacing=18)
        lb = Gtk.Label(label="候选个数"); lb.set_size_request(96, -1)
        self.sp_count = Gtk.SpinButton.new_with_range(1, 9, 1)
        self.sp_count.set_value(int(self.s.CandCount))
        row.pack_start(lb, False, False, 0); row.pack_start(self.sp_count, False, False, 0)
        lb2 = Gtk.Label(label="字号")
        self.sp_pt = Gtk.SpinButton.new_with_range(8, 24, 1)
        self.sp_pt.set_value(int(self.s.CandFontPt))
        row.pack_start(lb2, False, False, 0); row.pack_start(self.sp_pt, False, False, 0)
        p.pack_start(row, False, False, 6)

        # 客户端只报光标 x/y 而不报高度时（XIM 一系，如 winit/WordCraft）按这个估算行高，
        # 用它决定候选窗落在光标下方多远。
        row = Gtk.Box(spacing=18)
        lb3 = Gtk.Label(label="光标高度")
        lb3.set_size_request(96, -1)
        self.sp_caret = Gtk.SpinButton.new_with_range(8, 64, 1)
        self.sp_caret.set_value(int(getattr(self.s, "CaretHeight", 20)))
        lb4 = Gtk.Label(label="像素，客户端未报光标高度时用于定位候选窗")
        row.pack_start(lb3, False, False, 0)
        row.pack_start(self.sp_caret, False, False, 0)
        row.pack_start(lb4, False, False, 0)
        p.pack_start(row, False, False, 6)

        self.cb_face = Gtk.ComboBoxText.new_with_entry()
        fams = []
        try:
            fm = PangoCairo_font_map()
            if fm:
                for f in fm.list_families():
                    nm = f.get_name()
                    if not nm.startswith("@"):
                        fams.append(nm)
        except Exception:
            pass
        fams.sort(key=lambda x: x.lower())
        for nm in fams:
            self.cb_face.append_text(nm)
        self.cb_face.get_child().set_text(self.s.CandFontFace or "")
        self._row(p, "字体", self.cb_face)

        self.cb_theme = Gtk.ComboBoxText()
        self._theme_ids = []
        for tid, lab in THEME_LABELS:
            self.cb_theme.append_text(lab)
            self._theme_ids.append(tid)
        try:
            self.cb_theme.set_active(self._theme_ids.index(self.s.Theme))
        except ValueError:
            self.cb_theme.set_active(0)
        self._row(p, "主题", self.cb_theme)

        self._colors = {}
        for key, label in (("CandBgColor", "背景色"), ("CandTextColor", "文字色"),
                           ("CandBorderColor", "边框色")):
            val = getattr(self.s, key)
            btn = Gtk.ColorButton()
            rgba = Gdk.RGBA()
            rgba.red = ((val >> 16) & 0xFF) / 255.0
            rgba.green = ((val >> 8) & 0xFF) / 255.0
            rgba.blue = (val & 0xFF) / 255.0
            rgba.alpha = 1.0
            btn.set_rgba(rgba)
            self._colors[key] = btn
            self._row(p, label, btn)

        row = Gtk.Box(spacing=30)
        self.ck_inset = Gtk.CheckButton(label="内框凹陷")
        self.ck_inset.set_active(bool(self.s.CandInset))
        self.ck_vert = Gtk.CheckButton(label="候选竖排")
        self.ck_vert.set_active(bool(self.s.CandVertical))
        row.pack_start(self.ck_inset, False, False, 0)
        row.pack_start(self.ck_vert, False, False, 0)
        p.pack_start(row, False, False, 8)
        self.nb.append_page(p, Gtk.Label(label="外观"))

        # ---------------- 热键 ----------------
        p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        p.set_margin_start(22); p.set_margin_end(22)
        p.set_margin_top(10); p.set_margin_bottom(10)
        self._section(p, "快捷键")
        self.hk_trad = HotkeyButton(self.s.HotkeyTrad, None)
        self._row(p, "简繁切换", self.hk_trad)
        self.hk_eng = HotkeyButton(self.s.HotkeyEng, None)
        self._row(p, "中英切换", self.hk_eng)
        for txt in ("点一下，再按组合键；Esc 取消录制。",
                    "组合键必须带 Ctrl / Alt / Win 之一。",
                    "单击 Shift（左/右）也可切换中/英；少数 XIM 客户端不转发纯 Shift，",
                    "这时可用上面的热键或托盘菜单切换，其余行为与 Windows 版一致。"):
            h = Gtk.Label(label=txt, xalign=0.0)
            h.set_margin_start(10)
            h.set_margin_top(4)
            p.pack_start(h, False, False, 0)
        self.nb.append_page(p, Gtk.Label(label="热键"))

        # ---------------- 词库 ----------------
        p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        p.set_margin_start(22); p.set_margin_end(22)
        p.set_margin_top(10); p.set_margin_bottom(10)
        self._section(p, "词库文件")
        self.cb_dict = Gtk.ComboBoxText()
        names = []
        try:
            for nm in sorted(os.listdir(config.data_dir())):
                if nm.lower().endswith((".tsv", ".bin")):
                    names.append(nm)
        except OSError:
            pass
        if self.s.DictFile not in names:
            names.insert(0, self.s.DictFile)
        for nm in names:
            self.cb_dict.append_text(nm)
        self.cb_dict.set_active(names.index(self.s.DictFile) if self.s.DictFile in names else 0)
        self._row(p, "词库文件", self.cb_dict)
        h = Gtk.Label(label="列出 data 目录里的 *.tsv / *.bin，选一个即用。", xalign=0.0)
        h.set_margin_start(10)
        p.pack_start(h, False, False, 0)
        btn = Gtk.Button(label="自定义词 / 短语…")
        btn.set_margin_top(16); btn.set_margin_start(10)
        btn.set_halign(Gtk.Align.START)
        btn.connect("clicked", self._open_phrase)
        p.pack_start(btn, False, False, 0)
        h = Gtk.Label(label="自定义词和短语存在用户目录的 user.tsv 里。", xalign=0.0)
        h.set_margin_start(10)
        p.pack_start(h, False, False, 0)
        self.nb.append_page(p, Gtk.Label(label="词库"))

        # ---------------- 数据 ----------------
        p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        p.set_margin_start(22); p.set_margin_end(22)
        p.set_margin_top(10); p.set_margin_bottom(10)
        self._section(p, "目录")
        for label, path in (("数据目录", config.data_dir()),
                            ("配置目录", config.config_dir()),
                            ("用户词", config.user_dir())):
            ro = Gtk.Entry()
            ro.set_text(path)
            ro.set_editable(False)
            ro.set_width_chars(46)
            self._row(p, label, ro)
        h = Gtk.Label(label="数据目录可用环境变量 WUBI_DATA_DIR 指定；\n"
                            "配置与用户词可用 WUBI_CONFIG_DIR / WUBI_USER_DIR 指定。", xalign=0.0)
        h.set_margin_start(10); h.set_margin_top(10)
        p.pack_start(h, False, False, 0)
        btn = Gtk.Button(label="打开数据目录")
        btn.set_margin_top(10); btn.set_margin_start(10)
        btn.set_halign(Gtk.Align.START)
        btn.connect("clicked", lambda _b: self._open(config.data_dir()))
        p.pack_start(btn, False, False, 0)
        self.nb.append_page(p, Gtk.Label(label="数据"))

        # ---------------- 底部按钮 ----------------
        bottom = Gtk.Box(spacing=10, margin_top=8, margin_bottom=10, margin_end=16)
        bottom.set_halign(Gtk.Align.END)
        b_save = Gtk.Button(label="保存")
        b_save.connect("clicked", self._save)
        b_cancel = Gtk.Button(label="取消")
        b_cancel.connect("clicked", lambda _b: self.destroy())
        bottom.pack_start(b_save, False, False, 0)
        bottom.pack_start(b_cancel, False, False, 0)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.pack_start(self.nb, True, True, 0)
        outer.pack_start(bottom, False, False, 0)
        self.add(outer)

    # ------------------------------------------------------------ 动作
    def _open(self, path):
        try:
            import subprocess
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception:
            pass

    def _open_phrase(self, _b):
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        script = os.path.join(here, "panda_phrase.py")
        if os.path.isfile(script):
            subprocess.Popen([sys.executable, script], start_new_session=True)
        else:
            subprocess.Popen(["panda-wubi-phrase"], start_new_session=True)

    def _save(self, _b):
        s = self.s
        s.Level1Mode = 0 if self.l1_0.get_active() else (1 if self.l1_1.get_active() else 2)
        s.SortMode = 1 if self.sm_1.get_active() else 0
        s.TradChinese = 1 if self.trad.get_active() else 0
        s.CandCount = int(self.sp_count.get_value())
        s.CandFontPt = int(self.sp_pt.get_value())
        s.CaretHeight = int(self.sp_caret.get_value())
        s.CandFontFace = self.cb_face.get_child().get_text().strip()
        active = self.cb_theme.get_active()
        if 0 <= active < len(self._theme_ids):
            s.Theme = self._theme_ids[active]
        for key, btn in self._colors.items():
            rgba = btn.get_rgba()
            val = (int(round(rgba.red * 255)) << 16) | (int(round(rgba.green * 255)) << 8) | int(round(rgba.blue * 255))
            setattr(s, key, val)
        s.CandInset = 1 if self.ck_inset.get_active() else 0
        s.CandVertical = 1 if self.ck_vert.get_active() else 0
        s.HotkeyTrad = self.hk_trad.get_label() or "Ctrl+J"
        s.HotkeyEng = self.hk_eng.get_label() or "Ctrl+Shift+E"
        try:
            s.DictFile = self.cb_dict.get_active_text() or config.DEFAULT_DICT
        except Exception:
            pass
        if not s.save():
            self._msg("保存失败：检查配置目录是否可写")
            return
        # 通知正在运行的托盘（可选）
        self._write_request()
        self._msg("已保存，输入法会自动重新加载。")

    def _write_request(self):
        try:
            import json
            p = os.path.join(config.config_dir(), "requests.json")
            seq = 1
            try:
                with open(p, "r", encoding="utf-8") as f:
                    seq = int(json.load(f).get("seq", 0)) + 1
            except Exception:
                pass
            # 只带 english/trad 字段，其余保留为空以免覆盖
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"seq": seq, "english": None, "trad": None}, f)
        except Exception:
            pass

    def _msg(self, text):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True,
                                message_type=Gtk.MessageType.INFO,
                                buttons=Gtk.ButtonsType.OK, text=text)
        dlg.run()
        dlg.destroy()


def PangoCairo_font_map():
    try:
        from gi.repository import PangoCairo
        return PangoCairo.FontMap.get_default()
    except Exception:
        return None


def main():
    w = SettingsWindow()
    w.connect("destroy", Gtk.main_quit)
    w.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
