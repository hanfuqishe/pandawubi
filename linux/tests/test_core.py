"""PandaWubi Linux 核心规则自检（不依赖 IBus，可本地/远程直接运行）。"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)

from panda_wubi import core  # noqa: E402
from panda_wubi import placement  # noqa: E402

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
# 3 码已经空码（没有可显示的常用单字）：提前显示词组与非常用汉字
check("3码空码提前出非常用字 abk", "藬" in words("abk"))
check("3码空码词组与非常用字同现 wqv", "你好" in words("wqv") and "㑇" in words("wqv"))
check("3码空码词组后跟非常用字 abo", "节煤" in words("abo") and "𦵸" in words("abo"))
check("3码有常用字仍隐藏生僻字 aak", "戒" in words("aak") and "蓳" not in words("aak"))
check("四码鹄可见 tfkg", "鹄" in words("tfkg"))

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

# 候选窗定位（光标跟随）
MON_ONE = [(0, 0, 1920, 1080)]
MON_TWO = [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)]
MON_SHORT = [(0, 0, 800, 200)]

# XIM 客户端（winit/eframe，如 WordCraft）只送 spot 的 x/y，w/h 恒为 0：
# 不能按 y+2 贴住光标顶部，要按「光标顶部 + 估算行高」落在整行下方。
check("caret 高度为0补估算值", placement.normalize_caret((100, 200, 0, 0)) == (100, 200, 0, 20))
check("XIM 光标不压住文字行", placement.place((100, 200, 0, 0), 200, 100, MON_ONE) == (100, 222))
# 真实光标矩形（Firefox/GTK）行为不变：光标底边下方
check("真实光标矩形", placement.place((100, 200, 2, 18), 200, 100, MON_ONE) == (100, 220))
# 自定义估算行高
check("估算行高可配置", placement.place((100, 200, 0, 0), 200, 100, MON_ONE, default_h=32) == (100, 234))
# 下方放不下：翻到光标上方
check("下方放不下翻到上方", placement.place((100, 1000, 2, 18), 200, 100, MON_ONE) == (100, 898))
# 上方也放不下（显示器很矮）：夹回可见区域，不丢到负坐标
check("翻转溢出仍留在屏内", placement.place((100, 30, 2, 18), 200, 200, MON_SHORT) == (100, 4))
# 右边缘夹取
check("右侧夹取", placement.place((1900, 200, 2, 18), 300, 100, MON_ONE) == (1616, 220))
# 多显示器：用光标所在的那一块判断翻转，而不是虚拟屏包围盒
check("多屏下方放不下", placement.place((100, 1000, 2, 18), 200, 100, MON_TWO) == (100, 898))
check("多屏右屏贴边", placement.place((3800, 200, 2, 18), 300, 100, MON_TWO) == (3536, 220))
check("多屏左屏贴边不越界", placement.place((0, 200, 2, 18), 300, 100, MON_TWO) == (4, 220))
# 光标落在显示器缝隙里：选最近的一块
check("缝隙取最近显示器", placement.pick_monitor((1905, 500, 2, 18), MON_TWO) in MON_TWO)
# 无显示器信息时只按光标算，不夹取
check("无显示器信息", placement.place((1900, 200, 2, 18), 300, 100) == (1900, 220))
# 坏输入不炸
check("坏 caret 不炸", placement.place(None, 200, 100, MON_ONE) == (0, 0))
check("坏 caret 规整", placement.normalize_caret(("x", 1, 2, 3)) is None)

# XIM 光标是 X11 物理像素（XWayland 缩放下是逻辑坐标的 scale 倍）：
# w/h 为 0 的 XIM caret 先换算回逻辑坐标，再定位；真实矩形（Firefox/GTK）不动。
check("XIM 物理坐标转逻辑", placement.logical_caret((1977, 1098, 0, 0), 2) == (988, 549, 0, 0))
check("XIM 换算后定位", placement.place(
    placement.logical_caret((1977, 1098, 0, 0), 2), 300, 200, [(0, 0, 2560, 1440)]) == (988, 571))
check("XIM 缩放为1不换算", placement.logical_caret((1977, 1098, 0, 0), 1) == (1977, 1098, 0, 0))
check("真实矩形不换算", placement.logical_caret((100, 200, 2, 18), 2) == (100, 200, 2, 18))
check("logical_caret 坏输入不炸", placement.logical_caret(("x", 1, 2, 3), 2) == ("x", 1, 2, 3))

print("PASS=%d FAIL=%d" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
