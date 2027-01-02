# QQ五笔替代输入法 —— 设计与进度

目标：在 Windows 11 上提供一个稳定、行为接近 QQ五笔 2.4 的五笔输入法，且不复制它的架构缺陷
（进程内巨型引擎 + IMM32 + 全局钩子跟踪光标）。

## 一、数据层（已完成并验证）

### 1. 词库来源

| 资产 | 来源 | 条目 |
|---|---|---|
| 系统词表（词 + 3 个未完全定性的字段） | **REA 提取 QQ五笔 `wubi.dict`（SBWQ）** | 94,938 |
| 用户自造词（词 + 五笔码） | **REA 提取 QQ五笔 `WBUser3.dict`（2UWQ）** | 19,080 |
| 字→全码 | 本机 Rime 小狼毫 `wubi86.dict.yaml` | 27,515 字 |
| 词频权重 | 同上（Google 词频 / 极爽6 表） | 136,235 条 |

### 2. 正确性闭环（关键验证）

用五笔86标准规则重算 QQ 用户词库里的 18,681 条 `码↔词`：

```
完全一致      16,519 (88.4%)
简码前缀一致   2,158 (11.6%)
不一致             2 (0.0%)
缺字               2 (0.0%)
--------------------------------
合计正确率            99.98%
```

两条例外（已确认合理，非实现错误）：
- `跟踪` QQ 存 `kvkp`，标准规则为 `khkh`（QQ 特有变体）
- `齡` QQ 存 `hwwc`，标准为 `hbwc`（繁体字形差异）

**结论**：码生成规则与 QQ五笔 一致到 99.98%，可以放心用"公开字表 + 规则"为 QQ 的 9.4 万词补全码。

### 3. 已产出文件

| 文件 | 内容 |
|---|---|
| `data/wubi_words.tsv` | QQ 系统词 94,938 条（offset/word/A/B/C） |
| `data/qqwubi_user_words.tsv` | QQ 用户词 19,080 条（code/word/...） |
| `data/char_fullcodes.tsv` | 27,515 字 → 全码 |
| `data/qqwubi86.dict.tsv` | **最终词库 147,697 条**（code/word/weight/source） |

词库码长分布：1 码 25（一级简码 a–y）· 2 码 616 · 3 码 7,014 · 4 码 140,042。
其中 Rime 136,235 条 + QQ 独有词补全码 11,462 条。

### 4. QQ 二进制格式（REA 结论摘要）

`wubi.dict`（SBWQ）、`code.dict`（CBWQ）、`cache.dict`（ACBW）、`engcore.dat`（NEPQ）、
用户库（2UWQ）、单元格库（CYPQ/E2CQ）、`.qpyd`（魔数 `0x7D1EA609`）——详见分析报告。

`wubi.dict`：
```
u32 magic 'SBWQ' | u32 version | u32 totalSize(须等于文件大小) | u32 count(94939)
+0x10 : 索引区
0xFE68..EOF : 记录区, 记录 = wchar word[] + L'\0' + u32 A + u32 B + u32 C
```
`WBUser3.dict`：
```
u16 '2U' | u16 recLen | u8 flags | 15 字节固定区 | char code[4] | u8 wordLen | wchar word[wordLen]
```
未定性字段：`A`（1..406900，疑似码 id/桶 id）、`B`（疑似哈希或打包值）、
`C`（仅 14 种取值，疑似 类型<<8|属性）。**这些只影响 QQ 原始排序，不影响能否输入。**

## 二、引擎层（已完成，可编译运行）

```
src/engine/wubi_engine.h/.cpp   Dictionary: TSV 载入 / code->entries 桶 / 前缀查询 / 排序
src/cli/wubi-cli.cpp            验证用 harness
build.bat                       vcvars64 + cl 构建
```

排序策略：完全匹配 > 用户词 > 码短 > 权重降序。

已知待优化：`Lookup` 的前缀匹配目前遍历全部桶（~105k），单次约数毫秒；上生产前改为 **trie**
（按码逐字下降，候选直接落在子树上）。

## 二·五、引擎层第二轮（已验证）

| 能力 | 实现 | 验证 |
|---|---|---|
| 前缀查询性能 | 按码字典序排序索引 + `lower_bound` 定位前缀区间 + 堆选 Top-K（不再收集上万候选再全排序） | `bench` 20000 次 **59 µs/次**（原 589 µs，提速 10×） |
| 简繁转换 | 读 `simp2trad.dat`（65,536 项 uint16 映射），逐码元转换 | `汉语汉字简化龙` → `漢語漢字簡化龍` |
| 标点矩阵 | 解析 `punc.ini`（**UTF-16LE+BOM**，4 列 = 英半/中半/英全/中全，含引号“第一次/第二次”配对） | `,`→`，` `^`→`……` `"`→`“ ” “` |
| 用户词自学习 | `BumpUserWord` 提权 + `SaveUserWords`/`LoadUserWords` 持久化 TSV | 提频 `您好` 后置顶且重载保持，`userdemo` PASS |

编码坑（实测）：
- `punc.ini` 是 **UTF-16LE 带 BOM**，不是 UTF-8 也不是 GBK
- `.ps1` 必须带 BOM，否则 PowerShell 5.1 按 ANSI 解析中文注释直接语法错
- `cl` 需先过 `vcvars64.bat`（PATH 里有 cl 但 INCLUDE/LIB 未设置）

## 二·六、第三轮（双架构 / 配置迁移 / 状态机抽离）

| 能力 | 说明 | 验证 |
|---|---|---|
| 32 位构建 | `build-x86.bat`（vcvars32），产出 `dist\panda_tsf32.dll` | PE machine=0x014C，4 个 COM 导出齐全 |
| 双架构注册 | `register.cmd` 同时 `regsvr32` 与 `SysWOW64\regsvr32` | 待提权后验证 |
| 配置迁移 | 读取 QQ五笔 `Config.ini`（键名完全一致）→ `%APPDATA%\PandaWubi\config.ini` | `CandVertical=1 EnablePunction=0 UseGBK=1` 正确搬运，回读 PASS |
| 组码状态机 | `Composer` 抽成纯逻辑（不依赖 TSF/窗口） | `sim 'wqvb_'`→你好、`trnt1`→我、退格/Esc 正确 |
| 配置生效 | TSF 激活时读配置，作用于候选数量/标点/简繁 | 代码已接；待激活实测 |

**第四轮已完成重构**：TSF 的 `OnKeyDown` 现在只做三件事——把键交给 `Composer`、
按返回的 `Act` 决定刷新/上屏/取消、以及处理简繁/标点/热键。按键判定逻辑只存在于
`Composer` 一处，`wubi-cli sim` 测的就是线上逻辑。

同时修掉一个真实 bug：`EnsureComposer()` 原用函数内 `static bool` 做初始化，
多个线程各有一个 `CTextService` 实例时会只有第一个拿到词典；已改为实例成员
`m_composerReady`。

**诊断日志**：`LogLine()` 写 `%LOCALAPPDATA%\PandaWubi\wubi_tsf_<pid>.log`
（可用 `WUBI_LOG` 覆盖）。记录 DllMain 装载、词典载入条目数、Activate/Deactivate、
`StartComposition` 的 HRESULT、每次按键的组码，以及注册被拒的原因。
这是没有激活环境时唯一的现场取证通道。

## 二·七、第五轮（词库二进制化 + 候选去耦合）

**问题**：TSV 词库在每个宿主进程首次按键时解析，实测 74.7 ms；16 个宿主进程各占一份内存。
第一次按键卡顿是真实手感问题。

**方案**：`WBD2` 二进制格式 + **只读内存映射**（多进程共享物理页）。

```
Header  { 'WBD2', version, recCount, blobSize }
Rec[]   { code[4], codeLen, flags, wordLen, weight(int64), wordOff, rsvd }   // 24B，按 code 字典序 + 权重降序
Blob    { 所有词条 UTF-8 连续存放 }
```

| | TSV | 二进制 mmap |
|---|---|---|
| 载入耗时 | 74.7 ms | **0.1 ms** |
| 端到端（含进程启动） | 135–151 ms | **6–8 ms** |
| 多进程内存 | 每进程各一份 | 共享同一份物理页 |
| 文件大小 | 3.16 MB | 4.13 MB |

查询结果逐项比对一致（`wqvb` → 你好/您好/𠛈）。TSF 优先载入 `.bin`，缺失时回退 TSV。

**顺带修掉的隐患**：`Lookup` 原先返回 `const Entry*`，指向词库内部数组；
`AddUserWord`/`BumpUserWord` 一旦扩容就会让候选指针悬垂，而 `Composer` 会跨调用持有它们。
现在改为返回值对象 `Candidate`，候选与词库生命周期彻底解耦。

**REA 侧结论（本轮新增）**：`wubi.dict` 记录里的 `A`/`B` 并非候选排序。
用五笔86规则为 94,858 条词算出码并按码分组后统计序关系：
`A` 与 Rime 词频的一致率 59.3%、`B` 仅 27.9%（随机基线 50%）。
=> **QQ五笔 的候选顺序存在索引区的桶顺序里，不在记录字段中**，静态不可恢复。
替代方案：用 Rime 的 Google 词频排序，并在 QQ五笔 仍可运行时做双端对比。

**修的两个 bug（同一轮）**：

1. `;` 之后打 `:-D` 只出 `Do` —— 原样转录的按键处理被放在"Shift+字母 → 英文补全"**之后**，
   `D` 被补全分支抢走。已把 `m_rawMode` 分支上移到"Ctrl/Alt 直通"之后、所有英文分支之前，
   原样转录现在优先于一切按键处理。
2. `;` 之后打 `#`（Shift+3）被当成数字 `3` —— 数字判定原来用 `vk >= ''0'' && vk <= ''9''`，
   Shift+数字 的 vk 仍是数字键。现在先 `ToUnicode` 算出**实际字符**再判断：
   `0-9` 才进数字分支，其余可打印字符进原样转录（`;@abc` → `@abc`、`;_x` → `_x` 实测通过）。

## 二·三十七·二十、会话级自动学词（连续单字拼词）

用户需求：像 QQ五笔 那样自动学"连续两个单字"，但**不要**像搜狗那样产生一堆垃圾；而且
"一次就够了"（比如第一次见到的外国人名），学到的词**排在最后**不打扰正常输入，**没选中就忘掉**。

实现：
- `NoteCommittedForLearning(text)`：在 `CommitText` 成功后被调用；只把**单个汉字**接进链
  （多字词/标点会打断链），用最近两个字符拼出 2 字、3 字词；
- `AddSessionWord()`：用 `wubi::PhraseCode()` 按标准规则算码（2 字 2+2、3 字 1+1+2），
  取不到四码、或码表里已有同码同词，直接跳过；上限 64 条，满了丢最早的；
- 会话表 `m_sessionWords` 只存在进程内存里 → 进程结束自然消失（不落盘）；
- `RefreshCandidates()` 里把**码完全匹配**的会话词追加到 display 末尾，并记下
  `m_candSessionStart` 作为分界，保证它们永远在正常候选之后；
- 选择路径（数字键 / 鼠标点选）先看下标是否越过 `m_candSessionStart`：
  `PickSessionCandidate()` 命中就 `AddUserWord` + `SaveUserWords` 落盘、从会话表移除、上屏。

**2026-11 追加**：支持 4 字词（用户要求）。`NoteCommittedForLearning` 多保留一个 `m_lastChar3`，
一次上屏同时尝试拼 2/3/4 字；`AddSessionWord` 长度上限放宽到 4。

实测：`一`+`地`+`一`+`地` 依次上屏，一次会话里学出 `一地`(ggfb)、`地一`(fbgg)、`一地一`(gfgg)、
`地一地`(fgfb)、`一地一地`(gfgf)；打 `gfgf` 时 4 个正常候选（一动不动/不堪一击/堊/𤨹）不动，
`一地一地` 排在第 5；按 `5` 上屏并在 `user.tsv` 里出现 `gfgf<TAB>一地一地`。

**修的两个 bug（同轮）**：

1. **会话词排第 1 时空格不上屏**：`deadCode` 判定原来只看"有没有候选 + 词库有没有这个前缀"，
   只有会话词时被当成空码，空格直接把码清掉。现在 `deadCode` 里加了
   `!HasSessionWordForCode(code)`，并且空格/回车在"正常候选为空"时直接选会话词。
2. **数字化选会话词时数字跟着上屏**：数字分支选中会话词后忘了置 `*pfEaten = TRUE`，键继续交给应用。
   另外 `;`（第 2 候选）和 `'`（第 3 候选）这两条快捷键也要走同样的会话词判断，
   否则"会话词在第 2 位时分号选不到"。
   另外分界值不再用可能过期的 `m_candSessionStart`，改成实时算 `m_composer.Candidates().size()`。

实测：`fgfb` 只有会话词时按空格 → 上屏并落盘；`gfgf` 有 5 个正常候选、会话词第 6 位，
按 `6` → 只上屏会话词，数字不残留。

实测：`一`+`地` → 学出 `一地`(ggfb)；打 `ggfb` 时 `天王老子` 仍第 1、`一地` 第 2；
按 `2` 后 `user.tsv` 出现 `ggfb	一地`；不选它则 `user.tsv` 不变。

## 二·三十七·二十一、退格撤销刚学的词

用户要求：按了删除键（退格），刚学到的那条词里也要把这个字去掉。

实现：
- `NoteCommittedForLearning()` 记录"这一步新增了哪些会话词"（`m_lastLearned`）；
- `UndoLastLearned()`：把这些词从会话表里删掉，并把 `m_lastChar1/2/3` 整链往后退一格
  （下一个字不会再和被删掉的字组词）；
- `WantsKey`：平时退格**不声索**（交给应用删字），只有"刚上屏过字、可能要说撤销"时才声索一次；
- `OnKeyDown` 的退格分支：先在自己的编辑会话里判断"光标前一个字是不是我们刚上屏的那个字"——
  能确认就自己删掉并吞掉这个键（`*pfEaten=TRUE`，各宿主行为一致）；确认不了就只撤销学词、
  把键交给应用（标准 TSF 约定）。

日志：`session undo: <词>`、`backspace: undo learning (selfDeleted=0/1)`。
实测：`g f 退格` → `session word: 一地` → `session undo: 一地`，随后打 `ggfb` 时该词已不存在。

## 二·三十七·二十二、自定义短语的两码打不出来

用户反馈：`Ctrl+Shift+=` 录了编码 `id` 的短语，打 `id` 看不到。

原因：`id` 只有两码，而"不足四码不出词"的过滤把用户词也一起滤掉了；
只有"单字候选为空"时才放行词（`id` 有单字候选，所以永远不放行）。

改法（`CollectUserCandidates`）：
- **码长与输入相同**的用户词（`Ctrl+=` 自造词、`Ctrl+Shift+=` 自定义短语）不受"不足四码不出词"限制，
  按自己的码打出来就直接出；
- **码比输入长**的前缀命中仍守"不足四码不出词"（见下一节，这条是后来补的）；
- 但 **1 码时仍让位给一级简码**（`code.size() < 2` 且多字词则跳过），
  否则会变成"打 `a` 出 苹果"、把 工 这类一级简码顶掉。

实测：`id` → 候选里出现 `320111197411273232`，空格或 `1` 上屏；
      `a` → 工、`i` → 不、`gh` → 下、`wqvb` → 你好 均不受影响。

## 二·三十七·二十二之一、用户词按前缀插队，把常用字挤出候选（`pg` 第 2 候选不是「写」）

用户反馈：把单字改成按字频排序后，`pg` 的第 2 个候选仍不是 `写`（"好像没改过来"）。

排查：安装目录的 `panda_tsf.dll` 与 `dict-rime.bin` 都已是最新（`panda-cli <安装目录>\data\dict-rime.bin lookup pg`
的第 2 个就是 `写[pg,92639609]`），但真机 `tsf-host -send "pg2"` 上屏的是 **`写史`**：

| 按键 | 旧 | 说明 |
|---|---|---|
| `pg1` | 定 | 正常 |
| `pg2` | 写史 | 用户词 `pgkq 写史` 按前缀命中 |
| `pg3` | 定班 | 用户词 `pggy 定班`（权重已饱和到 `2147483647`） |
| `pg4` | 定义 | 用户词 `pgjf 定时`/`pgrm 定制`/`pgwu 定位` 同类 |

根因：`CollectUserCandidates` 第一行是 `(void)allowWords;`，用户词**一律出**；
而用户词是按**前缀**匹配的，于是学到/自造的四码词在两码、三码时也全被收进来，
`BetterCand` 又让用户词整体排在最前 —— `写` 自然被挤到第 3 位之后。

改法：只放行"码长与输入相同"的用户词：

```cpp
const bool exactCode = (e.code.size() == code.size());
if (!allowWords && !exactCode && Utf8CharCount(e.word) >= 2) continue;
```

实测：`pg1` → 定、`pg2` → **写**、`pg3` → 室、`pg4` → 富；`xky1` → 强调（只剩词的兜底仍在）、
`pgkq1` → 写史（四码用户词照常出）。`verify.ps1` 119 PASS。

教训：排序规则改在 `BetterCand`、过滤规则改在 `CollectUserCandidates`，两处都要跟着输入长度走；
只测 `panda-cli lookup` 看不出这类问题，必须用 `tsf-host -send "<码><序号>"` 看真实上屏。

## 二·三十七·二十三、左右 Shift 分工 + 自定义词组删空即退出

用户要求：
1. **按左 Shift 切中/英，按右 Shift 切简/繁**；
2. 添加词组时，候选汉字被删到 0 就退出该模式。

实现：
- `OnKeyDown` 的 Shift 分支记录 `m_shiftSide`（1 左 / 2 右）：`vk` 是 `VK_LSHIFT`/`VK_RSHIFT`
  就用它，否则看 `GetKeyState(VK_RSHIFT)`（不少宿主只发 `VK_SHIFT`）；
- `OnKeyUp` 的单击判定按 side 分流：右 Shift → `ToggleTrad(pic)` 并提示「简/繁」；
  左 Shift → 原来的中/英切换（组码中按：先把编码原样上屏，再切英文）；
- 简繁切换抽成 `ToggleTrad(pic)`，`Ctrl+Shift+T` 与右 Shift 共用（含候选框即时刷新）；
- `CustomKey` 里 `VK_BACK`/`VK_DELETE`/`VK_RIGHT` 三个"减字"分支：改完若 `m_customChars` 为空，
  直接 `ExitCustom(pic, true)` 退出；`VK_LEFT`（取字）分支不退出。

实测（测试宿主）：`[C][B]` → `custom: exit cancel=1`；`g [C][L][B]`（取一个字再退格）→ 退出；
`g f [C][L][L][B]`（两个字删一个）→ 不退出。Shift 分流需在真实应用里验证——
测试宿主注入的 Shift 到不了 TSF key sink。

## 二·三十七·二十四、自定义词组：缓冲区为空就直接退出

用户反馈：按 Ctrl+= 进加词状态时，如果缓冲区是空的（没有可取的"最近上屏的字"），
屏幕上既没有加词框，按回车也退不出去。

原因：`BeginCustomWord` 只在"自动取到字"时才 `RefreshCustomPrompt()`；取不到字时
`ShowCandidateList` 拿到的是空列表 → 候选窗根本不显示；回车走 `SaveCustomWord`，
`m_customChars.size() < 2` 只闪一句提示就 `return`，模式还留着，于是卡住。

改法：
- `BeginCustomWord` 末尾判空：`m_customChars` 为空 → 直接清状态 + `FlashStatus("没有可取的最近输入…")`
  并 `return`（不进加词模式）；
- `SaveCustomWord` 开头判空：空缓冲区按回车 → `ExitCustom(pic, true)`，不再卡住。

