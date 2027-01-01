#!/usr/bin/env python3
"""自定义短语窗口 — GTK3（对应 Windows 版 panda-phrase.exe）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

from panda_wubi import config


def sanitize_code(text):
    out = []
    for ch in text:
        if len(out) >= 4:
            break
        if "A" <= ch <= "Z":
            out.append(chr(ord(ch) - ord("A") + ord("a")))
        elif "a" <= ch <= "z":
            out.append(ch)
    return "".join(out)


def clean_phrase(text):
    out = "".join(c for c in text if c not in "\r\n\t")
    return out.strip(" ")


class PhraseWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="自定义短语 —— 熊猫五笔")
        self.set_default_size(520, 220)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_keep_above(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9,
                      margin_start=18, margin_end=18, margin_top=14, margin_bottom=14)

        row = Gtk.Box(spacing=10)
        lb = Gtk.Label(label="编码", xalign=0.0)
        lb.set_size_request(60, -1)
        self.code = Gtk.Entry()
        self.code.set_width_chars(10)
        self.code.set_max_length(4)
        self.code.connect("changed", self._on_code)
        self.code.connect("activate", lambda _e: self.phrase.grab_focus())
        row.pack_start(lb, False, False, 0)
        row.pack_start(self.code, False, False, 0)
        hc = Gtk.Label(label="a–z 字母，最多 4 位", xalign=0.0)
        row.pack_start(hc, False, False, 0)
        box.pack_start(row, False, False, 0)

        row2 = Gtk.Box(spacing=10)
        lb2 = Gtk.Label(label="短语", xalign=0.0)
        lb2.set_size_request(60, -1)
        self.phrase = Gtk.Entry()
        self.phrase.set_width_chars(40)
        self.phrase.connect("activate", lambda _e: self._save())
        row2.pack_start(lb2, False, False, 0)
        row2.pack_start(self.phrase, True, True, 0)
        box.pack_start(row2, False, False, 0)

        hint = Gtk.Label(label="中文直接打（本输入法在框里可用），邮箱/身份证号也能写；回车保存，Esc 取消。z 打头的编码与 Z 重复冲突。",
                         xalign=0.0)
        hint.set_line_wrap(True)
        box.pack_start(hint, False, False, 0)

        self.hint = Gtk.Label(label="", xalign=0.0)
        box.pack_start(self.hint, False, False, 0)

        rowb = Gtk.Box(spacing=8)
        rowb.set_halign(Gtk.Align.END)
        b_save = Gtk.Button(label="保存")
        b_save.connect("clicked", lambda _b: self._save())
        b_cancel = Gtk.Button(label="取消")
        b_cancel.connect("clicked", lambda _b: self.destroy())
        rowb.pack_start(b_cancel, False, False, 0)
        rowb.pack_start(b_save, False, False, 0)
        box.pack_start(rowb, False, False, 0)
        self.add(box)
        self.connect("key-press-event", self._key)

    def _on_code(self, entry):
        cur = entry.get_text()
        out = sanitize_code(cur)
        if out != cur:
            entry.set_text(out)
            entry.set_position(len(out))

    def _key(self, _w, event):
        if event.keyval == 65307:  # Escape
            self.destroy()
            return True
        return False

    def _save(self):
        code = sanitize_code(self.code.get_text())
        phrase = clean_phrase(self.phrase.get_text())
        if not code:
            self.hint.set_text("编码不能为空：用 a–z 的字母，最多 4 位（z 是五笔保留键）")
            self.code.grab_focus()
            return
        if not phrase:
            self.hint.set_text("短语不能为空")
            self.phrase.grab_focus()
            return
        path = config.user_words_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write("%s\t%s\t%d\n" % (code, phrase, 2147483647))
        except OSError as ex:
            self.hint.set_text("写入失败：%s" % ex)
            return
        self.destroy()


def main():
    # 单实例：把当前窗口提到最前
    w = PhraseWindow()
    w.connect("destroy", Gtk.main_quit)
    w.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
