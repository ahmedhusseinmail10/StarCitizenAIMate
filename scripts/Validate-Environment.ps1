$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
& .\.venv\Scripts\python.exe -m pip check
if ($LASTEXITCODE) { throw 'pip check failed' }
& .\.venv\Scripts\python.exe -m pytest tests/test_smoke.py -q
if ($LASTEXITCODE) { throw 'Smoke tests failed' }
