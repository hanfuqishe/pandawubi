#include "wubi_engine.h"

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <algorithm>
#include <queue>
#include <unordered_set>
#include <iterator>
#include <cstring>
#include <cstdio>
#include <fstream>
#include <map>

namespace wubi {

static size_t Utf8CharCount(const std::string& s);   // 定义在文件后部：候选过滤/排序都要用

// 编码字符：a..z。z 不是五笔码元，但自定义词组/短语常用拼音缩写（dz=地址、sfz=身份证），
// 所以编码允许 z；系统词库里的码仍然只会是 a..y。
bool IsCodeChar(char c) { return c >= 'a' && c <= 'z'; }

size_t Utf8CharLen(const std::string& s, size_t i) {
    if (i >= s.size()) return 0;
    unsigned char c = static_cast<unsigned char>(s[i]);
    if ((c & 0x80) == 0) return 1;
    if ((c & 0xE0) == 0xC0) return 2;
    if ((c & 0xF0) == 0xE0) return 3;
    if ((c & 0xF8) == 0xF0) return 4;
    return 1;
}

// ---------------------------------------------------------------- 词组取码
void Dictionary::BuildCharCodes() const {
    charCodes_.clear();
    charCodes_.reserve(32768);
    shortCodeChars_.clear();
    // 只收单字（一个 UTF-8 字符），并且保留码最长的那个（= 全码，而非简码）
    auto consider = [this](const std::string& word, const std::string& code) {
        if (word.empty() || code.empty()) return;
        if (Utf8CharLen(word, 0) != word.size()) return;   // 多字词不要
        auto it = charCodes_.find(word);
        if (it == charCodes_.end() || it->second.size() < code.size()) charCodes_[word] = code;
        if (code.size() < 4) shortCodeChars_.insert(word);   // 1~3 码就能打出来的单字
    };
    if (bin_) {
        for (size_t i = 0; i < binCount_; ++i) {
            const BinaryRec& r = bin_[i];
            consider(std::string(binBlob_ + r.wordOff, r.wordLen), std::string(r.code, r.codeLen));
        }
    } else {
        // 用户词（自学习/自造词）不参与"全码"判定：否则学一个四码用户词会把原本三码的字
        // 的全码改判成四码，1~3 码时就被当成不常用的字藏起来了。
        for (const Entry& e : entries_) if (!e.user) consider(e.word, e.code);
    }
    charCodesBuilt_ = true;
}

std::string Dictionary::FullCodeOfChar(const std::string& utf8Char) const {
    std::lock_guard<std::recursive_mutex> g(mu_);
    if (!charCodesBuilt_) BuildCharCodes();
    auto it = charCodes_.find(utf8Char);
    return it == charCodes_.end() ? std::string() : it->second;
}

std::vector<std::string> Utf8Chars(const std::string& s) {
    std::vector<std::string> out;
    size_t i = 0;
    while (i < s.size()) {
        const size_t n = Utf8CharLen(s, i);
        if (n == 0 || i + n > s.size()) break;
        out.push_back(s.substr(i, n));
        i += n;
    }
    return out;
}

std::string PhraseCode(const std::string& utf8Word, const Dictionary& dict) {
    const std::vector<std::string> chars = Utf8Chars(utf8Word);
    if (chars.size() < 2) return std::string();

    std::vector<std::string> codes;
    codes.reserve(chars.size());
    for (const auto& c : chars) {
        std::string fc = dict.FullCodeOfChar(c);
        if (fc.empty()) return std::string();      // 有字查不到全码：交给调用方兜底
        codes.push_back(std::move(fc));
    }

    // 取第 i 个字的第 k 码（码不够长时退到最后一码，避免越界）
    auto at = [&codes](size_t i, size_t k) -> char {
        const std::string& c = codes[i];
        if (c.empty()) return 'x';
        return c[k < c.size() ? k : c.size() - 1];
    };

    const size_t n = codes.size();
    std::string out;
    out.reserve(4);
    if (n == 2) {
        out += at(0, 0); out += at(0, 1); out += at(1, 0); out += at(1, 1);
    } else if (n == 3) {
        out += at(0, 0); out += at(1, 0); out += at(2, 0); out += at(2, 1);
    } else if (n == 4) {
        for (size_t i = 0; i < 4; ++i) out += at(i, 0);
    } else {
        out += at(0, 0); out += at(1, 0); out += at(2, 0); out += at(n - 1, 0);
    }
    return out;
}

// ---------------------------------------------------------------- Dictionary
void Dictionary::IndexOne(Entry&& e) {
    uint32_t idx = static_cast<uint32_t>(entries_.size());
    buckets_[e.code].push_back(idx);
    entries_.push_back(std::move(e));
    InsertSortedIndex(idx);
}

// 新词只插一个下标。sorted_ 唯一的作用是把「同码的候选凑在一块」，
// 同码内部的先后由 BetterCand 决定，所以整表重排毫无意义——而它每学一个词就要付一次
// （147,697 条 std::sort，比较器还在逐字节比字符串，正好卡在上屏后的第一个键上）。
void Dictionary::InsertSortedIndex(uint32_t idx) const {
    if (sortedDirty_ || sorted_.empty()) { sortedDirty_ = true; return; }   // 交给下次 Lookup 整表重建
    auto cmp = [this](uint32_t a, uint32_t b) {
        return entries_[a].code < entries_[b].code;
    };
    sorted_.insert(std::lower_bound(sorted_.begin(), sorted_.end(), idx, cmp), idx);
}

// 载入前清空内存态：否则同一进程里调两次 Load 会把词库翻倍（entries_/buckets_ 都是追加），
// 「改设置后重载词库」这条路也就永远走不通。
void Dictionary::ResetState() {
    entries_.clear();
    buckets_.clear();
    sorted_.clear();
    sortedDirty_ = true;
    charCodes_.clear();
    shortCodeChars_.clear();
    charCodesBuilt_ = false;
    level1_.clear();
    level1Built_ = false;
    userIndex_.clear();
    userSorted_.clear();
    userSortedDirty_ = true;
    stats_ = Stats{};
}

long long Dictionary::Load(const std::wstring& path) {
    std::lock_guard<std::recursive_mutex> g(mu_);
    ResetState();
    std::ifstream in(path, std::ios::binary);
    if (!in) return -1;

    long long n = 0;
    std::string line;
    bool first = true;
    while (std::getline(in, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        if (first) {
            first = false;
            if (line.rfind("code\t", 0) == 0) continue;
        }
        size_t p1 = line.find('\t');
        if (p1 == std::string::npos) continue;
        size_t p2 = line.find('\t', p1 + 1);
        if (p2 == std::string::npos) continue;
        size_t p3 = line.find('\t', p2 + 1);

        Entry e;
        e.code   = line.substr(0, p1);
        e.word   = line.substr(p1 + 1, p2 - p1 - 1);
        e.weight = 0;
        if (p3 != std::string::npos) {
            const std::string w = line.substr(p2 + 1, p3 - p2 - 1);
            if (!w.empty()) e.weight = std::atoll(w.c_str());
            e.user = (line.compare(p3 + 1, 4, "user") == 0);
        }
        if (e.code.empty() || e.word.empty()) continue;
        if (e.code.size() > 4) continue;
        bool ok = true;
        for (char c : e.code) { if (!IsCodeChar(c)) { ok = false; break; } }
        if (!ok) continue;
        IndexOne(std::move(e));
        ++n;
    }
    return n;
}

void Dictionary::AddUserWord(const std::string& code, const std::string& word, int64_t weight) {
    std::lock_guard<std::recursive_mutex> g(mu_);
    const std::string key = code + "|" + word;
    auto it = userIndex_.find(key);
    if (it != userIndex_.end() && it->second < entries_.size()) {
        // 重新加载用户词表时也会走到这里：必须再跟词库权重比一次，
        // 否则第二次加载会把上次合并好的权重覆盖回文件里的旧值（ghgo 焉 1400 万 压过 下来 1.12 亿）。
        entries_[it->second].weight = std::max(weight, SystemWeightOf(code, word));
        entries_[it->second].user = true;
        return;   // 只改了权重：同码之间的先后由 BetterCand 决定，不必重排索引
    }
    const uint32_t idx = (uint32_t)entries_.size();
    Entry e;
    e.code = code;
    e.word = word;
    // 学习值可能比词库还低（旧记录/被清零过）：取较大者，否则会把常用词压到生僻字后面
    e.weight = std::max(weight, SystemWeightOf(code, word));
    e.user = true;
    IndexOne(std::move(e));
    userIndex_[key] = idx;   // 必须登记，否则二进制模式下 CollectUserCandidates 看不到
    userSortedDirty_ = true; // 新词要进用户词前缀索引（下次查询时重建）
}

void Dictionary::BuildSortedIndex() const {
    sorted_.resize(entries_.size());
    for (size_t i = 0; i < sorted_.size(); ++i) sorted_[i] = (uint32_t)i;
    std::sort(sorted_.begin(), sorted_.end(), [this](uint32_t a, uint32_t b) {
        const Entry& x = entries_[a];
        const Entry& y = entries_[b];
        if (x.code != y.code) return x.code < y.code;
        return x.weight > y.weight;
    });
    sortedDirty_ = false;
}

bool Dictionary::HasExact(std::string_view code) const {
    std::lock_guard<std::recursive_mutex> g(mu_);
    return buckets_.find(std::string(code)) != buckets_.end();
}

bool Dictionary::HasPrefix(std::string_view prefix) const {
    std::lock_guard<std::recursive_mutex> g(mu_);
    // 注意：不能用 Lookup() 来判定 —— 它会按"四码才出词"过滤掉词，
    // 于是像 xky（只有 强度 这类词）会误判成"这个码不存在"，
    // 打第 4 码时输入法会把它当空码丢掉重开（用户报告：前 3 码被清空）。
    if (prefix.empty()) return false;
    if (bin_) {
        size_t lo = 0, hi = 0;
        if (!BinRange(prefix, lo, hi)) return false;
        for (size_t i = lo; i < hi; ++i) {
            const BinaryRec& r = bin_[i];
            if (r.codeLen < prefix.size()) continue;
            if (std::string_view(r.code, prefix.size()) == prefix) return true;
        }
        return false;
    }
    if (sortedDirty_) BuildSortedIndex();
    const std::string pfx(prefix);
    auto lower = std::lower_bound(sorted_.begin(), sorted_.end(), pfx,
        [this](uint32_t idx, const std::string& p) { return entries_[idx].code < p; });
    if (lower == sorted_.end()) return false;
    const std::string& code = entries_[*lower].code;
    return code.size() >= pfx.size() && code.compare(0, pfx.size(), pfx) == 0;
}
std::vector<Candidate> Dictionary::LookupExact(std::string_view code) const {
    std::lock_guard<std::recursive_mutex> g(mu_);
    std::vector<Candidate> hits;
    if (bin_) {
        size_t lo = 0, hi = 0;
        if (BinRange(code, lo, hi)) {
            for (size_t i = lo; i < hi; ++i) {
                const BinaryRec& r = bin_[i];
                if (r.codeLen != code.size()) continue;
                hits.push_back(Candidate{ std::string(binBlob_ + r.wordOff, r.wordLen),
                                          std::string(code), r.weight, (r.flags & 1) != 0 });
            }
        }
        // 用户词（学过的词/自造词/自定义短语）不在映射区，必须单独并入：
        // 否则 AddSessionWord 用 LookupExact 判"词库里已有"时看不见用户词，
        // 会话学习会和自定义词重复显示（用户反馈的重复候选项）。
        auto uit = buckets_.find(std::string(code));
        if (uit != buckets_.end()) {
            for (uint32_t i : uit->second) {
                const Entry& e = entries_[i];
                if (e.code != code) continue;
                hits.push_back(Candidate{ e.word, e.code, e.weight, e.user });
            }
        }
        std::sort(hits.begin(), hits.end(), [](const Candidate& a, const Candidate& b) {
            if (a.user != b.user) return a.user;
            if (a.weight != b.weight) return a.weight > b.weight;
            return a.word < b.word;
        });
        stats_.exactHits = hits.size();
        return hits;
    }
    auto it = buckets_.find(std::string(code));
    if (it != buckets_.end()) {
        for (uint32_t i : it->second) {
            const Entry& e = entries_[i];
            hits.push_back(Candidate{ e.word, e.code, e.weight, e.user });
        }
    }
    std::sort(hits.begin(), hits.end(), [](const Candidate& a, const Candidate& b) {
        if (a.user != b.user) return a.user;
        if (a.weight != b.weight) return a.weight > b.weight;
        return a.word < b.word;
    });
    stats_.exactHits = hits.size();
    return hits;
}
namespace {
// 候选优劣：用户词优先 > 码短优先 > 权重大优先
inline bool Better(const Candidate& a, const Candidate& b) {
    if (a.user != b.user) return a.user;
    if (a.code.size() != b.code.size()) return a.code.size() < b.code.size();
    if (a.weight != b.weight) return a.weight > b.weight;
    return a.word < b.word;
}
}

std::vector<Candidate> Dictionary::Lookup(std::string_view input, size_t maxCandidates) const {
    std::lock_guard<std::recursive_mutex> g(mu_);
    // 规则：不足四码不出词；但如果"只出单字"一个候选都没有（例如 xky 只匹配到 强度 这类词），
    // 就放开词再查一次 —— 否则用户看着空列表，其实只剩词可选。
    // 1~3 码时只出不常用的字（二级汉字/其余）是噪声：它们只能在全码时出现，
    // 之前若这一段"空码"，就落下去出词组（用户规则 2）。
    if (input.size() < 4) {
        auto stripUncommon = [this, input](std::vector<Candidate>& v) {
            v.erase(std::remove_if(v.begin(), v.end(), [this, input](const Candidate& c) {
                return IsUncommonHidden(c, input.size());
            }), v.end());
        };
        auto charsOnly = LookupImpl(input, maxCandidates, /*allowWords=*/false);
        stripUncommon(charsOnly);
        // 只有"真的出了单字"才认定这条路径足够；否则放开词再查一遍。
        // 不能用 !empty()：charsOnly 里可能只有一个"码刚好相同"的自造词/短语（例如 dz→地址），
        // 那样系统里同前缀的字就永远不出（xky 那类回归的根）。
        for (const auto& c : charsOnly) {
            if (Utf8CharCount(c.word) == 1) return charsOnly;
        }
        auto all = LookupImpl(input, maxCandidates, /*allowWords=*/true);
        stripUncommon(all);
        // 不常用字只在全码时显示：即使最后只剩它们，也不在 1~3 码时露出来
        // （用户规则 2：空码时宁可显示词组，生僻字留给第四码）。
        return all;
    }
    return LookupImpl(input, maxCandidates, /*allowWords=*/true);
}

std::vector<Candidate> Dictionary::LookupImpl(std::string_view input, size_t maxCandidates, bool allowWords) const {
    if (maxCandidates == 0) maxCandidates = 1;
    std::vector<Candidate> out;
    if (input.empty()) return out;

    // ---------- 二进制（mmap）模式 ----------
    if (bin_) {
        size_t lo = 0, hi = 0;
        if (!BinRange(input, lo, hi)) {
            // 系统词库里没有这个前缀（例如自定义短语用的 dz / sfz，含 z），
            // 但用户词可能在：不能直接返回空，否则自定义短语永远打不出来。
            stats_.exactHits = 0;
            stats_.prefixHits = 0;
            std::vector<Candidate> merged;
            CollectUserCandidates(input, merged, allowWords);
            // 走统一收尾：按词去重（同一个词可能既是自定义短语又是学习来的用户词）
            // 并应用与系统词库相同的排序/简码规则。
            RankAndDedupe(input, maxCandidates, merged, out);
            return out;
        }
        std::vector<Candidate> exact;
        auto worseFirst = [this, &input](const Candidate& a, const Candidate& b) { return BetterCand(a, b, input.size()); }; // top = worst (was inverted)
        std::priority_queue<Candidate, std::vector<Candidate>, decltype(worseFirst)> heap(worseFirst);

        for (size_t i = lo; i < hi; ++i) {
            const BinaryRec& r = bin_[i];
            // 先按"字的个数"过滤，再构造 Candidate：1 码时按字母能扫到上万行，
            // 每行都构造两个 std::string 只为把它丢掉，是 1 码查询 130µs 的主因。
            // 单字判断按 UTF-8 首字节数即可（≤4 字节，不分配）。
            if (!allowWords) {
                const char* pCur = binBlob_ + r.wordOff;
                const char* pEnd = pCur + r.wordLen;
                int chars = 0;
                for (; pCur < pEnd && chars < 2; ++pCur) {
                    if ((*pCur & 0xC0) != 0x80) ++chars;
                }
                if (chars >= 2) continue;   // 不足四码不出词
            }
            if (r.codeLen == input.size()) {
                exact.push_back(Candidate{ std::string(binBlob_ + r.wordOff, r.wordLen),
                                           std::string(r.code, r.codeLen), r.weight, (r.flags & 1) != 0 });
                continue;   // 磁盘顺序已是权重降序
            }
            // 前缀候选要先和堆顶比一次：落选的占绝大多数（1 码时上万行只留 9 个），
            // 用裸字段比完再决定要不要构造 Candidate，省掉两次堆分配。
            if (heap.size() < maxCandidates) {
                heap.push(Candidate{ std::string(binBlob_ + r.wordOff, r.wordLen),
                                     std::string(r.code, r.codeLen), r.weight, (r.flags & 1) != 0 });
            } else if (RawWins(r.codeLen, r.weight, std::string_view(binBlob_ + r.wordOff, r.wordLen), heap.top(), input.size())) {
                heap.pop();
                heap.push(Candidate{ std::string(binBlob_ + r.wordOff, r.wordLen),
                                     std::string(r.code, r.codeLen), r.weight, (r.flags & 1) != 0 });
            }
        }
        stats_.exactHits = exact.size();
        stats_.prefixHits = heap.size();

        std::vector<Candidate> pf;
        while (!heap.empty()) { pf.push_back(heap.top()); heap.pop(); }
        std::vector<Candidate> merged;
        merged.reserve(exact.size() + pf.size() + 8);
        for (auto& c : exact) merged.push_back(std::move(c));
        for (auto& c : pf)    merged.push_back(std::move(c));
        CollectUserCandidates(input, merged, allowWords);   // 用户词不在映射区，必须单独并入
        RankAndDedupe(input, maxCandidates, merged, out);
        return out;
    }

    // ---------- TSV 模式 ----------
    if (sortedDirty_) BuildSortedIndex();
    std::vector<Candidate> exact;
    auto it = buckets_.find(std::string(input));
    if (it != buckets_.end()) {
        for (uint32_t i : it->second) {
            const Entry& e = entries_[i];
            if (!allowWords && !e.user && Utf8CharCount(e.word) >= 2) continue;   // 不足四码不出词（用户词除外）
            exact.push_back(Candidate{ e.word, e.code, e.weight, e.user });
        }
    }
    std::sort(exact.begin(), exact.end(), [this, &input](const Candidate& a, const Candidate& b) { return BetterCand(a, b, input.size()); });

    const std::string pfx(input);
    auto lower = std::lower_bound(sorted_.begin(), sorted_.end(), pfx,
        [this](uint32_t idx, const std::string& p) { return entries_[idx].code < p; });

    auto worseFirst = [this, &input](const Candidate& a, const Candidate& b) { return BetterCand(a, b, input.size()); }; // top = worst (was inverted)
    std::priority_queue<Candidate, std::vector<Candidate>, decltype(worseFirst)> heap(worseFirst);
    size_t scanned = 0;
    for (auto i = lower; i != sorted_.end(); ++i) {
        const Entry& e = entries_[*i];
        if (e.code.size() <= pfx.size()) continue;
        if (e.code.compare(0, pfx.size(), pfx) != 0) break;
        ++scanned;
        // 不足四码不出词 —— 但用户词例外：那是用户自己指定要的（自定义短语、学过的词），
        // bin 路径的 CollectUserCandidates 一直是这样，TSV 路径漏了这条，两条路径才会不一致。
        if (!allowWords && !e.user && Utf8CharCount(e.word) >= 2) continue;
        // 同 bin 路径：先裸字段预筛，落选的不构造 Candidate
        if (heap.size() < maxCandidates) heap.push(Candidate{ e.word, e.code, e.weight, e.user });
        else if (e.user || RawWins(e.code.size(), e.weight, e.word, heap.top(), input.size())) {
            heap.pop();
            heap.push(Candidate{ e.word, e.code, e.weight, e.user });
        }
    }
    stats_.exactHits = exact.size();
    stats_.prefixHits = scanned;

    std::vector<Candidate> pf;
    while (!heap.empty()) { pf.push_back(heap.top()); heap.pop(); }
    std::vector<Candidate> merged;
    merged.reserve(exact.size() + pf.size() + 8);
    for (auto& c : exact) merged.push_back(std::move(c));
    for (auto& c : pf)    merged.push_back(std::move(c));
    RankAndDedupe(input, maxCandidates, merged, out);
    return out;
}

// 候选收尾：排序（BetterCand）→ 按词去重 → 一级简码噪声沉降/隐藏 → 简码字前置 → 单键重复字。
// bin 与 TSV 两条路径原来各写了一份，规则还有出入（bin 全量重排、TSV 精确在前不重排），
// 于是同一个查询换个词库就换了顺序。统一到这里，两套词库的表现才一致。
void Dictionary::RankAndDedupe(std::string_view input, size_t maxCandidates,
                               std::vector<Candidate>& merged, std::vector<Candidate>& out) const {
    std::sort(merged.begin(), merged.end(),
              [this, &input](const Candidate& a, const Candidate& b) {
                  return BetterCand(a, b, input.size());
              });
    std::unordered_set<std::string> seen;
    seen.reserve(merged.size() * 2 + 8);
    std::vector<Candidate> tail;   // level1Mode==2 时这些沉到末尾
    for (auto& c : merged) {
        if (out.size() >= maxCandidates) break;
        if (!seen.insert(c.word).second) continue;
        if (level1Mode_ != 0 && IsLevel1Noise(c, input.size())) {
            if (level1Mode_ == 1) continue;   // 隐藏
            tail.push_back(std::move(c));     // 沉底
            continue;
        }
        out.push_back(std::move(c));
    }
    if (level1Mode_ == 2) {
        for (auto& c : tail) {
            if (out.size() >= maxCandidates) break;
            out.push_back(std::move(c));
        }
    }
    EnsureExactFirst(input, out);
    InsertKeyRepeat(input, out, maxCandidates);
}
// ---------------------------------------------------------------- 二进制格式（mmap）
void Dictionary::UnmapBinary() {
    if (view_) { UnmapViewOfFile(view_); view_ = nullptr; }
    if (hMap_) { CloseHandle((HANDLE)hMap_); hMap_ = nullptr; }
    if (hFile_) { CloseHandle((HANDLE)hFile_); hFile_ = nullptr; }
    bin_ = nullptr; binBlob_ = nullptr; binCount_ = 0; viewSize_ = 0;
}

// 老代码没有析构：映射和一个 4 MB 视图 + 两个内核句柄在对象销毁时直接漏掉。
// （进程级单例侥幸没事，但 wubi-cli / 设置 / 测试里每 new 一个 Dictionary 就漏一份。）
Dictionary::~Dictionary() { UnmapBinary(); }

long long Dictionary::LoadBinary(const std::wstring& path) {
    std::lock_guard<std::recursive_mutex> g(mu_);
    UnmapBinary();
    ResetState();
    // 共享方式带上 WRITE|DELETE：只要还有宿主进程映射着这个文件，
    // 安装器/`wubi-cli pack` 覆盖或删除它就会被共享冲突拒绝（升级时被迫关掉所有应用）。
    HANDLE h = CreateFileW(path.c_str(), GENERIC_READ,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                           OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return -1;
    LARGE_INTEGER sz = {};
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < (LONGLONG)sizeof(BinaryHeader)) {
        CloseHandle(h);
        return -1;
    }
    HANDLE m = CreateFileMappingW(h, nullptr, PAGE_READONLY, 0, 0, nullptr);
    if (!m) { CloseHandle(h); return -1; }
    const uint8_t* v = (const uint8_t*)MapViewOfFile(m, FILE_MAP_READ, 0, 0, 0);
    if (!v) { CloseHandle(m); CloseHandle(h); return -1; }

    const BinaryHeader* hd = (const BinaryHeader*)v;
    // 64 位算术：32 位下 (size_t)recCount * sizeof(BinaryRec) 会回绕，
    // 校验通过后 bin_/binBlob_ 指到映射之外，取候选时立刻越界读。
    const uint64_t need = (uint64_t)sizeof(BinaryHeader)
                        + (uint64_t)hd->recCount * sizeof(BinaryRec)
                        + (uint64_t)hd->blobSize;
    if (memcmp(hd->magic, "WBD2", 4) != 0 || hd->version != 1 || hd->recCount == 0 ||
        need > (uint64_t)sz.QuadPart) {
        UnmapViewOfFile(v); CloseHandle(m); CloseHandle(h);
        return -1;
    }
    hFile_ = (void*)h; hMap_ = (void*)m; view_ = v; viewSize_ = (size_t)sz.QuadPart;
    bin_ = (const BinaryRec*)(v + sizeof(BinaryHeader));
    binBlob_ = (const char*)(v + sizeof(BinaryHeader) + (size_t)hd->recCount * sizeof(BinaryRec));
    binCount_ = hd->recCount;

    // 每条记录的偏移也要校验：损坏或被第三方生成的 .bin（wordOff=0xFFFFFFF0）
    // 会在取候选时对着裸偏移读，直接 AV。147k 次整数比较，不到 1ms。
    for (size_t i = 0; i < binCount_; ++i) {
        const BinaryRec& r = bin_[i];
        if (r.codeLen < 1 || r.codeLen > 4 || r.wordLen == 0 ||
            (uint64_t)r.wordOff + r.wordLen > hd->blobSize) {
            UnmapBinary();
            return -1;
        }
        for (int k = 0; k < 4; ++k) {
            const char c = r.code[k];
            if (c == 0) continue;
            if (!IsCodeChar(c)) { UnmapBinary(); return -1; }
        }
    }
    return (long long)binCount_;
}

bool Dictionary::SaveBinary(const std::wstring& path) {
    std::lock_guard<std::recursive_mutex> g(mu_);
    if (entries_.empty()) return false;

    // 按 code 字典序、权重降序排
    std::vector<uint32_t> idx(entries_.size());
    for (size_t i = 0; i < idx.size(); ++i) idx[i] = (uint32_t)i;
    std::sort(idx.begin(), idx.end(), [this](uint32_t a, uint32_t b) {
        const Entry& x = entries_[a]; const Entry& y = entries_[b];
        int c = memcmp(x.code.c_str(), y.code.c_str(), std::min<size_t>(4, std::min(x.code.size(), y.code.size())));
        if (c != 0) return c < 0;
        if (x.code.size() != y.code.size()) return x.code.size() < y.code.size();
        if (x.weight != y.weight) return x.weight > y.weight;
        return x.word < y.word;
    });

    std::string blob;
    blob.reserve(idx.size() * 8);
    std::vector<BinaryRec> recs(idx.size());
    for (size_t k = 0; k < idx.size(); ++k) {
        const Entry& e = entries_[idx[k]];
        BinaryRec& r = recs[k];
        memset(&r, 0, sizeof(r));
        memcpy(r.code, e.code.data(), std::min<size_t>(4, e.code.size()));
        r.codeLen = (uint8_t)e.code.size();
        r.flags   = e.user ? 1 : 0;
        r.wordLen = (uint16_t)std::min<size_t>(65535, e.word.size());
        r.weight  = e.weight;
        r.wordOff = (uint32_t)blob.size();
        // 只写 wordLen 声称的那一段：以前 wordLen 截到 65535 但布隆里写全量，
        // 读的时候按 wordLen 取，多出来的字节就成了下一个记录前的垃圾。
        blob.append(e.word.data(), r.wordLen);
    }
    BinaryHeader hd = {};
    memcpy(hd.magic, "WBD2", 4);
    hd.version = 1;
    hd.recCount = (uint32_t)recs.size();
    hd.blobSize = (uint64_t)blob.size();

    std::ofstream os(path, std::ios::binary | std::ios::trunc);
    if (!os) return false;
    os.write((const char*)&hd, sizeof(hd));
    os.write((const char*)recs.data(), (std::streamsize)(recs.size() * sizeof(BinaryRec)));
    os.write(blob.data(), (std::streamsize)blob.size());
    return os.good();
}

// 在二进制记录上按前缀定位区间（记录已按 code 字典序排序）
bool Dictionary::BinRange(std::string_view prefix, size_t& lo, size_t& hi) const {
    if (!bin_ || prefix.empty() || prefix.size() > 4) return false;
    char key[4] = { 0, 0, 0, 0 };
    memcpy(key, prefix.data(), prefix.size());
    // lower_bound：第一个 code >= prefix
    size_t l = 0, r = binCount_;
    while (l < r) {
        size_t mid = (l + r) / 2;
        if (memcmp(bin_[mid].code, key, 4) < 0) l = mid + 1; else r = mid;
    }
    lo = l;
    // 上界也用二分：老写法从 lo 一路 memcmp 扫到区间末尾，
    // 打一个 t 就要线性扫 10,327 条，然后主循环再把同一段走一遍。
    size_t a = lo, b = binCount_;
    while (a < b) {
        const size_t mid = a + (b - a) / 2;
        if (memcmp(bin_[mid].code, key, prefix.size()) <= 0) a = mid + 1; else b = mid;
    }
    hi = a;
    return lo < hi;
}
// ---------------------------------------------------------------- 用户词
long long Dictionary::LoadUserWords(const std::wstring& path) {
    std::lock_guard<std::recursive_mutex> g(mu_);
    std::ifstream in(path, std::ios::binary);
    if (!in) return -1;
    long long n = 0;
    std::string line;
    while (std::getline(in, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty() || line[0] == '#') continue;
        size_t p1 = line.find('\t');
        if (p1 == std::string::npos) continue;
        size_t p2 = line.find('\t', p1 + 1);
        std::string code = line.substr(0, p1);
        std::string word = (p2 == std::string::npos) ? line.substr(p1 + 1)
                                                     : line.substr(p1 + 1, p2 - p1 - 1);
        int64_t w = 1;
        if (p2 != std::string::npos) {
            const std::string ws = line.substr(p2 + 1);
            if (!ws.empty()) w = std::atoll(ws.c_str());
        }
        if (code.empty() || word.empty()) continue;
        AddUserWord(code, word, w);
        ++n;
    }
    return n;
}

// 用户词表是**多个进程共写**的文件：输入法在每个宿主进程里各有一份内存词表，
// 以前 SaveUserWords 直接 trunc 整表重写，等于「最后写的那个进程说了算」——
// 浏览器里学的词被微信的下一次保存抹掉。这里做两件事：
//   1) 写之前先把磁盘上别处新学的词并进来（同 code+word 取较大权重），只增不减；
//   2) 先写 <path>.tmp 再 MoveFileEx(REPLACE_EXISTING)，任何时刻读到的都是完整文件，
//      进程被强杀也不会留下半截词表。
namespace {
class NamedFileLock {
public:
    explicit NamedFileLock(const wchar_t* name) {
        h_ = CreateMutexW(nullptr, FALSE, name);
        if (h_) owned_ = (WaitForSingleObject(h_, 3000) == WAIT_OBJECT_0);
    }
    ~NamedFileLock() {
        if (h_) { if (owned_) ReleaseMutex(h_); CloseHandle(h_); }
    }
    NamedFileLock(const NamedFileLock&) = delete;
    NamedFileLock& operator=(const NamedFileLock&) = delete;
private:
    HANDLE h_ = nullptr;
    bool owned_ = false;
};
}  // namespace

bool Dictionary::SaveUserWords(const std::wstring& path) const {
    std::lock_guard<std::recursive_mutex> g(mu_);
    NamedFileLock lock(L"Local\\PandaWubi_UserDict");

    std::map<std::string, int64_t> merged;   // key = code \t word
    {
        std::ifstream in(path, std::ios::binary);
        std::string line;
        while (in && std::getline(in, line)) {
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (line.empty() || line[0] == '#') continue;
            const size_t p1 = line.find('\t');
            if (p1 == std::string::npos) continue;
            const size_t p2 = line.find('\t', p1 + 1);
            std::string code = line.substr(0, p1);
            std::string word = (p2 == std::string::npos) ? line.substr(p1 + 1)
                                                         : line.substr(p1 + 1, p2 - p1 - 1);
            if (code.empty() || word.empty()) continue;
            int64_t w = 1;
            if (p2 != std::string::npos) {
                const std::string ws = line.substr(p2 + 1);
                if (!ws.empty()) w = std::atoll(ws.c_str());
            }
            merged[code + '\t' + word] = w;
        }
    }
    for (const auto& kv : userIndex_) {
        if (kv.second >= entries_.size()) continue;
        const Entry& e = entries_[kv.second];
        int64_t& w = merged[e.code + '\t' + e.word];
        if (e.weight > w) w = e.weight;
    }

    std::string out;
    out.reserve(merged.size() * 24 + 64);
    out += "# wubi user dictionary: code <TAB> word <TAB> weight\n";
    for (const auto& kv : merged) {          // std::map 已按 code\tword 排序，输出稳定
        out += kv.first;
        out += '\t';
        out += std::to_string((long long)kv.second);
        out += '\n';
    }

    const std::wstring tmp = path + L".tmp";
    {
        std::ofstream os(tmp, std::ios::binary | std::ios::trunc);
        if (!os) return false;
        os.write(out.data(), (std::streamsize)out.size());
        os.flush();
        if (!os.good()) { os.close(); DeleteFileW(tmp.c_str()); return false; }
    }
    if (!MoveFileExW(tmp.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(tmp.c_str());
        return false;
    }
    return true;
}

// ---------------------------------------------------------------- 数字转中文
static const wchar_t* kLowerDigitsTbl = L"〇一二三四五六七八九";
static const wchar_t* kUpperDigitsTbl = L"零壹贰叁肆伍陆柒捌玖";
static const wchar_t* kLowerUnitsTbl  = L"十百千";
static const wchar_t* kUpperUnitsTbl  = L"拾佰仟";
static const wchar_t* kGroupUnitsTbl[] = { L"", L"万", L"亿", L"万亿" };

// 读一组（最多 4 位，值是 0..9999 的十进制串）
static std::wstring ReadFourDigits(const std::string& g, bool upper) {
    const wchar_t* digits = upper ? kUpperDigitsTbl : kLowerDigitsTbl;
    const wchar_t* units  = upper ? kUpperUnitsTbl  : kLowerUnitsTbl;
    std::wstring out;
    bool zeroPending = false;
    const int n = (int)g.size();
    for (int i = 0; i < n; ++i) {
        const int d = g[(size_t)i] - '0';
        const int pos = n - 1 - i;
        if (d == 0) {
            if (!out.empty()) zeroPending = true;
            continue;
        }
        if (zeroPending) { out += L'零'; zeroPending = false; }
        out += digits[d];
        if (pos > 0) out += units[pos - 1];
    }
    return out;
}

static int GroupValue(const std::string& g) {
    int v = 0;
    for (char c : g) v = v * 10 + (c - '0');
    return v;
}

void NumberForms(const std::string& digitsIn, std::vector<std::wstring>& forms) {
    forms.clear();
    std::string digits;
    for (char c : digitsIn) if (c >= '0' && c <= '9') digits.push_back(c);
    if (digits.empty()) return;

    // [1] 逐位直读（0 用 〇）
    std::wstring perDigit;
    for (char c : digits) perDigit += kLowerDigitsTbl[c - '0'];
    forms.push_back(perDigit);

    const size_t start = digits.find_first_not_of('0');
    const std::string d = (start == std::string::npos) ? std::string("0") : digits.substr(start);
    if (d == "0") {
        forms.push_back(std::wstring(1, L'零'));
        forms.push_back(std::wstring(1, L'零'));
        return;
    }

    auto buildGrouped = [&](bool upper) -> std::wstring {
        std::vector<std::string> groups;            // 低位组在前
        for (int i = (int)d.size(); i > 0; i -= 4) {
            const int b = (i - 4 > 0) ? i - 4 : 0;
            groups.push_back(d.substr((size_t)b, (size_t)(i - b)));
        }
        std::wstring out;
        for (int gi = (int)groups.size() - 1; gi >= 0; --gi) {
            const std::string& g = groups[(size_t)gi];
            const int v = GroupValue(g);
            if (v == 0) continue;                   // 整组为零，跳过
            // 低一组不足千位（或中间有整组零）时要补「零」：一亿零一万零一
            if (!out.empty() && v < 1000 && out.back() != L'零') out += L'零';
            std::wstring part = ReadFourDigits(g, upper);
            // 最高一组是 10-19 时，小写习惯读作「十X」「十万」「十二万」
            if (out.empty() && !upper && v >= 10 && v <= 19 &&
                !part.empty() && part[0] == kLowerDigitsTbl[1]) {
                part.erase(part.begin());
            }
            out += part;
            out += kGroupUnitsTbl[gi < 4 ? gi : 3];
        }
        return out;
    };

    forms.push_back(buildGrouped(false));
    forms.push_back(buildGrouped(true));
}

// ---------------------------------------------------------------- 日期/时间/星期
// kind: 0=date 1=time 2=week；weekday: 0=周日
static const wchar_t* kWeekNames[] = { L"星期日", L"星期一", L"星期二", L"星期三", L"星期四", L"星期五", L"星期六" };

static std::wstring UpperChineseNumber(int v);   // 前置声明（月/日的中文读法）

void DateTimeCandidates(int kind, int year, int month, int day,
                        int hour, int minute, int second, int weekday,
                        std::vector<std::string>& out) {
    out.clear();
    auto u8 = [](const std::wstring& w) -> std::string {
        if (w.empty()) return std::string();
        int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), nullptr, 0, nullptr, nullptr);
        std::string s((size_t)(n > 0 ? n : 0), '\0');
        if (n > 0) WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), &s[0], n, nullptr, nullptr);
        return s;
    };
    wchar_t buf[128];

    // 常用片段
    swprintf_s(buf, L"%04d.%02d.%02d", year, month, day);
    const std::wstring dDot = buf;
    swprintf_s(buf, L"%04d年%d月%d日", year, month, day);
    const std::wstring dCn = buf;
    swprintf_s(buf, L"%04d-%02d-%02d", year, month, day);
    const std::wstring dDash = buf;

    // 二〇二六年十一月十七日
    std::wstring dLong;
    {
        const wchar_t* digits = L"〇一二三四五六七八九";
        int v = year;
        wchar_t ybuf[8] = { 0 };
        swprintf_s(ybuf, L"%04d", v);
        for (int i = 0; i < 4; ++i) dLong += digits[ybuf[i] - '0'];
        dLong += L"年";
        dLong += UpperChineseNumber(month);
        dLong += L"月";
        dLong += UpperChineseNumber(day);
        dLong += L"日";
    }

    swprintf_s(buf, L"%02d:%02d:%02d", hour, minute, second);
    const std::wstring tHms = buf;

    const std::wstring wname = kWeekNames[(weekday >= 0 && weekday <= 6) ? weekday : 0];

    switch (kind) {
    case 0:  // date
        out.push_back(u8(dDot));
        out.push_back(u8(dCn));
        out.push_back(u8(dDash));
        out.push_back(u8(dLong));
        break;

    case 1:  // time（用户指定顺序：HMS / 短横线日期 / 中文日期 / AM-PM / 全中文）
        out.push_back(u8(tHms));
        out.push_back(u8(dDash + L" " + tHms));
        out.push_back(u8(dCn + L" " + tHms));
        {
            // 2026年11月17日, AM 10:51:40
            const wchar_t* ap = (hour < 12) ? L"AM" : L"PM";
            const int h12 = (hour % 12 == 0) ? 12 : (hour % 12);
            swprintf_s(buf, L"%ls, %ls %02d:%02d:%02d", dCn.c_str(), ap, h12, minute, second);
            out.push_back(u8(buf));
        }
        out.push_back(u8(dLong + L" " + tHms));
        break;

    case 2:  // week
        out.push_back(u8(wname));
        out.push_back(u8(dLong + L" " + wname));
        out.push_back(u8(dCn + L" " + wname));
        break;

    default:
        break;
    }
}

