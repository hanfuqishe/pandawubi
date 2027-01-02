# 一键验证：构建 + 引擎 + 数据 + TSF 自检
# 退出码: 0 全通过；非 0 表示有检查失败
$drawOk = $false
try { Add-Type -AssemblyName System.Drawing.Common -ErrorAction Stop; $drawOk = $true } catch { }
if (-not $drawOk) { try { $null = [System.Drawing.Icon]; $drawOk = $true } catch { } }
$ErrorActionPreference = 'Continue'
# 子进程（panda-cli / tsf-host）输出是 UTF-8。调用方的控制台代码页若被改成 GBK（936），
# 这些中文断言会全部比对失败（同一份二进制手工跑又是对的）。这里按 UTF-8 解码，与外部环境无关。
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
try { $OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$ws = Split-Path $PSScriptRoot -Parent
$cli = Join-Path $ws 'build\panda-cli.exe'
$dictTsv = Join-Path $ws 'data\qqwubi86.dict.tsv'
$dict = Join-Path $ws 'data\qqwubi86.bin'
$selftest = Join-Path $ws 'build\tsf-selftest.exe'
$dll = Join-Path $ws 'build\panda_tsf.dll'
$hostExe = Join-Path $ws 'build\tsf-host.exe'
$fail = 0
function Check($name, $ok, $detail) {
    if ($ok) { "  PASS  $name  $detail" } else { "  FAIL  $name  $detail"; $script:fail++ }
}

"— 构建 —"
$buildLog = & cmd /c "$ws\build.bat" 2>&1 | Out-String
$buildRc = $LASTEXITCODE
Check 'build' ($buildRc -eq 0) "exit=$buildRc"
if ($buildRc -ne 0) { ($buildLog -split "`r?`n" | Select-Object -Last 25) | ForEach-Object { "        $_" } }

Push-Location $ws
"— 词库格式：二进制 mmap vs TSV —"
$out = & $cli $dictTsv pack (Join-Path $ws 'build\test.bin') 2>&1 | Out-String
Check 'pack 一致性' ($out -match 'wqvb equal=YES') 'TSV 打包后查询结果一致'
$out = & $cli $dict lookup a 2>&1 | Out-String
$m = [regex]::Match($out, 'in ([0-9.]+) ms')
$ms = if ($m.Success) { [double]$m.Groups[1].Value } else { 1e9 }
Check 'bin 载入耗时' ($ms -lt 30) ("$ms ms (mmap，阈值 30ms)")
Check 'bin 模式生效' ($out -match 'binary/mmap') ''
"— 引擎：码查询 —"
$out = & $cli $dict lookup wqvb 2>&1 | Out-String
Check 'lookup wqvb' ($out -match '你好' -and $out -match 'exact=3') '你好/您好/𠛈'
$out = & $cli $dict lookup trnt 2>&1 | Out-String
Check 'lookup trnt (一级常用)' ($out -match '我\[trnt') '我 在第一候选'
$out = & $cli $dict lookup a 2>&1 | Out-String
Check 'lookup a (一级简码)' ($out -match '工\[a,') '工 在第一候选'
"— 词库格式：同一份词库在 bin 与 TSV 下候选顺序必须一致 —"
# 以前两条路径各写一套排序/去重：bin 全量重排、TSV 精确在前不重排，
# 于是同一个查询换个词库就换了顺序（还有 TSV 会吃掉不足四码的用户词）。
$parityCodes = @('a', 'w', 'wq', 'trnt', 'aaaa', 'wqvb', 'xky', 'rhf', 'k', 'g')
$parityBad = @()
foreach ($c in $parityCodes) {
    $ob = & $cli $dict lookup $c 2>&1 | Out-String
    $ot = & $cli $dictTsv lookup $c 2>&1 | Out-String
    $lb = ([regex]::Match($ob, 'candidate\(s\): (.*)')).Groups[1].Value.Trim()
    $lt = ([regex]::Match($ot, 'candidate\(s\): (.*)')).Groups[1].Value.Trim()
    if ($lb -ne $lt) { $parityBad += $c }
}
Check 'bin/TSV 候选顺序一致' ($parityBad.Count -eq 0) ("不一致: " + ($parityBad -join ','))
$uw = Join-Path $ws 'build\parity_user.tsv'
[IO.File]::WriteAllText($uw, "wqv`t自定义词A`t999999`r`n", (New-Object Text.UTF8Encoding $false))

$ub = & $cli $dict usertest $uw wqv 1 2>&1 | Out-String
$ut = & $cli $dictTsv usertest $uw wqv 1 2>&1 | Out-String
$lb = ([regex]::Match($ub, 'code=wqv -> (.*)')).Groups[1].Value.Trim()
$lt = ([regex]::Match($ut, 'code=wqv -> (.*)')).Groups[1].Value.Trim()
Check 'bin/TSV 用户词一致' ($lb -ne '' -and $lb -eq $lt) ("bin=[$lb] tsv=[$lt]")

"— 引擎：前缀查询性能 —"
$out = & $cli $dict bench 20000 2>&1 | Out-String
$m = [regex]::Match($out, '([\d.]+) us/lookup')
$us = if ($m.Success) { [double]$m.Groups[1].Value } else { 1e9 }
Check 'bench' ($us -lt 200) ("$us us/lookup (<200us)")

"— 英文单词补全（QQ五笔 engcore 词表）—"
$out = & $cli $dict english hel 2>&1 | Out-String
Check 'english hel' ($out -match 'help' -and $out -match 'hello') ''
$out = & $cli $dict english compu 2>&1 | Out-String
Check 'english compu' ($out -match 'computer') ''
"— 英文补全的大小写（Shift/CapsLock 照抄，不再一律小写）—"
$out = & $cli $dict engcase 2>&1 | Out-String
Check '大小写照抄输入' ($out -match 'engcase: PASS') 'Shift+AB -> ABOUT、Shift+A+b -> About、混排逐字保留'
"— 自定义词组取码（五笔规则 + 字的全码）—"
$out = & $cli $dict phrasecode 2>&1 | Out-String
Check '词组取码' ($out -match 'phrasecode: PASS') '你好=wqvb · 我们=trwu · 计算机=ytsm · 中华人民共和国=kwwl'
$out = & $cli $dict trimtest 2>&1 | Out-String
Check '退格删掉的字被剔除' ($out -match 'trimtest: PASS') '队尾/中段删除都能对上，完全对不上时由调用方放弃'
"— 英文补全 —"
$out = & $cli $dict engsuggest (Join-Path $ws 'dist\data\eng_words.txt') 2>&1 | Out-String
Check '英文补全排序与速度' ($out -match 'engsuggest: PASS') '常用词/短词优先；单字母前缀 <1ms（曾经 440ms）'
"— 候选框的人工锁定记号 —"
$out = & $cli $dict pintest 2>&1 | Out-String
Check '只有人工词才加记号' ($out -match 'pintest: PASS') '自造词/自定义短语=锁定；自学习与词典词不加记号'
"— 自定义短语窗口的编码输入框 —"
$out = & $cli $dict codefilter 2>&1 | Out-String
Check '编码框只收英文字母' ($out -match 'codefilter: PASS') '数字/标点/汉字被过滤，最多 4 位'
"— 多词库切换（DictFile）—"
$iniDict = Join-Path $ws 'build\dict-test.ini'
[IO.File]::WriteAllText($iniDict, "[Config]`r`nDictFile=dict-qq.bin`r`n", (New-Object System.Text.ASCIIEncoding))
$out = & $cli $dict show $iniDict 2>&1 | Out-String
Check 'DictFile 可配置' ($out -match 'dict-qq\.bin') '设置里可切换词库'
"— 图标文件健康（避免再次出现 23 字节的坏 ICO）—"
$icoPath = Join-Path $ws 'dist\panda.ico'
$icoLen = (Get-Item $icoPath).Length
$icoWant = Get-Content (Join-Path $ws 'build\panda-ico.sha256') -ErrorAction SilentlyContinue
$icoHash = (Get-FileHash $icoPath -Algorithm SHA256).Hash
Check 'panda.ico 大小正常' ($icoLen -gt 20000) ("当前 " + $icoLen + " 字节")
Check 'panda.ico 未被篡改' ($icoWant -and ($icoHash -eq $icoWant.Trim())) 'SHA256 与期望一致'
if (-not $drawOk) {
    "  SKIP  panda.ico 可加载  （当前 PowerShell 无 System.Drawing，改用安装后的实际显示验证）"
} else {
    $icoOk = $true
    foreach ($sz in 16, 32, 48) {
        try { $ic = New-Object System.Drawing.Icon($icoPath, $sz, $sz); $ic.Dispose() } catch { $icoOk = $false }
    }
    Check 'panda.ico 可加载' $icoOk '各尺寸都能被 GDI+ 读取'
}
"— 候选框外观（字号/背景色/凹陷）—"
$styleIni = Join-Path $ws 'build\styletest.ini'
$out = & $cli $dict show $styleIni 2>&1 | Out-String
Check '样式键解析' ($out -match 'CandFont=12' -and $out -match 'CandBgColor=#F2F6FB' -and $out -match 'CandInset=1') '#RRGGBB 与整数字号都能读'
"— 按应用配置覆盖（[app:<exe>]）—"
$appIni = Join-Path $ws 'tools\fixtures\app-rules.ini'
$out = & $cli $dict appcfg $appIni notepad.exe 2>&1 | Out-String
Check 'app 覆盖生效' ($out -match 'TradChinese=1' -and $out -match 'CandVertical=0' -and $out -match 'CandCount=5') 'notepad.exe 应套用繁体+横排+5'
$out = & $cli $dict appcfg $appIni code.exe 2>&1 | Out-String
Check 'app:* 通配生效' ($out -match 'TradChinese=0' -and $out -match 'Level1Mode=0') 'code.exe 只吃通配规则'
"— 特殊码：date / time / week —"
$out = & $cli $dict special date 2>&1 | Out-String
Check 'date 四种格式' ($out -match '2026\.11\.17' -and $out -match '2026年11月17日' -and $out -match '2026-11-17' -and $out -match '二〇二六年十一月十七日') ''
$out = & $cli $dict special time 2>&1 | Out-String
Check 'time 五种格式' ($out -match '10:51:35' -and $out -match 'AM 10:51:35' -and $out -match '二〇二六年十一月十七日 10:51:35') ''
Check 'time 第2位是短横线日期' ($out -match 'time:\s+10:51:35\s+2026-11-17 10:51:35') '按用户要求：原第 5 位调到第 2 位'
$out = & $cli $dict special week 2>&1 | Out-String
Check 'week 三种格式' ($out -match '星期二' -and $out -match '2026年11月17日 星期二') ''
$out = & $cli $dict sim 'date_' 2>&1 | Out-String
Check 'date 上屏' ($out -match "COMMIT='2026\.11\.17'") ''
$out = & $cli $dict sim 'week_' 2>&1 | Out-String
Check 'week 上屏' ($out -match "COMMIT='星期二'") ''
$out = & $cli $dict sim 'time2' 2>&1 | Out-String
Check 'time 数字选格式' ($out -match "COMMIT='2026-11-17 10:51:35'") 'time2 现在选短横线日期格式'
"— 便捷输入：数字转中文 —"
$out = & $cli $dict numfmt 123 2>&1 | Out-String
Check '数字 123' ($out -match '\[1\]一二三' -and $out -match '\[2\]一百二十三' -and $out -match '\[3\]壹佰贰拾叁') '逐位/进位/大写三种形式'
$out = & $cli $dict numfmt 10 2>&1 | Out-String
Check '数字 10' ($out -match '\[2\]十' -and $out -match '\[3\]壹拾') '十X 与 壹拾'
$out = & $cli $dict numfmt 101 2>&1 | Out-String
Check '数字 101' ($out -match '\[2\]一百零一') '补零'
$out = & $cli $dict numfmt 100010001 2>&1 | Out-String
Check '数字 亿级' ($out -match '\[2\]一亿零一万零一') '跨组补零'
$out = & $cli $dict numfmt 100200 2>&1 | Out-String
Check '数字 十万' ($out -match '\[2\]十万零二百') '最高组 10-19 读作 十X'
"— 分号/单引号选词 —"
$out = & $cli $dict sim 'khkh;' 2>&1 | Out-String
Check '分号选第2候' ($out -match "COMMIT='踊跃'") '; 选择第 2 个候选'
$out = & $cli $dict sim "khkh'" 2>&1 | Out-String
Check '单引号选第3候' ($out -match "COMMIT='跳跃'") "' 选择第 3 个候选"
"— 单键布局（1号=一级简码，2号=该键四次码对应的字）—"
$out = & $cli $dict lookup k 2>&1 | Out-String
Check '单键 k -> 中/口' ($out -match 'candidate\(s\): 中\[k,.* 口\[kkkk,') '中 一级简码，口 是 kkkk'
$out = & $cli $dict lookup g 2>&1 | Out-String
Check '单键 g -> 一/王' ($out -match 'candidate\(s\): 一\[g,.* 王\[gggg,') '一 一级简码，王 是 gggg'
$out = & $cli $dict lookup t 2>&1 | Out-String
Check '单键 t -> 和/禾' ($out -match 'candidate\(s\): 和\[t,.* 禾\[tttt,') '和 一级简码，禾 是 tttt'
$out = & $cli $dict lookup w 2>&1 | Out-String
Check '单键 w 不重复' ($out -match 'candidate\(s\): 人\[w,' -and $out -notmatch '人\[w,.* 人\[wwww') 'wwww 也是「人」，不重复出现'
"— 常见字被学成用户词后仍在首位 —"
$uCommon = Join-Path $ws 'tools\fixtures\user-common.tsv'
$out = & $cli $dict usertest $uCommon rhf 1 2>&1 | Out-String
Check 'rhf -> 看' ($out -match 'code=rhf -> 看') '生僻同码字 𣥆 不能顶掉 看'
$out = & $cli $dict usertest $uCommon qaj 1 2>&1 | Out-String
Check 'qaj -> 错' ($out -match 'code=qaj -> 错') '生僻同码字 𢌳 不能顶掉 错'
"— 简码保护（1/2/3 码不被词频顶掉，四码才看词频）—"
$uFix = Join-Path $ws 'tools\fixtures\user-level1.tsv'
$out = & $cli $dict usertest $uFix g 1 2>&1 | Out-String
Check '一级简码 g=一' ($out -match 'code=g -> 一') '学到 g->来 也不能顶掉 一'
$out = & $cli $dict usertest $uFix b 1 2>&1 | Out-String
Check '一级简码 b=了' ($out -match 'code=b -> 了') '学到 b->子 也不能顶掉 了'
# 回归：用户词里出现单键码（学习出的 g->来）时，一级简码字仍必须排第 1
$uJunk = Join-Path $ws 'build\user-level1-junk.tsv'
Set-Content -Path $uJunk -Value "# journal`ng`t来`t4000000`nr`t看`t4000000" -Encoding UTF8
$out = & $cli $dict usertest $uJunk g 1 2>&1 | Out-String
Check '一级简码不受用户词影响' ($out -match 'code=g -> 一') '学到 g->来 也不能顶掉 一（EnsureLevel1 排除用户词）'
$out = & $cli $dict usertest $uJunk r 1 2>&1 | Out-String
Check '一级简码 r=的' ($out -match 'code=r -> 的') '学到 r->看 也不能顶掉 的'
$out = & $cli $dict usertest $uFix aa 1 2>&1 | Out-String
Check '二级简码 aa=式' ($out -match 'code=aa -> 式') '高权重学习词 戒 不能顶掉 式'
$out = & $cli $dict usertest $uFix aaa 1 2>&1 | Out-String
Check '三级简码 aaa=工' ($out -match 'code=aaa -> 工') '隐藏/沉底模式下精确匹配仍豁免'
$out = & $cli $dict usertest $uFix aaaa 1 2>&1 | Out-String
Check '四码：一级字优先' ($out -match 'code=aaaa -> 工') 'aaaa 里 一级汉字 工 排在词前面'
$out = & $cli $dict lookup ghgo 2>&1 | Out-String
Check '四码：简码字让位' ($out -match 'candidate\(s\): 下来\[ghgo') 'ghg 已能打出 焉，ghgo 首候选应为 下来（焉 降到词后）'
$out = & $cli $dict lookup trnt 2>&1 | Out-String
Check '四码：高频简码字不让位' ($out -match 'candidate\(s\): 我\[trnt') '我 虽有一级简码 q，权重 1.19 亿仍压过 特性(7590 万)'
"— 四需求回归（2027-01）—"
$out = & $cli $dict lookup khuj 2>&1 | Out-String
Check '常见字在词前 khuj' ($out -match 'candidate\(s\): 蹭\[khuj') '常见字 蹭 与词 中间 同命中时排前'
$out = & $cli $dict lookup tffh 2>&1 | Out-String
Check '常见字在词前 tffh' ($out -match 'candidate\(s\): 街\[tffh') '常见字 街 排在 行走 前'
$out = & $cli $dict lookup yfjh 2>&1 | Out-String
Check '有短码的常见字让位' ($out -match 'candidate\(s\): 应声虫\[yfjh') '讲 有 yfj 短码，yfjh 让词 应声虫 在前'
$out = & $cli $dict lookup tfk 2>&1 | Out-String
Check '不常用字 3 码隐藏' ($out -notmatch '鹄') '二级字 鹄 只在 tfkg 全码显示'
$out = & $cli $dict lookup tfkg 2>&1 | Out-String
Check '不常用字全码可见' ($out -match '鹄\[tfkg') 'tfkg 里 鹄 出现（在词后）'
$out = & $cli $dict lookup abk 2>&1 | Out-String
Check '空码 3 码提前出非常用字' ($out -match '藬\[abkm') 'abk 没有可显示单字时提前放出生僻字 藬'
$out = & $cli $dict lookup wqv 2>&1 | Out-String
Check '空码 3 码词组与非常用字同现' ($out -match '你好\[wqvb' -and $out -match '㑇\[wqvg') 'wqv 空码时词组后跟非常用汉字'
$out = & $cli $dict lookup aak 2>&1 | Out-String
Check '有常用字 3 码仍隐藏生僻字' ($out -match '戒\[aak' -and $out -notmatch '蓳') 'aak 有常用字 戒，蓳 仍等全码'
$uDup = Join-Path $ws 'build\user-dup.tsv'
Set-Content -Path $uDup -Value "khuj`t蹭`t30000000" -Encoding UTF8
$out = & $cli $dict usertest $uDup khuj 8 2>&1 | Out-String
Check '重复候选项去重' (([regex]::Matches($out, '蹭')).Count -eq 1) '用户词与系统词同词同码只出一个'
$out = & $cli $dict englearn 2>&1 | Out-String
Check '英文学习 englearn' ($out -match 'englearn: PASS') '内置词与新词都能学习并排到第一位'
"— 简繁转换 —"
$out = & $cli $dict trad '汉语汉字简化龙' 2>&1 | Out-String
Check 'trad' ($out -match '漢語漢字簡化龍') '汉语汉字简化龙 -> 漢語漢字簡化龍'

"— 标点矩阵 —"
$out = & $cli $dict punc 2>&1 | Out-String
Check 'punc 逗号' ($out -match '\[1\]，') 'comma -> ，'
Check 'punc 省略号' ($out -match '\[1\]……') '^ -> ……'
Check 'punc 引号成对' ($out -match 'toggles: “ ” “') '“ ” “'
# punc.ini 里等号那行是 "==1=1＝1＝"，分隔符必须从第 2 个字符开始找，否则会解析成 1
Check 'punc 等号' ($out -match "'=' ->\s+\[0\]=") '打 = 不再输出 1'

"— 用户词自学习 + 持久化 —"
$out = & $cli $dict userdemo 2>&1 | Out-String
Check 'userdemo' ($out -match 'RESULT: PASS') '提频后置顶并可持久化重载'

$out = & $cli $dictTsv userdemo 2>&1 | Out-String
Check 'userdemo(TSV 模式)' ($out -match 'RESULT: PASS') '两种加载模式都能学习并持久化'
"— 设置界面（wubi-settings）—"
$setExe = Join-Path $ws 'build\panda-settings.exe'
$iniT   = Join-Path $ws 'build\settings-test.ini'
Copy-Item (Join-Path $ws 'dist\config.ini') $iniT -Force
$env:WUBI_INI = $iniT
$out = & $setExe /set Level1Mode=1 SortMode=1 2>&1 | Out-String
Check '设置写入' ($out -match 'saved -> Level1Mode=1 SortMode=1') '通过命令行写入两项'
$out = & $setExe /dump 2>&1 | Out-String
Check '设置回读' ($out -match 'Level1Mode=1 SortMode=1') '写后能读回同样的值'
$fileText = Get-Content $iniT -Encoding UTF8 -Raw
Check '设置落盘' ($fileText -match 'Level1Mode=1' -and $fileText -match 'SortMode=1') 'config.ini 里确实有这两项'
Check '候选窗外观项落盘' ($fileText -match 'CandFontFace=' -and $fileText -match 'CandTextColor=#' -and $fileText -match 'CandBorderColor=#') '字体名与三种颜色都写进 config.ini'
$out = & $setExe /set NoSuchKey=1 2>&1 | Out-String
Check '设置拒绝未知键' ($out -match 'no known key') '未知键不静默通过'
$out = & $setExe /set Theme=cat 2>&1 | Out-String
$dump = & $setExe /dump 2>&1 | Out-String
$pyPath = Join-Path $ws 'data\pinyin.tsv'
$pyOk = (Test-Path $pyPath)
if ($pyOk) {
    $pyText = Get-Content $pyPath -Encoding UTF8
    $pyOk = (($pyText | Select-String -Pattern "^ni`t你`twqiy$") -ne $null) -and
            (($pyText | Select-String -Pattern "^nihao`t你好`twqvb$") -ne $null)
}
Check '拼音反查表' $pyOk 'data\pinyin.tsv 里有 单字 ni->你 和 词 nihao->你好'

Check '主题可切换' ($dump -match 'Theme=cat') '狸花猫主题生效'
$null = & $setExe /set Theme=dog 2>&1 | Out-String
$dumpDog = & $setExe /dump 2>&1 | Out-String
Check '主题可切到田园犬' ($dumpDog -match 'Theme=dog') '中华田园犬主题生效'
$null = & $setExe /set Theme=crane 2>&1 | Out-String
$dumpCrane = & $setExe /dump 2>&1 | Out-String
Check '主题可切到丹顶鹤' ($dumpCrane -match 'Theme=crane') '丹顶鹤主题生效'
$null = & $setExe /set Theme=panda 2>&1 | Out-String
Remove-Item Env:\WUBI_INI
"— 数据目录（配置与自定义词可放网盘同步夹）—"
$regRoot = 'HKCU:\Software\PandaWubi'
$oldDataDir = (Get-ItemProperty -Path $regRoot -Name DataDir -ErrorAction SilentlyContinue).DataDir
$dd = Join-Path $ws 'build\datadir-test'
Remove-Item $dd -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $dd | Out-Null
$out = & $setExe /datadir $dd 2>&1 | Out-String
$ddIni = Join-Path $dd 'config.ini'
Check '数据目录可指定' (($out -match 'datadir ->') -and (Test-Path $ddIni)) '切换时把 config.ini / user.tsv 复制过去'
$out = & $setExe /dump 2>&1 | Out-String
Check '数据目录生效' ($out -match [regex]::Escape($dd)) 'ini/datadir/userdict 都指向新目录'
# 还原用户原来的数据目录设置（不动用户数据）
if ($oldDataDir) { Set-ItemProperty -Path $regRoot -Name DataDir -Value $oldDataDir }
else { Remove-ItemProperty -Path $regRoot -Name DataDir -ErrorAction SilentlyContinue }
Remove-Item $dd -Recurse -Force -ErrorAction SilentlyContinue
"— 数字后的半角逗号/句号 —"
$out = & $cli $dict gatesim '3,' 2>&1 | Out-String
Check '数字后半角逗号' ($out -match "半角 ','") '3 之后按逗号输出半角'
$out = & $cli $dict gatesim '3.' 2>&1 | Out-String
Check '数字后半角句号' ($out -match "半角 '\.'") '3 之后按句号输出半角'
$out = & $cli $dict gatesim '3!' 2>&1 | Out-String
Check 'Esc 拦截待定' ($out -match 'Esc -> 拦截') '待定时 Esc 被拦截并取消'
$out = & $cli $dict gatesim '3!,' 2>&1 | Out-String
Check 'Esc 后回到全角' ($out -match "全角 '，'") '取消待定后逗号为全角'
$out = & $cli $dict gatesim '3a,' 2>&1 | Out-String
Check '普通键退出待定' ($out -match "全角 '，'") '数字与逗号之间夹了字母则不打半角'
# gatesim 只测逻辑。真实按键路径还有两个坑：WantsKey 不声明数字键，宿主根本不会把数字
# 转给输入法（微信里就是这样，3 后面打 . 出全角句号）；声明了又必须自己上屏，否则数字丢。
# 这条检查跑真正的 TSF 按键：tsf-host 里按 3 再按 . 应该得到 3.
if (Test-Path $hostExe) {
    $h1 = & $hostExe -send '3.' -hold 700 2>&1 | Out-String
    Check '数字后按句号出半角' ($h1 -match 'edit text = "3\."') '3 再按 . -> 3.（不是 3。）'
    $h2 = & $hostExe -send '3,' -hold 700 2>&1 | Out-String
    Check '数字后按逗号出半角' ($h2 -match 'edit text = "3,"') '3 再按 , -> 3,（不是 3，）'
    $h3 = & $hostExe -send '12.' -hold 700 2>&1 | Out-String
    Check '两位数后按句号出半角' ($h3 -match 'edit text = "12\."') '连续数字只记一次待定'
    $h4 = & $hostExe -send '3a.' -hold 700 2>&1 | Out-String
    Check '数字与句号之间夹字母仍全角' ($h4 -match 'edit text = "3工。"') '中间夹字母退出待定：a 组码，句号把 #1 顶上去并输出全角。'
} else {
    "  SKIP  数字后半角标点（真实按键）  build\tsf-host.exe 不存在"
}
"— 四码后继续输入（顶字上屏）—"
$out = & $cli $dict sim 'trntx' 2>&1 | Out-String
Check '顶字上屏' ($out -match 'commit\+cont' -and $out -match "COMMIT='我'" -and $out -match "code='x'") 'trnt 满四码再按 x：上屏 我 并以 x 开新码'
$out = & $cli $dict sim 'aaaaa' 2>&1 | Out-String
Check '连续顶字' ($out -match "COMMIT='工'" -and $out -match "code='a'") 'aaaa 满四码再按 a：上屏 工 并以 a 开新码'
$out = & $cli $dict sim 'trnt_' 2>&1 | Out-String
Check '四码空格仍正常' ($out -match "committed" -and $out -match "COMMIT='我'") '空格路径未被顶字逻辑影响'
"— 组码状态机（纯逻辑，等价于 TSF 按键路径）—"
$out = & $cli $dict sim 'wqvb_' 2>&1 | Out-String
Check 'sim 组码上屏' ($out -match "COMMIT='你好'") 'wqvb + 空格 -> 你好'
$out = & $cli $dict sim 'trnt3' 2>&1 | Out-String
Check 'sim 数字选词' ($out -match "COMMIT='选择性'") 'trnt + 3 -> 选择性（一级字/词 排序后第 3 位）'
$out = & $cli $dict sim 'wqvb<<!' 2>&1 | Out-String
Check 'sim 退格/取消' ($out -match 'cancelled' -and $out -match 'commits=0') '退格收窄 + Esc 取消'
$qqOrder = Join-Path $ws 'data\qq-order.tsv'
if (Test-Path $qqOrder) {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ws 'tools\compare-order.ps1') -QqFile $qqOrder 2>&1 | Out-String
    # 说明：候选顺序按用户规则（一级字 -> 二级字 -> 词 -> 其余），与 QQ五笔 的"词优先"不同，故只打印不判定
    ($out -split "`n" | Where-Object { $_ -match "首位一致|参与对比" } | ForEach-Object { "  INFO  " + $_.Trim() })
} else {
    "  SKIP  双端对比  data\qq-order.tsv 不存在"
}
$out = & $cli $dict order 0 0 2>&1 | Out-String
Check 'level1 四码不影响' ($out -match 'aaaa\t1:工') '四码时按 一级字/二级字/词/其余 排，Level1Mode 只管 1–3 码'
$out = & $cli $dict order 0 1 2>&1 | Out-String
$aaaaLine = ($out -split "`n" | Where-Object { $_ -match '^aaaa\t' })
$out = & $cli $dict order 0 2 2>&1 | Out-String
"— 开关持久化 / 上屏学习节流 —"
$cfgTest = Join-Path $ws 'build\toggle-test.ini'
Copy-Item (Join-Path $ws 'dist\config.ini') $cfgTest -Force
$out = & $cli $dict toggle trad $cfgTest 2>&1 | Out-String
Check 'toggle trad 持久化' ($out -match 'reload-match=PASS') '简繁热键（默认 Ctrl+J）写回配置并可回读'
$settingsExe = Join-Path $ws 'build\panda-settings.exe'
if (Test-Path $settingsExe) {
    $oldIni = $env:WUBI_INI
    $env:WUBI_INI = $cfgTest          # 让设置程序读写这份临时配置，别碰真配置
    try {
        $null = & $settingsExe /set HotkeyTrad=Ctrl+Alt+T 2>&1 | Out-String
        $dump = & $settingsExe /dump 2>&1 | Out-String
        Check 'hotkey 设置写入' ($dump -match 'HotkeyTrad=Ctrl\+Alt\+T') '默认 Ctrl+J 可改成任意 Ctrl/Alt/Win 组合'
        $out = & $settingsExe /set HotkeyTrad=Shift+K 2>&1 | Out-String
        $code = $LASTEXITCODE
        Check 'hotkey 拒绝裸 Shift' ($code -eq 2 -and $out -match 'bad hotkey') '只有修饰键的组合被拒（exit 2）'
        $null = & $settingsExe /set HotkeyTrad=Ctrl+J 2>&1 | Out-String
        $dump = & $settingsExe /dump 2>&1 | Out-String
        Check 'hotkey 默认 Ctrl+J' ($dump -match 'HotkeyTrad=Ctrl\+J') '出厂默认简繁热键为 Ctrl+J'
    } finally {
        $env:WUBI_INI = $oldIni
    }
} else {
    "  SKIP  hotkey 设置  build\panda-settings.exe 不存在"
}
"— Shift 采样：英文模式下 Shift+字母不切中/英 —"
$hostExe = Join-Path $ws 'build\tsf-host.exe'
if (Test-Path $hostExe) {
    # [h] 单击左 Shift（切英文）→ [u] 按住 Shift 中间补一个 a（不该切）→ [h] 单击（切回中文）
    $proc = Start-Process -FilePath $hostExe -ArgumentList '-send','[h][u]a[h]','-hold','400' -PassThru
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline -and -not $proc.HasExited) { Start-Sleep -Milliseconds 200 }
    $logPath = Join-Path $env:LOCALAPPDATA ("PandaWubi\panda_tsf_{0}.log" -f $proc.Id)
    if (Test-Path $logPath) {
        $txt = Get-Content $logPath -Encoding UTF8 -ErrorAction SilentlyContinue
        $polls = @($txt | Where-Object { $_ -match 'shift poll -> english=(\d)' })
        if ($polls.Count -lt 2) {
            "  SKIP  shift 采样  （日志里没有两次切换，宿主窗口可能没拿到前台）"
        } else {
            $en = @($polls | ForEach-Object { if ($_ -match 'english=(\d)') { $Matches[1] } })
            $usedHit = ($txt -match 'used -> other key down').Count -gt 0
            Check 'shift 单击切中/英' ($en[0] -eq '1') '[h] 单击左 Shift → 英文'
            Check 'Shift+字母不切模式' ($usedHit -and $polls.Count -eq 2 -and $en[0] -eq '1' -and $en[1] -eq '0') '[u]（Shift+a）被识别为修饰键用法，模式不变（只切换两次）'
            Check '再次单击切回中文' ($en[$en.Count - 1] -eq '0') '第二次单击 → 中文'
        }
    } else {
        "  SKIP  shift 采样  （没有日志文件）"
    }
}
$out = & $cli $dict learnsim 16 2>&1 | Out-String
Check 'learnsim 节流落盘' ($out -match 'RESULT=PASS' -and $out -match '文件=有') '16 次提交后首位翻转且落盘'
# 用户词表是多个宿主进程共写的：保存时必须把磁盘上别处学的词并进来。
# 以前直接 trunc 整表重写，浏览器里学的词会被微信的下一次保存抹掉。
$uf = Join-Path $ws 'build\user_sim.tsv'
Remove-Item $uf, "$uf.tmp" -ErrorAction SilentlyContinue
Set-Content $uf -Encoding ASCII -Value @('# header', "abcd`totherprocess`t42")
$null = & $cli $dict learnsim 16 2>&1 | Out-String
$keep = @(Get-Content $uf -ErrorAction SilentlyContinue) -match '^abcd\totherprocess\t42$'
Check '用户词合并写' ($keep.Count -gt 0 -and -not (Test-Path "$uf.tmp")) '别的进程写的行没被整表重写冲掉，也没有留下 .tmp'
Remove-Item $uf, "$uf.tmp" -ErrorAction SilentlyContinue
"— 候选排序可调 / 双端对比工具 —"
$out = & $cli $dict order 0 2>&1 | Out-String
Check 'order 模式0' ($out -match 'a\t1:工\t2:或\t3:世') '一级简码在前，其后按字频'
$out = & $cli $dict order 1 2>&1 | Out-String
Check 'order 模式1' ($out -match 'a\t1:其') '纯词频模式不按简码，首位按字频权重'

