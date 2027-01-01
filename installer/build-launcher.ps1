$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize+ /reference:System.Windows.Forms.dll "/win32icon:$root\assets\StarCitizen-AIMate.ico" "/win32manifest:$PSScriptRoot\Launcher.manifest" "/out:$root\AIMate.exe" "$PSScriptRoot\Launcher.cs"
exit $LASTEXITCODE