// 1..31 的中文读法（十一、二十、二十三…）
static std::wstring UpperChineseNumber(int v) {
    const wchar_t* digits = L"〇一二三四五六七八九";
    if (v <= 0) return L"〇";
    if (v < 10) return std::wstring(1, digits[v]);
    if (v == 10) return L"十";
    if (v < 20) return std::wstring(L"十") + digits[v - 10];
    const int tens = v / 10, ones = v % 10;
    std::wstring s(1, digits[tens]);
    s += L"十";
    if (ones) s += digits[ones];
    return s;
}

// UTF-8 字符数（用于"词组优先"判断）
static size_t Utf8CharCount(const std::string& s) {
    size_t n = 0;
    for (size_t i = 0; i < s.size(); ) {
        const unsigned char c = (unsigned char)s[i];
        i += (c < 0x80) ? 1 : (((c >> 5) == 0x6) ? 2 : (((c >> 4) == 0xE) ? 3 : 4));
        ++n;
    }
    return n;
}

// 单键输入时把"该键重复四次"对应的字放到第 2 位（QQ五笔 的做法：k -> 中 / 口）
void Dictionary::InsertKeyRepeat(std::string_view input, std::vector<Candidate>& out, size_t maxCandidates) const {
    if (sortMode_ != 0) return;
    if (input.size() != 1) return;
    const std::string quad(4, input[0]);

    Candidate best;
    bool found = false;
    auto consider = [&](Candidate&& c) {
        // 单键输入只放单字：像 x 的 xxxx 首选是词「幽幽」，按新规则不该出现在简码里
        if (Utf8CharCount(c.word) >= 2) return;
        if (!found) { best = std::move(c); found = true; return; }
        if (best.user && !c.user) { best = std::move(c); return; }
        if (best.user == c.user && c.weight > best.weight) best = std::move(c);
    };

    if (bin_) {
        size_t lo = 0, hi = 0;
        if (BinRange(quad, lo, hi)) {
            for (size_t i = lo; i < hi; ++i) {
                const BinaryRec& r = bin_[i];
                if (r.codeLen != 4 || std::string_view(r.code, 4) != quad) continue;
                consider(Candidate{ std::string(binBlob_ + r.wordOff, r.wordLen), quad,
                                    r.weight, (r.flags & 1) != 0 });
            }
        }
    } else {
        auto it = buckets_.find(quad);
        if (it != buckets_.end()) {
            for (uint32_t idx : it->second) {
                if (idx >= entries_.size()) continue;
                const Entry& e = entries_[idx];
                if (e.code != quad) continue;
                consider(Candidate{ e.word, e.code, e.weight, e.user });
            }
        }
    }
    if (!found) return;
    if (!out.empty() && out[0].word == best.word) return;   // 与一级简码同一个字，无需重复

    out.erase(std::remove_if(out.begin(), out.end(),
              [&](const Candidate& c) { return c.word == best.word; }), out.end());
    const size_t pos = out.empty() ? 0 : 1;
    out.insert(out.begin() + (std::ptrdiff_t)pos, best);
    if (out.size() > maxCandidates) out.resize(maxCandidates);
}
// 1/2/3 码输入时，把该码的简码字（精确匹配）提到最前。
// 规则来自用户：一级/二级/三级简码不该被词频顶掉；只有四码上屏才考虑词频。
void Dictionary::EnsureExactFirst(std::string_view input, std::vector<Candidate>& out) const {
    // 只在"码短优先"模式下保证；纯词频模式严格按权重
    if (sortMode_ != 0) return;
    if (input.empty() || input.size() > 3 || out.empty()) return;

    // 单码：强制该码的一级简码字（哪怕它被学成了用户词，也要排第一）
    if (input.size() == 1) {
        EnsureLevel1();
        for (size_t i = 0; i < out.size(); ++i) {
            if (out[i].code.size() == 1 && level1_.find(out[i].word) != level1_.end()) {
                if (i != 0) std::rotate(out.begin(), out.begin() + (std::ptrdiff_t)i, out.begin() + (std::ptrdiff_t)i + 1);
                return;
            }
        }
    }

    // 二/三码：取"精确匹配"里权重最高的那个提到首位。
    // 不能用"非用户词"作为条件——用户学过的正字（如 rhf -> 看）反而会被跳过，
    // 导致生僻字（𣥆，权重 0）被顶上来。
    size_t best = out.size();
    for (size_t i = 0; i < out.size(); ++i) {
        if (out[i].code.size() != input.size()) continue;
        if (best == out.size() || out[i].weight > out[best].weight) best = i;
    }
    if (best != out.size() && best != 0) {
        std::rotate(out.begin(), out.begin() + (std::ptrdiff_t)best, out.begin() + (std::ptrdiff_t)best + 1);
    }
}
// 收集"一级简码"字：码长为 1 的那些字（共 25 个）
void Dictionary::EnsureLevel1() const {
    if (level1Built_) return;
    level1Built_ = true;
    if (bin_) {
        for (size_t i = 0; i < binCount_; ++i) {
            if (bin_[i].codeLen == 1) {
                level1_.insert(std::string(binBlob_ + bin_[i].wordOff, bin_[i].wordLen));
            }
        }
    } else {
        for (const auto& e : entries_) {
            // 用户词不能算"一级简码字"：学习出来的 `g -> 来` 这种条目一旦进这个集合，
            // EnsureExactFirst 会把「来」当成一级简码顶到第 1 位（用户报告：打 g 出来是「来」）。
            if (e.code.size() == 1 && !e.user) level1_.insert(e.word);
        }
    }
}

