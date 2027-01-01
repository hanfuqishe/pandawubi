// wubi_engine.h —— 五笔输入法核心数据层
// 词库: TSV  code <TAB> word <TAB> weight <TAB> source
#pragma once

#include <cstdint>
#include <mutex>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace wubi {

// 人工"强制指定"的用户词用这个权重（user.tsv 里写 2147483647），
// 和词频自学习得到的普通权重区分开：只有这类候选才在候选窗里加小记号。
constexpr int64_t kPinnedWeight = 0x7FFFFFFFLL;

// 候选值对象：从词库取出后即与词库解除耦合（词库可能重排/卸载）
struct Candidate {
    std::string word;
    std::string code;
    int64_t     weight = 0;
    bool        user = false;    // 用户词（自学习或人工）
    // 是否人工锁定：weight 达到 kPinnedWeight 即为人工指定，见下面 kPinnedWeight
    bool IsPinned() const { return user && weight >= kPinnedWeight; }
};

struct Entry {
    std::string code;    // 五笔码, 1..4 个 'a'..'y'
    std::string word;    // UTF-8 词条
    // 必须有默认值：Load 遇到只有 3 列的 TSV 行时不会写 weight/user，
    // 没有默认值就是未初始化内存（UB 会一路传进 BetterCand 的比较）。
    int64_t     weight = 0;  // 词频权重, 越大越靠前
    bool        user   = false;  // 是否用户词
};

// 二进制格式（按 code 排序，可 mmap 共享只读映射）
#pragma pack(push, 1)
struct BinaryRec {
    char     code[4];    // 'a'..'y'，不足 4 补 0
    uint8_t  codeLen;    // 1..4
    uint8_t  flags;      // bit0 = user
    uint16_t wordLen;    // UTF-8 字节数
    int64_t  weight;
    uint32_t wordOff;    // 相对 blob 基址
    uint32_t rsvd;
};
struct BinaryHeader {
    char     magic[4];   // 'W','B','D','2'
    uint32_t version;
    uint32_t recCount;
    uint32_t rsvd;
    uint64_t blobSize;
};
#pragma pack(pop)

class Dictionary {
public:
    Dictionary() = default;
    ~Dictionary();
    Dictionary(const Dictionary&) = delete;
    Dictionary& operator=(const Dictionary&) = delete;

    long long Load(const std::wstring& path);          // TSV
    long long LoadBinary(const std::wstring& path);    // mmap 二进制
    bool      SaveBinary(const std::wstring& path);    // 从已载入的 TSV 导出
    bool      UsingBinary() const { return bin_ != nullptr; }
    void AddUserWord(const std::string& code, const std::string& word, int64_t weight = 0);

    // 按输入码查询候选（完全匹配优先，其次前缀匹配）
    std::vector<Candidate> Lookup(std::string_view input, size_t maxCandidates = 30) const;
    // 仅完全匹配
    std::vector<Candidate> LookupExact(std::string_view code) const;
    bool HasExact(std::string_view code) const;
    // 码前缀是否可能构成更长码（用于判断是否继续吃键）
    bool HasPrefix(std::string_view prefix) const;

    // ---- 用户词（自造词 / 词频自学习）----
    long long LoadUserWords(const std::wstring& path);     // code \t word \t weight
    bool      SaveUserWords(const std::wstring& path) const;
    void      BumpUserWord(const std::string& code, const std::string& word, int64_t delta = 1000000);
    // 候选排序策略：0=码短优先（默认） 1=纯词频优先；用户词始终最优先
    void      SetSortMode(int mode) { std::lock_guard<std::recursive_mutex> g(mu_); sortMode_ = mode; }
    int       SortMode() const { std::lock_guard<std::recursive_mutex> g(mu_); return sortMode_; }
    // 候选分级（0=一级汉字 1=二级汉字 2=词 3=其余）；调试与测试用
    static int TierOf(const std::string& wordUtf8);
    // 输入多键时隐藏一级简码字（它们一键就能打出来，再出现在长码候选里是噪声）
    // 一级简码字在多键输入时的处理：0=不处理 1=隐藏 2=沉到候选末尾（默认）
    void      SetLevel1Mode(int m) { std::lock_guard<std::recursive_mutex> g(mu_); level1Mode_ = m; }
    int       Level1Mode() const { std::lock_guard<std::recursive_mutex> g(mu_); return level1Mode_; }
    size_t    UserWordCount() const { std::lock_guard<std::recursive_mutex> g(mu_); return userIndex_.size(); }

    size_t CodeCount() const { std::lock_guard<std::recursive_mutex> g(mu_); return bin_ ? binCount_ : buckets_.size(); }
    size_t EntryCount() const { std::lock_guard<std::recursive_mutex> g(mu_); return bin_ ? binCount_ : entries_.size(); }

