"""PandaWubi 五笔核心（Linux/IBus 移植版）。

与 Windows 版 `src/engine/wubi_engine.cpp`、`wubi_composer.cpp`、`wubi_english.cpp`
保持同一套规则：
  * 词库：`WBD2` 二进制（dict-rime.bin）或 TSV（qqwubi86.dict.tsv）
  * 1~3 码只出单字（空码时放开词组）；二级/其余汉字只在全码出现
  * 四码排序：一级简码 → 只四码一级汉字 → 词 → 有简码的一级汉字 → 二级汉字 → 其余
  * Z 拼音反查、`;` 便捷输入、标点、数字、日期、简繁、英文补全、用户词/会话学习
"""

from __future__ import annotations

import bisect
import datetime
import os
import struct
import time

K_PINNED_WEIGHT = 0x7FFFFFFF
WUBI_VERSION = "1.1.4"


# ---------------------------------------------------------------- 基础

def is_code_char(c: str) -> bool:
    return "a" <= c <= "z"


def utf8_char_count(s: str) -> int:
    return len(s)


def is_word(s: str) -> bool:
    return len(s) >= 2


class Candidate:
    __slots__ = ("word", "code", "weight", "user")

    def __init__(self, word, code, weight, user=False):
        self.word = word
        self.code = code
        self.weight = weight
        self.user = user

    def is_pinned(self):
        return self.user and self.weight >= K_PINNED_WEIGHT

    def __repr__(self):
        return "Candidate(%r, %r, %d, %s)" % (self.word, self.code, self.weight, self.user)


class Entry:
    __slots__ = ("code", "word", "weight", "user")

    def __init__(self, code, word, weight, user=False):
        self.code = code
        self.word = word
        self.weight = weight
        self.user = user


# ---------------------------------------------------------------- 词典