// 是否为"多键输入时的一级简码噪声"（一键就能打出来的单字）
bool Dictionary::IsLevel1Noise(const Candidate& c, size_t inputLen) const {
    if (level1Mode_ == 0 || inputLen <= 1) return false;
    // 四码全码时不再把一级简码字沉底：那时按"一级字 -> 二级字 -> 词 -> 其余"排，
    // 一级汉字就该排最前面（否则像 lgyi 这种，国 会被踢到末尾）。
    if (inputLen >= 4) return false;
    // 精确匹配豁免：输入长度 <= 3 且候选的码正好等于输入时，这条就是"该码的简码"，
    // 必须留在原位（一级/二级/三级简码不该被任何规则顶掉）。
    if (inputLen <= 3 && c.code.size() == inputLen) return false;
    if (Utf8CharCount(c.word) != 1) return false;
    EnsureLevel1();
    return level1_.find(c.word) != level1_.end();
}
// 汉字分级（用 GB2312 编码页判断，不需要外部字表）：
//   0 = 一级汉字（GB2312 常用 3,755）  1 = 二级汉字（次常用 3,008）
//   2 = 词（两个字及以上）             3 = 其余（GBK 扩展字、扩展区生僻字）
static int Gb2312LevelOf(wchar_t c) {
    char b[8] = { 0 };
    const int n = WideCharToMultiByte(936, 0, &c, 1, b, (int)sizeof(b), nullptr, nullptr);
    if (n != 2) return 3;
    const unsigned char hi = (unsigned char)b[0];
    const unsigned char lo = (unsigned char)b[1];
    if (lo < 0xA1 || lo > 0xFE) return 3;
    if (hi >= 0xB0 && hi <= 0xD7) return 0;      // 一级汉字
    if (hi >= 0xD8 && hi <= 0xF7) return 1;      // 二级汉字
    return 3;
}