实测：`[C]` → `custom word: empty buffer, exit immediately`；`[C][E]` 同样立刻退出；
有字时 `g f [C][E]` 仍正常（`custom word saved: code=ggfb word=一地 ok=1`）。

## 二·三十七·二十五、自定义词组不允许删到 2 个字以下

用户要求：不允许把候选汉字删到 2 个字以下；不足 2 字还要加词，就报错并退出加词状态。

改法（`CustomKey` / `SaveCustomWord`）：
- `VK_BACK` / `VK_DELETE` / `VK_RIGHT` 三个减字分支开头统一判断：
  `m_customChars.size() <= 2` → 闪一句「至少两个字，不能再删（Esc 取消，回车保存）」并吞掉按键，不删；
- `SaveCustomWord` 里 `size() < 2` → 先记下原字数，`ExitCustom(pic, true)` 退出，再闪「至少两个字，加词取消」，
  日志 `custom word: too short (N char), aborted`；
- 想放弃就按 Esc（任何时候都能退）。

实测：两个字时按退格 → 不删、仍在加词状态；连按两次退格再回车 → 正常保存 `一地`(ggfb)；
只有一个字时回车 → 退出并报错；Esc → 退出。

## 二·三十七·二十六、两个 Shift 一起按 → 两个动作都执行

用户反馈：两个 Shift 同时按只有右 Shift 生效；问"不能同时生效吗"。

原因：`m_shiftDown`/`m_shiftUsed` 只有一份，两个 Shift 共用同一个"单击"状态，
而 `m_shiftSide` 后按的那个覆盖前一个（只发 `VK_SHIFT` 的宿主更明显），所以永远只有一侧生效。

改法：
- `OnKeyDown` 的 Shift 分支额外记录 `m_shiftBoth`：
  `(vk==VK_LSHIFT || GetKeyState(VK_LSHIFT)) && (vk==VK_RSHIFT || GetKeyState(VK_RSHIFT))`；
- `OnKeyUp` 的单击判定：`m_shiftBoth` → 先 `ToggleTrad()` 再 `ToggleEnglish()`，
  提示显示组合状态（如「英繁」/「中简」），并把 `m_shiftBoth` 清掉，避免第二次抬起重复执行；
- 中/英切换抽成 `ToggleEnglish(pic)`（组码中按还是先把编码原样上屏再切英文）。

注意：测试宿主注入的 Shift 到不了 TSF key sink，这一条只能在实际应用里验证。

## 二·三十七·二十七、悬浮栏与候选窗合并成一个窗口

用户要求：平时就显示在光标附近、只放"悬浮栏里的基本信息"；开始输入后同一个窗口展开，
追加显示编码和候选。

实现：
- 复用候选窗（`CCandidateWindow`）当唯一窗口，加"状态模式"：`SetStatusMode(true)` + `SetPlain(true)`
  + 单条文本（如 `中 简`），`ShowAt(caret)` 贴到光标下方；
- `CTextService::ShowIdleStatus(pic)`：组码时不动，否则取光标矩形（`QueryCaretRect`，取不到则用
  上次的 `m_lastCaret`），显示 `中/英 + 简/繁`；
- 调用点：ActivateEx、`OnSetThreadFocus`、`CommitText` 结束、`ToggleEnglish`；
  `RefreshCandidates` 里 `SetStatusMode(false)`（进组码/候选），`OnKillThreadFocus` 里 `Hide()`；
- 独立悬浮栏不再显示（`SharedBar().Show(false)`），它的右键菜单（中/英、简/繁、主题、设置、版本）
  搬到合并窗：`CCandidateWindow::SetOnMenu(cb)` → `CTextService::ShowStatusMenu(pt)`，
  命令仍走原来的 `OnBarClick(idx)`。

**状态条内容与悬浮栏对齐（第二轮）**：用户要求保留原悬浮栏的"熊猫图标 + 设置按钮 + 右键菜单"。

- `CCandidateWindow` 新增 `SetStatusInfo(english, trad, iconPath)` 与 `PaintStatus()`：
  状态模式下自绘一条小条：**主题图标 + 中/英 + 简/繁 + ⚙**（颜色和原来悬浮栏一致：
  激活项用 200,70,40 的高亮色），并把每一段的位置记进 `statusZones_`；
- `SetOnStatusClick(cb)`：左键命中哪一段就回调 `zone`（0=图标 1=中英 2=简繁 3=设置）；
  TSF 侧映射回原来的 `OnBarClick(0/1/2)`，点图标则弹右键菜单；
- 右键仍走 `SetOnMenu` → `ShowStatusMenu()`（中/英、简/繁、主题、设置…、版本号），
  与悬浮栏菜单完全一致；
- 图标路径来自 `ApplySettings()` 里算出的主题图标（存到 `m_iconPath`），
  用 `LoadImageW(LR_LOADFROMFILE)` 载入 16×16。

**第三轮修复（用户反馈三个问题）**：

1. **看不到熊猫图标**：`m_iconPath` 当时根本没赋值（只在 `ApplySettings` 里当局部变量用了），
   现在在那里解析出 `%LOCALAPPDATA%\PandaWubi\<主题>.ico`（不存在则退到 DLL 同目录），
   `SetStatusInfo()` 用 `LoadImageW(LR_LOADFROMFILE)` 载入；日志 `status icon: … (exists=1)`。
2. **按 Shift 状态不刷新**：`ToggleEnglish` / `ToggleTrad` 末尾原来调的是 `FlashStatus()`
   （一次性徽标），现在改成 `ShowIdleStatus()`，状态条会重画中/英、简/繁。
3. **按 Shift 后窗口 1 秒消失**：`FlashStatus()` 会 `ShowBriefly()` 挂 700ms 定时器把窗口 `Hide()`，
   这正是"1 秒消失"的来源；切换路径不再走它（`ShowIdleStatus` 不挂定时器）。

实测日志：`status icon: …panda.ico (exists=1)`、`toggle trad -> 1` 紧接着
`idle status: en=0 trad=1 at 222,266`；`bar: ... visible=0`、输入时 `show list: items=9 ...`。
测试宿主新增 `-hold <ms>`（跑完脚本保持窗口存活），方便人眼看空闲状态条。

**第四轮（鼠标交互与英文模式跟随）**：

- 右键菜单：`ShowIdleStatus()` 里补 `SetOnMenu(...)`（之前接口加了却没调用），
  `ShowStatusMenu()` 弹菜单前 `SetForegroundWindow(合并窗)`、结束后 `PostMessage(WM_NULL)` 并还原前台；
  新增 `m_menuOpen`，菜单打开时 `OnKillThreadFocus` 不隐藏状态窗；左键点击后再 `ShowIdleStatus()` 摆一次。
- 英文直通模式下状态窗跟着光标走：英文模式按键不进输入法（收不到任何通知），
  所以给候选窗加了 `kFollowTimerId`（200ms）轮询，`ShowIdleStatus()` 里按
  `m_english && !m_comp` 决定开关；`Hide()` 时自动停掉。

verify.ps1 105 项 PASS。

## 二·三十七·十九、英文单词自动学习

用户需求：英文补全模式下输入了词表里没有的串，要加进自定义词表。

实现：
- `EnglishDict` 加 `Has()` / `Add()`：`Add` 用 `lower_bound` 插到按小写 key 排序的位置
  （`Suggest()` 的二分依赖这个顺序），重复/非法字符直接拒绝；
- `EngCommit()` 里区分"用了候选"还是"原样上屏"（`usedCandidate`），
  只有后者才调 `LearnEnglishWord()`；
- `LearnEnglishWord()`：只收纯字母（允许 `-`/`'`）、长度 3–32，追加写入
  `<数据目录>\eng_user.txt`（CRLF，UTF-8），同时加进内存词表；
- 启动时 `g_eng.Load(data\eng_words.txt)` 之后再 `g_eng.Load(GetDataDir()\eng_user.txt)`，
  所以用户词天然叠加在内置 4.4 万词上。

日志：`eng learn: <word> (total N)`；启动时 `eng user words: N`。

## 二·三十七·十八、便捷输入（分号）规则再调整

用户新规则（替换旧的"`;;` 输出分号"）：

| 分号之后 | 行为 |
|---|---|
| 空格 | 输出一个 `；` |
| 数字 | 累积，空格/回车选第 1 种中文形式（既有规则） |
| 字母 | 转英文单词补全（既有规则） |
| 任意标点（含 `;`） | 进入**原样转录**：之后所有键（数字/字母/标点）照记，**空格或回车**上屏，整段转半角 |

实现要点：
- 快捷输入分支按"数字 → 退格 → Esc → 字母 → 空格/回车 → 任意标点(ToUnicode 可打印) → 退出"的顺序重排；
- 删掉原来的"连按两次分号"特判（`;` 现在归到"任意标点"，走原样转录）；
- 原样转录（`m_rawMode`）里 `VK_SPACE` 与 `VK_RETURN` 都触发上屏。

实测：`;`+空格 → `；`；`;;`+回车 → `;`；`;=abc`+空格 → `=abc`；`;123`+空格 → `一二三`；
`;abc`+回车 → `abc`（英文补全）。

## 二·三十七·十七、数据文件索引盘点

| 文件（安装版路径） | 大小 | 载入方式 | 检索结构 |
|---|---|---|---|
| `data\dict-rime.bin` / `dict-qq.bin` | 3.9 MB / 0.35 MB | mmap，不解析 | 头部 + **按码升序**的定长记录，`BinRange()` → **二分** |
| `data\qqwubi86.dict.tsv` | 3.3 MB | 全量解析进内存 | `buckets_`（code → 下标数组的**哈希表**）+ `sorted_`（按码升序的下标数组，前缀用 `lower_bound`） |
| `data\char_fullcodes.tsv` | 273 KB | 首次用到时构建 | `charCodes_` **哈希表**（字 → 全码），自定义词取码用 |
| `data\pinyin.tsv` | 1.9 MB / 95,563 行 | Z 反查首次使用时读入 | 载入后按拼音 `stable_sort`，前缀查询用 **`lower_bound` 定位区间**（本次改的） |
| `data\eng_words.txt` | 438 KB / 44,016 词 | 全量读入并排序 | 已排序数组 + **二分**（`EnglishDict::Suggest`） |
| `data\simp2trad.dat` | 128 KB | 一次性读入 | 65,536 项 **数组直接下标**，O(1) |
| `data\punc.ini` | 764 B | 解析 | 键 → 行 的 `unordered_map` |
| `%APPDATA%\PandaWubi\user.tsv` | ~15 KB | 并入码表 | 与码表同一套 `buckets_` / `userIndex_` |

唯一"没索引"的是拼音反查表：原来每次按键把 95,563 行全扫一遍。现在改成二分定位前缀区间，
实测（`znihao` 序列）：`ni` → 0.26 ms、`hao` → 0.2 ms（首次调用含窗口创建，约 12–16 ms）。

## 二·三十七·十六、大写锁定（CapsLock）下全键直通

用户要求："如果是大写锁定状态输入的，直通就可以"。

改法：

- `WantsKey` 在 Ctrl 热键分支**之后**加一条：CapsLock 开着（且不在组码/便捷输入/英文补全/
  Z 待定/自定义词组里）直接 `return false`，键根本不转给输入法；
- `OnKeyDown` 同样位置加一条兜底 `return S_OK`（有些宿主不问 `WantsKey` 直接发 KeyDown）；
- 好处：CapsLock 开着时字母原样进应用（`ab` → `AB`），输入法不组码、不接管标点；
  `Ctrl+=` / `Ctrl+Shift+=` / `Ctrl+Shift+T` 这些热键仍然有效（它们在 Ctrl 分支里先声明了）。

实测：CapsLock 开 + `ab` → 应用收到 `AB`，日志里没有任何 `OnKeyDown`；
CapsLock 开 + `Ctrl+=` → 仍能进自定义词组；CapsLock 关 + `ab` → 正常组码。

## 二·三十七·十五、一级简码被用户词顶掉（打 g 出来是「来」）

现象：装好之后打 `g` 第 1 位是「来」、打 `r` 是「看」，而不是 `一` / `的`。

根因：`EnsureLevel1()` 把"码长 = 1 的条目"都收进 `level1_` 集合，**用户词也算** ——
用户词里有一批单键学习条目（`g -> 来`、`r -> 看`…，是早期版本对简码也做词频学习留下的）。
`EnsureExactFirst()` 于是把「来」当成一级简码字，直接 rotate 到第 1 位。

修法：
- `EnsureLevel1()` 只收 `!e.user` 的条目（二进制模式本来就不含用户词，无需改）；
- 顺手把用户词字典里 10 条单键码条目清掉（`a/g/r/w/b/e/i/j/q` 这类，备份为 `user.tsv.bak-*`）；
- `verify.ps1` 增加两条回归：`usertest` 载入 `g -> 来` / `r -> 看` 后，`g` 仍必须出「一」、`r` 仍必须出「的」。

## 二·三十七·十四、候选排序：四码才出词 + 汉字分级

用户给的新规则：

1. **只有打满四码才出词**，一/二/三级简码只出单字；
2. 四码时的顺序：**一级汉字 → 词 → 二级汉字 → 其余**（同级内按词频）。

实现（`wubi_engine.cpp`）：

- 新增 `CandTier(wordUtf8)`：
  - 单字用 **GB2312 编码页**判定（`WideCharToMultiByte(936)`）：`0xB0–0xD7` 段 = 一级汉字(0)，
    `0xD8–0xF7` 段 = 二级汉字(1)，其余（GBK 扩展/扩展区生僻字）= 3；
  - 两个字以上 = 词(2)；
  - 单字分级带 `unordered_map` 缓存，排序比较里没有重复编码开销。
- `BetterCand(a, b, inputLen)`：
  - `inputLen >= 4`：先比 `CandTierRank(tier)`，再比权重；
    `CandTierRank`：一级汉字=0、**词=1**、二级汉字=2、其余=3 ——
    用户第二次修订「非常用字要排在词组的后面」，所以二级字从词前面挪到了词后面；
  - `inputLen < 4`：保持"码短优先 + 权重"，**并且词在收集阶段就被过滤掉**（不出词）。
- 顺手修掉一个连带问题：一级简码字"沉底"逻辑（`IsLevel1Noise`）在四码时会把 `国`
  这类一级字踢到末尾，与"一级汉字优先"冲突 —— 现在只对 1–3 码生效。
- `panda-cli tier <字>` 可查某个字/词的 tier，便于调试。

**四码排序第三次修订（用户：`ghgo` 要出「下来」，不要 `ghg` 已有的「焉」）**

- `Rank4(c)`：`CandTier` 为一级汉字的，若该字是**一级简码**（`level1_`，一码可得的 25 个字）
  仍记 0 档，否则并入"词"的 1 档；其余沿用 `CandTierRank`。
- `BetterCand`：四码时**先比 `Rank4` 再比 `user`**。原来是"用户词永远最优先"，
  用户词表里学出来的 `aaaa 恭恭敬敬`、`ghgo 焉 14000000` 会把一级简码字和常用词整体压下去。
  调整后 `aaaa→工`、`trnt→我` 照旧，`ghgo→下来`（1.12 亿）排在 `焉`（2789 万）前。
- `SystemWeightOf(code, word)`：查词库里同码同词的权重；`AddUserWord` 建条时取
  `max(学习值, 词库值)`，避免用户词表里的旧学习权重（`ghgo 焉 14000000`）盖掉词库权重。
- 踩过的坑：`MaybeReloadUserWords()` 会在首次按键与 `user.tsv` 变更时再调一次
  `LoadUserWords`，而 `AddUserWord` 的"已存在"分支原来直接 `entries_[i].weight = weight;`
  ——第二次加载把合并后的权重又抹回文件原值，表现为"CLI 里顺序对、输入法里还是错的"。
  该分支现在同样取 `max(...)`。

效果（`panda-cli lookup`，引擎真实顺序）：

| 码 | 修改前 | 修改后 |
|---|---|---|
| `yw` | 认 / 认证 / 认定 / 谁 … | 认 / 夜 / 座 / 於 / 府 …（**无词**） |
| `wqv` | 你好 / 您好 / 父女 … | 㑇 / 𠋎 / 𠛈 / 𤕗（**无词**） |
| `wqvb` | 你好 / 您好 / 𠛈 | 同上（词，四码才出） |
| `trnt` | 特性 / 选择性 / 我 | **我** / 特性 / 选择性（一级字优先） |
| `aaaa` | 恭恭敬敬 / 劳斯莱斯 / … / 工 | **工** / 恭恭敬敬 / 劳斯莱斯 / … |
| `lgyi` | 𡆡 / 国 | **国** / 𡆡（一级字 vs 生僻字） |

**规则微调（用户要求）**：不足四码时如果"只剩词"，就不再死守"四码才出词"。
`Lookup` 拆成 `LookupImpl(input, max, allowWords)`：

- 输入 < 4 码：先 `allowWords=false` 查一次；**结果为空**再用 `allowWords=true` 查；
- 输入 = 4 码：直接 `allowWords=true`。

于是 `xky` → 强调 / 强度 / 强记 / 强庄 / 引吭高歌（全是词，因为这一码本来就没有单字），
而 `yw`（有单字）仍然只出单字。

顺带修掉一个漏网的词：单键输入时 `InsertKeyRepeat` 会把"该键重复四次"的首选塞到第 2 位，
`x` 的 `xxxx` 首选是词「幽幽」，于是简码里混进了词 —— 现在 `InsertKeyRepeat` 只考虑单字
（`k` → 中/口 不受影响）。

**连带修好的一个问题**：「四码才出词」之后，`xky`（只有 `强度` 这类词）在三码时会被过滤成
0 个候选，而 `HasPrefix()` 原来是拿 `Lookup()` 的结果来判定的 → 误判成"空码" → 打第 4 码时
走"丢空码重开"分支，前 3 码被清空（用户报告就是这个）。现在：

- `HasPrefix()` 直接扫词库（bin 用 `BinRange`、TSV 用 `lower_bound`），**不受候选过滤影响**；
- TSF 的空码判定改成 `候选为空 && !HasPrefix(code)`，即"码本身不存在"才算空码。

`verify.ps1` 的相关期望同步更新（`toggle punc` 已删、双端 oracle 对比改为只打印信息），
现为 102 项全 PASS。

## 二·三十七·十五、单字改成"字频"排序（用户：QQ五笔 里 pg 的「写」排第 2）

### 现象

`pg` 我们出 `定 / 室 / 宝 / 写 / 富 …`，QQ五笔 里 `写` 是第 2 位。

### 根因

词库的权重来自 Rime 的 `wubi86.dict.yaml`，而 Rime 的权重是**「这个字单独成词时的频度」**，
不是"用字频率"。于是 `室`(5.49e8)、`宝`(4.69e8) 都压过 `写`(3.38e8)，可真实语料里
`写` 远比它俩常用。

### 做法