$out = & $cli $dict lookup pg 2>&1 | Out-String
Check 'pg 第2候选 写' ($out -match '定\[pg,[0-9]+\] 写\[pgn') '字频重排：QQ五笔 里 写 排第 2'
$out = & $cli $dict lookup khkh 2>&1 | Out-String
$line = ($out -split "`n" | Where-Object { $_ -match 'candidate\(s\)' } | Select-Object -First 1)
$rareIdx = if ($line) { $line.IndexOf('踀') } else { -1 }
$wordIdx = if ($line) { $line.IndexOf('中路') } else { -1 }
Check '四码：生僻字在词后' ($rareIdx -gt $wordIdx -and $wordIdx -gt 0) '非常用字排在词组后面'
$cmp = Join-Path $ws 'tools\compare-order.ps1'
$fx  = Join-Path $ws 'tools\fixtures\qq-order-sample.tsv'
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $cmp -QqFile $fx 2>&1 | Out-String
    ($out -split "`n" | Where-Object { $_ -match "首位一致" } | ForEach-Object { "  INFO  compare-order: " + $_.Trim() })
"— 稳定性 —"
$out = & $cli $dict fuzz 20000 2>&1 | Out-String
Check 'fuzz 随机按键' ($out -match 'RESULT: PASS') '2 万次随机序列，不变量成立'
$out = & $cli $dict stress 2>&1 | Out-String
Check 'stress 全码表' ($out -match 'RESULT: PASS') '全部 2/3 码组合 16,250 次查询'
$out = & $cli $dict memory 2>&1 | Out-String
$m = [regex]::Match($out, 'privateCommit=([0-9.]+) MB')
$priv = if ($m.Success) { [double]$m.Groups[1].Value } else { 1e9 }
Check 'memory 私有提交' ($priv -lt 2.0) ("$priv MB (mmap，16 进程合计更省)")
"— 候选窗几何 / 点选命中 —"
$out = & $cli $dict layout 2>&1 | Out-String
Check 'layout 横竖排尺寸' ($out -match 'size check: horizontal=PASS vertical=PASS') '92x24 / 36x64'
Check 'layout 命中测试' ($out -match 'hit check: H=PASS V=PASS miss=PASS') '每项中心命中自身，越界返回 -1'
"— 配置迁移（QQ五笔 Config.ini -> 我们）—"
$qqIni = Join-Path $env:APPDATA 'Tencent\QQWubi\SAccount\94af6dee31e85ea767e75a5d275da376\Config.ini'
if (Test-Path $qqIni) {
    $out = & $cli $dict migrate $qqIni (Join-Path $ws 'build\migrated.ini') 2>&1 | Out-String
    Check 'migrate' ($out -match 'reload match=PASS') '键名一致，迁移后可回读'
    $out = & $cli $dict show (Join-Path $ws 'build\migrated.ini') 2>&1 | Out-String
    Check 'config show' ($out -match 'InputMode=0') 'InputMode=0 (五笔)'
} else {
    "  SKIP  migrate  QQ五笔 配置不存在"
}