static int CandTier(const std::string& wordUtf8) {
    const size_t n = Utf8CharCount(wordUtf8);
    if (n >= 2) return 2;                        // 词
    if (n == 0) return 3;
    wchar_t wc[4] = { 0 };
    if (MultiByteToWideChar(CP_UTF8, 0, wordUtf8.c_str(), (int)wordUtf8.size(), wc, 4) != 1) return 3;
    const unsigned u = (unsigned)wc[0];
    if (u > 0xFFFF) return 3;
    // 原来用 unordered_map<string,int> 缓存：排序比较器里每次比较都要哈希 + 分配临时串。
    // 改成按码点直接查表：O(1)、不分配、写回的值是幂等的（多线程并发只是重复算同一个结果）。
    static int8_t tbl[65536];                    // 0 = 未算过；1..4 = tier + 1
    int8_t v = tbl[u];
    if (v == 0) { v = (int8_t)(Gb2312LevelOf(wc[0]) + 1); tbl[u] = v; }
    return (int)v - 1;
}
int Dictionary::TierOf(const std::string& wordUtf8) { return CandTier(wordUtf8); }
// 四码候选的最终次序（用户第二次修订）：非常用字要排在词组后面。
//   一级汉字(常用) -> 词 -> 二级汉字(次常用) -> 其余(生僻)
// 原来的次序是 一级 -> 二级 -> 词 -> 其余，用户打「四码」时看到次常用字挤在词前面，
// 要求把"非常用"整体挪到词之后。
static int CandTierRank(int tier) {
    switch (tier) {
    case 0:  return 0;      // 一级汉字
    case 2:  return 1;      // 词
    case 1:  return 2;      // 二级汉字
    default: return 3;      // 其余
    }
}

