#!/usr/bin/env python3
"""独立显示候选窗，用于对比外观。"""
import os
import sys

sys.path.insert(0, os.path.expanduser("~/panda-wubi/src"))
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

from panda_wubi.candwin import CandidateWindow

cw = CandidateWindow()
cw.configure(bg=0xF2F6EC, text=0x243326, border=0xA8C49A,
             font_face="Noto Sans CJK SC", font_pt=14, vertical=True,
             theme="panda", theme_dir=os.path.expanduser("~/panda-wubi/src/themes"))
cw.show(head="wq", items=["你", "您", "我", "窝", "握"], caret=(400, 300, 1, 20))
GLib.timeout_add(6000, Gtk.main_quit)
Gtk.main()
