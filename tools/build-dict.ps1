# 合成替代品词库 v2
#   基座: Rime wubi86.dict.yaml 的全部 (词, 码, 权重)  —— 自带一级/二级简码与 Google 词频
#   补充: QQ五笔 系统词库中 Rime 未覆盖的词, 用五笔86规则生成全码
# 输出: code <TAB> word <TAB> weight <TAB> source
param(
  [string]$CharTable = 'D:\MobileSync\hanfu\src\wubi\data\char_fullcodes.tsv',
  [string]$QqWords   = 'D:\MobileSync\hanfu\src\wubi\data\wubi_words.tsv',
  [string]$YamlPath  = "$env:APPDATA\Rime\wubi86.dict.yaml",
  [string]$OutPath   = 'D:\MobileSync\hanfu\src\wubi\data\qqwubi86.dict.tsv'
)

$charCode = @{}
foreach ($l in [IO.File]::ReadAllLines($CharTable)) {
  $p = $l.Split("`t"); if ($p.Count -ge 2) { $charCode[$p[0]] = $p[1] }
}

function GenCode([string]$word) {
  $n = $word.Length
  $codes = @()
  for ($i = 0; $i -lt $n; $i++) {
    $ch = [string]$word[$i]
    if (-not $charCode.ContainsKey($ch)) { return $null }
    $codes += $charCode[$ch]
  }
  switch ($n) {
    1 { return $codes[0] }
    2 { return ($codes[0].Substring(0,2) + $codes[1].Substring(0,2)) }
    3 { return ($codes[0].Substring(0,1) + $codes[1].Substring(0,1) + $codes[2].Substring(0,2)) }
    4 { return ($codes[0].Substring(0,1) + $codes[1].Substring(0,1) + $codes[2].Substring(0,1) + $codes[3].Substring(0,1)) }
    default { return ($codes[0].Substring(0,1) + $codes[1].Substring(0,1) + $codes[2].Substring(0,1) + $codes[$n-1].Substring(0,1)) }
  }
}

$dict = @{}
$srcMap = @{}
$rimeWords = New-Object 'System.Collections.Generic.HashSet[string]'
$rimeCount = 0

foreach ($l in [IO.File]::ReadAllLines($YamlPath)) {
  if ($l.Length -eq 0 -or $l[0] -eq '#') { continue }
  $p = $l.Split("`t")
  if ($p.Count -lt 2) { continue }
  $w = $p[0]; $c = $p[1]
  if ($c -notmatch '^[a-y]{1,4}$') { continue }
  $wt = 0L
  if ($p.Count -ge 3) { [void][long]::TryParse($p[2], [ref]$wt) }
  $k = "$c|$w"
  if (-not $dict.ContainsKey($k) -or $wt -gt $dict[$k]) { $dict[$k] = $wt }
  $srcMap[$k] = 'rime'
  [void]$rimeWords.Add($w)
  $rimeCount++
}
"Rime 条目: $rimeCount  去重后: $($dict.Count)  独立词: $($rimeWords.Count)"

$qqNew = 0; $qqSkip = 0; $noCode = 0
$seenWord = New-Object 'System.Collections.Generic.HashSet[string]'
foreach ($l in [IO.File]::ReadAllLines($QqWords)) {
  if ($l.Length -eq 0 -or $l[0] -eq 'o') { continue }
  $p = $l.Split("`t"); if ($p.Count -lt 5) { continue }
  $word = $p[1]
  if ($word.Length -eq 0 -or -not $seenWord.Add($word)) { continue }
  if ($rimeWords.Contains($word)) { $qqSkip++; continue }
  $code = GenCode $word
  if ($null -eq $code) { $noCode++; continue }
  $k = "$code|$word"
  if ($dict.ContainsKey($k)) { continue }
  $dict[$k] = 0L
  $srcMap[$k] = 'qq'
  $qqNew++
}
"QQ 独有词新增: $qqNew   (Rime 已覆盖: $qqSkip, 缺字无法生成: $noCode)"
"最终条目: $($dict.Count)"

# 单字权重改成"字频序号"驱动。
#   Rime 自带的权重是"这个字单独成词时的频度"，和真实用字频率差得远：
#   典型例子是 pg —— 室里 室/宝 的权重都高于 写，但语料里 写 比它俩常用得多，
#   QQ五笔 把 写 排在第 2 位。所以单字统一按 data\char-freq.tsv 的序号重算权重，
#   越常用权重越大：w = 1.2e8 * 2^(-序号/1200)，最低 1000。
#   词（两个字及以上）不动，仍用 Rime/QQ 的词频。
$freqPath = 'D:\MobileSync\hanfu\src\wubi\data\char-freq.tsv'
$rank = @{}
if (Test-Path $freqPath) {
  foreach ($l in [IO.File]::ReadAllLines($freqPath)) {
    if ($l.Length -eq 0 -or $l[0] -eq '#') { continue }
    $p = $l.Split("`t"); if ($p.Count -ge 2) { $rank[$p[0]] = [int]$p[1] }
  }
}
$reweighted = 0
if ($rank.Count -gt 0) {
  foreach ($k in @($dict.Keys)) {
    $i = $k.IndexOf('|'); $w = $k.Substring($i + 1)
    if ($w.Length -ne 1) { continue }
    if (-not $rank.ContainsKey($w)) { continue }
    $r = [int]$rank[$w]
    $nw = [long][math]::Round(1.2e8 * [math]::Pow(2.0, -$r / 1200.0))
    if ($nw -lt 1000) { $nw = 1000 }
    $dict[$k] = $nw
    $reweighted++
  }
}
"单字按字频重排: $reweighted 条（字表 $($rank.Count) 字）"

# 字表外的单字（繁体/异体/生僻字）没有频率序号，把旧权重压到最低一档，
# 免得它们凭 Rime 的“独立成词频度”盖过常用字（典型：打 a 时 區/夢 跑到前面）。
$demoted = 0
if ($rank.Count -gt 0) {
  foreach ($k in @($dict.Keys)) {
    $i = $k.IndexOf('|'); $w = $k.Substring($i + 1)
    if ($w.Length -ne 1) { continue }
    if ($rank.ContainsKey($w)) { continue }
    if ($dict[$k] -gt 20000) { $dict[$k] = 20000; $demoted++ }
  }
}
"字表外单字压权: $demoted 条"


$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("code`tword`tweight`tsource")
foreach ($k in $dict.Keys) {
  $i = $k.IndexOf('|')
  $c = $k.Substring(0, $i); $w = $k.Substring($i + 1)
  [void]$sb.AppendLine(("{0}`t{1}`t{2}`t{3}" -f $c, $w, $dict[$k], $srcMap[$k]))
}
[IO.File]::WriteAllText($OutPath, $sb.ToString(), (New-Object System.Text.UTF8Encoding($false)))
"输出: $OutPath ($((Get-Item $OutPath).Length) bytes)"

$lenHist = @{}
foreach ($k in $dict.Keys) { $L = $k.IndexOf('|'); $lenHist[$L]++ }
"码长分布: " + (($lenHist.GetEnumerator() | Sort-Object Name | ForEach-Object { "{0}码={1}" -f $_.Key,$_.Value }) -join '  ')