// 四码候选的档位（数字越小越前）：
//   0 一级简码   1 只能四码打出的一级汉字   2 词（含用户词/会话词）
//   3 有更短码的一级汉字（如 ghg 就能出的 焉）  4 二级汉字   5 其余
// 用户规则 3：常见单字与词组同时命中时，单字排前面（如 khuj 的 蹭 要在 中间 前）。
// 但用户之前也要求：ghg 已能出的 焉 不抢 ghgo 的 下来 —— 所以"有更短码"的一级汉字仍在词后。
int Dictionary::Rank4(const Candidate& c) const {
    const int tier = CandTier(c.word);
    if (tier == 2) return 2;                    // 词（含用户词、会话词）
    if (tier == 1) return 4;                    // 二级汉字
    if (tier != 0) return 5;                    // 其余（生僻）
    // 一级**简码**（一码就能打出来的 25 个字：工/我/的/一…）仍然排最前：
    // 它们在四码里的同码组中就是最高频的字（aaaa->工、trnt->我），
    // 若跟词一起按权重比，会被用户词表里权重被学习到天花板的词（恭恭敬敬）压下去。
    EnsureLevel1();
    if (level1_.find(c.word) != level1_.end()) return 0;
    if (!charCodesBuilt_) BuildCharCodes();
    if (shortCodeChars_.find(c.word) != shortCodeChars_.end()) return 3;   // 1~3 码已能打出：让位给词
    return 1;   // 只能四码打出的一级汉字：排在词前面
}

