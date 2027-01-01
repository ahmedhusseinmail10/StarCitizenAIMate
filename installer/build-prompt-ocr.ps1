$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$metadata = Join-Path $env:WINDIR 'System32\WinMetadata'
$references = @(
    "$framework\System.Runtime.dll", "$framework\System.Runtime.WindowsRuntime.dll",
    "$framework\System.Runtime.InteropServices.WindowsRuntime.dll",
    "$metadata\Windows.Foundation.winmd", "$metadata\Windows.Graphics.winmd",
    "$metadata\Windows.Storage.winmd", "$metadata\Windows.Globalization.winmd", "$metadata\Windows.Media.winmd"
)
$argsForCompiler = $references | ForEach-Object { "/reference:$_" }
& "$framework\csc.exe" /nologo /optimize+ /platform:x64 /target:exe "/out:$PSScriptRoot\PromptOcr.exe" @argsForCompiler "$PSScriptRoot\PromptOcr.cs"
exit $LASTEXITCODE
