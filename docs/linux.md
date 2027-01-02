# 熊猫五笔 Linux（Ubuntu / IBus）版

Linux 版以 Python 3 + PyGObject（GTK3 + IBus）重写前端，核心词库、排序、标点、数字、简繁、英文补全、
Z 拼音反查等逻辑与 Windows 版逐条对应，共用同一套 `data/` 数据文件（`dict-rime.bin`、`pinyin.tsv`、
`punc.ini`、`simp2trad.dat`、`eng_words.txt`、`qqwubi86.dict.tsv`）。

## 目录结构

```
linux/
  panda_wubi/
    core.py       词库/查询排序/组码器/数字/简繁/标点/英文/Z 拼音反查（与 Windows 引擎同规则）
    config.py     配置读写、热键解析、路径（~/.config/panda-wubi、~/.local/share/panda-wubi）
    candwin.py    自绘 GTK3 候选窗（熊猫主题底图、主题配色、圆角、鼠标点选、右键菜单）
    engine.py     IBus 引擎（PandaEngine/PandaFactory），对应 wubi_tsf.cpp 的 TSF 外壳
  ui/
    panda_settings.py  GTK3 设置窗口（输入/外观/热键/词库/数据五个标签页）
    panda_phrase.py    自定义短语窗口（编码 + 短语，写入 user.tsv）
    panda_tray.py      托盘（Ayatana AppIndicator；状态图标：熊猫/a/A/繁；仅当前输入源为熊猫五笔时显示；右键菜单）
  icons/            托盘/应用图标（128px，蓝色主题底；sizes/ 下为 16/24/32/48/64/128 多尺寸）
  extension/panda-wubi@hanfu/  GNOME Shell 顶栏扩展（用状态图标替代输入源“中”字）
  themes/           4 套候选窗底图（panda/cat/dog/crane *_band.png）
  apps/             .desktop 文件
  panda-wubi.xml    IBus 组件定义
  install.sh / uninstall.sh
  tests/test_core.py  无界面核心测试（词库、排序、组码器、标点、数字、简繁、拼音、英文、半角）
  test/                Xvfb + 独立 dbus/ibus 会话下的冒烟/对照/安装测试脚本
```

## 安装