    // 单字的「全码」（最长码），用于给自定义词组取码。
    // 首次调用时扫一遍词库建表（147k 条，几毫秒），之后走哈希。
    std::string FullCodeOfChar(const std::string& utf8Char) const;

private:
    void IndexOne(Entry&& e);
    void BuildSortedIndex() const;
    // 新词只需要插一个下标：整表 147k 条重排太贵（每次学习后的第一键都要付一次）
    void InsertSortedIndex(uint32_t idx) const;
    void BuildCharCodes() const;
    // 同一进程里多个 TSF 实例（多线程/多进程内宿主）会并发读写同一份词库：
    // 查询侧原来直接持有 entries_[i] 与 sorted_ 迭代器，写入侧 push_back 一扩容就悬垂。
    mutable std::recursive_mutex mu_;   // 递归：内部方法之间会互相调用
    mutable std::unordered_map<std::string, std::string> charCodes_;
    mutable bool charCodesBuilt_ = false;
    // 有"更短码"（1~3 码）的单字：四码时这些常见字让位给词组（ghg 已能出 焉，ghgo 先出 下来），
    // 而没有短码的一级汉字（如 蹭/街/猫）四码时排在词前面。
    mutable std::unordered_set<std::string> shortCodeChars_;

    std::vector<Entry> entries_;
    std::unordered_map<std::string, std::vector<uint32_t>> buckets_;  // 完全匹配
    mutable std::vector<uint32_t> sorted_;                             // 按 code 升序的下标
    mutable bool sortedDirty_ = true;
    int sortMode_ = 0;
    int level1Mode_ = 2;
    mutable std::unordered_set<std::string> level1_;
    mutable bool level1Built_ = false;
    // inputLen = 当前输入的码长：1..3（简码）只出单字；4 码（全码）按 一级字/二级字/词/其余 排序
    bool BetterCand(const Candidate& a, const Candidate& b, size_t inputLen = 4) const;
    // 四码时的档位（数字越小越前）：
    //   0 一级简码 · 1 只能四码打出的一级汉字 · 2 词 · 3 有更短码的一级汉字 · 4 二级汉字 · 5 其余
    // 用户规则：常见单字与词组同时命中时单字在前；但「ghg 已能出的 焉」这类字不抢 ghgo 的 下来。
    int Rank4(const Candidate& c) const;
    // 不常用的字（二级汉字/其余）只在全码（最长码）时才显示；1~3 码时隐藏。
    bool IsUncommonHidden(const Candidate& c, size_t inputLen) const;
    // 词库里同一个 code+word 的权重（没有则返回 0）。用户词的初始权重不能低于它：
    // 学习记录里的旧权重（焉 1400 万）不该把词库权重（下来 1.12 亿）盖掉。
    int64_t SystemWeightOf(const std::string& code, const std::string& word) const;
    // 预筛版比较：只用裸字段（码长/权重/词），不构造 Candidate。
    // 前缀扫描时上万行里只有前 N 个能进候选，先用它挡掉落选者。
    bool RawWins(size_t codeLen, int64_t weight, std::string_view word,
                 const Candidate& t, size_t inputLen) const;
    // allowWords=false 时只出单字；Lookup 在"过滤后一个候选都没有"时会放开词再查一次
    std::vector<Candidate> LookupImpl(std::string_view input, size_t maxCandidates, bool allowWords) const;
    void EnsureLevel1() const;
    bool IsLevel1Noise(const Candidate& c, size_t inputLen) const;
    // 1/2/3 码输入时，该码的简码字（精确匹配）必须排第一；
    // 词频/用户词只在四码时参与竞争。
    void EnsureExactFirst(std::string_view input, std::vector<Candidate>& out) const;
    // 单键输入时，第 2 位放"该键重复四次"对应的字（QQ五笔 的行为：k -> 中 / 口(kkkk)）
    void InsertKeyRepeat(std::string_view input, std::vector<Candidate>& out, size_t maxCandidates) const;
    std::unordered_map<std::string, uint32_t> userIndex_;              // "code|word" -> entries_ 下标
    // 用户词按 code 升序的下标。原来每次查询都遍历整个 userIndex_（近 3000 条），
    // 前缀匹配只要 lower_bound 之后的一段。
    mutable std::vector<uint32_t> userSorted_;
    mutable bool userSortedDirty_ = true;
    // bin 与 TSV 两条路径原来各写了一套排序/去重，同一查询在两种词库下顺序不同。
    // 现在两条路径都只负责收集 exact + prefix，统一交给这里收尾。
    void RankAndDedupe(std::string_view input, size_t maxCandidates,
                       std::vector<Candidate>& merged, std::vector<Candidate>& out) const;

    // 二进制模式
    void*        hFile_ = nullptr;
    void*        hMap_  = nullptr;
    const uint8_t* view_ = nullptr;
    size_t       viewSize_ = 0;
    const BinaryRec* bin_ = nullptr;
    const char*  binBlob_ = nullptr;
    size_t       binCount_ = 0;
    void UnmapBinary();
    // 载入前清空上一次的内存态（映射由 UnmapBinary 负责）
    void ResetState();
    // 二进制模式下按码定位区间：返回 [lo, hi)
    bool BinRange(std::string_view prefix, size_t& lo, size_t& hi) const;
    // 二进制模式下用户词不在映射区，需要单独并入候选
    void CollectUserCandidates(std::string_view code, std::vector<Candidate>& out, bool allowWords) const;

public:
    // 命中统计（供 CLI/自检使用）
    struct Stats { size_t exactHits = 0; size_t prefixHits = 0; };
    mutable Stats stats_;
};

