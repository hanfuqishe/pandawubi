"""自绘候选窗（GTK3 + Cairo），复刻 Windows 版 TSF 的候选窗外观。

只用于 X11 / XWayland（GDK_BACKEND=x11），可以绝对定位；Wayland 原生会话下
引擎会退回 IBus 自带的候选框（见 engine.py）。
"""

from __future__ import annotations

import math
import os

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo

# 缺 python3-gi-cairo 时这里会抛错，引擎会捕获并退回原生候选框
gi.require_foreign("cairo")

from . import placement


def _rgb(v):
    return (((v >> 16) & 0xFF) / 255.0, ((v >> 8) & 0xFF) / 255.0, (v & 0xFF) / 255.0)


def _lighten(v):
    r = ((v >> 16) & 0xFF) // 2 + 0x60
    g = ((v >> 8) & 0xFF) // 2 + 0x60
    b = (v & 0xFF) // 2 + 0x60
    r = 0xFF if r > 0xFF else r
    g = 0xFF if g > 0xFF else g
    b = 0xFF if b > 0xFF else b
    return (((r << 16) | (g << 8) | b))


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class CandidateWindow:
    def __init__(self, on_pick=None, on_menu=None):
        self.on_pick = on_pick
        self.on_menu = on_menu
        self.win = None
        self.bg = 0xF2F6EC
        self.text = 0x243326
        self.border = 0xA8C49A
        self.font_face = ""
        self.font_pt = 14
        self.vertical = True
        self.theme = "panda"
        self.theme_dir = ""
        self.caret_h = placement.DEFAULT_CARET_H
        self.head = ""
        self.items = []
        self.labels = []
        self.pinned = []
        self.letter_labels = False
        self.plain = False
        self._rows = []
        self._w = 0
        self._h = 0
        self._x = 0
        self._y = 0
        self._caret = (0, 0, 0, 0)
        self._brief_id = 0
        self._band_cache = {}
        self._metrics = None

    # ------------------------------------------------------------ 配置
    def configure(self, **kw):
        for k in ("bg", "text", "border", "font_face", "font_pt", "vertical", "theme",
                  "theme_dir", "caret_h"):
            if k in kw and kw[k] is not None:
                setattr(self, k, kw[k])

    # ------------------------------------------------------------ 窗口
    def _ensure(self):
        if self.win is not None:
            return
        w = Gtk.Window(type=Gtk.WindowType.POPUP)
        w.set_decorated(False)
        w.set_resizable(False)
        w.set_skip_taskbar_hint(True)
        w.set_skip_pager_hint(True)
        w.set_accept_focus(False)
        w.set_focus_on_map(False)
        w.set_keep_above(True)
        w.set_type_hint(Gdk.WindowTypeHint.POPUP_MENU)
        try:
            screen = w.get_screen()
            visual = screen.get_rgba_visual()
            if visual is not None:
                w.set_visual(visual)
        except Exception:
            pass
        w.set_app_paintable(True)
        w.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        w.connect("draw", self._on_draw)
        w.connect("button-press-event", self._on_button)
        self.win = w

    def _fd(self, pt):
        face = self.font_face or "Noto Sans CJK SC"
        fd = Pango.FontDescription()
        fd.set_family(face)
        fd.set_size(int(pt * Pango.SCALE))
        return fd

    def _measure(self, text, pt):
        layout = self.win.create_pango_layout(text)
        layout.set_font_description(self._fd(pt))
        w, h = layout.get_pixel_size()
        return w, h

    def _layout(self):
        """计算尺寸、标签与行矩形，返回 (labels, w, h, headH, rowH, artW, maxW, tm_h)。"""
        padX = 7.0
        padY = 4.0
        _, tm_h = self._measure("测试Ag", self.font_pt)
        rowH = max(20.0, tm_h + 8.0)
        headH = (max(24.0, tm_h + 10.0) if self.head else 0.0)
        maxW = 90.0
        labels = []
        for i, item in enumerate(self.items):
            if self.plain:
                t = item
            elif self.letter_labels:
                t = "%s. %s" % (chr(ord('a') + i), item)
            else:
                t = "%d. %s" % (i + 1, item)
            labels.append(t)
            tw, _ = self._measure(t, self.font_pt)
            maxW = max(maxW, tw)
        if not self.items:
            cw, _ = self._measure(self.head, self.font_pt) if self.head else (0, 0)
            artW = 0.0
            w = max(cw + padX * 2 + 10.0, 120.0)
            h = headH + padY * 2 + 6.0
        else:
            artW = 74.0
            if self.vertical or self.plain:
                w = maxW + padX * 2 + artW
                h = headH + len(self.items) * rowH + padY * 2
            else:
                w = len(self.items) * (maxW + padX) + padX + artW
                h = headH + rowH + padY * 2
            w = max(w, 120.0)
            h += 4.0 + 18.0
        return labels, w, h, headH, rowH, artW, maxW, tm_h, padX, padY

    # ------------------------------------------------------------ 主题底图
    def _band(self):
        if not self.theme_dir:
            return None
        path = os.path.join(self.theme_dir, "%s_band.png" % self.theme)
        if not os.path.isfile(path):
            return None
        st = os.stat(path)
        key = (path, st.st_mtime_ns, int(self._w), int(self._h))
        hit = self._band_cache.get(key)
        if hit is not None:
            return hit
        try:
            pix = GdkPixbuf.Pixbuf.new_from_file(path)
            iw, ih = pix.get_width(), pix.get_height()
            if iw <= 0 or ih <= 0:
                return None
            scale = self._w / iw
            if ih * scale > self._h:
                scale = self._h / ih
            dw = max(1, int(round(iw * scale)))
            dh = max(1, int(round(ih * scale)))
            left = int(self._w) - dw
            top = int(self._h) - dh
            pix2 = pix.scale_simple(dw, dh, GdkPixbuf.InterpType.BILINEAR)

            def edge_avg(horizontal):
                data = pix.get_pixels()
                rs, nc, sw = pix.get_rowstride(), pix.get_n_channels(), pix.get_width()
                n = sw if horizontal else pix.get_height()
                r = g = b = 0
                cnt = 0
                for i in range(n):
                    if horizontal:
                        o = i * nc
                    else:
                        o = i * rs
                    r += data[o]
                    g += data[o + 1]
                    b += data[o + 2]
                    cnt += 1
                if cnt == 0:
                    return (r, g, b)
                return (r // cnt, g // cnt, b // cnt)
            top_avg = edge_avg(True)
            left_avg = edge_avg(False)
            bandfill = top_avg if top > 0 else left_avg
            hit = (pix2, left, top, dw, dh, bandfill, left_avg)
            self._band_cache[key] = hit
            return hit
        except Exception:
            return None

    # ------------------------------------------------------------ 显示
    def _monitors(self):
        """当前显示器矩形列表（逻辑像素）。取不到时退回整屏。"""
        out = []
        try:
            disp = Gdk.Display.get_default()
            if disp is not None:
                for i in range(disp.get_n_monitors()):
                    g = disp.get_monitor(i).get_geometry()
                    out.append((int(g.x), int(g.y), int(g.width), int(g.height)))
        except Exception:
            out = []
        if not out:
            try:
                screen = Gdk.Screen.get_default()
                if screen is not None:
                    out.append((0, 0, int(screen.get_width()), int(screen.get_height())))
            except Exception:
                pass
        return out

    def _position_for(self, caret):
        """按光标矩形算出候选窗左上角；h 为 0 时按 caret_h 估算行高。"""
        caret = placement.logical_caret(caret, self._scale())
        return placement.place(caret, self._w, self._h, self._monitors(),
                               default_h=self.caret_h)

    def _scale(self):
        """候选窗所在显示器的缩放（GDK 逻辑像素 -> X11 物理像素的倍数）。"""
        try:
            if self.win is not None:
                s = int(self.win.get_scale_factor())
                if s > 0:
                    return s
        except Exception:
            pass
        try:
            disp = Gdk.Display.get_default()
            if disp is not None:
                pm = disp.get_primary_monitor()
                if pm is not None:
                    s = int(pm.get_scale_factor())
                    if s > 0:
                        return s
        except Exception:
            pass
        return 1

    def show(self, head="", items=None, letter_labels=False, plain=False, pinned=None,
             caret=None, brief_ms=0):
        items = list(items or [])
        self.head = head or ""
        self.items = items
        self.letter_labels = bool(letter_labels)
        self.plain = bool(plain)
        self.pinned = list(pinned or [])
        if not items and not self.head:
            self.hide()
            return
        self._ensure()
        (self.labels, w, h, headH, rowH, artW, maxW, tm_h,
         padX, padY) = self._layout()
        self._metrics = dict(headH=headH, rowH=rowH, artW=artW, maxW=maxW,
                             tm_h=tm_h, padX=padX, padY=padY)
        self._w = w
        self._h = h
        self.win.resize(int(w), int(h))
        self.win.set_size_request(int(w), int(h))

        self._caret = caret if caret else (0, 0, 0, 0)
        x, y = self._position_for(self._caret)
        self._x, self._y = x, y
        self.win.move(x, y)
        self.win.show_all()
        self.win.move(x, y)
        self.win.queue_draw()
        self._cancel_brief()
        if brief_ms > 0:
            self._brief_id = GLib.timeout_add(int(brief_ms), self._brief_cb)

    def reposition(self, caret):
        """光标移动时把已显示的候选窗跟过去（不重算内容）。"""
        self._caret = caret if caret else (0, 0, 0, 0)
        if self.win is None or self._w <= 0 or self._h <= 0:
            return
        try:
            if not self.win.get_visible():
                return
        except Exception:
            return
        try:
            x, y = self._position_for(self._caret)
            if (x, y) == (self._x, self._y):
                return
            self._x, self._y = x, y
            self.win.move(x, y)
        except Exception:
            pass

    def hide(self):
        self._cancel_brief()
        self._rows = []
        if self.win is not None:
            try:
                self.win.hide()
            except Exception:
                pass

    def _cancel_brief(self):
        if self._brief_id:
            try:
                GLib.source_remove(self._brief_id)
            except Exception:
                pass
            self._brief_id = 0

    def _brief_cb(self):
        self._brief_id = 0
        self.hide()
        return False

    # ------------------------------------------------------------ 事件
    def _on_button(self, widget, event):
        if event.button == 1:
            for (x0, x1, y0, y1, idx) in self._rows:
                if x0 <= event.x < x1 and y0 <= event.y < y1:
                    if self.on_pick:
                        cb = self.on_pick
                        cb(idx)
                    return True
        elif event.button == 3:
            if self.on_menu:
                self.on_menu(event)
            return True
        return False

    # ------------------------------------------------------------ 绘制
    def _draw_text(self, cr, text, x, y, h, color, pt=None, bold=False):
        layout = self.win.create_pango_layout(text)
        fd = self._fd(pt if pt else self.font_pt)
        if bold:
            fd.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(fd)
        tw, th = layout.get_pixel_size()
        cr.save()
        cr.set_source_rgb(*color)
        cr.move_to(x, y + (h - th) / 2.0)
        PangoCairo.show_layout(cr, layout)
        cr.restore()
        return tw, th

    def _on_draw(self, widget, cr):
        m = self._metrics
        if not m or self._w <= 0 or self._h <= 0:
            return False
        W, H = self._w, self._h
        padX, padY = m["padX"], m["padY"]
        headH, rowH, artW = m["headH"], m["rowH"], m["artW"]
        bg = _rgb(self.bg)
        tx = _rgb(self.text)
        bd = _rgb(self.border)

        # 背景底色
        cr.set_source_rgb(*bg)
        cr.rectangle(0, 0, W, H)
        cr.fill()

        # 主题底图
        if self.items:
            band = self._band()
            if band is not None:
                pix, left, top, dw, dh, bandfill, left_avg = band
                fill = _rgb((bandfill[0] << 16) | (bandfill[1] << 8) | bandfill[2])
                cr.set_source_rgb(*fill)
                cr.rectangle(0, 0, W, H)
                cr.fill()
                cr.save()
                Gdk.cairo_set_source_pixbuf(cr, pix, left, top)
                cr.paint()
                cr.restore()
                if left > 0:
                    fw = min(22.0, float(dw))
                    g = __import__("cairo").LinearGradient(left, 0, left + fw, 0)
                    g.add_color_stop_rgba(0, fill[0], fill[1], fill[2], 1.0)
                    g.add_color_stop_rgba(1, fill[0], fill[1], fill[2], 0.0)
                    cr.set_source(g)
                    cr.rectangle(left, top, fw, dh)
                    cr.fill()
                if top > 0 and top + 22.0 < H:
                    g = __import__("cairo").LinearGradient(0, top, 0, top + 22.0)
                    g.add_color_stop_rgba(0, fill[0], fill[1], fill[2], 1.0)
                    g.add_color_stop_rgba(1, fill[0], fill[1], fill[2], 0.0)
                    cr.set_source(g)
                    cr.rectangle(left, top, dw, 22.0)
                    cr.fill()
                # 白纱
                cr.set_source_rgba(1, 1, 1, 66.0 / 255.0)
                cr.rectangle(0, 0, W, H)
                cr.fill()

        # 外框
        cr.set_line_width(1.0)
        cr.set_source_rgb(*bd)
        _rounded(cr, 0.5, 0.5, W - 1, H - 1, 6.0)
        cr.stroke()

        y = padY
        # 顶部组码框
        if headH > 0:
            hb_x = padX / 2.0
            hb_y = y
            hb_w = W - padX
            hb_h = headH - 2.0
            cr.set_source_rgb(*bg)
            _rounded(cr, hb_x, hb_y, hb_w, hb_h, 6.0)
            cr.fill()
            cr.set_source_rgb(*bd)
            _rounded(cr, hb_x, hb_y, hb_w, hb_h, 6.0)
            cr.stroke()
            self._draw_text(cr, self.head, hb_x + 6.0, hb_y, hb_h, tx)
            if self.items:
                ar = "\u25C0 \u25B6"
                aw, _ = self._measure(ar, self.font_pt)
                self._draw_text(cr, ar, hb_x + hb_w - 6.0 - aw, hb_y, hb_h,
                                _rgb(_lighten(self.text)))
            y += headH

        # 候选行
        n = len(self.labels)
        self._rows = []
        if self.vertical or self.plain:
            for i in range(n):
                x0 = padX
                x1 = W - padX - artW / 3.0
                ry = y + i * rowH
                self._rows.append((x0, x1, ry, ry + rowH, i))
                full = self.labels[i]
                if self.plain:
                    self._draw_text(cr, full, x0, ry, rowH, tx)
                    continue
                dot = full.find(".")
                num = full[:dot + 1] if dot >= 0 else ""
                word = full[dot + 1:] if dot >= 0 else full
                nw = 0.0
                if num:
                    nw, _ = self._draw_text(cr, num, x0, ry, rowH, tx)
                tw, _ = self._draw_text(cr, word, x0 + nw, ry, rowH, tx)
                if i < len(self.pinned) and self.pinned[i]:
                    star_pt = max(8, int(self.font_pt * 3 / 5))
                    self._draw_text(cr, "*", x0 + nw + tw + 2.0, ry + 1.0, rowH,
                                    (0x6F / 255.0, 0xA8 / 255.0, 0xD8 / 255.0), pt=star_pt)
        else:
            x = padX
            for i in range(n):
                self._rows.append((x, x + 110.0, y, y + rowH, i))
                tw, _ = self._draw_text(cr, self.labels[i], x, y, rowH, tx)
                if i < len(self.pinned) and self.pinned[i]:
                    star_pt = max(8, int(self.font_pt * 3 / 5))
                    self._draw_text(cr, "*", x + tw + 2.0, y + 1.0, rowH,
                                    (0x6F / 255.0, 0xA8 / 255.0, 0xD8 / 255.0), pt=star_pt)
                x += 110.0
        return False
