$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
if(!$engine){throw 'English OCR unavailable'}
$generic=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'} | Select-Object -First 1
function Await-Result($op,$type){
 $task=$generic.MakeGenericMethod($type).Invoke($null,@($op))
 $task.Wait()
 $task.Result
}
[Console]::WriteLine('READY')
while(($line=[Console]::ReadLine()) -ne $null){
 try{
  $ms=[IO.MemoryStream]::new([Convert]::FromBase64String($line))
  $stream=[System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($ms)
  $decoder=Await-Result ($([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream))) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap=Await-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $result=Await-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  $rows=@(foreach($l in $result.Lines){foreach($word in $l.Words){
    $r=$word.BoundingRect
    @{word=$word.Text;line=$l.Text;box=@($r.X,$r.Y,($r.X+$r.Width),($r.Y+$r.Height))}
  }})
  $payload=ConvertTo-Json -InputObject $rows -Depth 4 -Compress
  [Console]::WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($payload)))
 }catch{[Console]::WriteLine('ERROR')}
 finally{if($bitmap){$bitmap.Dispose()};if($stream){$stream.Dispose()};if($ms){$ms.Dispose()}}
}