// 不常用的字（二级汉字与其余）只在全码（该字最长码）时才显示。
bool Dictionary::IsUncommonHidden(const Candidate& c, size_t inputLen) const {
    if (inputLen >= 4) return false;
    if (Utf8CharCount(c.word) != 1) return false;
    if (CandTier(c.word) == 0) return false;   // 常用字不藏
    if (!charCodesBuilt_) BuildCharCodes();
    auto it = charCodes_.find(c.word);
    if (it == charCodes_.end()) return false;
    return inputLen < it->second.size();   // 还没打到全码
}

// 词库里同一个 code+word 的权重。用户词的初始权重取 max(学习值, 词库值)：
// 学习记录里的旧权重（焉 1400 万）不该把词库权重（下来 1.12 亿）盖掉。
int64_t Dictionary::SystemWeightOf(const std::string& code, const std::string& word) const {
    std::lock_guard<std::recursive_mutex> g(mu_);
    if (bin_) {
        size_t lo = 0, hi = 0;
        if (!BinRange(code, lo, hi)) return 0;
        for (size_t i = lo; i < hi; ++i) {
            const BinaryRec& r = bin_[i];
            if (r.codeLen != code.size()) continue;
            if (word.size() != r.wordLen) continue;
            if (memcmp(binBlob_ + r.wordOff, word.data(), r.wordLen) == 0) return r.weight;
        }
        return 0;
    }
    auto it = buckets_.find(code);
    if (it == buckets_.end()) return 0;
    for (uint32_t i : it->second) {
        const Entry& e = entries_[i];
        if (!e.user && e.code == code && e.word == word) return e.weight;
    }
    return 0;
}

