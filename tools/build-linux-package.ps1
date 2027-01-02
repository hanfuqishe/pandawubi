# build-linux-package.ps1 —— 打包 Linux 发布包 dist\PandaWubi-Linux-<版本>.tar.gz
#
# 包内结构：
#   PandaWubi-Linux-<版本>/
#     linux/    源码（IBus 引擎、设置/短语/托盘、扩展、安装脚本、测试）
#     data/     随包附带的词库与数据（git 不跟踪的大文件）
#     README.md  docs/linux.md  LICENSE
# 解压后在包根目录执行: sudo sh linux/install.sh
#
# 用法: powershell -ExecutionPolicy Bypass -File .\tools\build-linux-package.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$init = Get-Content (Join-Path $root 'linux\panda_wubi\__init__.py') -Raw
if ($init -notmatch '__version__\s*=\s*"([^"]+)"') { throw '读不到 Linux 版本号' }
$version = $matches[1]
$name = "PandaWubi-Linux-$version"

$stageRoot = Join-Path $root 'build\linux-stage'
$stage = Join-Path $stageRoot $name
if (Test-Path $stageRoot) { Remove-Item $stageRoot -Recurse -Force }
New-Item -ItemType Directory -Path (Join-Path $stage 'data') -Force | Out-Null

"[1/4] 版本 $version"
"[2/4] 收集源码"
Copy-Item (Join-Path $root 'linux') (Join-Path $stage 'linux') -Recurse -Force
Get-ChildItem $stage -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
Get-ChildItem $stage -Recurse -File -Include '*.pyc','*.pyo' | Remove-Item -Force
Copy-Item (Join-Path $root 'README.md') $stage -Force
New-Item -ItemType Directory -Path (Join-Path $stage 'docs') -Force | Out-Null
Copy-Item (Join-Path $root 'docs\linux.md') (Join-Path $stage 'docs') -Force
Copy-Item (Join-Path $root 'LICENSE') $stage -Force

"[3/4] 收集数据"
$dataFiles = @('dict-rime.bin', 'dict-qq.bin', 'qqwubi86.dict.tsv', 'pinyin.tsv', 'punc.ini', 'simp2trad.dat', 'eng_words.txt')
foreach ($f in $dataFiles) {
    $src = Join-Path $root "data\$f"
    if (-not (Test-Path $src)) { throw "缺少数据文件 data\$f" }
    Copy-Item $src (Join-Path $stage 'data') -Force
}
Copy-Item (Join-Path $root 'data\README.md') (Join-Path $stage 'data') -Force

"[4/4] 压缩"
$out = Join-Path $root "dist\$name.tar.gz"
New-Item -ItemType Directory -Path (Join-Path $root 'dist') -Force | Out-Null
if (Test-Path $out) { Remove-Item $out -Force }
& tar -czf $out -C $stageRoot $name
if ($LASTEXITCODE -ne 0) { throw 'tar 失败' }
$fi = Get-Item $out
"  输出: $out"
"  大小: {0:N1} MB" -f ($fi.Length / 1MB)
"  SHA256: {0}" -f (Get-FileHash $out -Algorithm SHA256).Hash