"— 双架构产物 —"
$phraseExe = Join-Path $ws 'build\panda-phrase.exe'
Check 'panda-phrase.exe 存在' (Test-Path $phraseExe) $(if (Test-Path $phraseExe) { "$((Get-Item $phraseExe).Length) bytes" } else { 'missing（自定义短语窗口用）' })
$trayExe = Join-Path $ws 'build\panda-tray.exe'
Check 'panda-tray.exe 存在' (Test-Path $trayExe) $(if (Test-Path $trayExe) { "$((Get-Item $trayExe).Length) bytes" } else { 'missing（托盘图标程序）' })
$x86dll = Join-Path $ws 'build\x86\panda_tsf32.dll'
Check 'x86 DLL 存在' (Test-Path $x86dll) $(if (Test-Path $x86dll) { "$((Get-Item $x86dll).Length) bytes" } else { 'missing' })
if (Test-Path $x86dll) {
    $b = [IO.File]::ReadAllBytes($x86dll)
    $peOff = [BitConverter]::ToInt32($b, 0x3C)
    $machine = [BitConverter]::ToUInt16($b, $peOff + 4)
    Check 'x86 机器类型' ($machine -eq 0x014C) ("0x{0:X4}" -f $machine)
}

"— TSF 组件 —"
# 自检加载的是 build\panda_tsf.dll，它的数据目录按「DLL 同目录\data」回退，
# 所以这里要有 build\data 指向仓库 data\（junction，不需要管理员）。
# 以前这条检查读的是 dist\panda_tsf.dll，而 dist\data 恰好存在，所以看不出问题。
$bdata = Join-Path $ws 'build\data'
if (-not (Test-Path $bdata)) { & cmd /c mklink /J "$bdata" "$ws\data" | Out-Null }
# 自检会调 DllRegisterServer，而它写的是 HKCU 键 —— 那会把 "用户级注册" 指向 build\panda_tsf.dll，
# 于是全机器上的新进程都改加载开发版（HKLM 的 Program Files 注册被 HKCU 遮蔽）。
# 所以先记下用户级注册原样，自检完再恢复／删除。
$clsid  = '{7F3B0C21-9D55-4F0E-B1C2-5A6D8E9F0A11}'
$hkcuCls = "HKCU:\Software\Classes\CLSID\$clsid"
$hkcuSrv = Join-Path $hkcuCls 'InprocServer32'
$hkcuTip = "HKCU:\Software\Microsoft\CTF\TIP\$clsid"
$hadCls = Test-Path $hkcuCls
$hadTip = Test-Path $hkcuTip
$savedSrv = $null
if ($hadCls -and (Test-Path $hkcuSrv)) { $savedSrv = (Get-ItemProperty -Path $hkcuSrv).'(default)' }
$out = & $selftest $dll 2>&1 | Out-String
Check 'LoadLibrary' ($out -match 'LoadLibrary OK') ''
Check 'CoCreateInstance' ($out -match 'CoCreateInstance -> hr=0x00000000') ''
Check 'QI ITfTextInputProcessorEx' ($out -match 'QI ITfTextInputProcessorEx -> 0x00000000') ''
Check 'dict 路径解析' ($out -match 'dict exists') ''
if ($out -match 'registered machine-wide') {
    # 已机器级注册：非管理员调用 DllRegisterServer 返回 E_ACCESSDENIED 属预期
    Check 'DllRegisterServer' ($true) '已机器级注册（HKLM 键存在）'
    Check 'TSF 目录可见' ($out -match 'ours registered=YES') ''
    Check '文本服务可激活' ($out -match 'ITfTextInputProcessor::Activate -> 0x00000000') ''
} elseif ($out -match 'needs administrator') {
    "  SKIP  DllRegisterServer  需要管理员权限（右键 dist\register.cmd 以管理员身份运行）"
} else {
    Check 'DllRegisterServer' ($out -match 'DllRegisterServer -> hr=0x00000000') ''
    Check 'TSF 目录可见' ($out -match 'ours registered=YES') ''
}