class Dictionary:
    def __init__(self):
        self.bin_records = None     # [(code, word, weight, user)]
        self.bin_codes = []         # sorted list of code (same order)
        self.blob = b""
        self.entries = []           # TSV 模式全部条目；bin 模式只有用户词
        self.buckets = {}           # code -> [Entry]（TSV 全部；bin 只有用户词）
        self.user = {}              # code|word -> Entry
        self._sorted_entries = None
        self._sorted_dirty = True
        self._char_codes = None
        self._short_code_chars = set()
        self._level1 = None
        self.sort_mode = 0
        self.level1_mode = 2
        self._tier_cache = {}
        self._rank4_cache = {}

    # ---- 载入 ----
    def _reset(self):
        self.bin_records = None
        self.bin_codes = []
        self.blob = b""
        self.entries = []
        self.buckets = {}
        self.user = {}
        self._sorted_entries = None
        self._sorted_dirty = True
        self._char_codes = None
        self._short_code_chars = set()
        self._level1 = None
        self._tier_cache = {}
        self._rank4_cache = {}

    def load(self, path):
        """自动识别 WBD2 二进制或 TSV 词库。返回条目数；失败返回 -1。"""
        self._reset()
        fp = os.fspath(path)
        try:
            f = open(fp, "rb")
        except OSError:
            return -1
        with f:
            head = f.read(24)
            if head[:4] == b"WBD2":
                magic, ver, rc, rsvd, blob_size = struct.unpack("<4sIIIQ", head)
                recs = []
                codes = []
                base = 24
                blob_off = 24 + rc * 24
                for i in range(rc):
                    off = base + i * 24
                    f.seek(off)
                    buf = f.read(24)
                    code_raw, code_len, flags, word_len, weight, word_off, _ = struct.unpack(
                        "<4sBBHqII", buf)
                    code = code_raw[:code_len].decode("ascii", "ignore")
                    recs.append([code, word_off, word_len, weight, bool(flags & 1)])
                    codes.append(code)
                f.seek(blob_off)
                self.blob = f.read(blob_size)
                self.bin_records = []
                for code, word_off, word_len, weight, user in recs:
                    word = self.blob[word_off:word_off + word_len].decode("utf-8", "ignore")
                    self.bin_records.append((code, word, weight, user))
                self.bin_codes = codes
                return len(self.bin_records)

            # TSV
            f.seek(0)
            n = 0
            first = True
            for raw in f:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if not line:
                    continue
                if first:
                    first = False
                    if line.startswith("code\t"):
                        continue
                parts = line.split("\t")
                if len(parts) < 2:
                    continue
                code = parts[0]
                word = parts[1]
                if not code or not word or len(code) > 4:
                    continue
                if not all(is_code_char(c) for c in code):
                    continue
                weight = 0
                user = False
                if len(parts) >= 3:
                    try:
                        weight = int(parts[2] or "0")
                    except ValueError:
                        weight = 0
                if len(parts) >= 4:
                    user = parts[3].startswith("user")
                self.entries.append(Entry(code, word, weight, user))
                self.buckets.setdefault(code, []).append(self.entries[-1])
                n += 1
            self._sorted_dirty = True
            return n

    def load_user_words(self, path):
        """载入用户词表（code\\tword\\tweight）。文件不存在返回 -1。"""
        no_bom_ok = True
        try:
            with open(path, "rb") as f:
                data = f.read().decode("utf-8", "replace")
        except OSError:
            return -1
        n = 0
        for line in data.splitlines():
            line = line.rstrip("\r")
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            code, word = parts[0], parts[1]
            if not code or not word:
                continue
            try:
                w = int(parts[2]) if len(parts) >= 3 and parts[2] else 1
            except ValueError:
                w = 1
            self.add_user_word(code, word, w)
            n += 1
        return n

    # ---- 用户词 ----
    def add_user_word(self, code, word, weight):
        key = code + "|" + word
        e = self.user.get(key)
        if e is not None:
            e.weight = max(weight, self.system_weight_of(code, word))
            e.user = True
            return
        w = max(weight, self.system_weight_of(code, word))
        e = Entry(code, word, w, True)
        self.user[key] = e
        self.entries.append(e)
        self.buckets.setdefault(code, []).append(e)
        self._sorted_dirty = True

    def bump_user_word(self, code, word, delta=1000000):
        key = code + "|" + word
        e = self.user.get(key)
        if e is not None:
            e.weight += delta
            e.user = True
            return
        w = max(delta, self.system_weight_of(code, word))
        e = Entry(code, word, w, True)
        self.user[key] = e
        self.entries.append(e)
        self.buckets.setdefault(code, []).append(e)
        self._sorted_dirty = True

    def save_user_words(self, path):
        """合并磁盘旧条目后原子写回（只增不减）。"""
        merged = {}
        try:
            with open(path, "rb") as f:
                for raw in f:
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if not line or line.startswith("#"):
                        continue
                    parts = line.split("\t")
                    if len(parts) < 2:
                        continue
                    try:
                        w = int(parts[2]) if len(parts) >= 3 and parts[2] else 1
                    except ValueError:
                        w = 1
                    merged[parts[0] + "\t" + parts[1]] = w
        except OSError:
            pass
        for e in self.user.values():
            k = e.code + "\t" + e.word
            if k not in merged or e.weight > merged[k]:
                merged[k] = e.weight
        lines = ["# wubi user dictionary: code <TAB> word <TAB> weight\n"]
        for k in sorted(merged):
            lines.append("%s\t%d\n" % (k, merged[k]))
        data = "".join(lines).encode("utf-8")
        tmp = os.fspath(path) + ".tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, os.fspath(path))
            return True
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return False

    def system_weight_of(self, code, word):
        if self.bin_records is not None:
            lo, hi = self._bin_range(code)
            for i in range(lo, hi):
                c, w, wt, _ = self.bin_records[i]
                if c == code and w == word:
                    return wt
            return 0
        for e in self.buckets.get(code, ()):
            if not e.user and e.code == code and e.word == word:
                return e.weight
        return 0

    # ---- 索引 ----
    def _bin_range(self, prefix):
        if not prefix or len(prefix) > 4 or self.bin_records is None:
            return 0, 0
        codes = self.bin_codes
        lo = bisect.bisect_left(codes, prefix)
        hi = lo
        n = len(codes)
        # 前缀长度有限（最多4），二分上界
        key = prefix
        a, b = lo, n
        while a < b:
            mid = (a + b) // 2
            if codes[mid][:len(key)] <= key:
                a = mid + 1
            else:
                b = mid
        hi = a
        return lo, hi

    def _ensure_sorted(self):
        if self._sorted_dirty or self._sorted_entries is None:
            self._sorted_entries = sorted(self.entries, key=lambda e: e.code)
            self._sorted_dirty = False
        return self._sorted_entries

    def _build_char_codes(self):
        if self._char_codes is not None:
            return
        char_codes = {}
        short = set()
        if self.bin_records is not None:
            for code, word, _w, _u in self.bin_records:
                if not word or not code:
                    continue
                if len(word) != 1:
                    continue
                cur = char_codes.get(word)
                if cur is None or len(cur) < len(code):
                    char_codes[word] = code
                if len(code) < 4:
                    short.add(word)
        else:
            for e in self.entries:
                if e.user:
                    continue
                word, code = e.word, e.code
                if not word or not code or len(word) != 1:
                    continue
                cur = char_codes.get(word)
                if cur is None or len(cur) < len(code):
                    char_codes[word] = code
                if len(code) < 4:
                    short.add(word)
        self._char_codes = char_codes
        self._short_code_chars = short

    def full_code_of_char(self, ch):
        self._build_char_codes()
        return self._char_codes.get(ch, "")

    def _ensure_level1(self):
        if self._level1 is not None:
            return
        s = set()
        if self.bin_records is not None:
            for code, word, _w, user in self.bin_records:
                if len(code) == 1 and not user:
                    s.add(word)
        else:
            for e in self.entries:
                if len(e.code) == 1 and not e.user:
                    s.add(e.word)
        self._level1 = s

    # ---- 分类 ----
    def cand_tier(self, word):
        t = self._tier_cache.get(word)
        if t is not None:
            return t
        if len(word) >= 2:
            t = 2
        elif len(word) == 0:
            t = 3
        else:
            try:
                b = word.encode("gb2312")
            except UnicodeEncodeError:
                b = b""
            if len(b) != 2:
                t = 3
            else:
                hi, lo = b[0], b[1]
                if lo < 0xA1 or lo > 0xFE:
                    t = 3
                elif 0xB0 <= hi <= 0xD7:
                    t = 0
                elif 0xD8 <= hi <= 0xF7:
                    t = 1
                else:
                    t = 3
        self._tier_cache[word] = t
        return t

    def rank4(self, c):
        word = c.word
        r = self._rank4_cache.get(word)
        if r is not None:
            return r
        tier = self.cand_tier(word)
        if tier == 2:
            r = 2
        elif tier == 1:
            r = 4
        elif tier != 0:
            r = 5
        else:
            self._ensure_level1()
            if word in self._level1:
                r = 0
            else:
                self._build_char_codes()
                r = 3 if word in self._short_code_chars else 1
        self._rank4_cache[word] = r
        return r

    def _is_uncommon_hidden(self, c, input_len):
        if input_len >= 4:
            return False
        if len(c.word) != 1:
            return False
        if self.cand_tier(c.word) == 0:
            return False
        self._build_char_codes()
        full = self._char_codes.get(c.word)
        if full is None:
            return False
        return input_len < len(full)

    def _is_level1_noise(self, c, input_len):
        if self.level1_mode == 0:
            return False
        if input_len <= 1:
            return False
        if input_len >= 4:
            return False
        if input_len <= 3 and len(c.code) == input_len:
            return False
        if len(c.word) != 1:
            return False
        self._ensure_level1()
        return c.word in self._level1

    # ---- 排序 ----
    def _better_key(self, c, n):
        k = []
        # 1~3 码：精确匹配（码长 == 输入长度）排最前
        if self.sort_mode != 1 and 1 <= n <= 3:
            k.append(0 if len(c.code) == n else 1)
        if self.sort_mode == 0 and n >= 4:
            k.append(self.rank4(c))
        k.append(0 if c.user else 1)
        if self.sort_mode == 0:
            k.append(len(c.code))
        k.append(-c.weight)
        k.append(len(c.code))
        k.append(c.word)
        return tuple(k)

    def _raw_wins(self, code_len, weight, word, t, input_len):
        if t.user:
            return False
        if self.sort_mode == 0 and code_len != len(t.code):
            return code_len < len(t.code)
        if self.sort_mode == 0 and input_len >= 4:
            return True
        if weight != t.weight:
            return weight > t.weight
        if code_len != len(t.code):
            return code_len < len(t.code)
        return word < t.word

    # ---- 查询 ----
    def lookup(self, input_code, max_candidates):
        if len(input_code) < 4:
            chars_only = self._lookup_impl(input_code, max_candidates, False)
            chars_only = [c for c in chars_only if not self._is_uncommon_hidden(c, len(input_code))]
            if any(len(c.word) == 1 for c in chars_only):
                return chars_only
            allc = self._lookup_impl(input_code, max_candidates, True)
            return [c for c in allc if not self._is_uncommon_hidden(c, len(input_code))]
        return self._lookup_impl(input_code, max_candidates, True)

    def _collect_user_candidates(self, input_code, out, allow_words):
        if not self.user:
            return
        n = len(input_code)
        for key, e in self.user.items():
            code = e.code
            if not code.startswith(input_code):
                continue
            exact = len(code) == n
            if not allow_words and not exact and len(e.word) >= 2:
                continue
            if n < 2 and len(e.word) >= 2:
                continue
            out.append(Candidate(e.word, code, e.weight, True))

    def _lookup_impl(self, input_code, max_candidates, allow_words):
        if max_candidates <= 0:
            max_candidates = 1
        if not input_code:
            return []
        n = len(input_code)

        if self.bin_records is not None:
            lo, hi = self._bin_range(input_code)
            if lo >= hi:
                merged = []
                self._collect_user_candidates(input_code, merged, allow_words)
                return self._rank_and_dedupe(input_code, max_candidates, merged)
            exact = []
            prefix = []
            for i in range(lo, hi):
                code, word, weight, user = self.bin_records[i]
                if not allow_words and len(word) >= 2:
                    continue
                if len(code) == n:
                    exact.append(Candidate(word, code, weight, user))
                else:
                    prefix.append(Candidate(word, code, weight, user))
            if len(prefix) > max_candidates:
                prefix.sort(key=lambda c: self._better_key(c, n))
                prefix = prefix[:max_candidates]
            merged = exact + prefix
            self._collect_user_candidates(input_code, merged, allow_words)
            return self._rank_and_dedupe(input_code, max_candidates, merged)

        # TSV
        entries = self._ensure_sorted()
        exact = []
        for e in self.buckets.get(input_code, ()):
            if not allow_words and not e.user and len(e.word) >= 2:
                continue
            exact.append(Candidate(e.word, e.code, e.weight, e.user))
        i = bisect.bisect_left(entries, input_code, key=lambda e: e.code)
        prefix = []
        L = len(entries)
        while i < L:
            e = entries[i]
            i += 1
            if len(e.code) <= n:
                continue
            if not e.code.startswith(input_code):
                break
            if not allow_words and not e.user and len(e.word) >= 2:
                continue
            prefix.append(Candidate(e.word, e.code, e.weight, e.user))
        if len(prefix) > max_candidates:
            prefix.sort(key=lambda c: self._better_key(c, n))
            prefix = prefix[:max_candidates]
        merged = exact + prefix
        return self._rank_and_dedupe(input_code, max_candidates, merged)

    def _rank_and_dedupe(self, input_code, max_candidates, merged):
        n = len(input_code)
        merged.sort(key=lambda c: self._better_key(c, n))
        out = []
        tail = []
        seen = set()
        for c in merged:
            if len(out) >= max_candidates:
                break
            if c.word in seen:
                continue
            seen.add(c.word)
            if self.level1_mode != 0 and self._is_level1_noise(c, n):
                if self.level1_mode == 1:
                    continue
                tail.append(c)
                continue
            out.append(c)
        if self.level1_mode == 2:
            for c in tail:
                if len(out) >= max_candidates:
                    break
                out.append(c)
        self._ensure_exact_first(input_code, out)
        self._insert_key_repeat(input_code, out, max_candidates)
        return out

    def _ensure_exact_first(self, input_code, out):
        if self.sort_mode != 0:
            return
        if not input_code or len(input_code) > 3 or not out:
            return
        if len(input_code) == 1:
            self._ensure_level1()
            for i, c in enumerate(out):
                if len(c.code) == 1 and c.word in self._level1:
                    if i:
                        out.insert(0, out.pop(i))
                    return
            return
        best = None
        for i, c in enumerate(out):
            if len(c.code) != len(input_code):
                continue
            if best is None or c.weight > out[best].weight:
                best = i
        if best is not None and best != 0:
            out.insert(0, out.pop(best))

    def _insert_key_repeat(self, input_code, out, max_candidates):
        if self.sort_mode != 0 or len(input_code) != 1 or max_candidates == 0:
            return
        quad = input_code * 4
        best = None
        cands = []
        if self.bin_records is not None:
            lo, hi = self._bin_range(quad)
            for i in range(lo, hi):
                c, w, wt, u = self.bin_records[i]
                if len(c) == 4 and c == quad:
                    cands.append(Candidate(w, quad, wt, u))
        else:
            for e in self.buckets.get(quad, ()):
                if e.code == quad:
                    cands.append(Candidate(e.word, e.code, e.weight, e.user))
        for c in cands:
            if len(c.word) >= 2:
                continue
            if best is None:
                best = c
                continue
            if best.user and not c.user:
                best = c
            elif best.user == c.user and c.weight > best.weight:
                best = c
        if best is None:
            return
        if out and out[0].word == best.word:
            return
        out[:] = [c for c in out if c.word != best.word]
        pos = 0 if not out else 1
        out.insert(pos, Candidate(best.word, best.code, best.weight, best.user))
        if len(out) > max_candidates:
            del out[max_candidates:]

    def lookup_exact(self, code):
        hits = []
        if self.bin_records is not None:
            lo, hi = self._bin_range(code)
            for i in range(lo, hi):
                c, w, wt, u = self.bin_records[i]
                if len(c) != len(code):
                    continue
                hits.append(Candidate(w, code, wt, u))
            for e in self.buckets.get(code, ()):
                if e.code == code:
                    hits.append(Candidate(e.word, e.code, e.weight, e.user))
            hits.sort(key=lambda x: (0 if x.user else 1, -x.weight, x.word))
            return hits
        for e in self.buckets.get(code, ()):
            hits.append(Candidate(e.word, e.code, e.weight, e.user))
        hits.sort(key=lambda x: (0 if x.user else 1, -x.weight, x.word))
        return hits

    def has_exact(self, code):
        return code in self.buckets

    def has_prefix(self, prefix):
        if not prefix:
            return False
        if self.bin_records is not None:
            lo, hi = self._bin_range(prefix)
            n = len(prefix)
            for i in range(lo, hi):
                c = self.bin_records[i][0]
                if len(c) >= n and c.startswith(prefix):
                    return True
            return False
        entries = self._ensure_sorted()
        i = bisect.bisect_left(entries, prefix, key=lambda e: e.code)
        if i >= len(entries):
            return False
        c = entries[i].code
        return len(c) >= len(prefix) and c.startswith(prefix)


