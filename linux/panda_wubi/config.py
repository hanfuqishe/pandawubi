"""配置与路径（Linux 版，对应 Windows 的 wubi_config）。"""

from __future__ import annotations

import os
import shutil

APP_NAME = "panda-wubi"
SYS_DATA_DIR = "/usr/share/panda-wubi"
DEFAULT_DICT = "dict-rime.bin"
FALLBACK_DICT = "qqwubi86.dict.tsv"

THEMES = ("panda", "cat", "dog", "crane")


def _home():
    return os.path.expanduser("~")


def config_dir():
    d = os.environ.get("WUBI_CONFIG_DIR") or os.path.join(_home(), ".config", APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def user_dir():
    d = os.environ.get("WUBI_USER_DIR") or os.path.join(_home(), ".local", "share", APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def config_path():
    return os.path.join(config_dir(), "config.ini")


def user_words_path():
    return os.path.join(user_dir(), "user.tsv")


def eng_user_path():
    return os.path.join(user_dir(), "eng_user.txt")


def _candidates():
    out = []
    env = os.environ.get("WUBI_DATA_DIR")
    if env:
        out.append(env)
    out.append(os.path.join(user_dir(), "data"))
    out.append(user_dir())
    out.append(SYS_DATA_DIR)
    # 开发/仓库内运行
    here = os.path.dirname(os.path.abspath(__file__))
    out.append(os.path.normpath(os.path.join(here, "..", "..", "data")))
    out.append(os.path.normpath(os.path.join(here, "..", "data")))
    return out


def find_data_dir():
    for d in _candidates():
        if not d:
            continue
        if os.path.isfile(os.path.join(d, DEFAULT_DICT)) or \
                os.path.isfile(os.path.join(d, FALLBACK_DICT)):
            return d
    return os.environ.get("WUBI_DATA_DIR") or SYS_DATA_DIR


def data_dir():
    return find_data_dir()


def theme_dir():
    env = os.environ.get("WUBI_THEME_DIR")
    if env and os.path.isdir(env):
        return env
    for base in (os.path.join(data_dir(), "themes"), os.path.join(SYS_DATA_DIR, "themes"),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "themes")):
        if os.path.isdir(base) and os.path.isfile(os.path.join(base, "panda_band.png")):
            return base
    return os.path.join(SYS_DATA_DIR, "themes")


def data_file(name):
    return os.path.join(data_dir(), name)


# ---------------------------------------------------------------- 设置

class Settings:
    def __init__(self):
        self.DictFile = DEFAULT_DICT
        self.Level1Mode = 2
        self.TradChinese = 0
        self.SortMode = 0
        self.CandCount = 9
        self.CandVertical = 1
        self.CandFontPt = 14
        self.CandBgColor = 0xF7F9FC
        self.CandBorderColor = 0xA8CDA8
        self.CandTextColor = 0x202028
        self.CandInset = 1
        self.CandFontFace = ""
        self.CaretHeight = 20
        self.Theme = "panda"
        self.HotkeyTrad = "Ctrl+J"
        self.HotkeyEng = "Ctrl+Shift+E"

    def load(self, path=None):
        path = path or config_path()
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
                text = f.read()
        except OSError:
            return self
        section = None
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith(";") or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
                continue
            if section not in (None, "", "config"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            kl = k.lower()
            if kl == "dictfile":
                self.DictFile = v or DEFAULT_DICT
            elif kl == "level1mode":
                self.Level1Mode = _to_int(v, 2)
            elif kl == "tradchinese":
                self.TradChinese = 1 if _to_int(v, 0) else 0
            elif kl == "sortmode":
                self.SortMode = _to_int(v, 0)
            elif kl == "candcount":
                self.CandCount = max(1, min(9, _to_int(v, 9)))
            elif kl == "candvertical":
                self.CandVertical = 1 if _to_int(v, 1) else 0
            elif kl == "candfontpt":
                self.CandFontPt = max(8, min(48, _to_int(v, 14)))
            elif kl == "candbgcolor":
                self.CandBgColor = _to_color(v, 0xF7F9FC)
            elif kl == "candbordercolor":
                self.CandBorderColor = _to_color(v, 0xA8CDA8)
            elif kl == "candtextcolor":
                self.CandTextColor = _to_color(v, 0x202028)
            elif kl == "candinset":
                self.CandInset = 1 if _to_int(v, 1) else 0
            elif kl == "candfontface":
                self.CandFontFace = v
            elif kl == "caretheight":
                self.CaretHeight = max(8, min(64, _to_int(v, 20)))
            elif kl == "theme":
                self.Theme = v.lower() if v.lower() in THEMES else "panda"
            elif kl == "hotkeytrad":
                self.HotkeyTrad = v or "Ctrl+J"
            elif kl == "hotkeyeng":
                self.HotkeyEng = v or "Ctrl+Shift+E"
        return self

    def save(self, path=None):
        path = path or config_path()
        lines = ["[Config]",
                 "DictFile=%s" % self.DictFile,
                 "Level1Mode=%d" % self.Level1Mode,
                 "TradChinese=%d" % self.TradChinese,
                 "SortMode=%d" % self.SortMode,
                 "CandCount=%d" % self.CandCount,
                 "CandVertical=%d" % self.CandVertical,
                 "CandFontPt=%d" % self.CandFontPt,
                 "CandBgColor=#%06X" % (self.CandBgColor & 0xFFFFFF),
                 "CandBorderColor=#%06X" % (self.CandBorderColor & 0xFFFFFF),
                 "CandTextColor=#%06X" % (self.CandTextColor & 0xFFFFFF),
                 "CandInset=%d" % self.CandInset,
                 "CandFontFace=%s" % self.CandFontFace,
                 "CaretHeight=%d" % self.CaretHeight,
                 "Theme=%s" % self.Theme,
                 "HotkeyTrad=%s" % self.HotkeyTrad,
                 "HotkeyEng=%s" % self.HotkeyEng,
                 ""]
        tmp = path + ".tmp"
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            os.replace(tmp, path)
            return True
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return False


def _to_int(v, default):
    try:
        return int(v, 0)
    except (ValueError, TypeError):
        return default


def _to_color(v, default):
    v = v.strip()
    if not v:
        return default
    try:
        if v.startswith("#"):
            return int(v[1:], 16) & 0xFFFFFF
        if v.lower().startswith("0x"):
            return int(v, 16) & 0xFFFFFF
        return int(v) & 0xFFFFFF
    except ValueError:
        return default


def color_to_rgb(c):
    return ((c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF)


# ---------------------------------------------------------------- 快捷键

_MOD_NAMES = ("ctrl", "alt", "shift", "win", "super")


def parse_hotkey(text):
    """'Ctrl+J' -> (frozenset(mods), key_lower)。不合法返回 None。"""
    if not text:
        return None
    parts = [p.strip().lower() for p in text.replace("＋", "+").split("+") if p.strip()]
    if not parts:
        return None
    key = parts[-1]
    mods = set()
    for p in parts[:-1]:
        if p in ("ctrl", "control"):
            mods.add("ctrl")
        elif p in ("alt",):
            mods.add("alt")
        elif p in ("shift",):
            mods.add("shift")
        elif p in ("win", "super", "meta"):
            mods.add("super")
        else:
            return None
    if not key:
        return None
    return frozenset(mods), key


def hotkey_pressed(hotkey, key, mods):
    """key 为字符；mods 为当前按下修饰键集合（ctrl/alt/shift/super）。"""
    parsed = parse_hotkey(hotkey)
    if not parsed:
        return False
    want, hk = parsed
    if key.lower() != hk:
        return False
    return want <= set(mods)


def copy_missing_user_files(src_dir, dst_dir):
    """安装/切换数据目录时补齐缺的文件。"""
    try:
        os.makedirs(dst_dir, exist_ok=True)
    except OSError:
        return
    for name in ("config.ini", "user.tsv", "eng_user.txt"):
        s = os.path.join(src_dir, name)
        d = os.path.join(dst_dir, name)
        if os.path.isfile(s) and not os.path.exists(d):
            try:
                shutil.copyfile(s, d)
            except OSError:
                pass
