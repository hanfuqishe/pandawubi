#!/usr/bin/python3
"""熊猫五笔 IBus 引擎（Linux 版）。

对应 Windows 版 src/tsf/wubi_tsf.cpp：五笔组码/选词、Z 拼音反查、分号便捷输入、
原样记录、英文补全、自定义词组、会话学习、繁简转换、标点、数字后半角门控。

运行方式：
  engine.py --ibus     由 ibus-daemon 按 component XML 拉起
  engine.py            手动注册组件后运行（调试用）
"""

from __future__ import annotations

import glob
import json
import os
import sys
import time
import traceback

import gi
gi.require_version("IBus", "1.0")
from gi.repository import GLib, IBus

_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from panda_wubi import config, core
from panda_wubi.core import (Composer, Dictionary, EnglishDict, Outcome, PinyinTable,
                             Punctuation, Transliteration, apply_case,
                             date_time_candidates, number_forms, phrase_code,
                             to_half_width)

APP_ID = "org.freedesktop.IBus.PandaWubi"
ENGINE_NAME = "panda"
VERSION = core.WUBI_VERSION
VERSION_FULL = "熊猫五笔v" + VERSION

BUS_NAME = APP_ID
ENGINE_PATH_FMT = "/com/pandawubi/IBus/engines/panda/engine/%d"

# 修饰键（IBus.ModifierType）
MOD_SHIFT = 1
MOD_LOCK = 2
MOD_CONTROL = 4
MOD_MOD1 = 8
MOD_MOD4 = 64
MOD_SUPER = 1 << 26
MOD_RELEASE = 1 << 30

# 主题默认配色（TSF ApplySettings 的 ThemeColors）
THEME_COLORS = {
    "panda": (0xF2F6EC, 0x243326, 0xA8C49A),
    "cat": (0xE8F3FC, 0x253029, 0xA5C39E),
    "dog": (0xE9F6FF, 0x2A3324, 0xA8C08E),
    "crane": (0xD3E9E6, 0x243632, 0x8FB8B0),
}

K_PINNED = core.K_PINNED_WEIGHT

# 状态文件 / 请求文件（给托盘、设置用）
STATE_NAME = "state.json"
REQUEST_NAME = "requests.json"


# ---------------------------------------------------------------- 日志

def log(msg: str) -> None:
    if os.environ.get("WUBI_LOG", "1") == "0":
        return
    path = os.environ.get("WUBI_LOG_PATH")
    if not path:
        try:
            base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
            d = os.path.join(base, "panda-wubi")
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "engine.log")
        except OSError:
            return
    try:
        if os.path.exists(path) and os.path.getsize(path) > 512 * 1024:
            os.replace(path, path + ".old")
    except OSError:
        pass
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


# ---------------------------------------------------------------- 键位工具

_SPECIAL_NAMES = {
    0xFF0D: "enter", 0xFF8D: "enter", 0xFE34: "enter",
    0xFF08: "backspace", 0xFFFF: "delete", 0xFF1B: "esc",
    0x0020: "space", 0xFF09: "tab", 0xFE20: "tab",
    0xFF51: "left", 0xFF53: "right", 0xFF52: "up", 0xFF54: "down",
    0xFF50: "home", 0xFF57: "end", 0xFF55: "pgup", 0xFF56: "pgdn",
}


def keyval_to_char(keyval: int) -> str:
    """keyval -> 可打印字符（含 Shift 后的结果），不可打印返回空串。"""
    if 0x20 <= keyval <= 0x7E:
        return chr(keyval)
    try:
        u = int(IBus.keyval_to_unicode(keyval))
    except Exception:
        return ""
    if u >= 0x20 and u != 0x7F:
        try:
            return chr(u)
        except ValueError:
            return ""
    return ""


def key_name(keyval: int, produced: str) -> str:
    if produced and len(produced) == 1 and ord(produced) < 0x80:
        return produced.lower()
    return _SPECIAL_NAMES.get(keyval, "")


def is_ascii_letter(ch: str) -> bool:
    return len(ch) == 1 and (("a" <= ch <= "z") or ("A" <= ch <= "Z"))


def is_digit(ch: str) -> bool:
    return len(ch) == 1 and "0" <= ch <= "9"


# ---------------------------------------------------------------- 引擎