# ---------------------------------------------------------------- 组码器

class Outcome:
    __slots__ = ("act", "commit", "commit_code", "cand_count")
    PASS = "pass"
    UPDATED = "updated"
    COMMITTED = "committed"
    CANCELLED = "cancelled"
    COMMIT_THEN_CONTINUE = "ctc"

    def __init__(self, act, commit="", commit_code="", cand_count=0):
        self.act = act
        self.commit = commit
        self.commit_code = commit_code
        self.cand_count = cand_count


class Composer:
    def __init__(self, dictionary=None):
        self.dict = dictionary
        self.code = ""
        self.candidates = []
        self.all_candidates = []
        self.page = 0
        self.page_size = 9
        self.special = None

    def set_dictionary(self, d):
        self.dict = d

    def set_special_provider(self, fn):
        self.special = fn

    def set_limit(self, n):
        self.page_size = n if n > 0 else 9

    def reset(self):
        self.code = ""
        self.candidates = []
        self.all_candidates = []
        self.page = 0

    def _slice(self):
        if not self.all_candidates or self.page_size <= 0:
            self.candidates = []
            return
        start = self.page * self.page_size
        self.candidates = self.all_candidates[start:start + self.page_size]

    def refresh(self):
        self.candidates = []
        self.all_candidates = []
        self.page = 0
        if not self.code:
            return Outcome(Outcome.CANCELLED)
        sp = []
        if self.special is not None:
            if self.special(self.code, sp) and sp:
                self.all_candidates = sp
        if not self.all_candidates and self.dict is not None:
            self.all_candidates = self.dict.lookup(self.code, self.page_size * 4)
        self._slice()
        return Outcome(Outcome.UPDATED, cand_count=len(self.candidates))

    def type_code(self, ch):
        if not is_code_char(ch):
            return Outcome(Outcome.PASS)
        if len(self.code) >= 4:
            if not self.candidates:
                return Outcome(Outcome.PASS)
            commit = self.candidates[0].word
            old = self.code
            self.reset()
            self.code = ch
            self.refresh()
            return Outcome(Outcome.COMMIT_THEN_CONTINUE, commit=commit, commit_code=old,
                           cand_count=len(self.candidates))
        self.code += ch
        return self.refresh()

    def _select(self, idx):
        if not self.code or idx < 0 or idx >= len(self.candidates):
            return Outcome(Outcome.PASS)
        commit = self.candidates[idx].word
        code = self.code
        self.reset()
        return Outcome(Outcome.COMMITTED, commit=commit, commit_code=code)

    def select_digit(self, digit):
        return self._select(digit - 1)

    def select_best(self):
        return self._select(0)

    def backspace(self):
        if not self.code:
            return Outcome(Outcome.CANCELLED)
        self.code = self.code[:-1]
        return self.refresh()

    def promote(self, digit):
        idx = digit - 1
        if digit < 1 or not self.code or idx >= len(self.candidates) or self.dict is None:
            return Outcome(Outcome.PASS)
        word = self.candidates[idx].word
        top = 0
        for c in self.all_candidates:
            if c.weight > top:
                top = c.weight
        if top > K_PINNED_WEIGHT - 2:
            top = K_PINNED_WEIGHT - 2
        self.dict.add_user_word(self.code, word, top + 1)
        self.refresh()
        return Outcome(Outcome.UPDATED, cand_count=len(self.candidates))

    def next_page(self):
        if not self.code or not self.all_candidates:
            return Outcome(Outcome.PASS)
        if (self.page + 1) * self.page_size >= len(self.all_candidates):
            return Outcome(Outcome.PASS)
        self.page += 1
        self._slice()
        return Outcome(Outcome.UPDATED, cand_count=len(self.candidates))

    def prev_page(self):
        if not self.code or not self.all_candidates or self.page == 0:
            return Outcome(Outcome.PASS)
        self.page -= 1
        self._slice()
        return Outcome(Outcome.UPDATED, cand_count=len(self.candidates))

    def escape(self):
        was = bool(self.code)
        self.reset()
        return Outcome(Outcome.CANCELLED if was else Outcome.PASS)