依赖：`python3-gi`、`python3-gi-cairo`（自绘候选窗需要 Cairo 绑定）、`gir1.2-gtk-3.0`、
`gir1.2-ayatanaappindicator3-0.1`（托盘；缺失时回退 Gtk.StatusIcon）、`ibus`。
GNOME 上托盘图标需要 AppIndicator 扩展，Ubuntu 默认自带 `ubuntu-appindicators@ubuntu.com`。
`data/` 中的词库大文件不随仓库分发（见 [data/README.md](../data/README.md)），安装前请先在仓库 `data/`
目录生成它们，或从 Windows 版 `data/` 复制 `dict-rime.bin`、`qqwubi86.dict.tsv`、`pinyin.tsv`、`punc.ini`、
`simp2trad.dat`、`eng_words.txt`。

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 ibus
sudo sh linux/install.sh
```

如果下载的是 Release 发布包 `PandaWubi-Linux-1.2.0.tar.gz`（已随包附带 data 大文件），解压后在包根目录
`PandaWubi-Linux-1.2.0/` 执行 `sudo sh linux/install.sh` 即可，无需再手工准备词库。

安装位置：

| 路径 | 内容 |
|---|---|
| `/usr/lib/panda-wubi/` | Python 包 `panda_wubi`、`ui`、`icons`、`themes` |
| `/usr/share/panda-wubi/` | 词库与数据文件 + 主题底图 |
| `/usr/share/ibus/component/panda-wubi.xml` | IBus 组件（引擎名 `panda`） |
| `/usr/bin/panda-wubi-{settings,phrase,tray}` | 命令行入口 |
| `/usr/share/applications/panda-wubi-*.desktop` | 桌面项 |
| `/etc/xdg/autostart/panda-wubi-tray.desktop` | 登录自启动托盘 |
| `/usr/share/gnome-shell/extensions/panda-wubi@hanfu/` | GNOME 顶栏状态图标扩展 |
| `/usr/share/icons/hicolor/<sz>x<sz>/apps/panda-wubi-*.png` | 多尺寸状态图标（16–128） |

安装后在 GNOME「设置 → 键盘 → 输入源」里添加「熊猫五笔」，或注销重登。如果 ibus-daemon 没加载到新组件，
执行 `ibus restart` 后重新选择输入源。GNOME 顶栏输入源会显示“中”，安装脚本会同时安装并启用 GNOME Shell
扩展 `panda-wubi@hanfu`（写入用户的 `enabled-extensions`）；GNOME Shell 只在启动时扫描扩展，注销重新登录后
顶栏的“中”会换成状态图标（正常主题图标 / `a` 英文 / `A` CapsLock / `繁` 繁体，与托盘一致）。
卸载：`sudo sh linux/uninstall.sh`（加 `--purge` 同时删除用户数据），卸载脚本也会移除该扩展和启用项。

## 功能对照

| 功能 | Linux 版 |
|---|---|
| 五笔86 组码/选词/4 码出词/分级排序/不常用字只在全码显示（空码时提前出词与非常用字）/常见单字优先/词优先回退 | 与 Windows 版同一套 `core.py` 规则（66 项单元测试） |
| 一级简码模式（不处理/隐藏/沉底）、码短优先/词频优先 | 设置窗口「输入」页，与 Windows 相同 |
| 用户词置顶、Ctrl+1..9 提词、自定义词组 Ctrl+=、短语窗口 Ctrl+Shift+= | 支持；`user.tsv` 格式一致（可跨平台复制） |
| Z 键：最近上屏列表（无上屏记录时作普通编码）= 拼音反查（精确优先、400 条上限、`-`/`=`/PgUp/PgDn 翻页、头部显示拼音与页码） | 支持 |
| `;` 便捷输入：数字三种形式（空格/回车选第 1 种）、`;`→；、字母→英文补全、其它可打印→原样记录（回车半角提交、不限长度） | 支持 |
| 标点表 `punc.ini`（引号按 key 交替）、数字后紧跟 `, . :` 输出半角、Esc 取消 | 支持 |
| Ctrl+J 简繁切换（配置可改），候选/拼音结果同步转繁体 | 支持 |
| 英文补全（Shift+字母进入，空格选 1 号 + 空格、回车原样、1-9 选号、Backspace/Esc），提交即学习到 `eng_user.txt` | 支持；进入方式是 Shift+字母（与 Windows 相同） |
| 会话学习词（连续单字自动拼 2–4 字词，4 码显示、选中入 user.tsv、退格撤销） | 支持 |
| 托盘/顶栏状态图标：蓝底主题熊猫 / a（英文）/ A（大写锁定）/ 繁（繁体） | 支持；CapsLock 轮询 Xkb；英文/繁体来自引擎 state.json 或菜单即时切换；顶栏由 GNOME Shell 扩展 `panda-wubi@hanfu` 提供，需注销重登一次；切换到其它输入源时顶栏/托盘图标隐藏 |
| 4 主题 + 候选窗底图、圆角、候选点击、右键菜单（中英/简繁/设置/短语/关于） | 自绘 GTK 候选窗（与 Windows 版外观一致）；Wayland 会话经 XWayland 显示自绘窗，无 X11 可用时回退 GNOME 原生 IBus 候选框；XIM 客户端（如 WordCraft）只报物理像素坐标且无光标高度，候选窗会按显示器缩放换算回逻辑坐标并用「设置 → 外观 → 光标高度」估算行高，不再偏到 2 倍远处 |
| Shift 单击切换中/英 | 支持（左/右 Shift 等价；按下期间没打别的键才切换，双 Shift 同时按只切一次；组码中按先把编码原样上屏再切英文）；另有可配置快捷键 `Ctrl+Shift+E`（默认）+ 托盘「中文输入」/候选窗右键/托盘菜单 |
| 设置窗口（输入/外观/热键/词库/数据） | GTK3 设置窗口：标签页、三个颜色选择、主题、字号、光标高度（XIM 客户端估算行高）、候选个数/竖排、热键录制、词库下拉、数据目录只读与打开、保存后热重载 |
| 自定义短语窗口（编码+短语，Enter 保存/Esc 取消，写入 user.tsv） | 支持 |
| Z 键列表中点击候选、鼠标点选候选、右键菜单 | 自绘候选窗支持点击选词与右键菜单 |
| CapsLock 大写锁定下全键直通 | 支持（原样交给应用） |

## 配置与环境变量

配置：`~/.config/panda-wubi/config.ini`（与 Windows 的 `wubi_config` 同键名，另增 `HotkeyEng=Ctrl+Shift+E`）。
用户词：`~/.local/share/panda-wubi/user.tsv`；英文学习词：`~/.local/share/panda-wubi/eng_user.txt`。
运行状态：`~/.config/panda-wubi/state.json`（引擎写，托盘读）与 `requests.json`（托盘/设置写，引擎读并热应用）。

环境变量（调试/测试用）：`WUBI_DATA_DIR`、`WUBI_THEME_DIR`、`WUBI_CONFIG_DIR`、`WUBI_USER_DIR`、
`WUBI_X11_CANDIDATE=1|0`（强制自绘候选窗/原生候选框，默认 X11 用自绘、Wayland 用原生）、
`WUBI_LOG=1` + `WUBI_LOG_PATH=...`（引擎/界面日志）。

## 测试

无界面核心测试可在任意平台运行（读取 Windows 仓库 `data/`）：

```bash
python3 linux/tests/test_core.py
```

在无显示器的 Ubuntu 上用 Xvfb + 最小 GTK 窗口做端到端测试（`linux/test/` 下的脚本）：
`smoke.sh`（编码、Z 反查、便捷输入、原样记录、英文补全、标点门控、截图）、`parity.sh custom|native`
（日期/时间/星期特殊码、简繁、Z 翻页、自定义词组、会话学习、引号切换、分号/数字边界、原生候选框路径）、
`installed.sh`（已安装到 `/usr/lib/panda-wubi`、`/usr/share/ibus/component` 后的加载与数据定位）、
`punct_test.sh`（繁体上屏转换、组码/拼音反查中标点自动上屏候选，含全角标点回归）、
`exttest.js`（`gjs -m linux/test/exttest.js` 用 mock 的 GNOME Shell 输入源指示器验证顶栏图标状态切换、
主题、CapsLock 回退、输入源切换与卸载恢复）。
脚本默认使用 `~/pw` 下的 `gtkapp.py` 测试窗口与临时用户目录，不触碰真实用户数据。

## 已知限制

- 仅支持 GNOME 的 IBus；Wayland 下自绘候选窗经 XWayland 显示（需要 X11 授权可用），否则退回 GNOME 原生候选框。
- 顶栏状态图标依赖 GNOME Shell 扩展 `panda-wubi@hanfu`，扩展只在 Shell 启动时扫描，安装后需注销重登（或重启 Shell）。
- 部分采用 XIM 的客户端（如 WordCraft）可能不把纯 Shift 按下/抬起转发给引擎，此时可用 Ctrl+Shift+E、托盘菜单或候选窗右键切换。
- 若系统缺少 `python3-gi-cairo`，引擎会自动退回 IBus 原生候选框并记录日志。
- 安装包脚本面向 Debian/Ubuntu（使用 `apt` 安装依赖的建议命令）；其它发行版需自行保证依赖。