class PandaEngine(IBus.EngineSimple):
    def __init__(self, bus, object_path):
        if hasattr(IBus.Engine.props, "has_focus_id"):
            super().__init__(connection=bus.get_connection(), object_path=object_path,
                             has_focus_id=True)
        else:
            super().__init__(connection=bus.get_connection(), object_path=object_path)
        self.bus = bus
        self._enabled = True
        self._custom_ok = self._want_custom_window()
        self._custom_failed = False
        self._cw = None
        self._status_shown = False
        self._flash_timer = 0
        self._native_flash = False

        # 状态
        self.english = False
        self.trad_enabled = False
        self.settings = config.Settings().load()
        self.caret = (0, 0, 0, 0)
        self._caret_logged_no_height = False
        self.gate_pending = False
        self.recent_commits = []      # 最近 4 次上屏（旧的在前）
        self.recent_chars = []        # 最近上屏的字符（供自定义词组 ← 回取）
        self.session_words = []       # [(code, word)]
        self.last_learned = []        # 最近一次上屏学到的会话词（退格撤销用）
        self.last_char1 = self.last_char2 = self.last_char3 = ""

        self.quick_mode = False
        self.quick_digits = ""
        self.quick_forms = []

        self.raw_mode = False
        self.raw_text = ""

        self.z_pending = False
        self.z_items = []

        self.py_lookup = False
        self.py_typed = ""
        self.py_all = []              # [(word, code)]
        self.py_page = 0
        self.py_chars = []
        self.py_codes = []

        self.eng_active = False
        self.eng_typed = ""

        self.custom_mode = False
        self.custom_chars = []
        self.custom_word = ""

        self.cand_pinned = []
        self.cand_session = []        # 当前显示的会话词 [(code, word)]

        # 配置/数据时间戳（热加载）
        self._config_mtime = -1
        self._user_mtime = -1
        self._request_mtime = -1
        self._request_seq = -1
        self._last_check = 0.0
        self._caps = False
        self._shift_down = False
        self._shift_used = False

        # 数据
        self.dictionary = Dictionary()
        self.composer = Composer(self.dictionary)
        self.composer.set_special_provider(self._special_provider)
        self.trad = Transliteration()
        self.punc = Punctuation()
        self.eng = EnglishDict()
        self.pinyin = PinyinTable()
        self._load_all(first=True)
        self.trad_enabled = bool(self.settings.TradChinese)
        self._write_state()
        GLib.timeout_add(400, self._tick)
        log("engine file: %s" % os.path.abspath(__file__))
        log("engine init: data=%s dict=%s entries=%d userWords=%d" % (
            config.data_dir(), self.settings.DictFile,
            len(self.dictionary.bin_records or self.dictionary.entries),
            len(self.dictionary.user)))

    # ---------------------------------------------------------- 初始化/加载

    @staticmethod
    def _prepare_x11_env():
        """Wayland 会话下让自绘候选窗走 XWayland（GDK_BACKEND=x11）。"""
        if os.environ.get("XDG_SESSION_TYPE") != "wayland":
            return
        os.environ.setdefault("GDK_BACKEND", "x11")
        if not os.environ.get("DISPLAY") and os.path.exists("/tmp/.X11-unix/X0"):
            os.environ["DISPLAY"] = ":0"
        if not os.environ.get("XAUTHORITY"):
            cands = []
            xdg = os.environ.get("XDG_RUNTIME_DIR")
            if xdg:
                cands.extend(sorted(glob.glob(os.path.join(xdg, ".mutter-Xwaylandauth*"))))
            cands.extend(sorted(glob.glob(os.path.expanduser("~/.mutter-Xwaylandauth*"))))
            cands.append(os.path.expanduser("~/.Xauthority"))
            for c in cands:
                if os.path.isfile(c):
                    os.environ["XAUTHORITY"] = c
                    break

    @staticmethod
    def _x11_available() -> bool:
        try:
            import ctypes
            lib = ctypes.CDLL("libX11.so.6")
            lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            lib.XOpenDisplay.restype = ctypes.c_void_p
            lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
            dpy = lib.XOpenDisplay(None)
            if not dpy:
                return False
            lib.XCloseDisplay(dpy)
            return True
        except Exception:
            return False

    def _want_custom_window(self) -> bool:
        v = os.environ.get("WUBI_X11_CANDIDATE")
        if v == "1":
            self._prepare_x11_env()
            return True
        if v == "0":
            return False
        if os.environ.get("XDG_SESSION_TYPE") == "wayland":
            self._prepare_x11_env()
            return self._x11_available()
        return True

    def _load_all(self, first=False):
        self.settings = config.Settings().load()
        self._config_mtime = self._mtime(config.config_path())
        self.dictionary.sort_mode = int(self.settings.SortMode)
        self.dictionary.level1_mode = int(self.settings.Level1Mode)
        name = self.settings.DictFile or config.DEFAULT_DICT
        path = config.data_file(name)
        if not os.path.isfile(path):
            path = config.data_file(config.FALLBACK_DICT)
        n = self.dictionary.load(path)
        if n < 0:
            log("dict load failed: %s" % path)
        elif first:
            log("dict load(%s): %d entries" % (path, n))
        self._user_mtime = self._mtime(config.user_words_path())
        self.dictionary.load_user_words(config.user_words_path())
        if first:
            self.trad.load(config.data_file("simp2trad.dat"))
            self.punc.load(config.data_file("punc.ini"))
            self.eng.load(config.data_file("eng_words.txt"))
            self.eng.load(config.eng_user_path(), append=True)
            self.pinyin.load(config.data_file("pinyin.tsv"))
        else:
            # 只重载用户词：先清掉旧用户词再按文件重建会比较麻烦，
            # 这里用整库重载最稳（文件变化很少发生）。
            self.dictionary.load(path)
            self.dictionary.load_user_words(config.user_words_path())
        self.composer.set_dictionary(self.dictionary)
        self.composer.set_limit(self._cand_count())
        self._apply_style()

    def _mtime(self, path: str) -> int:
        try:
            return os.stat(path).st_mtime_ns
        except OSError:
            return -1

    def _cand_count(self) -> int:
        try:
            return max(1, min(9, int(self.settings.CandCount)))
        except Exception:
            return 9

    def _apply_style(self):
        if self._cw is not None:
            self._cw_style()

    def _cw_style(self):
        s = self.settings
        bg, text, border = THEME_COLORS.get(s.Theme, THEME_COLORS["panda"])
        if s.CandBgColor != 0xF7F9FC:
            bg = s.CandBgColor
        if s.CandTextColor != 0x202028:
            text = s.CandTextColor
        if s.CandBorderColor != 0xA8CDA8:
            border = s.CandBorderColor
        if self._cw is not None:
            self._cw.configure(bg=bg, text=text, border=border,
                               font_face=s.CandFontFace or "",
                               font_pt=int(s.CandFontPt),
                               vertical=bool(s.CandVertical),
                               theme=s.Theme, theme_dir=config.theme_dir(),
                               caret_h=int(getattr(s, "CaretHeight", 20)))

    def _maybe_reload(self, now=None):
        now = time.monotonic() if now is None else now
        if now - self._last_check < 0.5:
            return
        self._last_check = now
        cfg = self._mtime(config.config_path())
        usr = self._mtime(config.user_words_path())
        req = self._mtime(os.path.join(config.config_dir(), REQUEST_NAME))
        if cfg != self._config_mtime or usr != self._user_mtime:
            old_theme = self.settings.Theme
            self._load_all()
            if self.trad_enabled != bool(self.settings.TradChinese):
                self.trad_enabled = bool(self.settings.TradChinese)
            self._write_state()
            if self.composer.code:
                self._show_composition()
            log("reload: config/user changed")
        if req != self._request_mtime:
            self._request_mtime = req
            self._apply_requests()

    def _apply_requests(self):
        p = os.path.join(config.config_dir(), REQUEST_NAME)
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        seq = int(data.get("seq", 0))
        if seq == self._request_seq:
            return
        self._request_seq = seq
        changed = False
        if "english" in data and data["english"] is not None:
            v = bool(data["english"])
            if v != self.english:
                self.english = v
                changed = True
        if "trad" in data and data["trad"] is not None:
            v = bool(data["trad"])
            if v != self.trad_enabled:
                self.trad_enabled = v
                self.settings.TradChinese = 1 if v else 0
                try:
                    self.settings.save()
                    self._config_mtime = self._mtime(config.config_path())
                except Exception:
                    pass
                if self.py_lookup:
                    self._py_refresh(reset_page=False)
                elif self.composer.code:
                    self._refresh_candidates()
                changed = True
        if changed:
            self._write_state()
            log("request applied: english=%d trad=%d" % (int(self.english), int(self.trad_enabled)))

    def _tick(self):
        try:
            self._maybe_reload()
        except Exception:
            log("tick error: " + traceback.format_exc())
        return True

    def _write_state(self):
        try:
            d = config.config_dir()
            tmp = os.path.join(d, STATE_NAME + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"english": bool(self.english),
                           "trad": bool(self.trad_enabled),
                           "caps": bool(self._caps),
                           "theme": self.settings.Theme,
                           "pid": os.getpid()}, f)
            os.replace(tmp, os.path.join(d, STATE_NAME))
        except OSError:
            pass

    # ---------------------------------------------------------- 特殊码

    def _special_provider(self, code, out):
        kind = -1
        if code == "date":
            kind = 0
        elif code == "time":
            kind = 1
        elif code == "week":
            kind = 2
        if kind < 0:
            return False
        now = time.localtime()
        import datetime
        dt = datetime.datetime.now()
        words = date_time_candidates(kind, dt)
        if not words:
            return False
        for w in words:
            out.append(core.Candidate(w, code, 0, False))
        return True

    # ---------------------------------------------------------- 显示层

    def _get_cw(self):
        if self._cw is None:
            self._prepare_x11_env()
            from panda_wubi.candwin import CandidateWindow
            self._cw = CandidateWindow(on_pick=self._cw_pick, on_menu=self._cw_menu)
            self._cw_style()
        return self._cw

    def _use_custom(self) -> bool:
        return self._custom_ok and not self._custom_failed

    def _hide_preedit_lookup(self):
        try:
            self.update_preedit_text(IBus.Text.new_from_string(""), 0, False)
            self.hide_lookup_table()
            self.hide_auxiliary_text()
        except Exception:
            pass

    def _present(self, head="", items=None, letter_labels=False, plain=False,
                 pinned=None, preedit="", aux="", brief_ms=0):
        items = list(items or [])
        if self._use_custom():
            try:
                cw = self._get_cw()
                cw.show(head=head, items=items, letter_labels=letter_labels,
                        plain=plain, pinned=pinned, caret=self.caret,
                        brief_ms=brief_ms)
                self._hide_preedit_lookup()
                self._native_flash = False
                return
            except Exception:
                log("custom window failed: " + traceback.format_exc())
                self._custom_failed = True
        # 原生 IBus 候选框
        if brief_ms > 0:
            self._native_flash_show(aux or (items[0] if items else head), brief_ms)
            return
        self._native_flash = False
        try:
            if preedit:
                self.update_preedit_text(IBus.Text.new_from_string(preedit),
                                         len(preedit), True)
            else:
                self.update_preedit_text(IBus.Text.new_from_string(""), 0, False)
            if items:
                lt = IBus.LookupTable.new(max(1, len(items)), 0, True, False)
                for it in items:
                    lt.append_candidate(IBus.Text.new_from_string(str(it)))
                if letter_labels:
                    try:
                        for i in range(len(items)):
                            lt.append_label(IBus.Text.new_from_string(chr(ord('a') + i)))
                    except Exception:
                        pass
                lt.set_cursor_pos(0)
                self.update_lookup_table(lt, True)
            else:
                self.hide_lookup_table()
            if aux:
                self.update_auxiliary_text(IBus.Text.new_from_string(aux), True)
            else:
                self.hide_auxiliary_text()
        except Exception:
            log("native present failed: " + traceback.format_exc())

    def _native_flash_show(self, text, brief_ms):
        self._native_flash = True
        try:
            self.update_auxiliary_text(IBus.Text.new_from_string(text), True)
        except Exception:
            pass
        if self._flash_timer:
            try:
                GLib.source_remove(self._flash_timer)
            except Exception:
                pass
        self._flash_timer = GLib.timeout_add(int(brief_ms), self._flash_timeout)

    def _flash_timeout(self):
        self._flash_timer = 0
        if self._status_shown:
            self._status_shown = False
            if self._custom_ok and not self._custom_failed:
                pass
            else:
                self._hide_preedit_lookup()
        return False

    def _hide_all(self):
        self._status_shown = False
        if self._custom_ok and not self._custom_failed:
            if self._cw is not None:
                self._cw.hide()
        self._hide_preedit_lookup()
        if self._flash_timer:
            try:
                GLib.source_remove(self._flash_timer)
            except Exception:
                pass
            self._flash_timer = 0

    def _flash(self, text):
        self._status_shown = True
        if self._use_custom():
            self._present(head="", items=[text], plain=True, brief_ms=700)
        else:
            self._native_flash_show(text, 700)

    def _clear_status(self):
        if not self._status_shown:
            return
        self._status_shown = False
        if self._use_custom():
            if self._cw is not None:
                self._cw.hide()
        else:
            if self._flash_timer:
                try:
                    GLib.source_remove(self._flash_timer)
                except Exception:
                    pass
                self._flash_timer = 0
            try:
                self.hide_auxiliary_text()
            except Exception:
                pass

    # ---------------------------------------------------------- 渲染各模式

    def _refresh_candidates(self):
        self.cand_pinned = []
        display = []
        for c in self.composer.candidates:
            w = c.word
            if self.trad_enabled and self.trad.loaded:
                w = self.trad.to_traditional(w)
            self.cand_pinned.append(c.is_pinned())
            display.append(w)
        self.cand_session = []
        shown = set(display)
        code = self.composer.code
        for (scode, sword) in self.session_words:
            if scode != code:
                continue
            w = sword
            if self.trad_enabled and self.trad.loaded:
                w = self.trad.to_traditional(w)
            if w in shown:
                continue
            shown.add(w)
            display.append(w)
            self.cand_pinned.append(False)
            self.cand_session.append((scode, sword))
        self._present(head=code, items=display, letter_labels=False, plain=False,
                      pinned=self.cand_pinned, preedit=code)

    def _show_composition(self):
        self._clear_status()
        self._refresh_candidates()

    def _show_quick(self):
        self._clear_status()
        if not self.quick_digits:
            self._present(head="", items=["便捷输入：请输入数字"], plain=False, preedit="")
            return
        self.quick_forms = number_forms(self.quick_digits)
        self._present(head="", items=self.quick_forms, letter_labels=True,
                      plain=False, preedit=self.quick_digits)

    def _show_raw(self):
        self._clear_status()
        shown = self.raw_text
        trunc = False
        if len(shown) > 48:
            shown = shown[:48]
            trunc = True
        lines = ["原样记录：" + shown + ("…" if trunc else ""),
                 "继续输入任意字符（不限长）· 回车整段半角输出 · Backspace 删一个 · Esc 取消"]
        self._present(head="", items=lines, plain=True, preedit=self.raw_text,
                      aux="原样记录：回车整段半角输出")

    def _show_pinyin(self):
        self._clear_status()
        page_size = self._cand_count()
        pages = (len(self.py_all) + page_size - 1) // page_size
        if pages == 0:
            self.py_page = 0
        elif self.py_page >= pages:
            self.py_page = pages - 1
        from_i = self.py_page * page_size
        self.py_chars = []
        self.py_codes = []
        display = []
        for i in range(from_i, min(len(self.py_all), from_i + page_size)):
            w, code = self.py_all[i]
            self.py_chars.append(w)
            self.py_codes.append(code)
            display.append(w + (" " + code if code else ""))
        head = self.py_typed
        if pages > 1:
            head += "  %d/%d" % (self.py_page + 1, pages)
        self._present(head=head, items=display, letter_labels=False, plain=False,
                      preedit=self.py_typed)

    def _show_z(self):
        self._clear_status()
        self._present(head="", items=self.z_items, plain=True, preedit="")

    def _show_eng(self):
        self._clear_status()
        if not self.eng_typed:
            self._hide_all()
            return
        sugg = self.eng.suggest(self.eng_typed.lower(), self._cand_count())
        display = [apply_case(w, self.eng_typed) for w in sugg]
        self._present(head=self.eng_typed, items=display, letter_labels=False,
                      plain=False, preedit=self.eng_typed)

    def _show_custom(self):
        self._clear_status()
        if not self.custom_mode:
            self._hide_all()
            return
        shown = self.custom_word
        trunc = ""
        if len(shown) > 16:
            shown = shown[:16]
            trunc = "…"
        lines = ["自定义词组：" + ("（按 ← 取字）" if not self.custom_chars else shown + trunc),
                 "← 添一个字（加到最前）· → 缩一个 · Del 删首 · Backspace 删尾 · 回车保存 · Esc 取消"]
        self._present(head="", items=lines, plain=True, preedit=self.custom_word,
                      aux=lines[0])

    # ---------------------------------------------------------- 提交/记忆

    def _conv_trad(self, text):
        """候选词上屏按当前简/繁设置转换（与 Windows 版 CommitText 一致）。"""
        if text and self.trad_enabled and self.trad.loaded:
            return self.trad.to_traditional(text)
        return text

    def _commit(self, text, remember=True, learn=True):
        if not text:
            return
        try:
            self.update_preedit_text(IBus.Text.new_from_string(""), 0, False)
            self.commit_text(IBus.Text.new_from_string(text))
            self.hide_lookup_table()
            self.hide_auxiliary_text()
        except Exception:
            log("commit failed: " + traceback.format_exc())
        if self._cw is not None and self._use_custom():
            self._cw.hide()
        self._status_shown = False
        if remember:
            self._remember_recent(text)
            self._remember_chars(text)
            if learn:
                self._note_committed_for_learning(text)

    def _remember_recent(self, text):
        if not text:
            return
        if _is_punct_text(text):
            return
        if self.recent_commits and self.recent_commits[-1] == text:
            return
        self.recent_commits.append(text)
        if len(self.recent_commits) > 4:
            del self.recent_commits[0]

    def _remember_chars(self, text):
        broke = False
        for ch in text:
            if ord(ch) < 0x20:
                continue
            if _is_punct_char(ch):
                if not broke:
                    self.recent_chars = []
                    broke = True
                continue
            self.recent_chars.append(ch)
            if len(self.recent_chars) > 64:
                del self.recent_chars[0]

    # ---------------------------------------------------------- 会话学习

    def _note_committed_for_learning(self, text):
        self.last_learned = []
        if len(text) != 1:
            self.last_char1 = self.last_char2 = self.last_char3 = ""
            return
        c = text[0]
        if not ("\u3400" <= c <= "\u9fff"):
            self.last_char1 = self.last_char2 = self.last_char3 = ""
            return
        if self.last_char1:
            w = self.last_char1 + c
            if self._add_session_word(w):
                self.last_learned.append(w)
        if self.last_char1 and self.last_char2:
            w = self.last_char2 + self.last_char1 + c
            if self._add_session_word(w):
                self.last_learned.append(w)
        if self.last_char1 and self.last_char2 and self.last_char3:
            w = self.last_char3 + self.last_char2 + self.last_char1 + c
            if self._add_session_word(w):
                self.last_learned.append(w)
        self.last_char3 = self.last_char2
        self.last_char2 = self.last_char1
        self.last_char1 = c

    def _add_session_word(self, w):
        if len(w) < 2 or len(w) > 4:
            return False
        code = phrase_code(w, self.dictionary)
        if not code or len(code) != 4:
            return False
        for c in self.dictionary.lookup_exact(code):
            if c.word == w:
                return False
        for (sc, sw) in self.session_words:
            if sc == code and sw == w:
                return False
        if len(self.session_words) >= 64:
            del self.session_words[0]
        self.session_words.append((code, w))
        log("session word: %s (code=%s, total %d)" % (w, code, len(self.session_words)))
        return True

    def _undo_last_learned(self):
        if not self.last_learned and not self.last_char1:
            return False
        for w in self.last_learned:
            for i, (sc, sw) in enumerate(self.session_words):
                if sw == w:
                    del self.session_words[i]
                    log("session undo: %s" % w)
                    break
        self.last_learned = []
        self.last_char1 = self.last_char2
        self.last_char2 = self.last_char3
        self.last_char3 = ""
        return True

    def _has_session_word_for_code(self, code):
        return any(sc == code for (sc, _sw) in self.session_words)

    def _pick_session_candidate(self, display_idx, suffix=""):
        normal_count = len(self.composer.candidates)
        if display_idx < normal_count:
            return False
        shown = display_idx - normal_count
        if shown >= len(self.cand_session):
            return False
        code, word = self.cand_session[shown]
        if code != self.composer.code:
            return False
        pick = -1
        for i, (sc, sw) in enumerate(self.session_words):
            if sc == code and sw == word:
                pick = i
                break
        if pick < 0:
            return False
        self.dictionary.add_user_word(code, word, K_PINNED)
        try:
            self.dictionary.save_user_words(config.user_words_path())
            self._user_mtime = self._mtime(config.user_words_path())
        except Exception:
            log("save user words failed: " + traceback.format_exc())
        del self.session_words[pick]
        self.composer.reset()
        # suffix：标点自动上屏时与候选合并为一次 commit_text
        self._commit(self._conv_trad(word) + suffix, remember=True, learn=True)
        return True

    def _append_user_word(self, code, word, weight):
        self.dictionary.add_user_word(code, word, weight)
        try:
            self.dictionary.save_user_words(config.user_words_path())
            self._user_mtime = self._mtime(config.user_words_path())
        except Exception:
            log("save user words failed: " + traceback.format_exc())

    # ---------------------------------------------------------- 模式切换

    def _toggle_trad(self):
        self.trad_enabled = not self.trad_enabled
        self.settings.TradChinese = 1 if self.trad_enabled else 0
        try:
            self.settings.save()
            self._config_mtime = self._mtime(config.config_path())
        except Exception:
            pass
        self._write_state()
        if self.py_lookup:
            self._py_refresh(reset_page=False)
        elif self.composer.code:
            self._refresh_candidates()
        self._flash("繁体" if self.trad_enabled else "简体")
        log("toggle trad -> %d" % int(self.trad_enabled))

    def _set_english(self, on):
        self.english = bool(on)
        self._write_state()
        log("switch english=%d" % int(self.english))

    def _toggle_english(self):
        composing = bool(self.composer.code)
        if composing:
            code = self.composer.code
            self.composer.reset()
            if code:
                self._commit(code, remember=True, learn=False)
            self.eng_typed = ""
            self.eng_active = False
            self.quick_mode = False
            self.z_pending = False
            self._set_english(True)
            self._flash("英")
        else:
            self._set_english(not self.english)
            self._flash("英" if self.english else "中")

    def _cancel_composition(self):
        if self.quick_mode:
            self._exit_quick(cancel=True)
        elif self.raw_mode:
            self._exit_raw(commit=False)
        elif self.py_lookup:
            self._py_end()
        elif self.composer.code:
            self.composer.reset()
            self._hide_all()

    def _begin_quick(self):
        self.quick_mode = True
        self.quick_digits = ""
        self.quick_forms = []
        self._show_quick()

    def _exit_quick(self, cancel):
        self.quick_mode = False
        self.quick_digits = ""
        self.quick_forms = []
        if cancel:
            self._hide_all()

    def _exit_raw(self, commit):
        text = to_half_width(self.raw_text)
        self.raw_mode = False
        self.raw_text = ""
        self._hide_all()
        if not commit or not text:
            return
        self._commit(text, remember=True, learn=False)

    def _py_end(self):
        self.py_lookup = False
        self.py_typed = ""
        self.py_all = []
        self.py_page = 0
        self.py_chars = []
        self.py_codes = []
        self._hide_all()

    def _py_refresh(self, reset_page=True, rebuild=True):
        if reset_page:
            self.py_page = 0
        if not self.py_typed:
            self._hide_all()
            return
        if rebuild:
            self.py_all = []
            res = self.pinyin.search(self.py_typed, 400)
            for (w, code) in res:
                if self.trad_enabled and self.trad.loaded:
                    w = self.trad.to_traditional(w)
                self.py_all.append((w, code))
        self._show_pinyin()

    def _py_flip_page(self, delta):
        if not self.py_lookup or not self.py_all:
            return False
        page_size = self._cand_count()
        pages = (len(self.py_all) + page_size - 1) // page_size
        want = self.py_page + delta
        if want < 0 or want >= pages:
            return False
        self.py_page = want
        self._py_refresh(reset_page=False, rebuild=False)
        return True

    # ---------------------------------------------------------- 英文补全

    def _eng_cancel(self):
        self.eng_typed = ""
        self.eng_active = False
        self._hide_all()

    def _eng_commit(self, idx, with_space):
        sugg = self.eng.suggest(self.eng_typed.lower(), self._cand_count())
        if 0 <= idx < len(sugg):
            out = apply_case(sugg[idx], self.eng_typed)
        else:
            out = self.eng_typed
        typed = self.eng_typed
        self.eng_typed = ""
        self.eng_active = False
        self._hide_all()
        text = out + (" " if with_space else "")
        self._commit(text, remember=True, learn=False)
        self._learn_english_word(out)

    def _learn_english_word(self, word):
        w = word.strip("\n\r ")
        if len(w) < 2 or len(w) > 32:
            return
        for ch in w:
            if not (ch.isascii() and (ch.isalpha() or ch in "-'")):
                return
        try:
            if self.eng.learn(w):
                with open(config.eng_user_path(), "a", encoding="utf-8") as f:
                    f.write(w + "\n")
        except Exception:
            log("learn english failed: " + traceback.format_exc())

    # ---------------------------------------------------------- 自定义词组

    def _begin_custom_word(self):
        self._cancel_composition()
        self.eng_active = False
        self.eng_typed = ""
        self.custom_chars = []
        if len(self.recent_chars) >= 2:
            self.custom_chars = list(self.recent_chars[-2:])
        self._rebuild_custom_word()
        self.custom_mode = True
        self._show_custom()

    def _rebuild_custom_word(self):
        self.custom_word = "".join(self.custom_chars)

    def _exit_custom(self, cancel):
        self.custom_mode = False
        self.custom_chars = []
        self.custom_word = ""
        if cancel:
            self._hide_all()

    def _save_custom_word(self):
        if not self.custom_chars:
            self._exit_custom(True)
            return
        if len(self.custom_chars) < 2:
            self._exit_custom(True)
            self._flash("至少两个字，加词取消")
            return
        code = phrase_code(self.custom_word, self.dictionary)
        if not code:
            self._flash("取码失败：有字查不到全码")
            return
        self._append_user_word(code, self.custom_word, K_PINNED)
        word = self.custom_word
        msg = "已加入词组 %s → %s" % (code, word[:12])
        self._exit_custom(False)
        self._hide_all()
        self._flash(msg)
        log("custom word saved: code=%s word=%s" % (code, word))

    def _custom_key(self, keyval, produced, ctrl, alt):
        if not self.custom_mode:
            return False
        if ctrl or alt:
            return False
        if keyval == IBus.KEY_Left:
            if self.recent_chars:
                self.custom_chars.insert(0, self.recent_chars.pop())
                self._rebuild_custom_word()
            self._show_custom()
            return True
        if keyval == IBus.KEY_Right:
            if self.custom_chars and len(self.custom_chars) <= 2:
                self._flash("至少两个字，不能再删（Esc 取消，回车保存）")
                return True
            if self.custom_chars:
                self.recent_chars.append(self.custom_chars.pop(0))
                self._rebuild_custom_word()
            if not self.custom_chars:
                self._exit_custom(True)
                return True
            self._show_custom()
            return True
        if keyval == IBus.KEY_Delete:
            if self.custom_chars and len(self.custom_chars) <= 2:
                self._flash("至少两个字，不能再删（Esc 取消，回车保存）")
                return True
            if self.custom_chars:
                del self.custom_chars[0]
                self._rebuild_custom_word()
            if not self.custom_chars:
                self._exit_custom(True)
                return True
            self._show_custom()
            return True
        if keyval == IBus.KEY_BackSpace:
            if len(self.custom_chars) <= 2:
                self._flash("至少两个字，不能再删（Esc 取消，回车保存）")
                return True
            if self.custom_chars:
                self.custom_chars.pop()
                self._rebuild_custom_word()
            if not self.custom_chars:
                self._exit_custom(True)
                return True
            self._show_custom()
            return True
        if keyval in (IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter):
            self._save_custom_word()
            return True
        if keyval == IBus.KEY_Escape:
            self._exit_custom(True)
            return True
        return True   # 其它键不落到文档里

    # ---------------------------------------------------------- 句柄/点击

    def _handle_outcome(self, o: Outcome):
        """处理 Composer 的 Outcome，返回 None。"""
        if o.act == Outcome.UPDATED:
            self._show_composition()
        elif o.act == Outcome.COMMITTED:
            self._commit(self._conv_trad(o.commit), remember=True, learn=True)
            self._hide_all()
        elif o.act == Outcome.COMMIT_THEN_CONTINUE:
            self._commit(self._conv_trad(o.commit), remember=True, learn=True)
            self._show_composition()
        elif o.act == Outcome.CANCELLED:
            self.composer.reset()
            self._hide_all()
        else:
            # PASS：状态机不处理，但键仍属输入法（翻页到边界等）
            pass

    def _choose_composer(self, display_idx):
        normal = len(self.composer.candidates)
        if display_idx >= normal:
            if self._pick_session_candidate(display_idx):
                return True
            return False
        o = self.composer.select_digit(display_idx + 1)
        self._handle_outcome(o)
        return o.act != Outcome.PASS

    def _cw_pick(self, idx):
        try:
            if self.raw_mode or self.custom_mode:
                return
            if self.quick_mode:
                if 0 <= idx < len(self.quick_forms):
                    out = self.quick_forms[idx]
                    if out:
                        self._exit_quick(cancel=True)
                        self._commit(out, remember=True, learn=True)
                return
            if self.py_lookup:
                self._py_pick(idx)
                return
            if self.eng_active or self.eng_typed:
                self._eng_commit(idx, False)
                return
            if self.z_pending:
                self._z_pick(idx)
                return
            if self.composer.code:
                self._choose_composer(idx)
        except Exception:
            log("click error: " + traceback.format_exc())

    def _cw_menu(self, event):
        try:
            import gi as _gi
            _gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk
            menu = Gtk.Menu()

            def add(label, cb):
                it = Gtk.MenuItem(label=label)
                it.connect("activate", lambda _w: cb())
                menu.append(it)

            add("中/英切换（Ctrl+Shift+E）", lambda: self._toggle_english())
            add("简/繁切换（Ctrl+J）", lambda: self._toggle_trad())
            add("设置…", lambda: self._launch(["panda-wubi-settings"]))
            add("自定义短语…", lambda: self._launch(["panda-wubi-phrase"]))
            add("关于熊猫五笔 v" + VERSION,
                lambda: self._flash("熊猫五笔 v" + VERSION))
            menu.show_all()
            menu.popup_at_pointer(event)
        except Exception:
            log("menu error: " + traceback.format_exc())

    def _launch(self, args):
        try:
            import subprocess
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except Exception:
            self._flash("无法启动：" + args[0])

    # ---------------------------------------------------------- Z 系列

    def _z_pick(self, idx):
        if idx < 0 or idx >= len(self.z_items):
            return
        text = self.z_items[idx]
        self.z_pending = False
        self.z_items = []
        self._hide_all()
        self._commit(text, remember=True, learn=False)
        self._remember_recent(text)
        log("z pick idx=%d len=%d" % (idx, len(text)))

    def _py_pick(self, idx, suffix=""):
        if idx < 0 or idx >= len(self.py_chars):
            self._py_end()
            return
        ch = self.py_chars[idx]
        code = self.py_codes[idx]
        self._py_end()
        self._commit(ch + suffix, remember=True, learn=False)
        log("pinyin pick '%s' code=%s" % (ch, code))

    # ---------------------------------------------------------- 事件

    def do_set_cursor_location(self, x, y, w, h):
        try:
            rect = (int(x), int(y), int(w), int(h))
        except Exception:
            return
        # 全零不是真实光标：部分客户端（XIM 一系，如 winit/eframe 的 WordCraft）在
        # focus-in 时会送 (0,0,0,0)，保留上一次有效值，免得候选窗跳到屏幕左上角。
        if rect[0] <= 0 and rect[1] <= 0 and rect[2] <= 0 and rect[3] <= 0:
            return
        if rect == self.caret:
            return
        self.caret = rect
        if rect[3] <= 0 and not self._caret_logged_no_height:
            self._caret_logged_no_height = True
            log("caret %s 没有高度（XIM 客户端？），按 CaretHeight 估算行高" % (rect,))
        # XIM 客户端只送 spot 的 x/y（w/h 恒为 0），candwin 内按 caret_h 估算行高；
        # 候选窗已经显示时立刻跟过去，光标移动（点击/方向键/滚动/回流）不用等按键。
        if self._cw is not None and self._use_custom():
            try:
                self._cw.reposition(self.caret)
            except Exception:
                log("cursor reposition failed: " + traceback.format_exc())

    def do_focus_in(self):
        self._enabled = True
        self._maybe_reload(0.0)

    def do_focus_out(self):
        self._cancel_composition()
        self._hide_all()

    def do_reset(self):
        self._cancel_composition()
        self._hide_all()

    def do_enable(self):
        self._enabled = True

    def do_disable(self):
        self._enabled = False
        self._cancel_composition()
        self._hide_all()

    def do_page_up(self):
        if self.py_lookup:
            self._py_flip_page(-1)
            return True
        if self.composer.code:
            o = self.composer.prev_page()
            self._handle_outcome(o)
            return True
        return False

    def do_page_down(self):
        if self.py_lookup:
            self._py_flip_page(+1)
            return True
        if self.composer.code:
            o = self.composer.next_page()
            self._handle_outcome(o)
            return True
        return False

    def do_candidate_clicked(self, index, button, state):
        try:
            self._cw_pick(int(index))
        except Exception:
            log("candidate click error: " + traceback.format_exc())

    def do_process_key_event(self, keyval, keycode, state):
        try:
            keyval = int(keyval)
            st = int(state)
            if st & MOD_RELEASE:
                if keyval in (0xFFE1, 0xFFE2):
                    self._on_shift_release()
                return False
            return self.process_key(keyval, int(keycode), st)
        except Exception:
            log("key error: " + traceback.format_exc())
            return False

    # ---------------------------------------------------------- 主按键处理

    def _on_shift_press(self):
        # 单击 Shift（按下期间没按别的键）→ 切中/英；左右等价，双 Shift 只切一次
        self._shift_down = True
        self._shift_used = False

    def _on_shift_release(self):
        if self._shift_down and not self._shift_used:
            self._toggle_english()
            log("shift tap -> english=%d" % int(self.english))
        self._shift_down = False
        self._shift_used = False

    def process_key(self, keyval, keycode, state) -> bool:
        if not self._enabled:
            return False
        self._maybe_reload()
        ctrl = bool(state & MOD_CONTROL)
        alt = bool(state & MOD_MOD1)
        shift = bool(state & MOD_SHIFT)
        caps = bool(state & MOD_LOCK)
        super_ = bool(state & (MOD_MOD4 | MOD_SUPER))
        if caps != self._caps:
            self._caps = caps
            self._write_state()

        if keyval in (0xFFE1, 0xFFE2):
            self._on_shift_press()
            return False
        if self._shift_down:
            self._shift_used = True

        # 纯修饰键：放行
        if keyval in (0xFFE3, 0xFFE4, 0xFFE5, 0xFFE6, 0xFFE7, 0xFFE8,
                      0xFFE9, 0xFFEA, 0xFFEB, 0xFFEC, 0xFFED, 0xFFEE, 0xFF7F, 0xFE03):
            return False

        self._clear_status()

        produced = keyval_to_char(keyval)
        name = key_name(keyval, produced)
        mods = set()
        if ctrl:
            mods.add("ctrl")
        if alt:
            mods.add("alt")
        if shift:
            mods.add("shift")
        if super_:
            mods.add("super")

        # 热键：简/繁（任何模式）、中/英（Linux 额外提供）
        try:
            if name and config.hotkey_pressed(self.settings.HotkeyTrad, name, mods):
                self._toggle_trad()
                return True
            if name and config.hotkey_pressed(self.settings.HotkeyEng, name, mods):
                self._toggle_english()
                return True
        except Exception:
            pass

        # Ctrl+= / Ctrl+Shift+=：自定义词组 / 短语窗口
        if ctrl and not alt and not super_ and (produced in ("=", "+") or keyval in (0x3D, 0x2B)):
            if shift:
                if self.custom_mode:
                    self._exit_custom(True)
                self._launch(["panda-wubi-phrase"])
                self._flash("自定义短语：在弹出的窗口里填编码和短语")
            else:
                if self.custom_mode:
                    self._exit_custom(True)
                self._begin_custom_word()
            return True

        # 自定义词组模式
        if self.custom_mode:
            if self._custom_key(keyval, produced, ctrl, alt):
                return True

        # 退格撤销学习记账（不吞键，删字交给应用）
        if (keyval == IBus.KEY_BackSpace and not self.composer.code and not self.eng_active
                and not self.quick_mode and not self.z_pending and not self.custom_mode
                and not self.english and not ctrl and not alt and self.last_char1):
            if self.recent_chars:
                self.recent_chars.pop()
            self._undo_last_learned()
            log("backspace: undo learning (pass-through)")

        # Ctrl+数字：把第 N 个候选提到首位（仅四码）
        if (ctrl and not alt and not shift and produced and produced.isdigit()
                and self.composer.code and len(self.composer.code) == 4):
            d = int(produced)
            o = self.composer.promote(d)
            if o.act == Outcome.UPDATED:
                self._show_composition()
                try:
                    self.dictionary.save_user_words(config.user_words_path())
                    self._user_mtime = self._mtime(config.user_words_path())
                except Exception:
                    pass
                log("promote candidate %d for code %s" % (d, self.composer.code))
            return True

        if ctrl or alt or super_:
            return False

        # 原样记录模式
        if self.raw_mode:
            if keyval in (IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter, IBus.KEY_space):
                self._exit_raw(commit=True)
                return True
            if keyval == IBus.KEY_Escape:
                self._exit_raw(commit=False)
                return True
            if keyval == IBus.KEY_BackSpace:
                self.raw_text = self.raw_text[:-1]
                if not self.raw_text:
                    self._exit_raw(commit=False)
                else:
                    self._show_raw()
                return True
            if produced and ord(produced) >= 0x20 and ord(produced) != 0x7F:
                self.raw_text += produced
                self._show_raw()
            return True

        # Shift+字母：英文单词补全模式（不改变自由英文状态）
        if is_ascii_letter(produced) and shift and not caps and not self.eng_active and not self.english:
            if self.composer.code:
                self.composer.reset()
            self.eng_active = True
            self.eng_typed = produced
            if len(self.eng_typed) > 32:
                self.eng_typed = self.eng_typed[:32]
            self._show_eng()
            return True

        # 英文补全模式
        if self.eng_active or self.eng_typed:
            if is_ascii_letter(produced):
                self.eng_active = True
                if len(self.eng_typed) < 32:
                    self.eng_typed += produced
                else:
                    self.eng_typed = self.eng_typed[:32]
                self._show_eng()
                return True
            if self.eng_typed:
                if keyval == IBus.KEY_space:
                    self._eng_commit(0, True)
                    return True
                if keyval in (IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter):
                    self._eng_commit(-1, False)
                    return True
                if produced and produced.isdigit() and produced in "123456789":
                    self._eng_commit(int(produced) - 1, True)
                    return True
                if keyval == IBus.KEY_BackSpace:
                    self.eng_typed = self.eng_typed[:-1]
                    if not self.eng_typed:
                        self._eng_cancel()
                    else:
                        self._show_eng()
                    return True
                if keyval == IBus.KEY_Escape:
                    self._eng_cancel()
                    return True
                # 其它键：先上屏当前词，再放行
                self._eng_commit(0, False)
                return False
            self.eng_active = False
            return False

        # 大写锁定：全键直通
        if (caps and not self.composer.code and not self.quick_mode and not self.eng_active
                and not self.raw_mode and not self.py_lookup and not self.z_pending
                and not self.custom_mode):
            return False

        # 自由英文模式：全部直通
        if self.english:
            return False

        # Z 待定：最近 4 次上屏 + 版本号
        if self.z_pending:
            n = len(self.z_items)
            idx = -1
            if keyval in (IBus.KEY_space, IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter):
                idx = 0
            elif produced and produced.isdigit() and 1 <= int(produced) <= 9 and int(produced) - 1 < n:
                idx = int(produced) - 1
            if keyval == IBus.KEY_Escape:
                self.z_pending = False
                self.z_items = []
                self._hide_all()
                return True
            if idx >= 0:
                self._z_pick(idx)
                return True
            if is_ascii_letter(produced):
                self.z_pending = False
                self.z_items = []
                if self.composer.code:
                    self.composer.reset()
                self.py_lookup = True
                self.py_typed = produced.lower()
                self._py_refresh(reset_page=True)
                return True
            # 其它键：放弃选择，继续正常流程
            self.z_pending = False
            self.z_items = []
            self._hide_all()

        # Z 反查
        if self.py_lookup:
            if is_ascii_letter(produced):
                if len(self.py_typed) < 24:
                    self.py_typed += produced.lower()
                self._py_refresh(reset_page=True)
                return True
            if keyval == IBus.KEY_BackSpace:
                if not self.py_typed:
                    self._py_end()
                else:
                    self.py_typed = self.py_typed[:-1]
                    self._py_refresh(reset_page=True)
                return True
            if keyval == IBus.KEY_Escape:
                self._py_end()
                return True
            if (produced == "-" and not shift) or keyval == IBus.KEY_Page_Up:
                self._py_flip_page(-1)
                return True
            if (produced == "=" and not shift) or keyval == IBus.KEY_Page_Down:
                self._py_flip_page(+1)
                return True
            if keyval in (IBus.KEY_space, IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter):
                self._py_pick(0)
                return True
            if produced and produced.isdigit() and produced in "123456789":
                self._py_pick(int(produced) - 1)
                return True
            # 标点：先把当前页第 1 个候选上屏，再输出标点（与组码中一致）
            if produced and _is_punct_char(produced):
                ascii_p = 0x20 < ord(produced) < 0x7F
                sym = self.punc.map(ord(produced[0])) if ascii_p else produced
                if self.py_chars:
                    # 候选+标点合并成一次 commit_text
                    self._py_pick(0, suffix=sym)
                else:
                    self._py_end()
                    self._commit(sym, remember=True, learn=True)
                log("punct auto-commit (pinyin) '%s'" % sym)
                return True
            self._py_end()

        # 分号便捷输入
        if self.quick_mode:
            if is_digit(produced):
                if len(self.quick_digits) < 12:
                    self.quick_digits += produced
                self._show_quick()
                return True
            if keyval == IBus.KEY_BackSpace:
                if not self.quick_digits:
                    self._exit_quick(cancel=True)
                    return True
                self.quick_digits = self.quick_digits[:-1]
                if not self.quick_digits:
                    self._exit_quick(cancel=True)
                    return True
                self._show_quick()
                return True
            if keyval == IBus.KEY_Escape:
                self._exit_quick(cancel=True)
                return True
            if is_ascii_letter(produced):
                self._exit_quick(cancel=True)
                self.eng_active = True
                self.eng_typed = produced
                self._show_eng()
                return True
            if keyval in (IBus.KEY_space, IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter):
                if self.quick_digits:
                    forms = number_forms(self.quick_digits)
                    self.quick_mode = False
                    self.quick_digits = ""
                    if forms:
                        out = forms[0]
                        self.quick_forms = []
                        self._commit(out, remember=True, learn=True)
                    else:
                        self._exit_quick(cancel=True)
                    return True
                if keyval == IBus.KEY_space:
                    self._exit_quick(cancel=True)
                    self._commit("；", remember=True, learn=True)
                    log("quick: semicolon + space")
                    return True
                self._exit_quick(cancel=True)
                return True
            if produced and ord(produced) >= 0x20 and ord(produced) != 0x7F:
                self._exit_quick(cancel=True)
                self.raw_mode = True
                self.raw_text = produced
                self._show_raw()
                return True
            self._exit_quick(cancel=True)

        # 数字之后的下一个逗号/句号/冒号输出半角（单次）
        is_digit_key = is_digit(produced)
        is_punct_keep = produced in (",", ".", ":")

        if keyval == IBus.KEY_Escape and self.gate_pending:
            self.gate_pending = False
            log("half-width pending cancelled by Esc")
            return True
        if not self.composer.code and self.gate_pending and is_punct_keep:
            self.gate_pending = False
            log("half-width punct: %s" % produced)
            return False   # 直接交给应用，输出的就是半角字符
        if not self.composer.code and is_digit_key:
            # 数字直接交给应用上屏，只记下"紧跟着的 , . : 输出半角"
            self.gate_pending = True
            return False
        if not self.composer.code:
            self.gate_pending = False

        # 快捷键：数字选择等所有键都经过输入法
        if not self.composer.code:
            # 开始组码前先处理非组码的按键
            return self._process_nocompose(keyval, produced, shift, ctrl, alt, super_)

        return self._process_composing(keyval, produced, shift)

    # ---------------------------------------------------------- 组码中

    def _process_composing(self, keyval, produced, shift):
        if not is_ascii_letter(produced):
            log("composing key: keyval=0x%X produced=%r shift=%d code=%s" % (
                keyval, produced, 1 if shift else 0, self.composer.code))
        dead = (not self.composer.candidates and not self._has_session_word_for_code(self.composer.code)
                and not self.dictionary.has_prefix(self.composer.code))
        if dead and keyval in (IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter, IBus.KEY_space):
            log("dead code cleared by Enter/Space (code=%s)" % self.composer.code)
            self.composer.reset()
            self._hide_all()
            return True
        if is_ascii_letter(produced):
            if dead:
                self.composer.reset()
            ch = produced.lower()
            log("key(composing) %c" % ch)
            o = self.composer.type_code(ch)
            self._handle_outcome(o)
            return True
        if keyval in (IBus.KEY_space, IBus.KEY_Return, IBus.KEY_KP_Enter, IBus.KEY_ISO_Enter):
            if not self.composer.candidates and self._pick_session_candidate(0):
                return True
            o = self.composer.select_best()
            self._handle_outcome(o)
            return True
        if produced and produced.isdigit() and produced in "123456789" and not shift:
            d = int(produced)
            normal = len(self.composer.candidates)
            if d - 1 >= normal and self._pick_session_candidate(d - 1):
                return True
            o = self.composer.select_digit(d)
            self._handle_outcome(o)
            return True
        if produced == ";" and not shift:
            normal = len(self.composer.candidates)
            if 1 >= normal and self._pick_session_candidate(1):
                return True
            o = self.composer.select_digit(2)
            self._handle_outcome(o)
            return True
        if produced == "'" and not shift:
            normal = len(self.composer.candidates)
            if 2 >= normal and self._pick_session_candidate(2):
                return True
            o = self.composer.select_digit(3)
            self._handle_outcome(o)
            return True
        if produced == "-" and not shift:
            o = self.composer.prev_page()
            self._handle_outcome(o)
            return True
        if produced == "=" and not shift:
            o = self.composer.next_page()
            self._handle_outcome(o)
            return True
        if keyval == IBus.KEY_Escape:
            o = self.composer.escape()
            self._handle_outcome(o)
            return True
        if keyval == IBus.KEY_BackSpace:
            o = self.composer.backspace()
            self._handle_outcome(o)
            return True
        # 其它符号（含全角/中文标点）：先把第 1 候选（或会话词）上屏，再输出该符号
        if produced and (0x20 < ord(produced) < 0x7F or _is_punct_char(produced)):
            ascii_p = 0x20 < ord(produced) < 0x7F
            sym = self.punc.map(ord(produced[0])) if ascii_p else produced
            code = self.composer.code
            if dead:
                self.composer.reset()
                self._hide_all()
            elif not self.composer.candidates:
                if self._pick_session_candidate(0, suffix=sym):
                    log("punct auto-commit: session + '%s' (code=%s)" % (sym, code))
                    return True
                self.composer.reset()
                self._hide_all()
            else:
                o = self.composer.select_best()
                if o.act in (Outcome.COMMITTED, Outcome.COMMIT_THEN_CONTINUE) and o.commit:
                    pre = self._conv_trad(o.commit)
                    log("punct auto-commit: '%s' + '%s' (code=%s)" % (pre, sym, code))
                    # 候选与标点合并为一次 commit_text：GNOME Wayland 下连续两次提交可能丢前一个
                    self._commit(pre + sym, remember=True, learn=True)
                    return True
                self._handle_outcome(o)
            self._commit(sym, remember=True, learn=True)
            log("punct: '%s'" % sym)
            return True
        self.gate_pending = False
        return False

    # ---------------------------------------------------------- 非组码

    def _process_nocompose(self, keyval, produced, shift, ctrl, alt, super_):
        # 分号：便捷输入
        if produced == ";" and not shift:
            self._begin_quick()
            log("quick input: on")
            return True
        # 无修饰的 z：最近上屏列表（没有上屏记录时仍是普通编码首字母）
        if produced == "z" and not shift and not ctrl and not alt and not super_:
            if self.recent_commits:
                self.z_items = list(reversed(self.recent_commits)) + [VERSION_FULL]
                self.z_pending = True
                self._show_z()
                log("z list: %d item(s)" % len(self.z_items))
                return True
            # 没有历史：直接开始组码
            self.z_pending = False
        # 中文标点接管
        if produced and 0x20 < ord(produced) < 0x7F:
            if self.punc.peek(ord(produced[0])):
                out = self.punc.map(ord(produced[0]))
                self._commit(out, remember=True, learn=True)
                log("punct: '%s'" % out)
                return True
        # 编码首字母开始组码
        if is_ascii_letter(produced):
            ch = produced.lower()
            self.gate_pending = False
            o = self.composer.type_code(ch)
            log("key %c -> code=%s act=%s" % (ch, self.composer.code, o.act))
            if o.act == Outcome.UPDATED:
                self._show_composition()
                return True
            if o.act == Outcome.CANCELLED:
                self._hide_all()
                return True
            return False
        return False