# ---------------------------------------------------------------- 数字

_LOWER_DIGITS = "〇一二三四五六七八九"
_UPPER_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_LOWER_UNITS = "十百千"
_UPPER_UNITS = "拾佰仟"
_GROUP_UNITS = ["", "万", "亿", "万亿"]


def _read_four_digits(g, upper):
    digits = _UPPER_DIGITS if upper else _LOWER_DIGITS
    units = _UPPER_UNITS if upper else _LOWER_UNITS
    out = []
    zero_pending = False
    n = len(g)
    for i in range(n):
        d = ord(g[i]) - 48
        pos = n - 1 - i
        if d == 0:
            if out:
                zero_pending = True
            continue
        if zero_pending:
            out.append("零")
            zero_pending = False
        out.append(digits[d])
        if pos > 0:
            out.append(units[pos - 1])
    return "".join(out)


def number_forms(digits_in):
    digits = "".join(ch for ch in digits_in if "0" <= ch <= "9")
    forms = []
    if not digits:
        return forms
    forms.append("".join(_LOWER_DIGITS[ord(ch) - 48] for ch in digits))
    d = digits.lstrip("0")
    if not d:
        forms.append("零")
        forms.append("零")
        return forms
    groups = []
    while d:
        groups.append(d[-4:])
        d = d[:-4]
    out_lo, out_up = [], []
    for gi in range(len(groups) - 1, -1, -1):
        g = groups[gi]
        v = int(g) if g else 0
        if v == 0:
            continue
        if out_lo and v < 1000 and out_lo[-1] != "零":
            out_lo.append("零")
            out_up.append("零")
        part = _read_four_digits(g, False)
        if gi == len(groups) - 1 and 10 <= v <= 19 and part.startswith("一"):
            part = part[1:]
        out_lo.append(part)
        if gi > 0:
            out_lo.append(_GROUP_UNITS[min(gi, 3)])
        part = _read_four_digits(g, True)
        out_up.append(part)
        if gi > 0:
            out_up.append(_GROUP_UNITS[min(gi, 3)])
    forms.append("".join(out_lo))
    forms.append("".join(out_up))
    return forms


