param([Parameter(Mandatory=$true)][string]$Workspace,[Parameter(Mandatory=$true)][string]$Processing)
$ErrorActionPreference='Stop'
foreach($d in 'Datasets','Recordings','Models','Exports'){ New-Item -ItemType Directory -Force (Join-Path $Workspace $d) | Out-Null }
foreach($d in 'Cache','Checkpoints','Temp','Logs'){ New-Item -ItemType Directory -Force (Join-Path $Processing $d) | Out-Null }
$env:AIMATE_WORKSPACE=$Workspace
$env:PIP_CACHE_DIR=Join-Path $Processing 'Cache\pip'
$env:TORCH_HOME=Join-Path $Processing 'Cache\torch'
$env:HF_HOME=Join-Path $Processing 'Cache\huggingface'
$env:TEMP=Join-Path $Processing 'Temp'
$env:TMP=$env:TEMP
