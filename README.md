# 熊猫五笔 · PandaWubi

Windows 11 上的**自研 TSF 五笔输入法**（五笔86），同时提供 **Ubuntu（IBus）** 版本。以 REA 对 QQ五笔输入法 2.4 的逆向分析为事实基础，
目标是在 Win11 上提供稳定、手感接近 QQ五笔 的五笔输入，同时不复刻它的架构缺陷（IMM32、全局钩子、每进程 6.6 MB 引擎）。

- 纯 TSF（`ITfTextInputProcessorEx` + 自绘候选窗），状态收进系统托盘，无全局钩子、无网络、无剪贴板
- 词库 mmap 加载 0.1 ms，多进程共享物理页（TSV 模式约 75 ms / 29 MB）
- 4 套主题（熊猫 / 狸花猫 / 中华田园犬 / 丹顶鹤）、托盘图标右键菜单、Z 键拼音反查五笔编码
- 免安装也可用：`regsvr32` 两个 DLL 即可

> **下载**：[最新安装包（GitHub Releases）](https://github.com/hanfuqishe/pandawubi/releases/latest)
> · Windows：直接下载 [PandaWubi-Setup-1.2.1.exe](https://github.com/hanfuqishe/pandawubi/releases/download/v1.2.1/PandaWubi-Setup-1.2.1.exe)（8.4 MB）
> · Linux：直接下载 [PandaWubi-Linux-1.2.1.tar.gz](https://github.com/hanfuqishe/pandawubi/releases/download/v1.2.1/PandaWubi-Linux-1.2.1.tar.gz)（含词库大文件；解压后 `sudo sh linux/install.sh`）

---

## 安装

### 方式一：安装包（推荐）

下载 `PandaWubi-Setup-1.2.1.exe`（约 8.4 MB，Inno Setup 打包），双击安装：

| 项 | 内容 |
|---|---|
| 安装位置 | `C:\Program Files\PandaWubi` |
| 权限 | 需要管理员（TSF 的语言配置是机器级的，见下文） |
| 内置数据 | 主码表 `qqwubi86.dict.tsv`、拼音反查表 `pinyin.tsv`、简繁映射、标点表、英文词表 |
| 卸载 | 控制面板「熊猫五笔」或安装目录下 `unins000.exe`；**用户数据不删** |

安装完成后：`Win+空格` 切到「熊猫五笔」即可。**已经在运行的程序需要重启**才会加载新输入法。

> 用户数据（配置、自定义词、自定义短语）放在 `%APPDATA%\PandaWubi`，卸载/重装都会保留。

### 方式二：源码构建 + 手动注册

```powershell
# 1. 构建（VS2022，x64 + x86）
build.bat
build-x86.bat

# 2. 一键验证（构建 + 引擎 + 数据 + TSF，共 102 项）
powershell -ExecutionPolicy Bypass -File .\tools\verify.ps1

# 3. 注册（管理员）
cd dist
regsvr32.exe /s panda_tsf.dll
"$env:WINDIR\SysWOW64\regsvr32.exe" /s panda_tsf32.dll
```

反注册用 `dist\unregister.cmd`（或 `regsvr32 /u`）。

### 打安装包

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build-setup.ps1
# 产物：dist\PandaWubi-Setup-1.2.1.exe
```

需要 **Inno Setup 6**（`C:\Program Files (x86)\Inno Setup 6\ISCC.exe`）。

### 方式三：Linux（Ubuntu）版

在 Ubuntu 上以 IBus 引擎运行，词库、排序规则、Z 拼音反查、分号便捷输入、原样记录、标点、简繁、会话学习词、英文补全、自定义词组与 Windows 版共用同一套 `data/` 数据文件。`data/` 里的大文件不随仓库分发（见 [data/README.md](data/README.md)），请先按该文生成，或把 Windows 版 `data/` 下的 `dict-rime.bin`、`qqwubi86.dict.tsv`、`pinyin.tsv`、`punc.ini`、`simp2trad.dat`、`eng_words.txt` 复制过来：

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 ibus
sudo sh linux/install.sh        # 安装到 /usr/lib/panda-wubi、/usr/share/panda-wubi、IBus 组件
# 然后在 设置 → 键盘 → 输入源 里添加「熊猫五笔」（或注销重登）
panda-wubi-settings             # 设置窗口
panda-wubi-tray &               # 托盘（Ubuntu 自带 appindicator 扩展）
```

详细说明与已知差异见 [docs/linux.md](docs/linux.md)。Linux 测试脚本在 `linux/test/`（Xvfb + 独立 dbus/ibus 会话），核心词库测试：`python3 linux/tests/test_core.py`。
注意：Linux 版单击 `Shift`（左右均可）同样切换中/英，另有可配置快捷键 `Ctrl+Shift+E`；安装脚本会同时安装并启用 GNOME Shell 顶栏图标扩展（注销重登后生效，顶栏的「中」换成状态图标）；候选窗为自绘主题窗（Wayland 经 XWayland，失败时回退 GNOME 原生候选框）。

---

## 常用操作

| 按键 | 作用 |
|---|---|
| 字母 | 五笔组码（最多 4 码），候选窗实时出字 |
| 空格 / 回车 | 选第 1 个候选 |
| 数字 `1`–`9` | 选第 N 个候选 |
| `-` / `=` | 上一页 / 下一页 |
| `Backspace` | 删一个码；无码时取消 |
| `Esc` | 取消本次组码 |
| 单击 `Shift`（左/右都行） | 中/英切换（英文态全键直通） |
| `Shift` + 字母 | 英文单词补全（内置 4.4 万词表；上屏过的词自动记入学习表，下次优先） |
| `Ctrl+J` | 简/繁切换（默认热键，可在 设置 → 热键 里改） |
| `Ctrl+=` | 自定义词组（← 取最近上屏的字，回车保存） |
| `Ctrl+Shift+=` | 打开自定义短语窗口（编码 + 短语） |
| `Z` + 字母 | **拼音反查**：打出拼音找汉字并显示五笔全码 |

**托盘图标**（`panda-tray.exe`，开机自启）：不再有跟着前台飘来飘去的悬浮栏。
右键托盘图标有：中文输入（勾）、简繁输出（勾）、主题子菜单、设置…、关于、退出；左键双击打开设置。
图标本身显示当前状态：正常（中文简体）是**蓝底**的主题图标（和语言指示栏那个黑白熊猫区分开），
按 Shift 进英文显示 `a`，Caps Lock 锁定大写显示 `A`，繁体显示 `繁`；悬停提示同步显示当前状态。
`退出` 只关托盘图标：Shift、`Ctrl+J` 等热键照常可用；再运行一次 `panda-tray.exe` 图标就回来。

---

## 候选排序规则

1. **四码才出词**：一/二/三级简码只出单字；某个不足四码的输入如果"只剩词"（没有任何单字候选），
   才会放开出词，例如 `xky` → 强调 / 强度 / 强记…
2. **不常用的字只在全码时显示**：二级汉字与生僻字在 1–3 码时隐藏，打到这个词的全码才出来；
   例如 `tfk` 不显示二级字「鹄」，`tfkg` 才显示。
   但 1–3 码如果已经**空码**（没有任何可显示的常用单字），就提前把词组与非常用汉字显示出来：
   `wqv` → 你好 / 您好 / … / 㑇，`abo` → 节煤 / 蒸烤 / 𦵸，`abk` → 藬（原先是空列表）；
   一旦有可显示的常用单字，非常用汉字仍照旧隐藏。
3. 四码时的顺序：**一级简码 → 只能四码打出的一级汉字 → 词 → 有更短码的一级汉字 → 二级汉字 → 其余**
   （同档内按词频）。
   一级简码（`a`工、`t`和、`w`人 等一码就能打出来的 25 个字）永远排最前；
   `aaaa` 仍然是「工」、`trnt` 仍然是「我」；
   常见单字与词组同时命中时单字在前（`khuj` → 蹭 / 中间 / 中意，`tffh` → 街 / 行走 / 选址）；
   但 `ghg` 已能打出的「焉」不再抢 `ghgo` 的「下来」——有更短码的一级汉字让位给词。
   汉字分级用 GB2312 编码页判定（`0xB0–0xD7` 一级、`0xD8–0xF7` 二级），GBK 扩展/生僻字归"其余"。
   也就是说**非常用字（二级汉字与生僻字）排在词组后面**，不会挤在词前面。
   单字之间按**字频**排（`data\char-freq.tsv`，Jun Da 语料库字频表），不再是 Rime 的"独立成词频度"。
4. 同码长同级别内按词频；用户自造词与词频自学习结果始终优先。
5. 同一候选窗里同一个词只显示一次（系统词、用户自造词、会话学习词重复时自动去重）。
6. 一级简码字在 1–3 码输入时按设置「不处理 / 隐藏 / 沉底」处理（四码不受此设置影响）。

例：`trnt` → **我** / 特性 / 选择性；`lgyi` → **国** / 𡆡；`aaaa` → **工** / 恭恭敬敬 / 劳斯莱斯 …

---

## Z 键：拼音反查编码

按 `Z` 先列出"最近上屏的 4 个词 + 版本号"，继续打字母即进入拼音反查：

- 打的字母当拼音，候选每项显示 `汉字/词 + 五笔全码`，例如 `zni` → `1. 你 wqiy`、`2. 呢 knxn`；
- 支持词：`znihao` → `你好 wqvb`；
- 匹配数超过一页时用 `-` / `=` 翻页，顶部编码框显示 `ni 1/45` 这样的页码；
- 空格/回车选本页第 1 个，数字选第 N 个，`Backspace` 改拼音，`Esc` 退出。

数据表 `data\pinyin.tsv`（约 9.5 万行 / 1.9 MB，拼音 + 词 + 五笔全码）由
`tools\build-pinyin.ps1` 从 Rime 的 `luna_pinyin.dict.yaml` + `char_fullcodes.tsv` + 主码表权重生成。

---

## 主题

| 主题 | 说明 |
|---|---|
| 熊猫（默认） | 竹子 + 熊猫吃竹子 |
| 狸花猫 | 猫追蝴蝶 |
| 中华田园犬 | 叼骨头的小狗 |
| 丹顶鹤 | 晨雾荷塘（作为候选窗背景，左缘淡出到纯色） |

主题在设置窗口或托盘图标右键菜单里切换，立即生效并同步到其它进程。

---

## 设置

`panda-settings.exe`（安装版在安装目录，源码版在 `dist\`）。左边是熊猫 Logo 加五个标签页，点标签切换，`Esc` 关窗：

| 标签页 | 选项 |
|---|---|
| 输入 | 一级简码：不处理 / 隐藏 / 沉底（默认）；候选排序：码短优先（默认）/ 纯词频优先；输出繁体 |
| 外观 | 候选个数、字号、字体、主题、配色、内框凹陷、候选竖排 |
| 热键 | 简繁切换热键（默认 `Ctrl+J`，点按钮后按组合键，`Esc` 取消） |
| 词库 | 选择词库文件；打开「自定义词 / 短语…」窗口 |
| 数据 | 配置/自定义词/短语的位置（可指向网盘同步目录） |

命令行也支持：`panda-settings.exe /dump`、`/set TradChinese=1`、`/set Theme=cat`。

---

## 数据

| 资产 | 来源 | 数量 |
|---|---|---|
| 主码表 | Rime wubi86 + QQ五笔 词库合并 | 147,697 条（1 码 25 · 2 码 616 · 3 码 7,014 · 4 码 140,042） |
| 单字全码 | `char_fullcodes.tsv` | 27,515 字 |
| 拼音反查 | luna_pinyin + 码表权重 | 95,563 行（单字全读音 + 72,140 个词） |
| 简繁映射 | OpenCC `STCharacters` → `simp2trad.dat` | 65,536 项 |
| 英文词表 | QQ五笔 `engcore.dat` → `eng_words.txt` | 44,016 词 |

**注意**：仓库不包含第三方词库（体积与授权原因）。首次从源码使用需要自行生成，
步骤见 [`data/README.md`](data/README.md)；安装包已经内置这些文件。

正确性：用五笔86 标准规则重算 QQ 用户词库中 18,681 条 `码↔词`，
完全一致 16,519 + 简码前缀一致 2,158 = **99.98%**。

---

## 性能与稳定性（实测）

| 指标 | 数值 |
|---|---|
| 词库载入（mmap） | 0.1 ms（TSV 74.7 ms） |
| 前缀查询 | ~40 µs/次 |
| 内存（私有提交） | 0.5 MB（TSV 28.8 MB），工作集 3.6 MB |
| 模糊测试 | 5 万次随机按键序列零不变量违规 |
| 验证套件 | `tools\verify.ps1` → **102 项 PASS / 0 FAIL** |

---

## 为什么需要管理员

TSF 的语言配置在 **`HKLM\SOFTWARE\Microsoft\CTF\TIP`**（机器级）。实测非管理员三条路径全部失败：

| API | 结果 |
|---|---|
| `ITfInputProcessorProfiles::AddLanguageProfile` | `E_FAIL` |
| `ITfInputProcessorProfiles::EnableLanguageProfile` | `E_FAIL` |
| `ITfInputProcessorProfileMgr::RegisterProfile` | `E_FAIL` |

只写 `HKCU\Software\Microsoft\CTF\TIP` 不会被 `EnumLanguageProfiles` 采纳（实测枚举不到）。
DLL 在权限不足时**明确返回 `E_ACCESSDENIED`**，不会静默假成功。

> 反过来，`HKCU\Software\Classes\CLSID\{…}\InprocServer32` 是**优先于 HKLM** 的：
> 如果曾经手工 `regsvr32` 过别的路径，装完安装包也会继续加载旧 DLL。安装包会自动清掉这条按用户注册。

---

## 目录结构

```
src/engine/     词库（TSV / 二进制 mmap）、组码状态机、标点矩阵、简繁、用户词
src/tsf/        TSF 文本服务、候选窗、悬浮状态栏、资源（主题图/图标）
src/ui/         设置窗口、自定义短语窗口、托盘图标（panda-tray）
src/cli/        panda-cli（验证 harness）、tsf-selftest、tsf-host（按键注入测试）
tools/          数据生成、验证、打包脚本
data/           词库与数据文件（不进仓库）
dist/           交付物（双架构 DLL + 数据 + 打包产物）
docs/           design.md（设计与进度）、test-guide.md（测试指南）
evidence/       REA 原始证据（QQ五笔 逆向分析产物）
```

## 排障

日志：`%LOCALAPPDATA%\PandaWubi\panda_tsf_<pid>.log`（每个宿主进程一个）

```
DllMain: attach pid=...
dict load(bin): path=... entries=147697 ok=1
ActivateEx: tid=... trad=0 candCount=9
cands: code=wqvb n=3 comp=...
```

按这四行就能区分"没激活 / 词库没载入 / 组码没起来 / 候选没刷新"。
注册失败会出现 `DllRegisterServer: HKLM denied (need admin)`。

常见问题：

| 现象 | 处理 |
|---|---|
| 装完还是旧版行为 | 有程序还在用旧 DLL：重启该程序；或检查 `HKCU\Software\Classes\CLSID\{7F3B0C21-…}` 是否指向别处 |
| 语言栏图标显示「简体」 | 指示器图标路径被删/移动，重装或把 4 个 `.ico` 放回 `%LOCALAPPDATA%\PandaWubi` |
| 打不出字 | 看日志里 `dict load` 是否失败；源码版需要先生成 `data\qqwubi86.dict.tsv` |
| 微信里单击 `Shift` 不切换 | 微信只转发字母/标点、连 `KeyUp` 都不给（日志里没有任何 `vk=0x10` 的 `OnKeyUp`），单击判定靠 20ms 轮询兜底。仍无效时先确认微信进程是在本次构建之后启动的（看日志 `build:` 时间） |
| 托盘图标不见了 | 运行安装目录的 `panda-tray.exe` 让它回来；它随安装器写进 `HKLM\...\CurrentVersion\Run` 开机自启。`退出` 菜单只结束托盘进程，输入法本身不受影响 |
| 上屏后第一次退格没反应 | 退格/删除**不声索**，删字交给应用；日志里 `backspace: undo learning (pass-through)` 说明只是记了账。组码中的退格仍由输入法删编码 |
| 简/繁热键没反应 | 默认 `Ctrl+J`，可在 设置 → 热键 里改名（必须带 `Ctrl`/`Alt`/`Win`）；日志 `hotkey trad fired:` 说明收到了、`hotkey: bad value` 说明配置里的写法不合法（会退回 `Ctrl+J`） |

## 数据位置

| 内容 | 路径 |
|---|---|
| 配置 | `%APPDATA%\PandaWubi\config.ini` |
| 用户词 / 自定义短语 | `%APPDATA%\PandaWubi\user.tsv` |
| 图标（语言指示器） | `%LOCALAPPDATA%\PandaWubi\*.ico` |
| 日志 | `%LOCALAPPDATA%\PandaWubi\panda_tsf_<pid>.log` |

## 已知限制

- 仅 `zh-CN` 语言配置
- 五笔/拼音**混输**未实现（拼音只用于 `Z` 反查）
- 皮肤只做到"主题图 + 配色"，没有独立的皮肤文件格式
- 词库源自腾讯 QQ五笔 与 Rime 词库，**仅供本地个人使用**；公开分发请替换为可再分发词库
  （Rime wubi86 为 Apache-2.0）

## 第三方素材

| 素材 | 来源 | 许可 |
|---|---|---|
| 候选窗主题图（熊猫/猫/狗/鹤） | 项目作者提供（AI 生成后裁切） | 由作者确认可用 |
| 五笔词库 | Rime wubi86（自备） | 遵循上游授权 |
| 拼音词表 | Rime `luna_pinyin`（自备） | 遵循上游授权 |
| 简繁映射 / 英文词表 | OpenCC / QQ五笔（自备） | 遵循上游授权 |
