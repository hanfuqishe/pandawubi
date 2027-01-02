"""候选窗定位（纯 Python，不依赖 GTK，便于自检）。

IBus 送来的光标矩形 `(x, y, w, h)` 有两种来源：

  * 正常客户端（Firefox、GTK/Qt 应用等）送真实 caret 矩形，`h` 就是光标（行）高，
    `y` 是光标顶部。
  * XIM 客户端（winit/eframe 这一类，例如 WordCraft）经 ibus-x11 转进来时，
    XIM 协议只有 XNSpotLocation 的 x/y，而 ibus-x11 的 preedit_area 只赋 x/y、
    width/height 保持 0（client/x11/main.c 的 _xim_store_ic_values），
    于是引擎收到 `(x, y, 0, 0)`，`y` 仍是光标顶部。

所以 `h` 为 0 时不能直接算 `y + h`，否则候选窗贴在光标顶部、压住正在输入的那一行，
表现出来就是候选窗整体偏高一个行高。这里统一把缺失的高度补成估算的行高。

另一个坑是坐标空间：ibus-x11 的 XNSpotLocation 是 X11 根窗口坐标（XWayland 下为
物理像素，且随显示器缩放翻倍），而正常 IBus 客户端送的是 GDK 逻辑坐标。
GTK 的 `window.move()` 收逻辑坐标、绘制时再乘缩放，所以 XIM 的 `(x, y, 0, 0)`
若直接交给 `place()`，候选窗会落到 2 倍远的位置（WordCraft 里偏很远、Firefox 正常）。
`logical_caret()` 专门把这类 XIM 光标换算回逻辑坐标。
"""

from __future__ import annotations

DEFAULT_CARET_H = 20      # 客户端没给光标高度时估算的行高（逻辑像素）
GAP = 2                   # 候选窗与光标之间的空隙
EDGE_MARGIN = 4           # 贴显示器边缘时保留的余量


def logical_caret(caret, scale):
    """把 XIM 客户端的物理像素光标换算成 GDK 逻辑坐标。

    `w <= 0 and h <= 0` 是 ibus-x11/XIM 的特征（见模块注释）；只有这种光标才需要
    除以显示器缩放，正常客户端送来的逻辑坐标原样返回。
    """
    if not caret:
        return caret
    try:
        x, y, w, h = (int(round(float(v))) for v in caret)
        s = float(scale or 1)
    except (TypeError, ValueError):
        return caret
    if s > 1.0 and w <= 0 and h <= 0:
        return (int(round(x / s)), int(round(y / s)), w, h)
    return (x, y, w, h)


def normalize_caret(caret, default_h=DEFAULT_CARET_H):
    """规整光标矩形，返回 (x, y, w, h)。

    `h <= 0`（XIM 客户端、部分自绘应用）时用 default_h 估算：约定 y 是光标顶部。
    输入完全不可用时返回 None。
    """
    if not caret:
        return None
    try:
        x, y, w, h = (int(round(float(v))) for v in caret)
    except (TypeError, ValueError):
        return None
    if w < 0:
        w = 0
    if h <= 0:
        h = max(1, int(default_h))
    return (x, y, w, h)


def _rect(m):
    try:
        x, y, w, h = (int(v) for v in m)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return (x, y, w, h)


def pick_monitor(caret, monitors):
    """挑出光标所在的显示器矩形 (x, y, w, h)；无显示器信息时返回 None。"""
    rect = normalize_caret(caret)
    if not rect:
        return None
    cx, cy, cw, ch = rect
    px = cx + cw // 2
    py = cy + ch // 2
    rects = [r for r in (_rect(m) for m in (monitors or ())) if r]
    if not rects:
        return None
    for mx, my, mw, mh in rects:
        if mx <= px <= mx + mw and my <= py <= my + mh:
            return (mx, my, mw, mh)
    # 光标落在显示器之间的缝隙里（多屏拼接）：取中心点最近的一块
    best = None
    best_d = None
    for m in rects:
        mx, my, mw, mh = m
        d = (mx + mw // 2 - px) ** 2 + (my + mh // 2 - py) ** 2
        if best_d is None or d < best_d:
            best, best_d = m, d
    return best


def _clamp(v, lo, hi):
    if hi < lo:
        return lo
    return lo if v < lo else (hi if v > hi else v)


def place(caret, win_w, win_h, monitors=None, gap=GAP,
          default_h=DEFAULT_CARET_H, margin=EDGE_MARGIN):
    """算候选窗左上角 (x, y)。

    caret    客户端送来的 (x, y, w, h)，y 为光标顶部
    win_w/h  候选窗尺寸（逻辑像素）
    monitors 显示器矩形列表 [(x, y, w, h)]；为空时不做翻边与夹取
    返回 (x, y)，总是整数。
    """
    rect = normalize_caret(caret, default_h)
    win_w = max(0, int(win_w))
    win_h = max(0, int(win_h))
    if not rect:
        return (0, 0)
    cx, cy, cw, ch = rect
    x = cx
    y = cy + ch + gap                      # 默认贴在光标（整行）下方
    mon = pick_monitor(rect, monitors)
    if mon:
        mx, my, mw, mh = mon
        left = mx + margin
        right = mx + mw - margin
        top = my + margin
        bottom = my + mh - margin
        if y + win_h > bottom:
            above = cy - gap - win_h       # 下方放不下，翻到光标上方
            y = above if above >= top else max(top, bottom - win_h)
        x = _clamp(x, left, right - win_w)
        y = _clamp(y, top, bottom - win_h)
    return (int(x), int(y))
