#!/usr/bin/env python3
"""GTK 测试窗口：把输入框里已提交的文本打印到 stdout（每 100ms 输出一次变化）。"""
import sys
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

_last = [None]


def report(e):
    t = e.get_text()
    if t != _last[0]:
        _last[0] = t
        print("TEXT:%r" % t, flush=True)


def tick(e):
    report(e)
    return True


w = Gtk.Window()
w.set_title("PandaTest")
w.set_default_size(600, 240)
w.set_position(Gtk.WindowPosition.CENTER)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
e = Gtk.Entry()
e.set_text("")
box.pack_start(e, False, False, 0)
w.add(box)
w.connect("destroy", Gtk.main_quit)
w.show_all()
e.grab_focus()
GLib.timeout_add(100, tick, e)
GLib.timeout_add(90000, Gtk.main_quit)
Gtk.main()