def _chinese_small(n):
    if n <= 0:
        return "〇"
    if n < 10:
        return _LOWER_DIGITS[n]
    if n == 10:
        return "十"
    if n < 20:
        return "十" + _LOWER_DIGITS[n - 10]
    return _LOWER_DIGITS[n // 10] + "十" + (_LOWER_DIGITS[n % 10] if n % 10 else "")


def _chinese_year(y):
    return "".join(_LOWER_DIGITS[int(c)] for c in str(y))


def date_time_candidates(kind, now):
    y, mo, dy, hh, mm, ss = now.year, now.month, now.day, now.hour, now.minute, now.second
    wd = (now.weekday() + 1) % 7          # 0 = 周日
    d_short = "%04d.%02d.%02d" % (y, mo, dy)
    d_dash = "%04d-%02d-%02d" % (y, mo, dy)
    d_cn = "%s年%s月%s日" % (_chinese_year(y), _chinese_small(mo), _chinese_small(dy))
    d_long = "%s %02d:%02d:%02d" % (d_short, hh, mm, ss)
    if kind == 0:
        return [d_short, "%d年%d月%d日" % (y, mo, dy), d_dash, d_cn]
    if kind == 1:
        out = ["%02d:%02d:%02d" % (hh, mm, ss), d_long,
               "%d年%d月%d日 %02d:%02d:%02d" % (y, mo, dy, hh, mm, ss)]
        h12 = hh % 12
        if h12 == 0:
            h12 = 12
        ampm = "AM" if hh < 12 else "PM"
        out.append("%s, %s %02d:%02d:%02d" % (d_cn, ampm, h12, mm, ss))
        out.append("%s %02d:%02d:%02d" % (d_long, hh, mm, ss))
        return out
    if kind == 2:
        wk = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"][wd]
        return [wk, d_long + " " + wk, d_cn + " " + wk]
    return []


# ---------------------------------------------------------------- 简繁

class Transliteration:
    def __init__(self):
        self.map = None

    def load(self, path):
        try:
            with open(path, "rb") as f:
                data = f.read(65536 * 2)
        except OSError:
            return False
        if len(data) < 65536 * 2:
            return False
        self.map = struct.unpack("<65536H", data)
        return True

    @property
    def loaded(self):
        return self.map is not None

    def to_traditional(self, s):
        if not self.map:
            return s
        out = []
        for ch in s:
            o = ord(ch)
            if o >= len(self.map):
                out.append(ch)
                continue
            t = self.map[o]
            out.append(chr(t) if t else ch)
        return "".join(out)


# ---------------------------------------------------------------- 标点

# 4 列：英文半角 / 中文半角 / 英文全角 / 中文全角
PM_DEFAULT = {
    ",": ("，", "，"),
    ".": ("。", "。"),
    ";": ("；", "；"),
    ":": ("：", "："),
    "?": ("？", "？"),
    "!": ("！", "！"),
    "(": ("（", "（"),
    ")": ("）", "）"),
    "[": ("【", "【"),
    "]": ("】", "】"),
    "<": ("《", "《"),
    ">": ("》", "》"),
    "-": ("-", "—"),
    "'": ("'", "'"),
    '"': ("“", "”"),
    "@": ("@", "@"),
    "#": ("#", "#"),
    "$": ("￥", "￥"),
    "%": ("%", "%"),
    "^": ("……", "……"),
    "&": ("&", "&"),
    "*": ("*", "*"),
    "+": ("+", "+"),
    "=": ("=", "="),
    "\\": ("、", "、"),
    "|": ("|", "|"),
    "~": ("～", "～"),
    "`": ("`", "`"),
    "_": ("—", "—"),
}


class Punctuation:
    """punc.ini（UTF-16 / UTF-8），与 Windows 版相同的配对翻转规则。

    每行 4 列：英文半角 / 中文半角 / 英文全角 / 中文全角；
    同一 key 若有两行（如引号“第一次/第二次”），中文半角列做配对翻转。
    """

    def __init__(self):
        self.rows = {}
        self.toggle = [0] * 256
        self.last_key = -1

    def build_default(self):
        self.rows = {}
        # 每行 3 列：中文半角 / 英文全角 / 中文全角（英文半角就是键本身）
        rows = {
            '!': ("！", "！", "！"),
            '@': ("@", "＠", "＠"),
            '#': ("#", "＃", "＃"),
            '$': ("￥", "＄", "￥"),
            '%': ("%", "％", "％"),
            '^': ("……", "＾", "……"),
            '&': ("&", "＆", "＆"),
            '*': ("*", "＊", "×"),
            '(': ("（", "（", "（"),
            ')': ("）", "）", "）"),
            '-': ("-", "－", "－"),
            '_': ("——", "＿", "——"),
            '+': ("+", "＋", "＋"),
            '=': ("=", "＝", "＝"),
            '[': ("【", "［", "【"),
            ']': ("】", "］", "】"),
            '{': ("｛", "{", "｛"),
            '}': ("｝", "}", "｝"),
            ',': ("，", "，", "，"),
            '.': ("。", "．", "。"),
            ':': ("：", "：", "："),
            ';': ("；", "；", "；"),
            '"': ("“", "＂", "“"),
            '\'': ("‘", "＇", "‘"),
            '\\': ("、", "＼", "＼"),
            '|': ("|", "｜", "｜"),
            '<': ("《", "＜", "《"),
            '>': ("》", "＞", "》"),
            '?': ("？", "？", "？"),
            '/': ("、", "／", "、"),
            '`': ("·", "｀", "·"),
            '~': ("~", "￣", "～"),
        }
        for k, (c_half, e_full, c_full) in rows.items():
            self.rows[ord(k)] = [[c_half, ""], [e_full, ""], [c_full, ""]]
        # 配对：第一次/第二次
        self.rows[ord('"')][0][1] = "”"
        self.rows[ord('\'')][0][1] = "’"

    def load(self, path):
        self.rows = {}
        self.last_key = -1
        try:
            with open(path, "rb") as f:
                raw = f.read()
        except OSError:
            self.build_default()
            return
        if raw[:2] == b"\xff\xfe":
            text = raw[2:].decode("utf-16-le", "replace")
        elif raw[:2] == b"\xfe\xff":
            text = raw[2:].decode("utf-16-be", "replace")
        else:
            text = raw.decode("utf-8", "replace")
        lines = text.splitlines()
        first_row = True
        seen = set()
        for line in lines:
            if first_row:
                first_row = False
                # 表头（英文半角 中文半角 英文全角 中文全角）
                if "\t" in line or "英文半角" in line:
                    continue
            if len(line) < 3:
                continue
            key = ord(line[0])
            eq = line.find("=", 1)
            if eq < 0:
                continue
            payload = line[eq + 1:]
            groups = []
            i = 0
            for _g in range(3):
                if i >= len(payload):
                    break
                ch = payload[i]
                n = ord(ch) - 48 if "1" <= ch <= "9" else 1
                i += 1
                take = payload[i:i + n]
                i += n
                groups.append("".join(take))
            if not groups:
                continue
            row = self.rows.get(key)
            if row is None:
                row = [["", ""] for _ in range(3)]
                self.rows[key] = row
            head = line[:8]
            if "第一次" in head:
                slot = 0
            elif "第二次" in head:
                slot = 1
            else:
                slot = 0 if key not in seen else 1
            seen.add(key)
            for gi in range(min(3, len(groups))):
                row[gi][slot] = groups[gi]

    def peek(self, key):
        row = self.rows.get(key)
        if not row or not row[0] or not row[0][0]:
            return False
        return bool(row[0][0])

    def map(self, key):
        """返回中文半角（列1）下的输出；无映射返回单个原字符。"""
        row = self.rows.get(key)
        if not row:
            return chr(key) if key < 0x10000 else ""
        col = row[0] if len(row) > 0 else ["", ""]
        if not col or not col[0]:
            return chr(key) if key < 0x10000 else ""
        if len(col) >= 2 and col[1]:
            if self.last_key != key:
                self.toggle[key] = 0
                self.last_key = key
            idx = 1 if self.toggle[key] else 0
            self.toggle[key] ^= 1
            return col[idx]
        return col[0]


# ---------------------------------------------------------------- 英文补全

_COMMON_WORDS = [
    "a", "about", "after", "all", "also", "am", "an", "and", "any", "are", "as", "at",
    "back", "be", "because", "been", "before", "between", "both", "but", "by", "can",
    "come", "could", "day", "do", "down", "each", "even", "first", "for", "from", "get",
    "give", "go", "good", "have", "he", "her", "here", "him", "his", "how", "I", "if",
    "in", "into", "is", "it", "its", "just", "know", "like", "look", "make", "many",
    "me", "more", "most", "my", "new", "no", "not", "now", "of", "on", "one", "only",
    "or", "other", "our", "out", "over", "people", "say", "see", "she", "should", "so",
    "some", "still", "such", "take", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "think", "this", "time", "to", "two", "up", "use", "very",
    "want", "way", "we", "well", "what", "when", "which", "who", "will", "with", "work",
    "would", "year", "you", "your",
    "hello", "world", "thank", "thanks", "please", "sorry", "yes", "ok", "okay",
    "computer", "keyboard", "mouse", "input", "method", "text", "word", "windows",
    "linux", "ubuntu", "panda", "wubi", "github", "email", "phone", "chinese", "english",
    "system", "software", "update", "today", "tomorrow", "yesterday", "morning",
    "afternoon", "evening", "night", "week", "month", "online", "offline", "file",
    "folder", "image", "video", "music", "message", "number", "question", "answer",
]


class EnglishDict:
    def __init__(self):
        self.words = []          # 排序后的（小写）词
        self._keys = []          # 与 words 对齐的小写键（有序）
        self.user_keys = set()   # 学习过的词小写
        self._loaded = False

    def _rebuild_keys(self):
        self._keys = [w.lower() for w in self.words]

    def load(self, path, append=False):
        if not append:
            self.words = []
            self.user_keys = set()
        seen = set(self.words) | set(self.user_keys)
        user_hits = set()
        new = 0
        try:
            with open(path, "rb") as f:
                for idx, raw in enumerate(f):
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if not line or line.startswith("#"):
                        continue
                    w = line.strip()
                    if not (2 <= len(w) <= 40) and len(w) != 1:
                        continue
                    if not all(ch.isalpha() or ch in "'-" for ch in w):
                        continue
                    low = w.lower()
                    if low in seen:
                        if append:
                            user_hits.add(low)
                        continue
                    seen.add(low)
                    self.words.append(w)
                    if append:
                        user_hits.add(low)
                    new += 1
        except OSError:
            pass
        self.words.sort(key=lambda s: s.lower())
        # 同词不同大小写去重：保留全小写
        out = []
        last = None
        for w in self.words:
            low = w.lower()
            if low == last:
                if w == low:
                    out[-1] = w
                continue
            out.append(w)
            last = low
        self.words = out
        if append:
            self.user_keys |= user_hits
        else:
            self.user_keys = set()
        self._rebuild_keys()
        self._loaded = True
        return new

    def has(self, word):
        low = word.lower()
        i = bisect.bisect_left(self._keys, low)
        return i < len(self.words) and self._keys[i] == low

    def add(self, word):
        low = word.lower()
        if self.has(word):
            return
        i = bisect.bisect_left(self._keys, low)
        self.words.insert(i, word)
        self._keys.insert(i, low)

    def learn(self, word):
        if not word or len(word) < 3:
            return False
        low = word.lower()
        new = low not in self.user_keys
        self.user_keys.add(low)
        if not self.has(low):
            self.add(low)
        return new

    def suggest(self, prefix, limit=9):
        if not self._loaded and not self.words:
            for w in sorted(_COMMON_WORDS, key=str.lower):
                self.words.append(w)
            self._rebuild_keys()
            self._loaded = True
        low = prefix.lower()
        words = self.words
        keys = self._keys
        start = bisect.bisect_left(keys, low)
        hits = []
        i = start
        while i < len(words) and len(hits) < 4000:
            if not keys[i].startswith(low):
                break
            hits.append(words[i])
            i += 1
        common_set = {w.lower() for w in _COMMON_WORDS}

        def sort_key(w):
            lw = w.lower()
            return (0 if lw in self.user_keys else 1,
                    0 if lw in common_set else 1,
                    len(w), lw, 0 if w == lw else 1)
        hits.sort(key=sort_key)
        return hits[:limit]


def apply_case(word, typed):
    """按用户键入的大小写模式给补全词套用大小写。"""
    letters = [ch for ch in typed if ch.isalpha()]
    if not letters:
        return word
    all_upper = all(ch.isupper() for ch in letters)
    shout = len(letters) >= 2 and all_upper
    out = []
    ti = 0
    for ch in word:
        if ch.isalpha():
            if ti < len(typed):
                src = typed[ti]
                out.append(ch.upper() if src.isupper() else ch.lower())
            else:
                out.append(ch.upper() if shout else ch.lower())
            ti += 1
        else:
            out.append(ch)
    return "".join(out)


# ---------------------------------------------------------------- 拼音反查表

class PinyinTable:
    """pinyin.tsv：拼音<TAB>字/词<TAB>五笔全码，按拼音升序。"""

    MAX_MATCH = 400

    def __init__(self):
        self.entries = []       # [(py, ch, code)]
        self.pys = []           # 与 entries 对齐，加速二分

    def load(self, path):
        self.entries = []
        try:
            with open(path, "rb") as f:
                first = True
                for raw in f:
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if not line:
                        continue
                    if first:
                        first = False
                        if line.startswith("pinyin\t"):
                            continue
                    parts = line.split("\t")
                    if len(parts) < 3:
                        continue
                    self.entries.append((parts[0], parts[1], parts[2]))
        except OSError:
            pass
        self.entries.sort(key=lambda e: e[0])
        self.pys = [e[0] for e in self.entries]
        return len(self.entries)

    def search(self, typed, limit=MAX_MATCH):
        if not typed or not self.entries:
            return []
        n = len(typed)
        i = bisect.bisect_left(self.pys, typed)
        out = []
        while i < len(self.entries) and len(out) < limit:
            py, ch, code = self.entries[i]
            i += 1
            if len(py) < n:
                continue
            if not py.startswith(typed):
                break
            out.append((ch, code))
        return out


# ---------------------------------------------------------------- 全角/半角

_HALF_MAP = {
    "。": ".", "、": ",", "《": "<", "》": ">", "「": "[", "」": "]",
    "『": "[", "』": "]", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "...",
    "—": "-", "～": "~", "·": ".",
}


def to_half_width(s):
    out = []
    for ch in s:
        o = ord(ch)
        if 0xFF01 <= o <= 0xFF5E:
            out.append(chr(o - 0xFEE0))
        elif ch in _HALF_MAP:
            out.append(_HALF_MAP[ch])
        elif ch == "　":
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def is_code_text(s):
    return bool(s) and all(is_code_char(c) for c in s.lower())


def phrase_code(word, dictionary):
    """与 Windows 版相同的词组取码规则（2~4 字四码；5 字以上前 3 字首码 + 末字首码）。"""
    chars = list(word)
    n = len(chars)
    if n < 2:
        return ""
    codes = [dictionary.full_code_of_char(c) for c in chars]
    if any(not c for c in codes):
        return ""
    if n == 2:
        code = codes[0][:2] + codes[1][:2]
    elif n == 3:
        code = codes[0][:1] + codes[1][:1] + codes[2][:2]
    elif n == 4:
        code = codes[0][:1] + codes[1][:1] + codes[2][:1] + codes[3][:1]
    else:
        code = codes[0][:1] + codes[1][:1] + codes[2][:1] + codes[-1][:1]
    return code if len(code) == 4 else ""