def _is_punct_char(ch: str) -> bool:
    if len(ch) != 1:
        return False
    o = ord(ch)
    if o < 0x21 or o > 0x7E and o < 0x2010:
        # 空白/控制字符不算标点（RememberCommitted 里直接跳过控制字符）
        pass
    if 0x21 <= o <= 0x2F or 0x3A <= o <= 0x40 or 0x5B <= o <= 0x60 or 0x7B <= o <= 0x7E:
        return True
    if o in (0x00B7, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0x2026, 0x3001, 0x3002,
             0x300A, 0x300B, 0x300C, 0x300D, 0x300E, 0x300F, 0x3010, 0x3011, 0x2013):
        return True
    if 0xFF01 <= o <= 0xFF5E:
        return True
    return False


def _is_punct_text(text: str) -> bool:
    return bool(text) and all(_is_punct_char(c) for c in text)


# ---------------------------------------------------------------- Factory / main

class PandaFactory(IBus.Factory):
    def __init__(self, bus):
        self.bus = bus
        super().__init__(connection=bus.get_connection(), object_path=IBus.PATH_FACTORY)
        self.engine_id = 0

    def do_create_engine(self, engine_name):
        path = ENGINE_PATH_FMT % self.engine_id
        self.engine_id += 1
        log("create engine %s path=%s" % (engine_name, path))
        return PandaEngine(self.bus, path)


