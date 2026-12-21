$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if (!(Test-Path '.venv\Scripts\python.exe')) { py -3.12 -m venv .venv; if ($LASTEXITCODE) { throw 'venv failed' } }
$p = '.\.venv\Scripts\python.exe'
& $p -m pip install torch==2.12.0+cu130 torchvision==0.27.0+cu130 --index-url https://download.pytorch.org/whl/cu130
if ($LASTEXITCODE) { throw 'Torch install failed' }
$lines = Get-Content requirements-lock.txt | Where-Object { $_ -notmatch '^(torch|torchvision)==' }
$tmp = [IO.Path]::GetTempFileName()
try { $lines | Set-Content -Encoding utf8 $tmp; & $p -m pip install -r $tmp --index-url https://pypi.org/simple; if ($LASTEXITCODE) { throw 'Dependency install failed' } } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
& $p -m pip check
if ($LASTEXITCODE) { throw 'Dependency check failed' }
