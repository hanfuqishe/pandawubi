"""PandaWubi Linux 核心规则自检（不依赖 IBus，可本地/远程直接运行）。"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)

from panda_wubi import core  # noqa: E402

DATA = os.environ.get("WUBI_DATA_DIR") or ""
if not DATA or not os.path.isfile(os.path.join(DATA, "dict-rime.bin")):
    for cand in (os.path.normpath(os.path.join(ROOT, "..", "data")),
                 "/usr/share/panda-wubi"):
        if os.path.isfile(os.path.join(cand, "dict-rime.bin")):
            DATA = cand
            break

PASS = 0
FAIL = 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL:", name)


def words(code, n=9):
    return [c.word for c in DICT.lookup(code, n)]


DICT = core.Dictionary()
DICT.sort_mode = 0
DICT.level1_mode = 2
n = DICT.load(os.path.join(DATA, "dict-rime.bin"))
check("dict load", n > 100000)

# 候选顺序/规则
check("a 首选工", words("a")[0] == "工")
check("aaaa 首选工", words("aaaa")[0] == "工")
check("wq 你", words("wq")[0] == "你")
check("wqv 你好", words("wqv")[0] == "你好")
check("xky 出词", "强度" in words("xky"))
check("ghgo 下来", words("ghgo")[0] == "下来")
check("khuj 蹭", words("khuj")[0] == "蹭")
check("t 和", words("t")[0] == "和")
check("tf 行", words("tf")[0] == "行")
check("r 的", words("r")[0] == "的")
check("g 一", words("g")[0] == "一")
check("1~3码不出词", all(len(w) == 1 for w in words("wq")))
check("四码去重", len(set(words("aaaa", 36))) == len(words("aaaa", 36)))
check("不常用字1码隐藏", all(len(w) == 1 for w in words("a")))

# 用户词
DICT.add_user_word("wq", "测试", 1)
check("用户词出现", "测试" in words("wq"))
DICT.add_user_word("aaaa", "测试", core.K_PINNED_WEIGHT)
check("用户词排在常用字后", words("aaaa")[0] == "工" and words("aaaa")[1] == "测试")
DICT.add_user_word("dz", "地址", core.K_PINNED_WEIGHT)
check("用户短语 dz", "地址" in words("dz"))
DICT.user.pop("wq|测试", None)

# 组码器
comp = core.Composer(DICT)
comp.set_limit(9)
o = comp.type_code("w")
o = comp.type_code("q")
o = comp.type_code("v")
check("组码器 wqv", o.cand_count >= 1 and comp.candidates[0].word == "你好")
o = comp.select_best()
check("组码器提交", o.commit == "你好" and comp.code == "")
for ch in "aaaa":
    comp.type_code(ch)
o = comp.type_code("w")
check("四码自动上屏", o.act == core.Outcome.COMMIT_THEN_CONTINUE and o.commit == "工"
      and comp.code == "w")

# 标点
p = core.Punctuation()
p.load(os.path.join(DATA, "punc.ini"))
check("punc 逗号", p.map(ord(",")) == "，")
check("punc 等号", p.map(ord("=")) == "=")
check("punc 引号1", p.map(ord('"')) == "“")
check("punc 引号2", p.map(ord('"')) == "”")
check("punc 引号3", p.map(ord('"')) == "“")
check("punc 单引号1", p.map(ord("'")) == "‘")
check("punc 单引号2", p.map(ord("'")) == "’")
check("punc 分号", p.map(ord(";")) == "；")
check("punc peek", p.peek(ord(";")) and not p.peek(ord("x")))

# 数字
check("数字123", core.number_forms("123")[1] == "一百二十三")
check("数字大写", core.number_forms("123")[2] == "壹佰贰拾叁")
check("数字逐位", core.number_forms("123")[0] == "一二三")

# 简繁
tr = core.Transliteration()
check("简繁表载入", tr.load(os.path.join(DATA, "simp2trad.dat")))
check("简繁 汉字", tr.to_traditional("汉字") == "漢字")

# 拼音反查
py = core.PinyinTable()
np = py.load(os.path.join(DATA, "pinyin.tsv"))
check("拼音表载入", np > 50000)
res = py.search("ni", 400)
check("拼音 ni", any(ch == "你" for ch, _ in res))
res = py.search("nihao", 400)
check("拼音 nihao", any(ch == "你好" for ch, _ in res))

# 英文补全
eng = core.EnglishDict()
eng.load(os.path.join(DATA, "eng_words.txt"))
check("英文表载入", len(eng.words) > 1000)
sug = eng.suggest("hell", 9)
check("英文 hell", "hello" in sug)
check("英文大小写", core.apply_case("hello", "HEL") == "HELLO")

# 全角半角
check("半角", core.to_half_width("，。！ＡＢＣ１２３") == ",.!ABC123")

print("PASS=%d FAIL=%d" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