// ---------------------------------------------------------------- 简繁转换
// 数据: QQ五笔 simp2trad.dat —— 65,536 个 uint16 的逐码元映射表
class Transliteration {
public:
    bool Load(const std::wstring& path);
    bool Loaded() const { return loaded_; }
    std::wstring ToTraditional(std::wstring_view s) const;
    std::wstring ToSimplified(std::wstring_view s) const { return std::wstring(s); }  // 预留
private:
    std::vector<uint16_t> map_;   // 65536 项；空表表示恒等
    std::vector<uint16_t> rev_;   // 繁 -> 简（由正向表反推第一匹配）
    bool loaded_ = false;
};

// ---------------------------------------------------------------- 标点矩阵
// QQ五笔 punc.ini 语义: 4 列 = 英文半角 / 中文半角 / 英文全角 / 中文全角
// 每项含 count(=1 或 2 个码元) 与输出串；引号类有“第一次/第二次”两套
enum class PuncMode { AsciiHalf = 0, ChineseHalf = 1, AsciiFull = 2, ChineseFull = 3 };

// 数字之后的下一个逗号/句号输出半角（单次）。
// 该"待定"状态下按 Esc 取消它，并且 Esc 本身应被拦截、不发给应用。
struct DigitPunctGate {
    bool pending = false;

    // 每次按键后调用：数字 -> 进入待定；其它非逗号/句号键 -> 退出待定
    void NoteKey(bool isDigit, bool isPunctKey) {
        if (isDigit) pending = true;
        else if (!isPunctKey) pending = false;
    }
    // 待定时消费掉：返回 true 表示本次逗号/句号应输出半角
    bool TakeHalfWidth() {
        if (!pending) return false;
        pending = false;
        return true;
    }
    // 待定时消费掉：返回 true 表示本次 Esc 应被拦截
    bool TakeEsc() {
        if (!pending) return false;
        pending = false;
        return true;
    }
};
// 阿拉伯数字 -> 三种中文形式
//   [0] 逐位直读：123 -> 一二三
//   [1] 带进位读：123 -> 一百二十三
//   [2] 大写财务：123 -> 壹佰贰拾叁
void NumberForms(const std::string& digits, std::vector<std::wstring>& forms);

// 日期/时间/星期的候选（kind: 0=date 1=time 2=week；weekday: 0=周日）
void DateTimeCandidates(int kind, int year, int month, int day,
                        int hour, int minute, int second, int weekday,
                        std::vector<std::string>& out);

class Punctuation {
public:
    // 从 punc.ini 载入；失败时使用内置表
    bool Load(const std::wstring& path);
    // 返回 true 表示该键被标点表接管
    bool Map(char asciiKey, PuncMode mode, std::wstring& out);
    // 只查询「这个键有没有映射」，绝不推进配对状态 —— WantsKey 探测用。
    // 用 Map 来探测会把 toggle 提前翻一次，真正的输出就永远落在第二形态（右引号）。
    bool Peek(char asciiKey, PuncMode mode, std::wstring& out) const;
    // 清空"引号配对"状态（换应用/换文档时调）
    void ResetToggle() { std::memset(toggle_, 0, sizeof(toggle_)); lastKey_ = -1; }
private:
    struct Item { std::wstring first; std::wstring second; };  // 无二段时 second 为空
    struct Row { Item col[4]; };
    std::unordered_map<int, Row> rows_;
    // 配对状态必须按"键"记：原来只有一个全局 toggle_，按过 " 之后再按 ' 会出 ’（右单引号），
    // 而且状态永不归零，表现为"引号永远出同一个方向"。
    int toggle_[128] = { 0 };
    int lastKey_ = -1;
    void BuildDefault();
};

// 工具
bool IsCodeChar(char c);
size_t Utf8CharLen(const std::string& s, size_t i);

// 按 UTF-8 拆成单字
std::vector<std::string> Utf8Chars(const std::string& s);

// 用"文档里光标前实际还留着的文本"清洗最近上屏的字队列（每个元素是一个字）：
// 从后往前做子序列匹配——对得上的留下，对不上的就是已经被用户删掉的，丢弃。
// 返回被丢弃的字数；调用方在 kept 为空（一个字都对不上，多半是换了文档）时应放弃清洗。
size_t TrimCharsByText(std::vector<std::wstring>& history, const std::wstring& tail);

// 自定义词组取码（五笔标准规则，用每个字的全码）：
//   2 字词：各取前两码                    你好 -> wq vb
//   3 字词：前两字各首码 + 第三字前两码    计算机 -> y t sm
//   4 字词：各取首码                      中华人民共和国(多字) 见下
//   5 字以上：前三字首码 + 末字首码        中华人民共和国 -> k w w l
// 任一字查不到全码、或不足 2 字时返回空串。
std::string PhraseCode(const std::string& utf8Word, const Dictionary& dict);

} // namespace wubi