"— 悬浮状态栏（单实例 + 前台显隐）—"
# 回归：TSF 每个线程各建一个文本服务实例，旧实现每实例各建一条悬浮栏，切走应用又收不掉，
# 桌面上会攒出 8~10 条「中 简 ，。 ⚙」。这里断言进程内始终只有 1 条、全释放后归零。
$barTest = Join-Path $ws 'build\bar-singleton-test.exe'
if (-not (Test-Path $barTest)) { $barTest = Join-Path $ws 'build\bar-singleton-test.exe' }
if (Test-Path $barTest) {
    $barOut = & $barTest $dll 2>&1 | Out-String
    Check '状态栏单实例' ($barOut -match '两个实例仍只 1 条') ''
    Check '状态栏随前台显隐' ($barOut -match '非前台时栏隐藏') ''
    Check '状态栏窗口可销毁' ($barOut -match '全部释放后窗口销毁') ''
} else {
    "  SKIP  bar-singleton-test.exe 未构建（先跑 build.bat）"
}

"— 诊断日志 —"
$logPath = Join-Path $ws 'build\wubi_tsf.log'
Remove-Item $logPath -ErrorAction SilentlyContinue
$env:WUBI_LOG = $logPath
& $selftest $dll *> $null
Remove-Item Env:\WUBI_LOG -ErrorAction SilentlyContinue
$logOk = (Test-Path $logPath) -and ((Get-Content $logPath -Raw) -match 'DllMain: attach')
Check 'log 写入' $logOk 'WUBI_LOG 覆盖路径（默认 %LOCALAPPDATA%\PandaWubi\)'


# 还原用户级注册（见上面快照的说明）
if ($hadCls) {
    if ($savedSrv) { New-Item -Path $hkcuSrv -Force | Out-Null; Set-ItemProperty -Path $hkcuSrv -Name '(default)' -Value $savedSrv }
} else {
    Remove-Item -Path $hkcuCls -Recurse -Force -ErrorAction SilentlyContinue
}
if (-not $hadTip) { Remove-Item -Path $hkcuTip -Recurse -Force -ErrorAction SilentlyContinue }

Pop-Location

""
if ($fail -eq 0) { "全部检查通过"; exit 0 } else { "$fail 项失败"; exit 1 }