def main():
    try:
        bus = IBus.Bus()
        if not bus.is_connected():
            log("ibus bus not connected")
            return 1
        _factory = PandaFactory(bus)
        if "--ibus" in sys.argv[1:]:
            ok = bus.request_name(BUS_NAME, 0)
            log("ibus mode: request_name %s -> %s" % (BUS_NAME, ok))
            # 提前触发一次组件注册（ibus-daemon 会读 XML；这里仅作兼容）
        else:
            try:
                component = IBus.Component(name=BUS_NAME, description="PandaWubi",
                                           version=VERSION, license="",
                                           author="", homepage="", textdomain="")
                desc = IBus.EngineDesc(name=ENGINE_NAME, longname="熊猫五笔",
                                       description="熊猫五笔（五笔86）", language="zh_CN",
                                       license="", author="", icon="panda-wubi",
                                       layout="us")
                component.add_engine(desc)
                bus.register_component(component)
                log("registered component (manual mode)")
            except Exception:
                log("register component failed: " + traceback.format_exc())
        loop = GLib.MainLoop()
        try:
            loop.run()
        except KeyboardInterrupt:
            pass
        return 0
    except Exception:
        log("main error: " + traceback.format_exc())
        return 1


if __name__ == "__main__":
    sys.exit(main())