bool Dictionary::BetterCand(const Candidate& a, const Candidate& b, size_t inputLen) const {
    // 简码（码正好等于当前输入）永远排在最前：一级/二级/三级简码是"照码打出来的字"，
    // 不能被学习出来的词顶掉。用户报告：打 t 时 和 消失、打 tf 时 行 消失 —— 因为
    // 学习过的 thgc 版 / tffu 等 / tfqp 选 这些单字词权重虽低，但 user=1 在
    // 下面的判定里压倒一切，9 个格子被占满，精确码的简码字直接被截掉。
    if (sortMode_ != 1 && inputLen >= 1 && inputLen <= 3) {
        const bool ea = a.code.size() == inputLen;
        const bool eb = b.code.size() == inputLen;
        if (ea != eb) return ea;
    }
    // 四码全码时先比分档，再比"是不是用户词"：否则用户词表里学习出来的词
    // （aaaa 恭恭敬敬、ghgo 焉）会把一级简码字/常用字整体压到后面。
    if (sortMode_ == 0 && inputLen >= 4) {
        const int ra4 = Rank4(a);
        const int rb4 = Rank4(b);
        if (ra4 != rb4) return ra4 < rb4;
    }
    if (a.user != b.user) return a.user;              // 用户词永远最优先（同档内）
    if (sortMode_ == 0 && a.code.size() != b.code.size()) return a.code.size() < b.code.size();
    // 同码长时词组优先于单字：实测 QQ五笔 就是这个行为（trnt→特性/选择性/我，aaaa→词组/工）。
    // 仅作用于"码短优先"模式；纯词频模式应严格按权重。
    // 四码全码时的词序（用户的规则）：
    //   一级汉字 -> 词 -> 二级汉字 -> 其余（GBK 扩展字/生僻字），同级内按权重。
    // 不足四码不出词（在 Lookup 里已经过滤），这里保持"码短优先 + 权重"。
    if (a.weight != b.weight) return a.weight > b.weight;
    if (a.code.size() != b.code.size()) return a.code.size() < b.code.size();
    return a.word < b.word;
}

// 预筛：与 BetterCand 同序，但只吃裸字段（零分配）。
// 前缀扫描时上万行只有前 N 个能进候选，先用它比一次，落选者不构造 Candidate。
bool Dictionary::RawWins(size_t codeLen, int64_t weight, std::string_view word,
                         const Candidate& t, size_t inputLen) const {
    if (t.user) return false;                            // 用户词永远最优先
    if (sortMode_ == 0 && codeLen != t.code.size()) return codeLen < t.code.size();
    if (sortMode_ == 0 && inputLen >= 4) return true;    // 四码要按汉字分级排，交给完整比较
    if (weight != t.weight) return weight > t.weight;
    if (codeLen != t.code.size()) return codeLen < t.code.size();
    return word < std::string_view(t.word);
}

void Dictionary::CollectUserCandidates(std::string_view code, std::vector<Candidate>& out, bool allowWords) const {
    if (userIndex_.empty()) return;
    // 用户词上千条时，每次按键都全表扫一遍纯属浪费：按 code 排好序，前缀只需要 lower_bound 之后的一段。
    // 学新词只置脏标记，下一次查询重建一次（一次排序 ≪ 每键扫全表）。
    if (userSortedDirty_) {
        userSorted_.clear();
        userSorted_.reserve(userIndex_.size());
        for (const auto& kv : userIndex_) {
            if (kv.second < entries_.size()) userSorted_.push_back(kv.second);
        }
        std::sort(userSorted_.begin(), userSorted_.end(),
                  [this](uint32_t a, uint32_t b) { return entries_[a].code < entries_[b].code; });
        userSortedDirty_ = false;
    }
    auto it = std::lower_bound(userSorted_.begin(), userSorted_.end(), code,
        [this](uint32_t i, std::string_view c) {
            return std::string_view(entries_[i].code) < c;
        });
    for (; it != userSorted_.end(); ++it) {
        const Entry& e = entries_[*it];
        if (e.code.size() < code.size()) continue;
        if (e.code.compare(0, code.size(), code) != 0) break;
        // 用户词（Ctrl+= 自造词、Ctrl+Shift+= 自定义短语）不受"不足四码不出词"限制：
        // 那是用户自己指定要的，按它自己的码打出来就该直接出。
        // 但"码比输入长"的前缀命中要守规矩：否则打 pg 会先蹦出 写史(pgkq)、定班(pggy) 这些
        // 学出来的四码词，把 写 挤到后面去（用户就是这么发现 写 没排到第 2 的）。
        // 1 码时让位给一级简码：否则"打 a 出 苹果"会顶掉最常用的单字。
        const bool exactCode = (e.code.size() == code.size());
        if (!allowWords && !exactCode && Utf8CharCount(e.word) >= 2) continue;
        if (code.size() < 2 && Utf8CharCount(e.word) >= 2) continue;
        out.push_back(Candidate{ e.word, e.code, e.weight, true });
    }
}

void Dictionary::BumpUserWord(const std::string& code, const std::string& word, int64_t delta) {
    std::lock_guard<std::recursive_mutex> g(mu_);
    const std::string key = code + "|" + word;
    auto it = userIndex_.find(key);
    if (it != userIndex_.end() && it->second < entries_.size()) {
        entries_[it->second].weight += delta;
        entries_[it->second].user = true;
        return;   // 同上：权重变化不需要重排索引
    }
    Entry e;
    e.code = code;
    e.word = word;
    e.weight = std::max(delta, SystemWeightOf(code, word));
    e.user = true;
    uint32_t idx = (uint32_t)entries_.size();
    buckets_[e.code].push_back(idx);
    entries_.push_back(std::move(e));
    userIndex_[key] = idx;
    userSortedDirty_ = true;
    InsertSortedIndex(idx);
}
// ---------------------------------------------------------------- Transliteration
bool Transliteration::Load(const std::wstring& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return false;
    in.seekg(0, std::ios::end);
    std::streamoff sz = in.tellg();
    if (sz < 65536) return false;
    in.seekg(0, std::ios::beg);
    map_.resize(65536);
    in.read(reinterpret_cast<char*>(map_.data()), 65536 * 2);
    if (!in) { map_.clear(); return false; }
    rev_.assign(65536, 0);
    for (size_t i = 0; i < map_.size(); ++i) {
        uint16_t t = map_[i];
        if (t != i && rev_[t] == 0) rev_[t] = (uint16_t)i;
    }
    loaded_ = true;
    return true;
}