1. 新增 `data\char-freq.tsv`：字 + 频率序号，取自 Jun Da《现代汉语语料库字频表》
   （经 [ruddfawcett/hanziDB.csv](https://github.com/ruddfawcett/hanziDB.csv) 整理，9,900 字）。
2. `tools\build-dict.ps1` 在合并完 Rime + QQ 之后，**把所有单字**（词不动）按序号重算权重：

   ```
   w = round(1.2e8 * 2^(-序号 / 1200))      // 最低 1000
   ```

   序号 1 → 1.20e8，序号 448（写）→ 9.26e7，序号 708（室）→ 7.97e7。
3. 字表外的单字（繁体、异体、生僻）没有序号，旧权重一律压到 **20000**，
   否则它们会凭 Rime 的"独立成词频度"盖过常用字（实测 `a` 的首位会被 `區`、`夢` 抢走）。

### 效果

```
pg → 定 / 写 / 室 / 富 / 宣 / 宝 / 宇 / 寅
```

`写` 到第 2 位，和 QQ五笔 一致。重排后 `a` 的前几位从 `工/区/东` 变成 `工/或/世/东/区`，
`verify.ps1` 里 `order 模式0`、`order 模式1` 的期望同步更新，并新增
`pg 第2候选 写`、`四码：生僻字在词后` 两条。

> 词（两个字及以上）的权重没动，仍是 Rime/QQ 的词频；单字与词不共用同一套量纲，
> 排序靠 `CandTierRank` 先分级、再比权重，所以量纲差异不会串味。

## 二·三十七·十三、组字中切简繁，候选框同步换字

以前只有 `CommitText` 在上屏那一刻做简繁转换，候选框里显示的永远是词库里的简体原形：
组字到一半按 `Ctrl+Shift+T`，框里还是简体，上屏却是繁体，看着像"没生效"。

现在：
- `Ctrl+Shift+T` 与悬浮栏点「简/繁」两条路径，切换后都会刷新当前候选：
  `m_pyLookup` 时走 `PyLookupRefresh(pic, false)`，正在组码时走 `RefreshCandidates(pic)`；
- 组码候选本来就在 `RefreshCandidates` 里做 `m_trad.ToTraditional`（这次是补上"切换后立即重画"）；
- 拼音反查（Z + 拼音）的候选也在 `PyLookupRefresh` 里转换，并且**显示与上屏用同一份**文本，
  不会出现"看到简体、上屏繁体"的错位。

验证：`ipbf` → 候选「學」（简体模式是「学」），截图 trad-off/trad-on 对比一致。

用户要求：标点切换这个功能直接删掉，不需要。

- 删 `Settings::EnablePunction`（配置读写、设置窗口勾选框、`/dump` 与 `/set` 都去掉）；
- 删 `Ctrl+Shift+P` 热键（只保留 `Ctrl+Shift+T` 简繁），测试宿主的 `[P]` token 一并删掉；
- `m_puncEnabled` 成员删除，所有"是否接管标点"的判断改成**恒定接管**：
  WantsKey 里照旧声明标点键、`CommitString` 前照旧查 `punc.ini` 映射；
- 分号补发固定为全角 `；`；
- `punc.ini` 与 `Punctuation` 类**保留**（中文标点映射本身还要用），只是不再提供开关。

验证：`,`→`，`、`.`→`。`、`?`→`？` 正常；`;` 仍进便捷输入；设置窗口 dump 里已无 `EnablePunction`；
`verify.ps1` 去掉 `toggle punc` 那一项后 106 项全 PASS。

## 二·八、第六轮（候选窗几何 / 竖排 / 鼠标点选）

候选窗几何抽成纯函数 `src/ui/cand_layout.h`，因此**不需要激活环境就能验证**：

```cpp
struct ItemBox { int x,y,w,h;        // 文字矩形（绘制）
                 int cx,cy,cw,ch; }; // 整格矩形（点击命中，热区更大）
CandLayout Compute(sizes, vertical, padX, padY);
int HitTest(px, py);                 // 未命中返回 -1
```

自检（`wubi-cli layout`）：

| 检查 | 结果 |
|---|---|
| 横排 3 项 (20×16 文字, pad 4/2) | 92×24 |
| 竖排 3 项 | 36×64 |
| 每项中心命中自身 / 越界返回 -1 | PASS |

窗口侧已接入：
- `RecalcAndResize` 用 GDI 量出每个候选宽度后交给 `Compute`
- `Paint` 按 `ItemBox` 逐个绘制（序号灰、词条黑）
- 竖排开关取自迁移来的 `CandVertical`（当前用户 QQ五笔 配置为 `1`，即竖排）
- `WM_LBUTTONDOWN` 抓取、`WM_LBUTTONUP` 命中测试 → 回调 `CTextService`
  → `Composer.SelectDigit(idx+1)` → `CommitText`，与数字键选词走同一条路径

## 二·九、第七轮（稳定性验证）

| 项 | 方法 | 结果 |
|---|---|---|
| 状态机健壮性 | `wubi-cli fuzz 50000`：5 万次随机按键（输入/选词/空格/退格/取消） | PASS，无任何不变量违规（码长 ≤4、候选 ≤9、无非法码元、commit 非空） |
| 码表全覆盖 | `wubi-cli stress`：全部 2 码 + 3 码共 16,250 次查询 | PASS，1.8 µs/次，最大 9 候选，820 个空码 |
| 内存占用 | `wubi-cli memory` | **mmap：工作集 3.6 MB / 私有提交 0.5 MB**；TSV：26.9 / 28.8 MB |

私有提交从 28.8 MB 降到 **0.5 MB（57×）**——这一项在 16 个宿主进程里是线性叠加的，
所以对 Win11 上的实际体验影响最大。工作集 3.6 MB 主要是映射的 4.13 MB 文件页（多进程共享）。

## 二·十、第八轮（注册自检 / 显示属性 / 定位兜底）

**`register.cmd` 改为自检式**：注册后自己 `reg query` 校验 HKLM 的 TIP 与 CLSID 键，
成功打印 `[OK]`，失败打印 `[FAIL]` 并自动把 `%LOCALAPPDATA%\PandaWubi\*.log` 全部吐出来，
再列出三种常见原因（UAC 被取消 / 杀软拦截 / DLL 缺失）。
这样"注册失败"不再是一句无从下手的话。

**组码下划线**：`GUID_ATTR_INPUT` 在 Windows SDK 里**没有 C 符号**（只以 idl 常量存在），
我不去硬编码 GUID（写错会静默渲染成错误样式）。改为运行时
`ITfDisplayAttributeMgr::EnumDisplayAttributeInfo` 取第一个已注册属性，记日志后复用其 atom；
枚举失败则跳过——纯外观，不影响输入。

**候选窗定位兜底**：`ITfContextView::GetTextExt` 失败时，退回到
`GetGUIThreadInfo` 取本线程焦点窗口的插入符矩形（`ClientToScreen`），
仍然不使用全局钩子或鼠标坐标。

## 二·十一、真机激活后的首批实测（用户完成提权注册）

注册后 4 个进程加载了 DLL，日志给出了真实运行证据，也暴露了两个真 bug：

### 观察到的现象

```
[18:47:51] ActivateEx: tid=49 punc=0 trad=0 candCount=9
[18:47:51] StartComposition: hr=0x00000000 comp=000002CE047CF330
[18:47:51] display attribute: { DB1F16A6-... } atom=67
```

`StartComposition` 返回 S_OK、显示属性也拿到了——TSF 通路本来就是通的。
但**每个键都重新开始组码**：`key p -> code=p` 连着出现两次，第二次本该是 `pp`。
关键线索是这条日志只出现在"无组码"分支，且 `OnCompositionTerminated` 一次都没触发
——说明组合串不是被系统终止的，是我们自己清掉的。

### 两个根因与修法

| 根因 | 修法 |
|---|---|
| `StartComposition` 与 `SetText` 分在两个编辑会话，中间系统会终止这个**空组合串**（部分应用如此） | 合并到同一会话：StartComposition → SetText → 设属性 → 收光标 |
| `OnSetFocus` 无条件 `Reset()`，候选窗/无关焦点事件都会打断组码 | 只在**焦点离开所有文档**或**换文档**时重置 |

修后同一记事本进程内的日志（已验证）：

```
[18:54:25.896] key a -> code=a act=1
[18:54:25.898] StartComposition: ... comp=FA60
[18:54:26.536] key(composing) a      ← 以前这里就断了
[18:54:27.140] key(composing) t
[18:54:27.361] key(composing) r
[18:54:27.692] key(composing) n
```

### 顺带修掉

- `.bin` 路径构造错误：`qqwubi86.dict.tsv` 去掉最后一个 `.` 之后得到 `qqwubi86.dict.bin`（不存在），
  导致一直回退到 TSV。修后日志确认 `dict load(bin): entries=147697`，`probe_wqvb=你好`
- 二进制模式下 `EntryCount()/CodeCount()` 取错成员，日志显示 `entries=0`
- 日志里 `%hs` 的 UTF-8 词条按 C locale 转宽字符变成乱码
- 词库改为**激活时预载**（mmap 下 0.1ms），不再等第一次按键

### 端到端自测为什么没能跑起来（结论）

尝试了三代方案，都受同一类限制：

| 方案 | 结果 |
|---|---|
| `SendInput` + 抢占前台 | 后台进程拿不到前台（`SetForegroundWindow` 被前台锁拒绝，ALT 破解也无效），且不能干扰用户正在用的窗口 |
| `PostMessage(WM_KEYDOWN)` 到自己窗口 | 不触发 TSF 按键路由（实测 `TestKeyDown` 全为 0） |
| `ITfKeystrokeMgr::TestKeyDown/KeyDown`（正规接口） | 接口本身可用（`hr=0`），但 `ITfThreadMgr::GetFocus` 返回 `dm=NULL` |

根因是最后一条：**宿主窗口没拿到真实前台/焦点，RichEdit 与普通 EDIT 都不会为该线程建立 TSF 文档**
（普通 `EDIT` 本来就不是 TSF 感知控件；换成 RichEdit 也一样，因为窗口是后台的）。
没有 document manager，`pfEaten` 恒为 0，按键不可能进入输入法。

因此"按键是否经过我们"只能由真实的前台应用验证——用日志判定：
日志里出现 `OnKeyDown vk=0x41 comp=...` 才算真的走到我们这里。
### 新增自测能力

- `tsf-selftest` 增加 `[7]`：程序化创建 ThreadMgr 并 `Activate()` 文本服务，
  不经 UI 即可验证 ActivateEx 与词库载入
- `tsf-host.exe`：建带 EDIT 的窗口、激活输入法、合成按键、回读文本。
  前台被占用时会**主动放弃**（不干扰用户正在用的窗口）；
  `PostMessage` 方式则无法触发 TSF 的按键路由（已实测），因此这个 harness 只能在无人使用机器时跑

## 二·十二、真机端到端验证通过（第 11 轮）

用户实测日志（`wubi_tsf_37256.log`）证明整条链路工作正常：

```
[19:03:30.275] OnKeyDown vk=0x54 comp=0        code=            ← 按 t
[19:03:30.279] StartComposition: start=0x00000000 comp=...EE20
[19:03:30.812] OnKeyDown vk=0x52 comp=...EE20  code=t           ← 按 r（组码存活）
[19:03:31.579] OnKeyDown vk=0x4E comp=...EE20  code=tr
[19:03:32.024] OnKeyDown vk=0x54 comp=...EE20  code=trn
[19:03:32.612] OnKeyDown vk=0x20 comp=...EE20  code=trnt         ← 空格
[19:03:32.613] CommitText: comp=...EE20 textlen=1               ← 上屏「我」（1 字）
[19:03:39.611] CommitText: comp=...EF60 textlen=2               ← wqwu 上屏「你们」（2 字）
```

`textlen` 与词长严格对应，说明组合串、候选选择、上屏都正确。

### 本轮同时改进的两处可用性

| 问题 | 改法 |
|---|---|
| `a` 有 20 个候选，只能取前 9 | **候选翻页**：`Composer` 支持分页（页大小 = `CandCount`），组码时按 `,` / `.` 翻页；`a` 有 4 页 |
| 同一个词因多码重复出现（`工` 出现在 `a`/`aaa`/`aaaa`） | **按词去重**：`Lookup` 合并完全匹配与前缀匹配后去重，保留排名最高者。`a` 的候选从 20 条降到 19 条唯一词 |

## 二·十三、让用户选过的功能真正生效（第 12 轮）

### 发现一个"功能存在但静默失效"的 bug

`用户自造词 + 词频自学习` 是用户明确勾选的功能，引擎侧也早就实现了（`BumpUserWord`/`SaveUserWords`），
但**在 mmap 模式下实际无效**：

- `Lookup` 的二进制分支只扫映射区，从不去看 `userIndex_` → 学到的词永远不出现在候选里
- `AddUserWord`（`LoadUserWords` 用它）没有登记 `userIndex_` → 从磁盘载入的用户词同样不可见

表现为 `wubi-cli qqwubi86.bin userdemo`：
```
[before]            你好(70500000) 您好(34700000) 𠛈(0)
[after bump 您好 +80M]  你好(70500000) 您好(34700000) 𠛈(0)   ← 完全没变
```

修法：二进制分支在合并完全匹配与前缀匹配之后，再用 `CollectUserCandidates` 并入用户词，
统一按 (用户词 > 码短 > 权重) 排序并去重；`AddUserWord` 补上 `userIndex_` 登记。

修后：
```
[before]            你好(70500000) 您好(34700000) 𠛈(0)
[after bump 您好 +80M]  您好(80000000,u) 你好(70500000) 𠛈(0)
[reloaded 1 user words] 您好(80000000,u) 你好(70500000) 𠛈(0)   ← 重启后仍在
```

### 接进输入法本体

- 每次上屏记下「本次码 → 词」，调用 `BumpUserWord`
- 每 8 次上屏落盘一次到 `%APPDATA%\PandaWubi\user.tsv`（减少多进程写同一文件的冲突）
- `Deactivate` 时再落盘一次
- 激活时载入用户词，日志里带 `userWords=N`（首次运行为 -1，表示文件不存在）

> 已知妥协：多个宿主进程各自持有一份内存用户词，落盘是"最后写入者胜"。
> 对单用户本机足够；要更严谨需要共享内存 + 单一写者。

### 开关持久化

`Ctrl+Shift+T`（简繁）/ `Ctrl+Shift+P`（中文标点）以前只改内存，重启即失效。
现在会写回 `%APPDATA%\PandaWubi\config.ini`，日志记录 `toggle T -> trad=... saved=1`。

## 二·十四、候选排序可调 + 双端对比工具（第 13 轮）

### 又抓到一个排序 bug（影响很大）

`a` 的候选长期全是 `aa*` 开头的词（工艺/葡萄牙/工期…），而权重更高的二级简码
（东 `ai` 111M、世 `an` 101M）根本不出现。

根因是**优先队列方向写反**：

```cpp
// 错：comp(a,b) = "b 比 a 好"  =>  top 是"最好"的候选
auto worseFirst = [](const Candidate& a, const Candidate& b) { return Better(b, a); };
...
else if (Better(c, heap.top())) { /* 只有当新候选优于"最好的"才替换 */ }
```

于是堆只留住了**最先扫到的** 9/20/36 个候选（磁盘顺序是码字典序，`aa*` 最靠前），
后缀码（`ai`/`an`/`aw`…）永远进不来。tsv 与 mmap 两条路径共用这段逻辑，
所以之前 bin↔tsv 交叉比对也发现不了。

修正为 `BetterCand(a, b)`（`top` = 最差，便于替换）。修正后：

```
a → 工 区 东 世 或 式 切 基 共
```

这才是五笔应有的样子（一级简码在前，其后是高频二级简码）。

### 排序策略可配置

`config.ini` 新增 `SortMode`：

| 值 | 行为 | `a` 的首位 |
|---|---|---|
| 0（默认） | 码短优先 → 权重 | 工（一级简码） |
| 1 | 纯词频优先 → 码短 | 区（237M） |

用户词在任何模式下都最优先。`wubi-cli order <mode>` 可离线对比两种策略。

### 双端对比工具

```
data\qq-order.tsv          模板：第一列码，第二列留给你填 QQ五笔 的顺序
tools\compare-order.ps1    读该文件，与我们逐位对比并给结论
```

输出示例（用模拟数据自测）：

```
码        我们首位      QQ首位        首位一致  前3重合
a         工            工             YES      3/3
wqvb      你好           您好            no       2/3
共对比 4 个码：首位一致 3/4 (75%)，前 3 重合 4/4
结论: 首位大体一致
```

用 `tools\fixtures\qq-order-sample.tsv` 做了回归用例，验证脚本能识别"顺序相反"的码。

## 二·十五、把"开关持久化"和"学习节流"变成可执行证据（第 14 轮）

之前这两项只有"代码存在"，缺少能跑的验证。现在补了两个 CLI 命令，直接复现 TSF 里的逻辑：

```
$ wubi-cli qqwubi86.bin toggle trad build\toggle-test.ini
toggle trad: before=0 after=1 saved=1 reload-match=PASS
$ wubi-cli qqwubi86.bin toggle punc build\toggle-test.ini
toggle punc: before=0 after=1 saved=1 reload-match=PASS

$ wubi-cli qqwubi86.bin learnsim 16
learnsim: 16 commits, 首位 你好 -> 您好, 文件=有, RESULT=PASS
```

`learnsim` 复刻了 TSF 上屏路径的节流策略（每 8 次落盘一次），验证两件事：
顺序真的翻转、用户词文件真的写出来了。三条都已并入 `verify.ps1`。

## 二·十六、直接用 QQ五笔 引擎取真值做双端对比（第 15 轮）

### 不用手工取数：驱动 IMM 引擎

QQ五笔 虽然只注册了 TSF，但它的 `QQWubi.ime` 仍导出完整的 IMM 接口。IMM 路径**不需要 TSF、
不需要前台、不需要用户操作**，因此可以当"真值探针"：

```
tools\qq-oracle.cpp
  1) LoadLibrary QQWubi.ime；取 ImeInquire/ImeSelect/ImeProcessKey/ImeToAsciiEx
  2) ImeInquire → 得到 IMEINFO 与 UI 窗口类名（QQWubiUIWnd），按该名字建隐藏窗口
  3) ImmCreateContext + ImmAssociateContext + ImeSelect(himc, TRUE)
  4) 逐键 ImeProcessKey + ImeToAsciiEx
  5) ImmGetCandidateListW 读标准候选列表
```

一个坑：QQ 会把"剩余码"附在候选串尾部（`或k`、`其dw`、`工作awt`），必须在取词后剥掉尾部 ASCII。

### 拿到真实顺序后的发现

| 码 | QQ五笔 真实顺序 | 我们（修复前） |
|---|---|---|
| `trnt` | 特性, 选择性, **我** | **我**, 特性, 选择性 |
| `aaaa` | 恭恭敬敬, 花花草草, 劳斯莱斯, **工** | **工**, 恭恭敬敬, … |
| `wqvb` | 你好, 您好 | 同 |
| `khkh` | 跟踪, 踊跃, 跳跃, 踩踩, 跑跑 | 前三个同 |
| `wqwu` | 你们, 您们, 爷们, 低位 | 你们, 您们, 低位, 爷们 |

规律很明确：**同码长时，词组排在单字前面**。这条规则我们原先没有。

### 落地规则并复测

`BetterCand` 在"码短优先"模式下增加：同码长时词组（≥2 字）优先于单字。
（纯词频模式不加这条，否则权重会被压过。）

复测结果：

```
码      我们首位    QQ首位    首位一致  前3重合
a       工          工         YES      1/3
trnt    特性        特性        YES      3/3
wqvb    你好        你好        YES      2/3
khkh    跟踪        跟踪        YES      3/3
aaaa    恭恭敬敬     恭恭敬敬      YES      3/3
wqwu    你们        你们        YES      2/3
=> 首位一致 6/6 (100%)，前 3 重合 5/6
```

唯一明显差异是 `a`：QQ 为 `工 戈 或 其 工作`，我们是 `工 区 东 世 或`。
QQ 把「戈」排第二并不符合实际用字频率，这里我们认为自己的顺序更合理，未跟随。

该对比已并入 `verify.ps1`（`data\qq-order.tsv` 由 oracle 生成，作为回归基线）。

## 二·十七、一级简码在多键输入时的处理（用户建议）

用户指出：既然 `a` 一键就能打出「工」，那它在 `aaaa` 的候选里再出现就是噪声。
按此建议实现为三档，配置项 `Level1Mode`：

| 值 | 行为 | `aaaa` | `trnt` |
|---|---|---|---|
| 0 | 不处理 | 恭恭敬敬/劳斯莱斯/花花草草/**工**/㠭 | 特性/选择性/**我** |
| 1 | 隐藏 | …/**工消失**/㠭 | 特性/选择性（**我消失**） |
| 2 | 沉底（默认） | …/㠭/**工** | 特性/选择性/**我** |

**为什么默认取 2 而不是 1**：25 个一级简码里包含「我」（`Q` 键）和「工」（`A` 键）等高频字。
若选 1，用户完整敲 `trnt` 时将**打不出「我」**——而 QQ五笔 在 `trnt` 下是把「我」放第 3 位的。
沉底既把噪声移出视野，又保留可达性。

实现上：`EnsureLevel1()` 在首次调用时扫描码长为 1 的记录建立集合（bin/tsv 两种模式各一条路径），
`IsLevel1Noise()` 判定"多键输入 + 单字 + 属于一级简码"，随后按 `Level1Mode` 跳过或沉底。

## 二·十八、四码后继续输入 = 顶字上屏（用户建议）

原来的实现：`TypeCode` 在码长已达 4 时直接 `Pass`，于是第 5 个键会被**原样透传给应用**
（等于在文档里打了个字母）——这是错的。

五笔习惯是"顶字上屏"：四码打满后继续输入，先把当前第 1 候选上屏，再用这个键开新的一轮组码。

状态机新增 `Act::CommitThenContinue`：

```
't' updated code=t
'r' updated code=tr
'n' updated code=trn
't' updated code=trnt       ← 满四码
'x' commit+cont code=x  COMMIT='特性'   ← 上屏第 1 候选，并以 x 开新码
```

顺带修了一个连带 bug：顶字上屏时 `m_composer.Code()` 已经变成**新码**，
如果还用它做词频学习，就会把旧词记到新码上。现在 `Outcome` 额外带出 `commitCode`（Reset 之前记下），
学习与上屏都用它。

TSF 侧的处理顺序也相应明确：先用 `CommitText(..., resetComposer=false)` 结束当前组合串并写入文本，
再用新码重新 `StartComposition`。

## 二·十九、设置界面（用户要求"放在设置里给用户选择"）

之前 `Level1Mode`/`SortMode` 只能手改 ini，太隐晦。现在提供独立设置工具 `panda-settings.exe`：

- 双击 `dist\settings.cmd`（或直接跑 exe）弹出设置窗口
- 选项：一级简码处理（不处理/隐藏/沉底）、候选排序（码短优先/纯词频）、
  中文标点、输出繁体、候选个数
- 保存写回 `%APPDATA%\PandaWubi\config.ini`

同时保留命令行用法，便于脚本与自检：

```
panda-settings.exe /dump                       # 打印当前设置
panda-settings.exe /set Level1Mode=1 SortMode=1  # 批量修改
```

### 两个实现细节

- 无参数启动时先 `FreeConsole()` 再建窗口，双击不会闪黑框；带参数时保留控制台输出，
  这样一个 exe 同时是 GUI 与 CLI 工具。
- 支持 `WUBI_INI` 环境变量覆盖配置文件路径——既是便携部署能力，也让自检能在工作区里验证写入
  （DSH 沙箱会拒绝其派生子进程写 `%APPDATA%`，返回 `ERROR_ACCESS_DENIED`，
  这曾让我误以为设置保存有 bug）。

## 二·二十、Ctrl 组合键被当成组码吞掉（用户报告的 bug）

现象：输入法激活时按 `Ctrl+C` 无法复制——输入法把 `C` 当成了组码。

原因：`OnKeyDown` 里判断组码时**没有检查修饰键**，字母键一律走 `IsCodeKey`。
更糟的是这个分支在"组码进行中"的路径里，所以只要有组合串，连 `Ctrl+V`、`Ctrl+Z` 也会被吃掉。

修法：把修饰键判定提到函数最前，顺序变成

1. `Ctrl+Shift+T/P`（我们的快捷键，组码中也生效）
2. **`ctrl || alt` → 原样交还应用**（`*pfEaten` 保持 FALSE）
3. 组码进行中 → 状态机
4. 标点接管 → 组码

日志新增 `pass-through: ctrl=1 alt=0 vk=0x43` 这样的行，便于确认按键确实交还给了应用。

> 附带好处：`Alt` 组合键（菜单访问键）也不会再被输入法拦截。

## 二·二十一、数字后的单次半角逗号/句号（用户需求）

需求：中文输入时符号转全角（空格除外）；但**前面刚输入数字**时，按 `,`/`.` 应输出**半角**，
且只此一次；该"待定"状态下按 `Esc` 取消它，并**拦截 Esc**（不发给应用）。

实现为一个可复用的状态机 `wubi::DigitPunctGate`（放在引擎头文件里，TSF 与 CLI 共用）：

| 事件 | 行为 |
|---|---|
| 数字键 | 进入待定 |
| 待定中 `,` / `.` | 输出半角 `,` / `.`，退出待定（单次） |
| 待定中 `Esc` | 取消待定，**吃掉 Esc** |
| 其它普通键 | 退出待定 |

TSF 侧要点：

- 待定判定放在 `OnKeyDown` 最前面（修饰键守卫之后），早于标点接管与组码
- 组码期间的数字是"选词"不是"输入数字"，所以组码路径会把待定清掉
- 开始组码也会清掉待定（上一字符不再是数字）
- 空格不参与标点映射（处理器本来就要求 `buf[0] > 0x20`），符合"除了空格"

### 二·二十一·一、为什么"逻辑对、真实按键却全角"（2026-12-09 用户报告）

现象：微信里输入 `3` 再打 `.`，出来的是全角 `。`。而 `gatesim` 一直是 PASS。

根因：**数字键根本没进 `OnKeyDown`**。TSF 的规矩是宿主先问 `OnTestKeyDown`（即 `WantsKey`），
答 `TRUE` 才把这一键转给输入法；不答就等于没看见。原来 `WantsKey` 只在"组码/便捷输入进行中"
声明 `0`–`9`，没组码时数字一律放行给宿主 —— 于是 `DigitPunctGate` 永远收不到 `NoteKey`，
`pending` 永远是 `false`，`.` 走普通标点映射变全角。

反过来，**一旦声明就必须自己上屏**：宿主把键交给输入法后不会再去插字，`OnKeyDown` 里只是记账、
`*pfEaten` 留 `FALSE`，实测数字整颗消失（`3.` 只剩 `.`）。

现在的做法：
- `WantsKey` 无条件声明 `0`–`9` 与小键盘 `VK_NUMPAD0`–`VK_NUMPAD9`（英文模式、CapsLock 让路的分支在它之前，不受影响）
- `OnKeyDown` 里数字由输入法自己 `CommitString` 上屏（`remember=false`：不进"最近上屏"、
  不进自定义词组的字符队列），成功后才 `pending = true` 并吞掉这一键
- 上屏失败（焦点在抖、拿不到编辑会话）就**不吞**，把键交回应用自己插 —— 宁可丢功能也不丢字符

回归：`tools/verify.ps1` 除了原来的 `gatesim`（纯逻辑），还加了四条走真实 TSF 按键的检查
（`3.`→`3.`、`3,`→`3,`、`12.`→`12.`、`3a.`→`3工。`），因为这次正是"逻辑绿、真机红"。

CLI 侧有对应模拟命令，便于回归：

```
$ wubi-cli qqwubi86.bin gatesim '3,'      # 3 -> 数字（待定）；, -> 半角 ','
$ wubi-cli qqwubi86.bin gatesim '3!,'     # Esc 被拦截；, -> 全角 '，'
$ wubi-cli qqwubi86.bin gatesim '3a,'     # 夹了字母 -> 全角 '，'
$ wubi-cli qqwubi86.bin gatesim '3.14'    # 3.14 -> 半角小数点
```

## 二·二十二、半角符号上屏后光标停在符号左边（用户报告）

现象：半角逗号/句号插入成功，但插入点停在符号**左侧**。

原因：`CommitString` 用的是 `ITfInsertAtSelection::InsertTextAtSelection(ec, 0, …)`。
文档里 flags=0 的"quirk"语义是"把插入点移到插入文本之后"，但**实际很多应用不会这么做**，
于是选区仍停在插入点之前——光标看起来"退了一位"。

修法：插入成功后，克隆插入范围、`Collapse(TF_ANCHOR_END)`，再用 `ITfContext::SetSelection`
显式把选区收拢到末尾：

```cpp
ITfRange* after = nullptr;
if (SUCCEEDED(r->Clone(&after)) && after) {
    if (SUCCEEDED(after->Collapse(ec, TF_ANCHOR_END))) {
        TF_SELECTION sel = {};
        sel.range = after;
        sel.style.ase = TF_AE_NONE;
        sel.style.fInterimChar = FALSE;
        ctx->SetSelection(ec, 1, &sel);
    }
    after->Release();
}
```

这条修复同时覆盖了中文标点（全角）路径，因为它走的是同一个 `CommitString`。

### 附带：编译戳

每次激活都会记一行 `build: Nov 16 2026 20:17:24`。
这一轮排查中曾误判"功能没生效"，实际是用户测试的程序里加载着**部署前**的旧 DLL
（已加载的 DLL 不会被替换，必须重启宿主进程）。有了编译戳就能一眼确认。

## 二·二十三、一级简码被"词频自学习"顶掉（用户报告）

现象：很多单键码打出来，一级简码不在首位。

排查：字典层 25 个一级简码**全部正确**（`lookup g` → 一 第一）。
问题出在用户词表 `%APPDATA%\PandaWubi\user.tsv`：

```
g	来	3000000      <- 学习结果把「一」顶到第 2
b	子	2000000      <- 把「了」顶到第 2
```

用户词在排序里无条件最优先，所以只要在一个单码上选过别的字，一级简码立刻掉位。
更糟的是这件事**会自我强化**：掉位后更容易被再次选到，权重继续涨。

修法两条：

1. `Dictionary::EnsureLevel1First()`：单码输入时，把该码的一级简码字强制提到首位
   （仅在"码短优先"模式；纯词频模式仍然严格按权重）。
2. 上屏学习**不再记录单码**（`code.size() > 1` 才学）。一级简码是固定约定，
   不应该被使用频次改写。

验证（用真实 user.tsv，25 个一级简码逐个比对，全部命中）：

```
usertest g -> 一 来(u) 不 到 下      # 学的「来」退到第 2
usertest b -> 了 子(u) 也 出 阿
usertest a -> 工(u) 区 东 世 或
```

回归用例落在 `tools\fixtures\user-level1.tsv`，已并入 `verify.ps1`。

### 附带：build.bat 被污染

排查中发现 `build\panda-settings.exe` 消失。原因是早前一次字符串替换在 `build.bat` 里
留下了两个多余的引号（`'echo === settings ===`），cmd 报错后跳过了那一步编译。
已清理，并在文档里记一笔：改批处理脚本时要检查引号是否成对。

## 二·二十四、简码优先级规则（用户定稿）

用户明确规则：**一级/二级/三级简码不该被词频顶掉；只有四码上屏的字词才考虑词频。**

落地为三条：

1. `EnsureExactFirst()`：输入长度 1–3 时，把**系统词库里码长等于输入长度的那条**提到首位。
   注意必须是"系统条目"——用户自造词即使码长相同也不算，否则学到的「来」(g) 会继续顶掉「一」。
2. `IsLevel1Noise()` 增加**精确匹配豁免**：输入长度 ≤3 且候选码正好等于输入时，
   不参与"一级简码隐藏/沉底"。否则 `aaa` 的三级简码「工」会被当成"一级简码噪声"隐藏掉
   ——这正是本轮实测到的 `工` 消失的真正原因（`Level1Mode=1`）。
3. 上屏学习只在 `code.size() == 4` 时记录。

各长度的实际效果（带高权重干扰用户词）：

```
g    -> 一 来(u) 不 到 下            # 学到 g->来 也顶不掉 一
aa   -> 式 戒(u) 区(u) 芽 苷          # 学到 aa->戒 也顶不掉 式
aaa  -> 工 区(u) 工艺 葡萄牙 工期      # 隐藏模式下精确匹配仍豁免
aaaa -> 恭恭敬敬 劳斯莱斯 花花草草 …   # 四码按词频/用户词自由竞争
```

### 已知取舍

三码就是完整码的字（如 `试 yaa`、`真 fhw`）在新规则下**不参与学习**，
因为无法从码长区分"三级简码"与"三码完整码"。它们的顺序由字典决定，
但精确匹配保护保证它们仍在该码首位。要放开需要再加"该词是否存在四码条目"的判断。

用户词表里 1–3 码的历史学习记录已清理（备份 `user.tsv.bak`）。

## 二·二十五、单键布局：1号一级简码，2号该键四次码（QQ五笔 行为）

用户指出 QQ五笔 的单键候选布局：按 `k` 时第 1 位是「中」（一级简码），第 2 位是「口」（`kkkk`）。

实现 `Dictionary::InsertKeyRepeat()`：

- 仅对 `input.size() == 1` 生效，且只在"码短优先"模式
- 取该键重复四次形成的码（`k` → `kkkk`），在字典里找精确匹配，选出权重最高且优先非用户词的条目
- 若该字与第 1 位的一级简码相同（`a`→本字 `工`、`w`→本字 `人`），跳过，不重复
- 否则插到第 2 位（先按词去重，避免同一字出现两次），并裁剪到候选上限

实测：

```
k -> 中 口 只          kkkk = 口
g -> 一 王 不          gggg = 王
t -> 和 禾 得          tttt = 禾
j -> 是 日 时          jjjj = 日
m -> 同 山 几          mmmm = 山
q -> 我 金 然          qqqq = 金
a -> 工 区 东          aaaa = 工，与一级简码相同 -> 跳过
w -> 人 他 个          wwww = 人，同上
```

四条已并入 `verify.ps1`。

## 二·二十六、分号/单引号选词 + Shift 切中英文（用户需求）

### 分号 = 第 2 候选，单引号 = 第 3 候选

组码期间在 `OnKeyDown` 里加了两个分支（`VK_OEM_1` = `;`，`VK_OEM_7` = `'`）：

```
khkh;  -> 上屏 踊跃（第 2）
khkh'  -> 上屏 跳跃（第 3）
```

这两个键在**非组码**时不拦截，所以标点接管开启时仍会输出 `；`/`’`。

### 单击 Shift 切换中英文

实现要点：

- `OnKeyDown` 里遇到 Shift 记 `m_shiftDown = true`，并**不拦截**该键（避免影响应用）
- 按下 Shift 期间若出现了其它键，置 `m_shiftUsed = true`（这样 Shift+字母不算切换）
- `OnKeyUp` 里若 `m_shiftDown && !m_shiftUsed` 则切换 `m_english`
- 切到英文时如果正在组码，先取消组合串，避免残留
- 英文模式下 `OnKeyDown` 在快捷键判定之后直接返回（不组码、不接管标点、全键直通）
- 状态提示复用候选窗显示单字「中」/「英」，**下一次按键时自动隐藏**（不用定时器）

日志会记录 `toggle english=0/1`，便于确认。

## 二·二十七、Z 键重复上一次上屏（QQ五笔 特性）

- `CommitText` 成功后把实际写入的文本存进 `m_lastCommit`（是转换过大写/繁体之后的最终文本）
- `OnKeyDown` 非组码路径里，`VK 'Z'` 且 `m_lastCommit` 非空 → 用 `CommitString` 重放该文本并吞掉按键
- 组码进行中不触发（组码分支更早返回）；英文模式下也不触发（英文模式在更早处直通）
- `z` 本来就不是五笔码键（`IsCodeKey` 只认 A–Y），所以不与组码冲突
- 没有任何上屏记录时按 Z 仍然原样输出字母 `z`

日志会记 `repeat last commit: N chars`。

> 注：这条行为只能真机验证。重启记事本后打一个词、再按 Z，应重复出同样的词。

## 二·二十八、Z 需空格上屏 + 分号便捷输入（用户需求）

### Z 改为"待定后空格上屏"

上一版 Z 是直接上屏；本版改成：

- 按 `Z` → 开始一个组合串，内容就是上次上屏的文本（候选窗同时显示该文本作为提示）
- 按 `空格`/`回车` → 上屏
- 按 `Esc` → 取消（组合串一并结束）
- 按其它键 → 放弃这次重复，**并继续按正常流程处理该键**（不会丢键）

### 分号="便捷输入"（数字转中文）

单按 `;`（非组码、非英文模式）不再输出分号，而是进入便捷输入：

- 继续按数字键 → 组合串显示数字，候选为三种形式：
  1. 逐位直读：`123` → `一二三`
  2. 进位读法：`123` → `一百二十三`
  3. 大写财务：`123` → `壹佰贰拾叁`
- `空格` 选第 1 个，`;` 选第 2 个，`'` 选第 3 个（与组码时的选词键一致）
- `退格` 删掉一位；`Esc` 或其它键退出便捷输入
- **还没输数字时再按一次 `;`** → 用户其实就是想要分号：退出便捷输入并上屏一个**全角分号 `；`**
  （中文标点关闭时输出半角 `;`）。因为分号被便捷输入吃掉了，这里是"补发"。
  `;;;` 则是"分号 + 重新进便捷输入"。

数字转换在引擎里实现为 `wubi::NumberForms()`，纯函数、可离线验证：

```
123         -> 一二三 / 一百二十三 / 壹佰贰拾叁
10          -> 一〇 / 十 / 壹拾
101         -> 一〇一 / 一百零一 / 壹佰零壹
100200      -> 一〇〇二〇〇 / 十万零二百 / 壹拾万零贰佰
100010001   -> 一〇〇〇一〇〇〇一 / 一亿零一万零一 / 壹亿零壹万零壹
```

实现规则要点：
- 4 位一组，组间按 万/亿 进位
- 组内缺位补「零」；低一组不足千位时也要补「零」
- 最高一组为 10–19 时，小写读作「十X」（十万、十二万），大写形式不省「壹」

## 二·二十八·五、组码不上屏（用户需求）

需求：组码阶段屏幕上不要出现字母（现在会先显示 `wqvb`，上屏后又被"你好"替换）。

改法：组合串（composition）始终留空，编码只交给候选窗顶部小框显示：

- `CTextService::UpdateCompositionText()` 传空串（原来传 `m_code`）
- 两处 `StartComposition(pic, m_code)` 改成空串：首键组码、以及"顶字上屏后继续组码"

影响面（都实测过）：简码/四码上屏、数字选候选、退格改码、Esc 取消、四码溢出顶字上屏
均正常；英文补全与便捷输入仍照旧显示输入内容（那是最终输出）。

代价：光标不再随组码右移（空组合串），候选窗固定贴在原光标处。

空码处理（`m_composer.Candidates().empty()`）：回车/空格 → `CancelComposition` 丢弃空码、不写文档；
字母 → 只 `m_composer.Reset()` 保留组合串、用新键重开（`Updated` 分支若发现没有组合串会补一个
`StartComposition`）；标点 → 先丢空码再只输出标点。这样不会出现"打错一串码就卡在那里只能按 Esc"。

配套：组码一个候选都没匹配到时，`ShowCandidateList` 不再整块隐藏，而是保留"只有编码框"的状态
（空候选列表，`ShowAt` 在编码也为空时才隐藏）。否则"组码不上屏 + 候选窗隐藏"会让屏幕一片空白，
用户不知道输入法是否还在工作。

## 二·二十九、便捷输入的选词改为字母（用户反馈）

问题：便捷输入里数字是"输入内容"，不能用数字选候选。

改动：

- 候选序号在便捷输入下改成 `a. b. c.`（`CCandidateWindow::SetLetterLabels`）
- `a` / 空格 → 第 1 个（逐位读法）
- `b` / `;` → 第 2 个（进位读法）
- `c` / `'` → 第 3 个（大写财务）
- 退出便捷输入或回到组码时，序号自动恢复成数字
- 单按 `;` 进入时立刻弹出提示框「便捷输入：请输入数字」，不再毫无反馈

### 这一轮暴露的流程问题

用户在 **DSH Desktop（pid 34272，12:33 启动）** 里测试，那个进程锁着几小时前的 DLL，
所以"分号没反应 / 四码自动上屏不对"都不是新代码的问题。已加载的 DLL 不会被替换，
必须重启宿主进程才能换新版；`explorer` 这类系统进程不能随便重启。

结论：**新功能一律在新建的记事本里验证**，并在日志里核对 `build:` 编译戳。

## 二·三十、Z 待定时不要往文档里写字（用户反馈）

第一版实现是"按 Z 就创建组合串并把上次的文本写进去"，逻辑上正确（日志证明空格才 CommitText），
但**文字已经出现**在文档里（组合串没有可见下划线时和已上屏没有区别），用户看到的就是"没按空格就上屏了"。

改为：

- 按 `Z`：**完全不碰文档**，只在候选窗显示提示「空格重复：<上次内容>」
- 按 `空格`/回车：这时才用 `CommitString` 写入文档
- 按 `Esc`：仅清状态、隐藏提示
- 按其它键：清状态后继续正常处理该键

日志相应改为 `repeat pending: N chars (waiting for space)`，可与 `CommitText` 时间戳对照。

## 二·三十一、改名 Panda五笔 + 图标 + 托盘 + 候选框美化

### 改名

源码里 5 处 `QQ五笔替代输入法` 全部改为 `Panda五笔`（TSF 描述、自检输出、设置窗口标题）。
注意：**语言栏里显示的名字存在 HKLM**，要在名称上生效需要以管理员重跑一次 `dist\register.cmd`。

### 图标

`tools\make-icon.ps1` 用 GDI+ 现画再手工封装 ICO（不依赖外部库）：

- 设计：深蓝→青绿渐变圆角方块 + 白色「五」+ 右下角金色「PP」角标
- 尺寸：16/24/32/48/64/128/256（≤128 用 BMP 载荷，256 用 PNG 载荷）
- 产物：`dist\panda.ico`（约 110KB）

### 托盘程序 `ppwubi-tray.exe`

原生 Win32，常驻托盘：

- 左键单击/双击 → 打开设置
- 右键菜单：设置 / 关于 / 退出
- 监听 `TaskbarCreated` 消息，资源管理器重启后自动重新挂载图标
- 互斥体保证单实例
- 图标优���从同目录 `panda.ico` 加载（多尺寸），失败回退系统默认图标

启动方式：双击 `dist\tray.cmd`（可放进启动目录）。

### 候选框美化

| 项 | 改动 |
|---|---|
| 阴影 | 窗口类加 `CS_DROPSHADOW` |
| 背景 | 纯白 → `#FCFCFD` |
| 边框 | `GRAY_BRUSH` → 1px `#D6D8DC` 细边 |
| 序号色 | `#808080` → `#96989E`（更浅） |
| 词条色 | 纯黑 → 首选 `#143C78` 深蓝，其余 `#1C1C20` |
| 字体 | Microsoft YaHei → Microsoft YaHei UI（ClearType） |

## 二·三十二、组码中按符号：先上屏 1 号候选（用户需求）

需求：组码时输入符号，应先把当前 1 号候选上屏，再输出符号；`;` 与 `'` 例外（它们用于选第 2/3 候选）。

实现（`OnKeyDown` 组码分支）：

- `;` → 选第 2；`'` → 选第 3（保留）
- `-` / `=` → 上下翻页（**从 `,` / `.` 移过来**，因为用户要求 `,` `.` 也按符号处理）
- **其它可打印符号** → `SelectBest()` 提交 1 号候选，随后按标点表输出该符号（标点接管关闭时输出原字符）
- `Esc` 取消、`退格` 删码不变

### 顺带修掉一个键泄漏

原来翻页键在"没有下一页"时状态机返回 `Pass`，而 `handle()` 的 `default` 分支不设置 `*pfEaten`，
于是 `,`/`.` 会漏给应用 → 应用插入字符 → TSF 终止组合串（日志里表现为
`OnKeyDown vk=0xBE ... code=pfwg` 紧跟 `OnCompositionTerminated: code=pfwg`）。

修法：`default` 分支也置 `*pfEaten = TRUE`——进入组码后，这些键都属于输入法，不该漏出去。

## 二·三十三、特殊码：date / time / week（用户需求）

打 `date` / `time` / `week` 直出日期时间，格式与 QQ五笔 对齐：

```
date:  2026.11.17
       2026年11月17日
       2026-11-17
       二〇二六年十一月十七日

time:  10:51:35
       2026年11月17日 10:51:35
       2026年11月17日, AM 10:51:35
       二〇二六年十一月十七日 10:51:35
       2026-11-17 10:51:35

week:  星期二
       二〇二六年十一月十七日 星期二
       2026年11月17日 星期二
```

实现分三层：

1. 引擎 `DateTimeCandidates(kind, y,m,d,h,mi,s,weekday, out)` —— 纯函数，时间由调用方传入，
   因此可以离线验证（`wubi-cli special date|time|week`，可带固定时间戳）。
2. `Composer::SetSpecialProvider()` —— 组码到 `date/time/week` 时优先用这个回调的候选，
   否则再查字典。上屏/选词/翻页逻辑完全复用。
3. TSF 在 `EnsureComposer()` 里安装 provider，用 `GetLocalTime()` 取当前时间。

细节：
- 12 小时制的 `AM/PM` 与 `12:05` 这种边界已处理（0 点显示 AM 12:05）
- 月/日的中文读法用「十一、二十、二十三」，年份逐位「二〇二六」
- 特殊码优先于字典和用户词——即使用户词表里误学了 `date -> 春花秋月` 也不会干扰

## 二·三十四、锁定标记 + 托盘状态（用户反馈）

### Ctrl+数字 提频（已生效）

组码满四码时 `Ctrl+数字` 把第 N 个候选提到首位，并把权重设为「当前最高 + 1」写回用户词固化。

### 候选框标记

只有**人工强制指定**的候选（自造词 `Ctrl+=`、自定义短语）才加记号：**词尾一个小淡蓝色 `*`**
（约为正文 60% 的字号，`RGB(0x6F,0xA8,0xD8)`；选中项用更亮的天蓝 `RGB(0xD8,0xEA,0xFA)`）。
词频自学习把某个词顶到前面时**不加任何记号**——那是输入法自己学的，不该打扰用户。

```
1.踊跃*   2.跟踪   3.跳跃 …
```

判定：`Candidate::IsPinned()` = `user && weight >= kPinnedWeight`（`0x7FFFFFFF`）。
自造词与自定义短语写入 user.tsv 时都用这个权重（`2147483647`），自学习只在普通权重上做加法。

### 托盘图标（先前失败的真正原因）

排查结论：`Shell_NotifyIcon` 返回 `ACCESS_DENIED(5)`，但**不是权限策略**——是 `dist\` 目录及其中所有文件
被我（沙箱进程）创建时继承了 **Low 完整性标签**，导致托盘进程以 low integrity 运行，
既无法给 medium 的 Explorer 发消息，也写不了用户目录。

修复：`icacls "dist" /setintegritylevel (OI)(CI)Medium /T` 递归改为 Medium。

修复后的真实日志：

```
env session=1 integrity=0x2000     ← 不再是 0x1000(Low)
NIM_ADD attempt=1 ok=1 err=0       ← 成功
NIM_SETVERSION ok=1 err=0
```

> 教训：在沙箱/低权限环境里产出并分发 Windows 可执行文件时，必须检查并修正文件完整性标签，
> 否则用户侧会出现"莫名权限失败"。

## 二·三十五、语言指示器显示自定义图标（成功方案，查文档后定案）

目标：`Win+Space` 切换输入法时，任务栏/输入指示器显示 Panda五笔 的图标，而不是「简体」两个字。

### 先排除的两条错路

| 尝试 | 结果 |
|---|---|
| 用**通知区托盘图标**来指示 | 用户明确否定：那是 trayicon，不是语言指示器 |
| 注册 `IconFile` 到 DLL + `AddLanguageProfile` | 仍显示「简体」 |
| 实现 `ITfLangBarItemButton` + `ITfLangBarItemMgr::AddItem` | 真实应用里一律 `AddItem failed hr=0x80004005`（Win11 语言栏默认关闭，管理器拒绝条目） |

### 成功的三步（依据 [msime-windows PR #863](https://github.com/metasequoiaime/msime-windows/pull/863)）

1. **`ITfInputProcessorProfileMgr::RegisterProfile` 带图标注册**（不是只写注册表）：
   ```cpp
   pm->RegisterProfile(CLSID_PandaWubi, kLangId, GUID_WubiProfile,
                       desc, (ULONG)wcslen(desc),
                       iconFile.c_str(), (ULONG)iconFile.size(), 0,  // index 0 = .ico 第一组
                       nullptr, 0, TRUE, 0);
   ```
2. **图标必须是固定路径的独立 `.ico`**，不能指向 DLL：
   - 取 `dist\panda.ico`，找不到才回退 DLL + 内嵌资源索引
   - 原因：DLL 路径随版本变化；任务栏某次取不到图标就**缓存「简体」直到 Explorer 重启**
3. **补注册 TIP 能力类别**（原来只有 `TIP_KEYBOARD`）：
   ```cpp
   cm->RegisterCategory(CLSID_PandaWubi, GUID_TFCAT_TIP_KEYBOARD,            CLSID_PandaWubi);
   cm->RegisterCategory(CLSID_PandaWubi, GUID_TFCAT_TIPCAP_IMMERSIVESUPPORT,  CLSID_PandaWubi);
   cm->RegisterCategory(CLSID_PandaWubi, GUID_TFCAT_TIPCAP_SYSTRAYSUPPORT,    CLSID_PandaWubi);
   ```

注册后必须**重启资源管理器**，否则任务栏仍用上次缓存的「简体」。

最终日志：

```
RegisterProfile icon=D:\MobileSync\hanfu\src\wubi\dist\panda.ico
RegisterProfile(icon) hr=0x00000000
RegisterCategory: keyboard=0x0 immersive=0x0 systray=0x0
```

图标成功显示在输入指示器上（用户确认）。

> ⚠️ 维护要点：`dist\panda.ico` 现在是注册表里被引用的**固定路径文件**。
> 删除它或移动 `dist` 目录，图标会退回「简体」，且需要重启资源管理器才能恢复。

## 二·三十六、中/英切换的状态提示（查开源实现后定案）

### 两条路都验证过

| 尝试 | 结果 |
|---|---|
| 切换时改写 `dist\panda.ico` 文件内容（路径不变） | **无效**：shell 缓存的是图标句柄，不重读文件 |
| 写入 TSF 隔间 `GUID_COMPARTMENT_KEYBOARD_OPENCLOSE` / `INPUTMODE_CONVERSION` | 写入成功（`hr=0x0`），但**系统指示器不刷新** |

### 开源的结论

参考 [msime-windows PR #504](https://github.com/metasequoiaime/MSIME-Windows/pull/504) 的注释：

> Only explicit user actions call this: shortcuts (including the system Ctrl+Space toggle), Caps Lock,
> and moving focus into another text field.

也就是说：**只有"系统自己"处理的中/英切换（如 Ctrl+Space）才会让 Windows 更新指示器**；
输入法自己写的切换，系统不刷新。所以开源实现都改为**自己画一个光标旁的状态徽标**。

### 我们的实现

- 隔间写入保留（`OPENCLOSE` + `CONVERSION`），保证与系统状态一致
- 另外在光标旁显示**纯文字徽标**「中」/「英」：
  - 复用候选窗，但 `SetPlain(true)` → **不显示序号**（避免被误认为候选词）
  - `ShowBriefly(rect, 700ms)` → 700ms 后由 `WM_TIMER` 自动隐藏
  - 显示真实候选时 `SetPlain(false)` 恢复数字序号

## 二·三十七、大写字母自动进英文 + 英文单词补全（用户需求）

需求：
1. 正常输入时打**大写字母**（Shift+字母 或 CapsLock）→ 自动进入英文模式，并随输入提示合法英文单词
2. **便捷输入（分号）模式**下打字母 → 也转入英文模式

### 词表来源

从 QQ五笔 的 `engcore.dat`（魔数 `NEPQ`）提取。格式是**长度前缀的 ASCII 串**：

```
06 41 61 63 68 65 6E   ->  "Aachen"
03 41 41 46            ->  "AAF"
```

解析后得到 45,535 个词，写入 `data\eng_words.txt`（437 KB）。

### 排序策略

词表本身是字母序、无词频。为了让常用词优先，`EnglishDict::Suggest()` 的排序是：

1. 内置常用词表（~300 高频词）优先
2. 词更短的优先
3. 字母序

效果：`hel → help hello held …`、`compu → computer compute computers …`。

> 注意：必须**先收集全部匹配项再排序截断**——一开始在收集阶段就用 limit 截断，
> 导致 hello 排在 9 名之外被丢掉。

### 提示框别再挂上一次的组码

`ShowCandidateList()` 统一处理"非组码的提示"（便捷输入、Z 重复、自定义词组、中/英徽标）：
进入时如果当前没有组合串（`!m_comp`），就把顶部编码框清空，否则按分号进便捷输入时
框里还留着刚才那个字的编码（用户实测发现）。便捷输入自己也有组合串（数字），
所以在 `RefreshQuickCandidates()` 里单独再清一次。

### 性能：Shift+字母第一下曾经卡 440ms

用户反馈"按 Shift+字母要顿一会儿候选窗才出来"。打点测出耗时全在 `Suggest()`：第一次 439.9ms。

原因：`IsCommon()` 每次都 `LowerAscii(word)` 再和 ~300 个常用词逐个比较，而它在排序比较器里
被调用——单字母前缀能匹配到 4000 个词，排序约 4.8 万次比较，等于 **1900 万次字符串分配**。

改法：

1. 常用词表一次性灌进 `unordered_set`，判定变成一次哈希查找；
2. 收集阶段就把每个词的**小写 key / 长度 / 是否常用**算好存进 `Hit`，比较器只看结构体字段；
3. 顺带修掉的显示问题：词表里 `An/an`、`Word/word` 两种写法会让同一候选出现两次，
   改成按小写 key 去重（同 key 保留全小写那条），比较器最后再用小写 key + 全小写优先做 tiebreak。

结果：`suggest` 439.9ms → 0.4ms（后续 0.0ms），首键总延迟约 20ms（其余是 TSF 组词会话）。
`panda-cli <dict> engsuggest <eng_words.txt>` 里有回归测试：排序用例 + 重复候选检查 + 200 次计时。

### TSF 接入

- 启动时从 `<DLL目录>\data\eng_words.txt` 载入（`eng load: words=45535`）
- 大写字母且未组码 → `SetEnglish(true)` + 开始组词
- 英文模式：字母继续组词、**空格 = 选第 1 个候选补全并补空格**、**回车 = 原样上屏不补全**、
  数字选候选、退格删字母、Esc 取消、其它键先把当前词上屏再放行
- `EngUpdate` 里 `m_candWnd.SetCode(m_engTyped)`：候选窗顶部小框显示**实际敲入的样子**（含大小写），
  不再是上一段中文组码；上屏/取消时清空，避免下次复用时残留
- 没有匹配单词时**不隐藏候选窗**：`RecalcAndResize` 支持"只有顶部小框、没有候选行"的布局
  （宽度按当前输入文本量算，不画翻页箭头和熊猫装饰），`ShowAt` 也不再因为 items 为空而隐藏
- 便捷输入模式下按字母 → `ExitQuick` + 进英文 + 开始组词

## 二·三十七·五、悬浮状态栏又变多了（第二次复发，根因：跨线程 Destroy）

现象：桌面上又同时挂了 3–5 条「中 简 ⚙」（当时还带着 ，。 那一格），其中 explorer 一个进程里就有 5 条。

排查：
- 每个进程只加载了 1 份 `panda_tsf.dll`（`Process.Modules` 确认），所以不是多份静态变量；
- 12 条栏窗口的 `GWLP_USERDATA` 全非 0，说明它们不是"USERDATA 被清零的幽灵"，而是真的被
  `Create()` 建出来的窗口。

根因：`Deactivate()` 很可能跑在**另一个线程**上（TSF 的线程模型），而 `DestroyWindow` 只能在建窗线程调用。
旧代码的 `Destroy()` 顺序是：

```
KillTimer → SetWindowLongPtr(USERDATA, 0) → DestroyWindow（失败）→ PostMessage(WM_CLOSE) → hwnd_ = nullptr
```

一旦 `DestroyWindow` 失败：
1. `hwnd_` 被置空，但窗口还在 → 下一次 `Activate` 的 `Create()` 看到 `hwnd_ == nullptr` 又建一条；
2. 计时器已被 `KillTimer`，`WM_CLOSE` 若没被处理，这条窗口就永远留着、也不再自检；
3. 反复激活/切换 → 一个进程里堆出好几条。

修法：
- `Deactivate` 不再销毁窗口，只 `Show(false)`；窗口留着，它的 500ms 计时器继续做"前台自检"，
  切到后台自动隐藏；
- `Destroy()` 变成线程安全版：不是建窗线程就只隐藏、**不**清 `USERDATA`、**不**把 `hwnd_` 置空；
- `Create()` 自愈：`hwnd_` 已失效就当作没建；建窗前/建窗后各扫一遍同进程的同类窗口并 `WM_CLOSE`
  （`CloseStrayBarsInProcess`），保证一个进程最多一条栏。

清理工具：`tools\hide-stale-bars.ps1 -Close`（直接 WM_CLOSE 掉所有残留栏；下次激活会重建一条）。

## 二·三十七·六、Z 菜单（最近 4 次上屏 + 版本号）与设置即时生效

### Z 菜单

需求：按 Z 时把"前 4 次输入（倒序）"作为 4 个选项，第 5 项是版本号（显示成 `熊猫五笔v1.0.0`）。

- `m_recentCommits`（最多 4 个，旧的在前，连续的同一个词只记一次）在 `CommitText`/`CommitString`
  里通过 `RememberRecentCommit()` 维护；
- 按 Z（无 Shift、不在组码/英文/便捷输入中）→ 组装 `m_zItems` = 最近 4 条倒序 + `PANDA_WUBI_VERSION_FULL`（`熊猫五笔v1.0.0`），
  用 `ShowCandidateList` 显示，进入 `m_zPending`；
- `空格`/`回车` 选第 1 项、`1`–`5` 选对应项、`Esc` 取消；选中的内容 `CommitString` 上屏并记入历史。
- 按 Z 时会开一个空组合串，选完/取消再收掉：这样选词期间的 `WM_CHAR` 会被组合吸收，
  不会在菜单关闭后往文档里漏一个数字（实测简易测试宿主里确实会漏）。
- 版本号在 `src/tsf/panda_version.h`：`PANDA_WUBI_VERSION` 是纯数字，`PANDA_WUBI_VERSION_FULL` 是展示用的 `熊猫五笔v1.0.0`；报问题时让用户按 Z 看一眼即可。

代价：`z` 变成菜单键，以 z 开头的编码（dz/sfz）在"有历史"时打不出来——与之前的 Z 重复行为一致。

### 设置即时生效（消息通知，不是轮询文件）

需求：改完设置立刻生效，不要求用户重启应用。

- `src/tsf/ipc.h` 里定义 `PandaReloadMessage()`（`RegisterWindowMessageW("PandaWubi.ReloadSettings")`，
  两端拿到同一个 id，跨进程可 `PostMessage`）；
- 设置窗口保存（GUI 或 `/set`）后 `NotifyReload()`：枚举 `PandaWubiStatusBar` / `PandaWubiCandidateWnd`
  窗口逐个 `PostMessage`；
- 输入法侧：`StatusBar::WndProc` 收到消息 → `RequestSettingsReload()` → `g_reloadPending = 1`
  并立刻让状态栏拥有者实例 `ReloadSettingsNow()`（重读 ini + `ApplySettings()` + 刷新候选）；
- 其它实例/线程在下次按键时看到 `g_reloadPending` 也会重载（`MaybeReloadUserWords()` 里消费）。

一开始写的是"轮询 config.ini 修改时间"，用户指出应该由设置窗口发消息——消息方案更省、
也不依赖文件时间戳精度，已改过来。

## 二·三十七·七、悬浮栏去掉「全角/半角」格 + 位置兜底

用户要求：悬浮栏上那个「，。」（中文标点 / 全角半角）开关没有意义 —— 需要半角直接切英文模式即可。

- `StatusBar::Layout()` 段数从 5 段（手柄/中英/简繁/标点/设置）减到 4 段，宽度 76→46（逻辑像素）；
- `Paint()` 只画 3 个文字段；`SetState(english, trad)` 不再带 punc 参数；
- 右键菜单去掉「中文标点」，变成：中文输入 / 简繁输出 / 设置… / 版本号；
- 点击索引随之变化：0=中/英、1=简/繁、2=打开设置、3=关于（原来 2 是标点、4 是关于）。

> 中文标点仍然可以在设置窗口里改，也保留 `Ctrl+Shift+P` 临时切换 —— 只是不再挂在悬浮栏上。

顺带修掉一个位置 bug：`StatusBar::Show()` 原来直接用 config.ini 里存的 `[Bar] X/Y`。
实测存过 `6136,3091`（来自别的分辨率/已拔掉的显示器），整条栏落在所有屏幕之外，用户以为"没了"。
现在先用 `MonitorFromPoint(..., MONITOR_DEFAULTTONULL)` 判断这个点在哪块屏上：
不在任何屏 → 回默认右下角；在屏上 → 夹进该显示器的工作区。实测坐标从 6136,3091 回到 3633,2009。

## 二·三十七·八、悬浮栏加产品 Logo；保存提示不再要求重启

- 悬浮栏最左边原来是三条短横线（拖动手柄），现在换成**产品 Logo**：
  `StatusBar::LoadIcon_()` 按"与输入法指示器相同的顺序"找图标 ——
  DLL 同目录 `panda.ico` → `%LOCALAPPDATA%\PandaWubi\panda.ico` → DLL 内置图标（资源 1）；
  左侧那一格宽度 10→24（逻辑像素），图标 18px，仍是拖动区。
- 设置窗口保存后的提示改了：原来写"新设置对之后启动的程序生效；已打开的程序需要重启才会重新读取"，
  现在是"已保存，并已通知正在运行的输入法立即生效（不需要重启任何程序）"；
  切换数据目录的提示也去掉了"需要重启"。

## 二·三十七·九、主题（熊猫 / 狸花猫 / 中华田园犬 / 丹顶鹤）

需求：熊猫保持默认，另有狸花猫、中华田园犬两套主题。

- 配置项 `Theme=panda|cat|dog|crane`（默认 panda，未知值归一成 panda）；
- 图标来源都是用户给的 AI 图（2048²）：用 `System.Drawing` 裁出头像、套圆形羽化 alpha，
  再交给 `tools\make-ico.ps1` 生成 6 个尺寸的 ico；同一张 PNG（256²）作为候选窗右下角装饰图。
  田园犬那张先**左右镜像**（改成向左奔跑）再裁；丹顶鹤那张同样先镜像（原本朝右，镜像后朝左）；
- **四套主题的装饰图都是整幅场景、统一 192×192**（与 `panda_bamboo.png` 同尺寸/同占比）：
  熊猫=熊猫+竹子；狸花猫=猫扑蝴蝶；田园犬=叼骨头坐着的小狗（第二版换的图）；丹顶鹤=鹤+小鱼+荷叶（镜像后朝左）。
  `tools\make-theme-art.ps1` 负责抠图 —— 区域生长（相邻像素色差 `< -Tol` 才继续，能吃掉天空/水面渐变）、
  缩到 700²，从四边洪水填充删掉浅色背景（主体的白毛被轮廓围住，不会被误删），
  连通块过滤丢掉草叶/小花等小碎片，3×3 羽化 alpha，按内容裁边后缩到 256²；
  这样贴在候选窗右下角的效果和 `panda_bamboo.png`（熊猫+竹子）一致。
- 资源 id：`3 RCDATA panda_bamboo.png`、`4 RCDATA cat_art.png`、`6 RCDATA dog_art.png`、
  `8 RCDATA crane_art.png`；图标 `1 ICON panda.ico`、`5 ICON cat.ico`、`7 ICON dog.ico`、
  `9 ICON crane.ico`；
- 生效点：悬浮栏 Logo（`StatusBar::SetIconFile`）、候选窗装饰图（`CCandidateWindow::SetArtId`
  → `LoadArtFromResource(3|4|6)`）、语言栏项的图标资源（1=熊猫 5=猫 7=狗）、
  注册表里输入指示器的 `IconFile`（HKCU，写失败不影响别的）；
- 切换路径与别的设置一样：保存 → 发 `PandaReloadSettings` → `ReloadSettingsNow()` → `ApplySettings()`。

### 踩到的两个坑

1. **装饰图缓存只按"有/没有"缓存**：`LoadArtFromResource` 原来用单个 `g_artBitmap`，第一次预热
   （panda, id=3）之后，切主题再要 id=4 仍然返回熊猫。改成按 id 缓存（`g_artCache[8]`）。
2. **`inst_` 为空时加载图标会拿到宿主 exe 的目录**：`ApplySettings()` 在 `SharedBar().Create()` 之前跑，
   那会儿 `inst_ == nullptr`，`GetModuleFileNameW(nullptr,...)` 返回的是 host 的 exe 路径，
   于是在 host 目录找不到 cat.ico，反而回落到 `%LOCALAPPDATA%\PandaWubi\panda.ico` ——
   表现就是"切了主题但 Logo 还是熊猫"。改成：`SetIconFile` 在 `inst_` 为空时只记名字，
   等 `Create()` 里拿到 DLL 句柄再加载。

## 二·三十七·十、丹顶鹤主题：候选窗底部整幅风景条

需求：把这套主题的整张风景图（3072×768）当"底图"放在候选框最下方，右对齐+底对齐，不要抠图；
并且整个候选窗的色调要跟画面融合。

- 新资源 `10 RCDATA "crane_band.png"`（1536×768，晨雾荷塘）、`11 RCDATA "cat_band.png"`（1536×576）、`12 RCDATA "panda_band.png"`（768×1367，竖图）、`13 RCDATA "dog_band.png"`（1344×1008）；四个主题下 `SetArtId(0)` 关掉角落小图，
  改调 `SetBottomBand(10, 130)`（130 = 条带最大高度，逻辑像素）；
- `RecalcAndResize()` 按图片比例算条带高度 `bandH_ = width_ * H / W`，超过上限就截到上限，
  并把 `height_` 加上 `bandH_` —— 条带是真占位，不压候选文字；没有候选行的"只显示编码"状态不画条带；
- `Paint()` 里 GDI+ 等比放大到铺满 (W × bandH_)，**右对齐 + 底对齐**（`x = W - dw, y = H - dh`），
  超过条带的部分从上面裁掉；
- 配色：`ApplySettings()` 里判断"用户颜色是否还是出厂默认"（0xF7F9FC/0x202028/0xA8CDA8），
  是则换成画面配色 —— 背景 #D3E9E6（取画面天空色，条带上沿与窗口背景几乎无缝）、
  文字 #243632、边框 #8FB8B0；改过颜色就完全尊重用户设置。

实测：竖排（669×634，窗口不再变高）图片贴在下方、文字压在上面且可读，接缝不可见；横排时按高度对齐（不会把画裁掉）。

## 二·三十七·十一、全系统只留一条悬浮栏（跨进程"让位"协议）

现象：TSF 会给每个宿主进程各加载一份 DLL，每份都建一条栏；光靠"非前台就隐藏"不够 ——
有些宿主的 TSF 线程/计时器停了，那条栏就永远留在桌面上（实测同一个位置叠了 2 条可见，
其中一条是 DSH Desktop 的僵尸栏，`PostMessage` 过去它根本不 hide，但 `SendMessageTimeout` 回 1，
说明线程还在、只是跑的是旧 DLL）。

做法（`StatusBar::YieldOtherBars`）：
- 本进程的栏**显示出来的那一刻**，枚举所有 `PandaWubiStatusBar` 窗口，跳过自己和同进程的；
- 对每条：先 `PostMessage(PandaBarYieldMessage())`（配对端会自己 `SW_HIDE`，优雅），
- 再直接 `ShowWindow(w, SW_HIDE)`（跨进程隐藏顶层窗口是允许的；**不能** `DestroyWindow` ——
  那正是之前炸出十几条幽灵栏的根因）。这样即使对方是旧 DLL、或者计时器已经停了，也能压下去；
- 可见期间每 5 个计时器 tick（~2.5s）再压一次，防止别人的栏又冒出来；
- 自己只在"前台窗口属于本进程"时才显示（`ForegroundIsSelf()`），所以两边的判定不会打架。

实测：两个 tsf-host 交替抢前台，任意时刻全系统只有一条栏可见；DSH Desktop 那条旧僵尸栏
被新进程一压就隐藏了。

## 二·三十八、按应用使用不同配置（[app:<exe>]）

需求：同一个输入法，A 程序用简体、B 程序用繁体（而不是切换输入法本身）。

### 实现

配置加载多了一个参数：宿主进程的可执行文件名（小写）。

```cpp
m_settings = wubi::LoadSettings(GetConfigPath(), HostAppName());
```

`HostAppName()` 用 `GetModuleFileNameW(nullptr, ...)` 取**当前进程**（也就是宿主程序）的 exe 名。
`LoadSettings(ini, appExe)` 在读完 `[Config]` 后，依次套用：

1. `[app:*]` —— 通配规则，对所有程序生效
2. `[app:<appExe>]` —— 具体程序，覆盖通配

小节里没写的键保持原值（把"当前值"作为 `GetPrivateProfileIntW` 的默认值即可）。

### 配置示例

```ini
[Config]
CandVertical=1
CandCount=9
TradChinese=0

[app:notepad.exe]
TradChinese=1          ; 记事本用繁体
CandVertical=0         ; 横排候选
CandCount=5

[app:*]
Level1Mode=0           ; 所有程序都隐藏一级简码
```

### 验证

`wubi-cli appcfg <ini> <exe>` 打印该 exe 的最终生效值（不再启动 TSF，纯离线）。

日志里每次激活都会记录：

```
app config: exe=notepad.exe trad=1 punc=1 vertical=0
```

### 注意

- 每个进程各读一次配置，所以**改完配置要重启宿主程序**（DLL 已加载的进程不会重读）
- `TradChinese` 等值在激活时应用到实例，所以同一程序的不同窗口行为一致

## 二·三十九、候选框外观可配置（字号 / 背景色 / 内框凹陷）

### 配置项

| 键 | 默认 | 说明 |
|---|---|---|
| `CandFont` | 14 | 字号（pt），范围 8–24，原来写死 15 |
| `CandBgColor` | `#F7F9FC` | 背景色，支持 `#RRGGBB` / `0xRRGGBB` / 十进制 |
| `CandInset` | 1 | 内框凹陷效果开关 |

三个键同样支持放进 `[app:<exe>]` 小节，按程序区分外观。

### 每按一键闪一下（用户反馈）

组码时每敲一个键候选框都"闪一下"。四个原因叠在一起，逐个修掉：

1. `ShowCandidateList()` 开头有一句 `m_candWnd.Hide()`——组码阶段每键都走这里，
   hide → 立刻 show 就是肉眼看到的那一下闪。现在只在真正需要隐藏时才隐藏。
2. `ShowAt()` 无条件 `SetWindowPos(..., SWP_SHOWWINDOW)`：内容一变（候选数/编码宽度）窗口尺寸就变，
   每次都是一次"移动+缩放+重绘"。现在先比较几何，位置尺寸都没变就只 `InvalidateRect`。
3. `InvalidateRect(..., TRUE)` 会先擦背景再重画：擦完到重画之间就是一片空白。
   改成 `FALSE`（`Paint()` 自己会填满背景），并在 `WM_PAINT` 里**双缓冲**（内存位图 + `BitBlt`）。
4. 中/英状态提示的 700ms `kBriefTimerId` 定时器：提示出现过之后如果立刻开始组码，
   定时器会在组码中途把窗口藏掉。`SetItems()` 里补 `KillTimer`。

另外实测采样（25ms 一次看 `IsWindowVisible`）：组码全过程可见性只翻转 1 次（从隐藏到显示），
不再逐键 hide/show。

### 绘制

`Paint()` 里：

1. 先用 `bgCol_` 填充背景
2. 画 1px 外框（RGB 206,209,214）
3. `inset_` 打开时，在内缩 2px 的矩形上画"左上暗、右下亮"两条折线：

```
左上：RGB(198,201,207)   右下：纯白
```

这是经典的 3D 内凹画法，不需要额外控件，也不引入主题依赖。

### 设置界面

`panda-settings.exe` 新增三项（窗口加高到 560）：

- 候选框字号（8-24）
- 背景色（#RRGGBB）
- 内框凹陷效果（勾选框）

保存后写入 `[Config]`，`CandBgColor` 以 `#RRGGBB` 形式回写，便于手改。

### 验证

`wubi-cli show <ini>` 会打印最终生效值：

```
... CandFont=12 CandBgColor=#F2F6FB CandInset=1
```

## 二·四十、多词库切换（DictFile）—— 用于对比手感

### 配置

```ini
[Config]
DictFile=qqwubi86.dict.tsv     ; 默认：Rime + QQ 合并
; DictFile=dict-rime.bin       ; 纯 Rime（136,235 条）
; DictFile=dict-qq.bin         ; 纯 QQ（11,462 条）
```

也支持放进 `[app:<exe>]` 小节，让不同程序用不同词库。

### 界面

设置窗口新增「词库（data 目录）」下拉框，自动枚举 `data\*.tsv` 与 `data\*.bin`。

### 词库是怎么切出来的

合并库 `qqwubi86.dict.tsv` 的第 4 列是来源：

```
code	word	weight	source
wqvb	你好	70500000	rime
...
```

按 `source` 分组即得两个变体（`dict-rime.bin` / `dict-qq.bin`），再用
`panda-cli <tsv> pack <bin>` 打包成 mmap 可用的二进制。

### 实测差异（同一批码）

| 码 | 纯 Rime | 纯 QQ |
|---|---|---|
| `wqvb` | 你好 / 您好 / 𠛈 | **无候选** |
| `khkh` | 跟踪 / 踊跃 / 跳跃 | 中路 / 嘘嘘 / 足足 / 跑跑 |

结论：Rime 词频（来自 Google 词频）更贴近现代书面语，QQ 词库更偏口语短词。
用户可据此选默认。

## 二·四十一、输入指示器图标：最终可用方案（实测结论）

### 排查过程（三个坑叠加）

| # | 现象 | 根因 |
|---|---|---|
| 1 | 指示器显示「简体」 | `IconFile` 被 **32 位 regsvr32 最后执行**覆盖成 `panda_tsf32.dll` |
| 2 | 改成 `panda.ico` 仍不显示 | **`panda.ico` 只有 23 字节**（生成脚本的 byte[] 展开 bug），是坏文件 |
| 3 | 文件修好后仍不显示 | 图标放在**深层路径** `D:\MobileSync\hanfu\src\wubi\dist\`，指示器读不到 |

### 可用组合

```
IconFile  = %LOCALAPPDATA%\PandaWubi\panda.ico
IconIndex = 0
```

即：**把图标复制到用户目录**再指向它。`dist\panda.ico` 与 DLL 内资源（`RT_GROUP_ICON 1`）都保留作为回退，
但实测只有用户目录这条路在 Win11 输入指示器上生效。

### 落地

- `register.cmd`：复制 `panda.ico` → `%LOCALAPPDATA%\PandaWubi\`，`attrib +R` 置只读，再写注册表
- `DllRegisterServer`：同样的优先级（LOCALAPPDATA 副本 → DLL 同目录 → DLL 自身）
- `dist\seticon.cmd`：保留为诊断工具（file / dir / dll / dllneg 四种模式）
- `verify.ps1`：校验 `panda.ico` 的大小与 **SHA256**（期望值存 `build\panda-ico.sha256`），
  防止再次出现"文件被改成 23 字节却没人发现"的情况

### 关键教训

> 语言指示器图标这种"系统帮我们显示"的功能，失败时**不要只看注册表**——
> 要同时验证：① 路径是否被后续注册覆盖；② 文件本身是否完整；③ 路径是否在系统可读的常规位置。

## 二·四十二、微信 Shift：宿主不发 KeyUp → 20ms 轮询采样

用户反馈：微信里单击左 Shift 不切中/英、单击右 Shift 不切简/繁（别的宿主正常）。

采样办法：日志里加三行（`testkey` / `shift down` / `shift poll`），
再用 `tools\wechat-shift-sample.ps1` 把微信拉到前台、只发 Shift（不按任何字母）。

真机证据（2026-11-24 16:37:24，微信 4.x `Weixin.exe` pid 21108，build 16:34:51）：

```
testkey: vk=0x10 scan=0x00 wants=1          ← 微信会来问 Shift，声明也生效
shift poll: side=1 DOWN other=0 both=0      ← 轮询能看到真实按下
shift poll: side=1 UP held=157ms used=0 hostUp=0 justActed=0
switch english=1 (composing=0)              ← 左 Shift：中→英
toggle trad -> 1 saved=1                    ← 右 Shift：简→繁
shift poll -> both (english=0 trad=0)       ← 两个一起：两个动作都执行
```

而同一份日志里**没有任何 `OnKeyUp`**——不只是 Shift，连字母的 KeyUp 都没有。
`OnKeyUp` 那行是无条件打印的，所以"缺失"就是结论：微信的 Qt 窗口不把 `WM_KEYUP`
转给 TSF。单击判定（按下→抬起、期间没按别的键）靠的正是 KeyUp，于是永远走不完；
这也解释了为什么只在 `OnTestKeyDown` 里声明 Shift 没用。

实现（`CTextService::ShiftSampleTick` + `CCandidateWindow::SetShiftSampler`）：

- 候选窗上挂一个 20ms 定时器（`kShiftTimerId = 0xB3`），激活时打开、`Deactivate` 时关掉；
- 每次读 `GetAsyncKeyState(VK_LSHIFT/VK_RSHIFT)`，down→up 变化即一次单击；
- 只在前台窗口属于本进程、且 `m_docFocused` 时动作 —— 同一份 DLL 在很多宿主里都有实例，
  不判这个，后台实例会把前台的 Shift 当成自己的；
- 让位规则：这一轮按过别的键（`used`）不算单击；宿主自己报过 Shift KeyUp（`hostUp`）
  以事件通路为准；200ms 内刚切过（`justActed`）不再切，避免事件/轮询各切一次；
- 两个 Shift 同时按住过（`both`）：等两侧都抬起来时先 `ToggleTrad` 再 `ToggleEnglish`，
  一轮只执行一次。

边界：短于 20ms 的极快点击可能漏采（人手单击一般 60–150ms）；
轮询按宿主进程各一份，但只在"前台 + 文档焦点"时才有实际动作。

测试宿主配套：`[h]`/`[j]` = 按住 150ms 再松（轮询看得见），
`[H]`/`[J]` 仍是瞬时注入（只有事件通路能看见）。

## 二·四十三、状态窗跟光标：Win32 插入符靠不住，改走 TSF

用户反馈：鼠标点一下，光标已经移到别处，悬浮状态窗还停在老位置。

三个原因叠在一起：

1. `QueryCaretRect` 只认 `GetGUIThreadInfo` 的 `hwndCaret`（Win32 插入符）。
   Qt（微信 4.x）、Chromium/Electron、UWP 都没有这个东西，取不到就退回 `m_lastCaret` —— 也就是旧位置。
2. 取不到光标时 `ShowIdleStatus` 直接 `Hide()`，而 `Hide()` 会顺手杀掉 250ms 跟随定时器；
   于是"这一拍没取到"变成"以后再也不取"，窗口就永远停在老地方。
3. `RequestEditSession` 可能返回 `TF_S_ASYNC`（会话被排到稍后执行）。
   原来把栈上变量的地址交给会话闭包，异步执行时就是悬空引用（UB）。

修法：

- 新增 `QueryCaretRectEx`：`ITfThreadMgr::GetFocus` → `ITfDocumentMgr::GetTop`（不再依赖 `m_context`，
  空闲状态它经常是空的）→ `ITfContext::GetSelection(TF_DEFAULT_SELECTION)` →
  `ITfContextView::GetTextExt`。注意 `GetSelection` 是批量签名 `(ec, 起始项, 取几项, 数组, 取到几项)`。
- 结果放在 `shared_ptr` 里，`TF_S_ASYNC` 时直接放弃这一拍（不读悬空引用）。
- 矩形做虚拟屏范围校验：VS Code 在切换面板的瞬间回过 `-1052,1162`，不过滤窗口会跳到屏幕边缘。
- `ShowIdleStatus` 取不到光标时用 `HideKeepFollow()`（藏窗口但保留 250ms 跟随表），
  连续 4 秒都取不到才停；`m_docFocused` 为假时不贴状态条。
- `OnSetFocus` 换文档（同一进程里点另一个输入框）后，`Reset()` 会 Hide+停表，这里补一次
  `ShowIdleStatus` + 重开跟随表。

验证（VS Code / Monaco，没有 Win32 插入符）：

```
idle status: en=0 trad=1 at 285,558 tsf=1
idle status: en=0 trad=1 at 285,591 tsf=1   ← 按一下 Down
idle status: en=0 trad=1 at 292,623 tsf=1   ← 再按一下 Down
```

`tsf=%d` 是这次新加的日志字段：1 = TSF 拿到了光标，0 = 退回旧路径（这时窗口不会跟）。

另外一条相关规则（同一个函数里）：**前台不是本进程就收起状态条**。
不能只靠 `OnKillThreadFocus` —— 有的宿主切走时不发这个回调，或者被"刚点过状态窗"的
1.2 秒宽限挡掉，状态条就挂在别人的窗口上了。现在 250ms 的跟随轮询里会查一次
`GetForegroundWindow()` 的进程 id：不是自己就 `HideKeepFollow()`（只藏不画，表留着），
前台切回来时下一拍自动重新出现。

再一条：**只有"活的插入点"才算有输入焦点**。以前 `ShowIdleStatus` 在取不到光标时会用
`m_lastCaret` 兜底，于是"焦点已经不在输入框里了，状态条还停在上一个输入框旁边"——
浏览器里点一下网页正文、点一下按钮就会这样。现在只认两条：TSF 的
`GetSelection`（先 `Collapse` 成插入点，Chromium 否则回整篇文档的包围盒）+ Win32 插入符；
都没有就当没有输入焦点，收起窗口（继续 250ms 重试，最多 4 秒）。

最后加了一道范围校验：光标矩形必须落在**前台窗口**内（±120px），否则也当作没有光标。
Chromium 的 TSF 会给出几倍屏宽高的包围盒（实测 `3839,2075`），不过滤的话状态条会被
钉在屏幕角落 —— 看着就像"焦点不在了还挂着"。

## 二·四十五、状态栏改回"固定角落"，与光标解耦

用户反馈：贴着光标的状态条"看着还是不太好"，希望状态栏和输入框分开、固定显示在屏幕某个角落。

于是把 v1.1.1 里"悬浮窗与候选窗合并"的那一步退回来一半：

- 状态信息重新由**进程内唯一的共享状态栏**（`wubi_bar.cpp` 的 `StatusBar`，窗口类
  `PandaWubiStatusBar`）显示：默认落在**主屏工作区右下角**（留 12px），可以拖动，
  位置存 `config.ini` 的 `[Bar] X/Y`；跨进程只留一条（`YieldOtherBars`），
  前台判断 + 500ms 自检由 `Reconcile()` 负责。
- `ShowIdleStatus()` 瘦成一行 `BarSync()`：只把 中/英、简/繁、主题图标同步给状态栏，
  不再查询光标、不再摆窗口。候选窗（`PandaWubiCandidateWnd`）只负责候选、组码、
  闪示提示，不再兼职状态条。
- `BarSync()` 里补了主题图标与主题序号（`ThemeIconFile` / `ThemeIndex`），
  这样设置窗口改主题后角落里的图标也跟着换。
- 删掉了为"贴光标"服务的 250ms 跟随表与相关的 `SetOnFollow` 接线。
- 显示条件不变：**前台是本进程且有文档输入焦点**（`UpdateDocFocusForBar` + `Reconcile`），
  所以浏览器里点到网页正文时角落的指示灯也会收起来。

## 二·四十六、上屏后第一次退格被吃掉：退格不再声索

用户反馈：输入汉字之后按退格，第一次没反应（吃掉一个），第二次才删。

原因（`WantsKey` + `OnKeyDown` 的旧实现）：

- "刚学过词"时把退格 `TestKeyDown=TRUE` 声索下来，然后在 `OnKeyDown` 里自己用
  `m_context->GetSelection` + `SetText("")` 删掉光标前那个字，删成功就 `*pfEaten=TRUE`；
- 只要拿不到 context（微信这类宿主焦点一直在抖，`Reset()` 会把 `m_context` 清空），
  自己删失败 → `*pfEaten` 保持 FALSE；
- 可宿主已经按"输入法要这个键"处理过了：**声明了却不吃，宿主就把这一键丢掉**，
  于是既没删字、键也没了 —— 表现就是"第一次退格被吃掉"。
  （同一个坑里还躺着 `VK_DELETE`：旧代码声索了它，却从来没有处理分支。）

修法：退格（非组码）**一律不声索**，删字始终交给应用；`OnKeyDown` 里如果宿主仍然把
退格转进来，只做记账（撤销刚学的会话词、把字符退出学习链、从"最近上屏"里弹掉），
`*pfEaten` 保持 FALSE。组码/补全期间的退格照旧声索（那是删编码，不是删字）。

验证（tsf-host，隐藏控制台以免抢前台）：

```powershell
.\build\tsf-host.exe -send "trnt "       # exit=0，edit text = 我
.\build\tsf-host.exe -send "trnt [B]"    # exit=1，edit text = 空（那个字被退格删掉了）
```

## 二·四十七、左右 Shift 都切中/英；简/繁改为可配置热键（默认 Ctrl+J）

用户要求（原话）：“改回来：左右Shift都用于切换中英模式，在设置里面加个热键设置功能，
默认使用Ctrl - J切换简繁体。”

改动：

- **Shift 不再分左右**：`OnKeyUp` 的单击判定和 `ShiftSampleTick` 的轮询采样都只调一次
  `ToggleEnglish()`；两个 Shift 一起按也只切一次（`m_shiftBoth` / `m_pollBoth`）。
  右 Shift 不再碰简/繁。
- **简/繁热键可配**：`Settings::HotkeyTrad`（`[Config] HotkeyTrad`，默认 `Ctrl+J`），
  用 `ParseHotkey` / `FormatHotkey`（`wubi_config.cpp`）解析与规范化，
  键名表覆盖 `A–Z`、`0–9`、`F1–F24`、`Space/Enter/Tab/Esc/…` 与方向键；
  规则是**必须带 `Ctrl`/`Alt`/`Win` 之一**（只有 `Shift` 的组合会跟打字冲突，判非法）。
- `HotkeyPressed(hk, vk)` 要求**修饰键完全一致**：配了 `Ctrl+J` 时，
  `Ctrl+Shift+J` 不会误触发。
- `WantsKey` 开头无条件声明热键（`return TRUE`）。原因：VS Code、浏览器自己绑了 `Ctrl+J`
  （往下跳转），不先声明的话 `OnKeyDown` 根本收不到，输入法就没机会吃键。
- `ApplySettings` 解析失败退回 `Ctrl+J` 并记 `hotkey: bad value`；成功记 `hotkey trad = %ls`。
  关于框文案改成 `简繁: %ls（设置 → 热键 里可改）`，跟着配置走。
- 设置窗口新增「热键」分组：`panda-settings.exe` 里一个按钮，点一下进入录制
  （子类过程 `HotkeyBtnProc`：`WM_GETDLGCODE` 要 `DLGC_WANTALLKEYS`、
  `WM_KEYDOWN`/`WM_SYSKEYDOWN` 录键、按修饰键时先显示 `Ctrl+…`、`Esc` 取消、
  无 `Ctrl/Alt/Win` 提示、`Format→Parse` 回读校验、`WM_KILLFOCUS` 结束）。
- 测试宿主：`[T]`/`[t]` 从 `Ctrl+Shift+T` 改成 `Ctrl+J`；`[J]`/`[j]`（右 Shift）现在也切中/英。
- `tools/verify.ps1` 增加三条断言：`HotkeyTrad` 能被 `/set` 写入并回读、
  裸 `Shift+K` 被判非法（exit 2）、默认值是 `Ctrl+J`。

真机验证（tsf-host，2026-11-27 12:08）：

```
[12:08:22.568] hotkey trad = Ctrl+J / toggle trad -> 0 saved=1 / hotkey trad fired: vk=0x4A (Ctrl+J)
[12:08:25.691] shift poll -> english=1 (side=1 both=0 trad=0)   ← 左 Shift：中→英
[12:08:28.194] shift poll -> english=0 (side=2 both=0 trad=0)   ← 右 Shift：英→中（不再切繁简）
```

### 补：英文模式下 Shift+字母不再误切中/英（2026-11-27 傍晚）

用户报：“英文模式下按 Shift + 其他键（譬如输入大写字母）还是会切换中英文模式。不应该这样。”

根因：判断“这次 Shift 是单击还是当修饰键用”，原来只看**经过输入法的键**（`OnKeyDown` 里的
`m_shiftUsed`，以及轮询里 `m_pollShiftUsed` 的 Ctrl/Alt 判定）。但英文模式下
`WantsKey` 在 `if (m_english) return false;` 处就退出了（在 Shift 声明之前），字母键根本不声明，
宿主自己把 Shift+A 变成大写 A —— 输入法一条事件都收不到，`used` 永远是 0，
于是 Shift 一松就被判成“干净的单击”，把中/英翻掉。

修法（`src/tsf/wubi_tsf.cpp`）：

- 新增 `static bool OtherKeyPressed(bool sinceLastScan)`：扫 `GetAsyncKeyState` 0x01–0xFE，
  跳过 Shift/Ctrl/Alt/Win 与锁定键。`sinceLastScan` 时连 **0x0001 位**（“自上次查询后按过”）
  一起看 —— 合成按键或极快的敲击可能整个落在两次 20ms 采样之间，只查 0x8000 会漏。
- `ShiftSampleTick`：按住期间每轮（20ms）都查一次，命中就置 `m_pollShiftUsed[i]` 并记
  `shift poll: side=%d used -> other key down`；按下 Shift 的那一轮只查实时状态
  （`sinceLastScan=false`），顺便把所有 0x0001 位读掉，避免把按下 Shift 之前敲的键算进来。
- 事件通路不变（`m_shiftUsed` 仍由 `OnKeyDown` 记账），轮询负责英文模式这种“看不见字母”的场合。

测试宿主新增记号 `[u]`：按住左 Shift 150ms，其间（timer 5，75ms 处）补发一个 `a` 再松开；
`tools/verify.ps1` 加三条断言（单击切英文 / Shift+a 不切 / 再单击切回中文），
日志里出现 `used -> other key down` 且 `shift poll ->` 只出现两次即为通过。

真机日志（tsf-host，2026-11-27 18:05，构建 18:04:44）：

```
[18:05:29.873] shift poll: side=1 DOWN other=0 both=0
[18:05:30.033] shift poll -> english=1 (side=1 both=0 trad=0)      ← [h] 单击：中→英
[18:05:30.378] shift poll: side=1 DOWN other=0 both=0
[18:05:30.464] shift poll: side=1 used -> other key down           ← [u]：Shift+a，判为修饰键用法
[18:05:30.535] shift poll: side=1 UP held=156ms used=1 …（没有切换）
[18:05:31.530] shift poll -> english=0 (side=1 both=0 trad=0)      ← 再单击：英→中
```

## 二·四十八、代码审计：20 处问题的根因与修法（2026-11-27 夜）

一整轮"通读 + 审计"（6 个方向并行：引擎核心、引擎杂项、TSF 核心、TSF UI、UI/CLI、构建工具），
逐条对照源码核实后确认 20 处问题，全部修掉。按性质分三类记在这里，便于以后回看为什么这么写。

### 一、功能真的不生效（用户能直接感觉到）

1. **英文补全只剩用户词**：`wubi::EnglishLexicon::Load()` 第一行 `words_.clear()` 之后才开文件，
   而 `wubi_tsf.cpp` 启动时连调两次（`data\eng_words.txt` 再 `%APPDATA%\PandaWubi\eng_user.txt`），
   第二次把 4.4 万主词表清空。改为 `Load(path, append = false)`：`append=true` 时不清表、
   返回值是"本次新增条数"，日志变成 `eng user words: +25` / `eng load: words=44016 -> total 44041`。
2. **设置窗「一级简码」「候选排序」不生效**：`SetSortMode/SetLevel1Mode` 只有 CLI 调，
   TSF 的 `ApplySettings` 从不调。补接线，并在日志里记 `dict modes: sort=0 level1=2`。
3. **单击托盘图标打不开设置**：设了 `NOTIFYICON_VERSION_4` 却仍按 v3 的
   `LOWORD(lp) == WM_LBUTTONUP` 判定。v4 下是 `NIN_SELECT`，两种都认。
4. **托盘"打开数据目录"在 `C:\Program Files` 下必失败**：`ShellExecuteW` 传给
   `explorer.exe` 的路径没加引号。加引号，并按 `(INT_PTR)h > 32` 判断成败。
5. **安装完 32 位组件没注册也显示成功**：Inno Setup 的两条 `regsvr32` `[Run]` 行默认
   "失败不报错"。改成 `[Code]` 里 `TryRegister` 逐个 `Exec(... ewWaitUntilTerminated, ResultCode)`，
   收集失败项，`ssPostInstall` 时用 `mbError` 提示用户手动注册。
6. **`wubi-cli show` 打印完不退**：少了 `return 0;`，掉进兜底交互循环等 stdin。
7. **`/set` 不校验范围**：`CandCount=999`、`Level1Mode=7` 直接落盘，下次启动读回垃圾。
   现在范围检查失败打印 `bad value: … (need …)` 并 `return 2`。
8. **Win+Shift 误切中/英**：轮询判定里只看了 Ctrl/Alt，而 `OtherKeyPressed` 的跳过列表里
   有 `VK_LWIN/VK_RWIN` —— Win+Shift+S（截图）、Win+Shift+方向键（跨屏移动）都会被当成
   "干净的 Shift 单击"。加 `win` 到修饰键判定。
9. **两处图标不一致**：状态栏 `LoadIcon_` 不找 `%LOCALAPPDATA%\PandaWubi\<主题>.ico`，
   候选窗却找。统一成：LOCALAPPDATA 主题 ico → DLL 同目录主题 ico → LOCALAPPDATA `panda.ico`
   → DLL 同目录 `panda.ico` → DLL 内置图标。

### 二、稳定性与性能

10. **`OnCompositionTerminated` 误杀新组合串**：不比对 `pComposition` 就 Release `m_comp`。
    加 `m_comp == pComposition` 守卫（晚到的终止回调不再影响新建的组合串）。
11. **两处 EditSession 捕获栈变量**：`ShowCandidateList` 与 `TrimRecentCharsByDocument`
    按引用捕获栈上的 `RECT`/`std::wstring`，又只判 `FAILED(hr)` —— 但 `TF_S_ASYNC`
    （`0x00040300`）是 SUCCEEDED，异步执行时写的是已经析构的栈帧。改成
    `std::make_shared` 持有，会话里写、会话外用。
12. **每键十几次文件系统往返**：`LogLine` 每次 `CreateFile + GetFileSizeEx + WriteFile + CloseHandle`。
    改成进程内常驻句柄（`FILE_FLAG_WRITE_THROUGH`，避免崩溃时丢最后几行）、
    内存里记住大小、16 MB 滚动、写失败就弃句柄下次重开。
13. **学一个词就全表重排**：`AddUserWord`/`BumpUserWord` 一律置 `sortedDirty_`，
    下次 `Lookup` 就 `std::sort` 14.7 万条（约 250 万次逐字节比较），
    正好卡在"上屏后敲第一个键"那一拍。改为：命中已有条目时用 `InsertSortedIndex`
    做一次 `lower_bound + insert`，只有真正加了新码才整表重排。
14. **`Dictionary` 跨线程无锁**：被 `static DictHolder g_dict` 进程级共享，多个 TSF 实例
    并发时 `entries_.push_back`/`sorted_.resize` 会让查询侧引用悬垂。加
    `mutable std::recursive_mutex mu_`（递归，因为内部方法互相调用），
    12 个公共方法入口 `lock_guard`。
15. **Shift 轮询空转**：20ms 定时器只在 Activate/Deactivate 开关，而"切到别的应用"不触发
    Deactivate，后台实例常年 50 Hz × 246 次 `GetAsyncKeyState`。改为：每次 tick 先判
    `HostForeground() && m_docFocused`，不活跃就把采样间隔调到 200ms 并清状态
    （`SetShiftInterval`），活跃时恢复 20ms。
16. **`LoadBinary` 校验不足**：`(size_t)recCount * sizeof(BinaryRec)` 在 32 位会回绕；
    也不校验 `wordOff/wordLen/codeLen`。改成 64 位算术的总长校验 + 逐条校验
    （codeLen 1..4、wordLen > 0、`wordOff + wordLen <= blobSize`、code 字节都是五笔码字符）。
17. **映射文件句柄泄漏**：`Dictionary` 没有析构。补 `~Dictionary() { UnmapBinary(); }`；
    `CreateFileW` 的共享模式从只读改成 `FILE_SHARE_READ | WRITE | DELETE`，
    升级覆盖时不再撞"文件被占用"。
18. **`BinRange` 上界线性扫**：打 `t` 要扫 10,327 条才找到区间末尾。改成二分
    （`memcmp(bin_[mid].code, key, prefix.size()) <= 0` → `a = mid + 1`）。
19. **DLL 9.7 MB，其中 9.1 MB 是四张风景条**：`wubi_tsf.rc` 里 `cat/dog/crane/panda_band.png`
    是 1536×576 / 1344×1008 / 1536×768 / 768×1367，合计 8.3 MB，而候选窗绘制高度上限
    是 `bandCapDip_ = 120` DIP。等比缩到最长边 768px（8.13 MB → 2.58 MB），
    `panda_tsf.dll` 从 9,749,504 降到 3,877,888 字节。
20. **死代码与残留资源**：`wubi_tsf.cpp` 里 `art_` 加载的是资源 id 2（.rc 里不存在），
    `Destroy()` 也从不释放。直接删掉。

### 三、界面细节

- 设置窗在高 DPI 下按 96 DPI 排版、被位图拉伸发糊 → `wWinMain` 开头
  `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)`（失败退回 `SetProcessDPIAware()`）；
  `RunDialog` 用 `GetDpiForMonitor` 取主屏 DPI，建窗后再 `MeasureClient + AdjustWindowRectEx
  + SetWindowPos` 按真实 DPI 重摆一次，`WM_CREATE` 里再用 `GetDpiForWindow` 校正。
- `EnsureDir` 只判"路径存在"，同名文件会让后续写配置失败 → 同时判 `FILE_ATTRIBUTE_DIRECTORY`。
- 「外观」页把两个复选框挪到独立一行，避免和"边框色"输入框挤在一起。

验证：`tools/verify.ps1` 全过；`tsf-host -send "trnt [h]hel"` 得 `我hel`，
日志 `dict modes: sort=0 level1=2`、`shift poll -> english=1 (side=1 both=0 trad=0)`；
设置窗五页在 168 DPI 下截图（`build/aware-p*.png`）无重叠、无裁切。

## 二·四十九、一级/二级简码被学习词挤出候选窗（2026-11-29）

用户报告：打 `t` 时一级简码「和」不在候选里，打 `tf` 时二级简码「行」也不在了。

排查路径（每一步都排除了一个嫌疑人）：

1. `wubi-cli data\dict-rime.tsv lookup t` → 和排第 1，`lookup tf` → 行排第 1；
   `data\dict-rime.bin` 用 `build\binlookup.exe`（独立 `Dictionary::LoadBinary` 探针）
   查也是和/行第 1。→ 词典与二进制索引没问题。
2. `binlookup.exe` 的探针不加载用户词，于是补一个 `build\candprobe.exe`
   （`LoadBinary` + `LoadUserWords(user.tsv)` + `Lookup`）。一加上用户词，
   打 `t` 的前 9 名就变成 `和 禾 版 等 选 造 往 船 待` 之外的错位形态 ——
   用户词 `版 thgc`、`等 tffu`、`选 tfqp`、`造 tfkp`… 全是 `user=1`。
3. 在 TSF 侧临时打日志确认（`CANDBG[i]=… code=… w=… user=…`）：9 个格子里 8 个是
   `user=1` 的学习词，最小权重才 4,000,000，远低于「和」的 427,734,734。

根因（`src/engine/wubi_engine.cpp` `Dictionary::BetterCand`）：

```cpp
if (a.user != b.user) return a.user;   // 用户词压倒一切
```

用户词优先级盖过权重，于是 9 个格子被学习出来的单字词占满；`MergeDedupe` 先按
`maxCandidates` 截断、后做 `level1Mode_` 沉底与 `EnsureExactFirst`，等轮到时
「和」已经不在 `out` 里，任何后置规则都救不回来。

修法：在 user 判定**之前**插入"简码精确命中优先"，只对 1–3 键输入生效：

```cpp
if (inputLen >= 1 && inputLen <= 3) {
    const bool ea = a.code.size() == inputLen;
    const bool eb = b.code.size() == inputLen;
    if (ea != eb) return ea;
}
```

理由：一级/二级/三级简码是"照码打出来的那个字"，是用户手指记忆的一部分，
不该被学习词顶掉；四码输入不受影响，`trnt`、`thgc` 等仍按 user/权重排。

修复后实测（`candprobe.exe`，真实 `user.tsv` 2,760 条）：

```
t  → 和 禾 版 等 选 造 往 船 待
tf → 行 靠谱 行程 等 选择 选 告诉 造 行政
```

`t` 与 `tf` 的第一位都回到精确简码；`trnt → 我` 不变。
真机候选窗截图 `build/fix-t.png` 与之一致。
## 二·五十、悬浮栏加大小写指示，设置图标改成真齿轮（2026-12-03）

- 用户要求：悬浮栏要有**大小写（CapsLock）指示**；设置那一格现在的图标像"一朵花"，要一个齿轮。
- 大小写：`StatusBar` 新增 `bool caps_` + `SetCaps()`，栏上在「简/繁」与「设置」之间加一格
  （宽 22px），`A` 用强调色 `RGB(200,70,40)`、`a` 用正文色 `RGB(60,64,70)`。
  这一格只是指示，点了没有动作 —— 段号与点击含义的映射收在 `ActionOfZone()`：
  `0=中/英 1=简/繁 2=无（大小写） 3=设置`。
- 状态从哪来：TSF 拿不到 `VK_CAPITAL` 的按键回调（先在别处被吃掉了），所以栏的 500ms 自检定时器
  每次 `GetKeyState(VK_CAPITAL)` 采一次，`SetCaps` 内部状态没变就不重画 —— 不做无谓的 `InvalidateRect`。
  实测 `keybd_event(VK_CAPITAL)` 切换后 ≤500ms 栏上就变成 `A`。
- 齿轮：原来画的是字符 `U+2699「⚙」`，雅黑没有这个字形，字体回退的结果用户看到的是一朵花。
  改成 **GDI 矢量画**：`Ellipse` 轮体（半径 `S(5)`）+ 8 条 `LineTo` 齿（内 `S(5)` → 外 `S(8)`，
  45° 一步，`std::lround(std::cos/sin)`）+ 中心孔（`S(3)`），画笔宽 2px（≥144dpi 时按 `S(2)`）。
  好处是彻底不依赖字体，任何语言版本、任何 DPI 下都是同一个齿轮。
- 栏宽 120 → 142px（96dpi）。拖动、点击、右键菜单都不受影响（`HitTest` 仍返回段号，
  点击含义改由 `ActionOfZone` 翻译，避免把"设置"错当成大小写那格）。
- 视觉验证：`PrintWindow(hwnd, dc, 2)` 抓栏窗口（`CopyFromScreen` 在 150% 缩放下坐标对不上，
  全屏图上根本找不到这条 142×26 的小栏），得到 `bar-off.png`（`中 简 a ⚙`）与 `bar-on.png`（`中 简 A ⚙`）。

## 二·五十一、去掉悬浮状态栏，改为托盘图标（2026-12-18）

用户反馈（m05488）：「悬浮窗口飘来飘去很烦人，还是放到托盘里吧。做成托盘图标，提供一个右键菜单就可以了。」

- **不再显示的悬浮栏**：`SharedBar().Show(true)` 的调用（`OnSetThreadFocus`、`ActivateEx`、`BarSync`）
  全部去掉。`StatusBar` 窗口仍按原规则每进程创建一条（只作跨进程消息接收端，不 `Show`），
  所以 `bar-singleton-test` 的三条"单实例 / 随前台显隐 / 可销毁"检查不变。
- **新增 `src/ui/panda-tray.cpp` → `panda-tray.exe`**（约 400 行，单进程常驻）：
  - 单实例互斥 `Local\PandaWubiTraySingleton`；`--quit` 向托盘窗口发 `WM_CLOSE`；
  - 窗口类 `PandaWubiTrayWnd`，托盘回调 `WM_APP+1`，`NIM_ADD` 失败 2s 重试、`TaskbarCreated` 后重建；
    图标优先 `%LOCALAPPDATA%\PandaWubi\<主题>.ico`，再退回 exe 目录 / 资源 / `IDI_APPLICATION`；
  - 右键菜单（`TrackPopupMenu(TPM_RETURNCMD|TPM_RIGHTBUTTON|TPM_NONOTIFY)`）：
    `中文输入`（勾）、`简繁输出`（勾）、`主题 ▸`（4 项，当前项打勾）、`设置…`、`关于`、`退出`；
    左键双击 = 打开设置；悬停提示「熊猫五笔 · 中文/英文」；
  - 日志 `%LOCALAPPDATA%\PandaWubi\tray.log`（`state:` / `tray cmd:`）。
- **跨进程协议**（`src/tsf/ipc.h`）：
  - `PandaWubi.TrayCommand`：托盘 → 栏窗口（`wParam`：0 中/英、1 简/繁、100+n 主题）。
    托盘记下最近一次 `TrayState` 里栏窗口的 pid，优先只发给它，找不到就发给所有栏窗口；
    栏窗口在 `WndProc` 里转 `onClick_`（与旧栏点击同一个 `OnBarClick`），所以不需要在托盘里再实现一份状态机。
  - `PandaWubi.TrayState`：`BarSync()` → 托盘（`wParam` bit0=english、bit1=trad、bit2..5=themeIdx，
    `lParam`=栏窗口 HWND）；托盘据此更新勾选/提示。`BarSync()` 原先对栏的 `Show(true)`、`SetEnglish` 等
    也保留（窗口隐藏但状态仍是活的）。
  - `BroadcastSettingsReload` / 设置窗口 `NotifyReload` 的类名表加上 `PandaWubiTrayWnd`，主题/简繁改完托盘图标即时换。
- **安装器**（`installer/panda.iss`）：`[Files]` 加 `panda-tray.exe`（`ignoreversion overwritereadonly restartreplace`）；
  `HKLM\...\CurrentVersion\Run` 值 `PandaWubiTray` = `"{app}\panda-tray.exe"`（`uninsdeletevalue`）；
  `[Run]` 安装完启动托盘（忽略退出码）；`[UninstallRun]` 卸载前 `--quit`；
  升级时 `[Code] CurStepChanged(ssInstall)` 先 `--quit` 旧托盘再覆盖。
- **文档**：`README.md` 改「托盘图标」说明、主题切换入口、目录结构、排障行；`docs/test-guide.md`
  的悬浮栏两节改为候选窗 + 托盘图标两节；`tools/verify.ps1` 加 `panda-tray.exe 存在` 检查。
- **验证**：`tools/verify.ps1` 121 PASS / 1 SKIP / 0 FAIL（其中状态栏三条仍 PASS）；
  `build/regdev.ps1` + `build/test-tray.ps1` 手工验证过菜单命令和状态回报链路（见 b54）。

## 二·五十二、托盘图标按状态切换（2027-01-01）

用户反馈（m06083）：Shift 进英文时托盘显示 `a`，Caps Lock 大写显示 `A`，繁体显示 `繁`；
正常态显示蓝色背景的熊猫，和语言指示栏的黑白熊猫区分开。

- **7 个状态图标编译进 `panda-tray.exe` 资源**（`src/ui/panda-tray.rc`，ID 2..8）：
  2..5 = 正常态（蓝底圆角方块 + 熊猫/猫/狗/鹤，按主题），6 = 英文 `a`，7 = 大写锁定 `A`，8 = 繁体 `繁`；
  蓝底渐变 `(40,132,245)→(21,94,200)`，白字/白图，16..128px 六帧。源文件在 `src/tsf/tray_{panda,cat,dog,crane,en,caps,trad}.ico`，
  由 PIL 从 `dist/{panda,cat,dog,crane}.ico` 与 Segoe UI Bold / 微软雅黑 Bold 生成。
- **图标选择**（`panda-tray.cpp`）：`CapsOn()` 读 `GetKeyState(VK_CAPITAL)&1`（不能用 `GetAsyncKeyState` 的 bit0，
  那是"上次调用后按过"）；`CurrentIconState()` 优先级 `caps(A) > english(a) > trad(繁) > 正常(2+themeIdx)`；
  `RefreshIcon()` 用 `LoadImageW(g_inst, MAKEINTRESOURCEW(state), IMAGE_ICON, SM_CXSMICON, SM_CYSMICON, 0)` 取资源，
  `LoadImageW` 失败退 1（旧熊猫 ico）再退 `IDI_APPLICATION`；tooltip `StateText()` 同步状态。
- **CapsLock 轮询**：CapsLock 不经过 TSF，托盘加 300ms 定时器 `kCapsTimer`，`CapsOn()` 变化才刷新图标/写日志；
  状态消息与 `PandaReloadMessage` 处理里也会重读 CapsLock。
- **验证**：`panda-tray.exe` 重编译后，用 Python `PostMessage(PandaWubi.TrayState)` 与 `keybd_event(VK_CAPITAL)`
  实测 `a`/`A`/`繁`/蓝底熊猫均正确切图（`tray.log` 出现 `icon state=6/7/8/2`）；`GetAsyncKeyState` 的 bit0 试过，
  会把 CapsLock 误判成"短暂按下"，已改回 `GetKeyState`。

## 三、TSF 外壳（已实现，真机已验证工作）

```
src/tsf/
  dllmain.cpp        DllMain / DllGetClassObject / DllRegisterServer
  text_service.cpp   ITfTextInputProcessorEx + ITfThreadMgrEventSink
  key_sink.cpp       ITfKeyEventSink: a-y 组码, 空格/数字上屏, Esc 取消, 退格
  composition.cpp    ITfComposition 显示组码串
  candidate_ui.cpp   ITfCandidateListUIElement(+Behavior) 或自绘分层窗
  config.cpp         Config.ini 兼容 QQ五笔 键名
```

平台要点（针对 QQ五笔 在 Win11 上的两个病根）：
1. **每宿主进程一份引擎** 无法避免（TSF 模型如此），但要把初始化做成惰性 + 轻量，
   不在 `ImeInquire` 阶段碰文件/网络；词库用共享内存只读映射，避免 16 个进程各读一遍 3 MB。
2. **候选窗跟随** 必须走 TSF 的 `ITfContextView::GetTextExt` + 每屏 DPI 感知（`WM_DPICHANGED`），
   绝不使用 `SetCursorPos`/`mouse_event`/全局钩子。

注册：`HKLM\SOFTWARE\Microsoft\CTF\TIP\{CLSID}` + LanguageProfile `0x0804`，
CLSID 由我们自己生成，不与 QQ五笔 冲突（它用 `{6AF21238-…}`）。

现状：`src/tsf/wubi_tsf.cpp` 已实现 COM 服务、组码、候选窗、上屏、自注册，
编译产物 `dist/panda_tsf.dll`（304 KB，x64），已接入简繁与标点。

已验证：`LoadLibrary` · `DllGetClassObject` 四个导出 · `CoCreateInstance` ·
`ITfTextInputProcessor` / `Ex` QI 全部成功。

阻塞点：TSF 的 profile 目录在 `HKLM\SOFTWARE\Microsoft\CTF\TIP`，当前账户不可写
（实测 `E_ACCESSDENIED`），因此 `AddLanguageProfile`/`EnableLanguageProfile` 全部 `E_FAIL`，
`EnumLanguageProfiles(zh-CN)` 能看到 5 个既有配置但不含我们。
→ 需要一次管理员权限的 `dist\register.cmd`（见 [test-guide.md](test-guide.md)）。
DLL 已改为权限不足时返回 `E_ACCESSDENIED`，不再静默假成功。

功能顺序（对应用户选择）：
1. 五笔86 码表 + 词组（数据已就绪）
2. 用户自造词 + 词频自学习（`AddUserWord` 已具备，需持久化）
3. 简繁转换 + 标点矩阵（`simp2trad.dat` 65,536 项映射表结构已摸清，`punc.ini` 四列矩阵已摸清）
4. 五笔/拼音混输
5. 迁移 QQ五笔 配置与用户词库（提取器已就绪）

## 四、版权与分发说明

`data/*.tsv` 中的词表源自腾讯 QQ五笔 与 Rime 词库，仅供本地个人使用；
若要公开发布，应替换为可再分发词库（Rime wubi86 为 Apache-2.0），仅保留引擎与规则。

## 二·三十七·二十、候选的四项修正（2027-01）

用户四条要求：①同一次候选窗里重复出现的候选（学习词与自造词/系统词重复）要过滤；
②不常用的字只在全码显示，之前若出现空码就显示词组；③常见单字与词组同时命中时单字排前；
④英文单词模式输入的英文自动加入学习列表。

实现：

1. **去重**
   - 引擎统一走 `RankAndDedupe`：`LookupImpl` 在二进制模式下"前缀不在词库、只有用户词"
     的早退分支原本只排序不去重，现改为 `CollectUserCandidates + RankAndDedupe`；
   - `LookupExact` 的二进制分支并入 `buckets_` 里的用户词（原来只扫 `bin_`），
     `AddSessionWord` 用它判"词库里已有"时才看得见用户词；
   - TSF 侧 `RefreshCandidates` 追加会话词前先用 `unordered_set<wstring>` 与已显示候选比词，
     重复的会话词不再追加；并新增 `m_candSessionWords` 记录实际显示的会话词，
     `PickSessionCandidate` 按显示下标取词（不再按"同码遍历计数"对齐），避免去重后选错项。
2. **不常用字只在全码显示**（`IsUncommonHidden`）
   - 二级汉字与"其余"（GBK 扩展/生僻）在 `inputLen < 该字最长码` 时隐藏；
     一级汉字不藏；
   - `Lookup` 在 1–3 码时先只出单字并过滤，若无单字则放开词再过滤；
     过滤后为空就返回空（不再把生僻字还回去），"空码显示词组"由放开词这一步承担；
    - "该字最长码"来自 `BuildCharCodes` 新维护的 `shortCodeChars_`（码长 < 4 的单字），
      TSV 模式只统计非用户词。
3. **四码分档**（`Rank4` 重写）
   - 0 一级简码（`level1_`，一码就能出） → 1 只能四码打出的一级汉字 →
     2 词（含用户词/会话词） → 3 有更短码的一级汉字（`shortCodeChars_`） →
     4 二级汉字 → 5 其余；
   - 于是 `khuj` 蹭 在 中间 前、`tffh` 街 在 行走 前（规则③），
     而 `ghgo` 的 焉 仍排在 下来 后（保留用户早先"ghg 已能出 焉，ghgo 让 下来 第一"的要求）。
   - 注意 `BetterCand` 四码时仍先比 `Rank4` 再比 `user`。
4. **英文自动学习**
   - `EnglishDict::Learn()`：把词登记进用户学习表 `userKeys_`（即使内置词表里已有也记，
     这样以后 `Suggest` 排在前面）；返回是否新登记；
     `Load(append=true)` 的每行也记入 `userKeys_`，`Suggest` 排序键最前加 `user`；
   - `EngCommit` 不再只在"没用候选"时才学习：上屏的英文词一律 `LearnEnglishWord`；
   - `LearnEnglishWord` 长度下限 3 → 2（ID/IT 这类两字母词也学），用 `Learn` 判重；
   - 新 CLI 子命令 `englearn` 验证：内置词 `help` 学习后 `Suggest(hel)` 首位为 `help`，
     新词 `zzqxuser` 学习后能补全；`verify.ps1` 加 7 条检查（常见字在词前、短码让位、
     生僻字隐藏/全码可见、重复去重、英文学习共 7 条），总数 122 → 129 全过。

实测：`khuj → 蹭 中间 中意…`、`tffh → 街 行走 选址…`、`ghgo → 下来 焉…`、
`tfk` 不含 鹄、`tfkg` 含 鹄且排在词后；`aaaa → 工`、`trnt → 我`、`pg → 定 写…` 不变。

## 二·三十七·二十一、3 码空码时提前放词组与非常用汉字（2027-01-02）

用户补充规则：正常情况下非常用汉字与词组仍要四码才出，但如果 1–3 码已经"空码"
（过滤后没有任何可显示的常用单字候选），就把词组与非常用汉字提前显示出来。

实现（Windows `src/engine/wubi_engine.cpp` `Lookup()` 与 Linux
`linux/panda_wubi/core.py` `Dictionary.lookup()` 同步）：

- 1–3 码仍先 `LookupImpl(input, max, false)` 并 `stripUncommon`；只要还剩任意单字候选就照旧只出单字；
- 只有这条路为空时才走 `LookupImpl(input, max, /*allowWords=*/true)`，且**不再过滤非常用字**，
  直接返回（原先是过滤后返回，生僻字始终藏着）。

实测：`abk` → 藬 / 䓧；`wqv` → 你好 / 您好 / … / 㑇；`abo` → 节煤 / 蒸烤 / 𦵸；
有常用字的 3 码不变（`aak` → 戒，蓳 仍等全码；`tfkg` 才有 鹄）。
Linux 单测新增 5 项（PASS=66），`tools/verify.ps1` 新增 3 项（全部通过）。