// ---------------------------------------------------------------- 上屏字队列清洗
size_t TrimCharsByText(std::vector<std::wstring>& history, const std::wstring& tail) {
    if (history.empty() || tail.empty()) return 0;

    std::vector<std::wstring> kept;
    kept.reserve(history.size());
    size_t dropped = 0;
    size_t pos = tail.size();                     // 只在 tail[0..pos) 里往前找
    for (size_t i = history.size(); i-- > 0;) {
        const wchar_t want = history[i].empty() ? 0 : history[i][0];
        size_t hit = pos;
        while (hit > 0 && tail[hit - 1] != want) --hit;
        if (hit > 0) {                            // 文档里还在：留下，并把搜索位置往前挪
            kept.push_back(history[i]);
            pos = hit - 1;
        } else {
            ++dropped;                            // 文档里找不到了：被删掉
        }
    }
    if (!kept.empty()) std::reverse(kept.begin(), kept.end());  // 从后往前收集的，翻回输入顺序
    history.swap(kept);                                        // 全都对不上时 history 变空，由调用方决定放弃
    return dropped;
}

std::wstring Transliteration::ToTraditional(std::wstring_view s) const {
    std::wstring out;
    out.reserve(s.size());
    for (wchar_t c : s) {
        if (!loaded_ || (size_t)c >= map_.size()) { out.push_back(c); continue; }
        uint16_t t = map_[(size_t)c];
        out.push_back(t ? (wchar_t)t : c);
    }
    return out;
}

// ---------------------------------------------------------------- Punctuation
void Punctuation::BuildDefault() {
    // 内置兜底表（QQ五笔 punc.ini 的常见子集）：
    //   col0 英文半角 = 原字符, col1 中文半角, col2 英文全角, col3 中文全角
    auto add = [this](char k, const wchar_t* half, const wchar_t* full, const wchar_t* half2 = nullptr, const wchar_t* full2 = nullptr) {
        Row r;
        std::wstring base(1, (wchar_t)k);
        r.col[(int)PuncMode::AsciiHalf]   = { base, L"" };
        r.col[(int)PuncMode::ChineseHalf] = { half, half2 ? half2 : L"" };
        r.col[(int)PuncMode::AsciiFull]   = { full ? full : base.c_str(), full2 ? full2 : L"" };
        r.col[(int)PuncMode::ChineseFull] = { half, half2 ? half2 : L"" };
        rows_[(int)k] = r;
    };
    add(',',  L"，", L"，");
    add('.',  L"。", L"．");
    add('?',  L"？", L"？");
    add('!',  L"！", L"！");
    add(':',  L"：", L"：");
    add(';',  L"；", L"；");
    add('(',  L"（", L"（");
    add(')',  L"）", L"）");
    add('[',  L"【", L"［");
    add(']',  L"】", L"］");
    add('{',  L"｛", L"｛");
    add('}',  L"｝", L"｝");
    add('<',  L"《", L"＜");
    add('>',  L"》", L"＞");
    add('@',  L"@",  L"＠");
    add('#',  L"#",  L"＃");
    add('$',  L"￥", L"＄");
    add('%',  L"%",  L"％");
    add('&',  L"&",  L"＆");
    add('*',  L"*",  L"＊");
    add('+',  L"+",  L"＋");
    add('-',  L"-",  L"－", L"—", L"—");
    add('=',  L"=",  L"＝");
    add('/',  L"/",  L"／");
    add('\\', L"、", L"＼");
    add('|',  L"|",  L"｜");
    add('_',  L"——", L"＿");
    add('^',  L"……", L"＾");
    add('~',  L"～", L"～");
    add('`',  L"`",  L"｀");
    add('\'', L"‘", L"’");
    add('"',  L"“", L"＂", L"”", L"＂");
}

bool Punctuation::Load(const std::wstring& path) {
    rows_.clear();
    std::ifstream in(path, std::ios::binary);
    if (!in) { BuildDefault(); return false; }
    std::string raw((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (raw.size() < 4) { BuildDefault(); return false; }

    // punc.ini 实测为 UTF-16LE + BOM；同时兼容 UTF-8(BOM/无) 与 ANSI
    std::wstring text;
    const unsigned char* u = reinterpret_cast<const unsigned char*>(raw.data());
    if (raw.size() >= 2 && u[0] == 0xFF && u[1] == 0xFE) {
        size_t n = (raw.size() - 2) / 2;
        text.resize(n);
        memcpy(&text[0], raw.data() + 2, n * 2);
    } else if (raw.size() >= 2 && u[0] == 0xFE && u[1] == 0xFF) {   // UTF-16BE
        size_t n = (raw.size() - 2) / 2;
        text.resize(n);
        for (size_t i = 0; i < n; ++i) {
            text[i] = (wchar_t)((u[2 + i * 2] << 8) | u[3 + i * 2]);
        }
    } else {
        size_t off = (raw.size() >= 3 && u[0] == 0xEF && u[1] == 0xBB && u[2] == 0xBF) ? 3 : 0;
        const char* s = raw.data() + off;
        int len = (int)(raw.size() - off);
        int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s, len, nullptr, 0);
        UINT cp = CP_UTF8;
        if (n <= 0) { cp = CP_ACP; n = MultiByteToWideChar(CP_ACP, 0, s, len, nullptr, 0); }
        if (n > 0) {
            text.resize((size_t)n);
            MultiByteToWideChar(cp, 0, s, len, &text[0], n);
        }
    }
    if (text.empty()) { BuildDefault(); return false; }

    // 按行切分
    size_t pos = 0;
    bool header = true;
    while (pos <= text.size()) {
        size_t nl = text.find(L'\n', pos);
        std::wstring line = text.substr(pos, (nl == std::wstring::npos ? text.size() : nl) - pos);
        if (!line.empty() && line.back() == L'\r') line.pop_back();
        pos = (nl == std::wstring::npos) ? text.size() + 1 : nl + 1;

        if (header) { header = false; continue; }     // 跳过表头
        if (line.size() < 3) continue;
        const char key = (char)line[0];
        // 分隔符要从第 2 个字符开始找：等号那一行本身长这样 `==1=1＝1＝`，
        // 从 0 开始找会把键名当成分隔符，解析出 "1"（用户报告：打 = 出来 1）。
        size_t eq = line.find(L'=', 1);
        if (eq == std::wstring::npos || eq + 1 >= line.size()) continue;

        // payload: 3 组，每组 = 数字 + 该数量码元（顺序: 中文半角 / 英文全角 / 中文全角）
        const std::wstring payload = line.substr(eq + 1);
        Item cols[3];
        size_t i = 0;
        for (int g = 0; g < 3 && i < payload.size(); ++g) {
            int cnt = (payload[i] >= L'1' && payload[i] <= L'9') ? (payload[i] - L'0') : 1;
            ++i;
            for (int k = 0; k < cnt && i < payload.size(); ++k) cols[g].first.push_back(payload[i++]);
        }

        auto it = rows_.find((int)key);
        if (it == rows_.end()) {
            Row r;
            r.col[(int)PuncMode::AsciiHalf]   = { std::wstring(1, (wchar_t)key), L"" };
            r.col[(int)PuncMode::ChineseHalf] = cols[0];
            r.col[(int)PuncMode::AsciiFull]   = cols[1];
            r.col[(int)PuncMode::ChineseFull] = cols[2];
            rows_[(int)key] = r;
        } else {
            // 同键第二行（引号的“第二次”）：记为配对后半
            Row& r = it->second;
            r.col[(int)PuncMode::ChineseHalf].second = cols[0].first;
            r.col[(int)PuncMode::AsciiFull].second   = cols[1].first;
            r.col[(int)PuncMode::ChineseFull].second = cols[2].first;
        }
    }
    if (rows_.empty()) { BuildDefault(); return false; }
    return true;
}
bool Punctuation::Peek(char asciiKey, PuncMode mode, std::wstring& out) const {
    auto it = rows_.find((int)(unsigned char)asciiKey);
    if (it == rows_.end()) return false;
    const Item& item = it->second.col[(int)mode];
    if (item.first.empty()) return false;
    out = item.first;      // 只报"能映射"，具体形态留给 Map 决定
    return true;
}

bool Punctuation::Map(char asciiKey, PuncMode mode, std::wstring& out) {
    auto it = rows_.find((int)asciiKey);
    if (it == rows_.end()) return false;
    const Item& item = it->second.col[(int)mode];
    if (item.first.empty()) return false;
    if (!item.second.empty()) {
        // 成对引号：第一次 -> first（“），第二次 -> second（”）
        // 只有"连续按同一个键"才算配对；中间按了别的标点就重新开始。
        const int idx = (unsigned char)asciiKey;
        if (lastKey_ != idx) { std::memset(toggle_, 0, sizeof(toggle_)); lastKey_ = idx; }
        out = (toggle_[idx] == 0) ? item.first : item.second;
        toggle_[idx] ^= 1;
    } else {
        out = item.first;
    }
    return true;
}

} // namespace wubi
