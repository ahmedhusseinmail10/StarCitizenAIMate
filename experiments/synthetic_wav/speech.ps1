# Windows PowerShell 5.1, in-process desktop speech only. No default audio device.
param([Parameter(Mandatory)][ValidateSet('generate','recognize','commands')]$Mode,
      [Parameter(Mandatory)][string]$Path, [string]$Text, [string]$Voice)
$ErrorActionPreference = 'Stop'
$Path = [IO.Path]::GetFullPath($Path)
if ($Path -notmatch '^[A-Za-z]:\\' -or
    ([IO.DriveInfo]::new($Path.Substring(0,3))).DriveType -ne 'Fixed') {
    throw 'A local fixed-drive path is required'
}
Add-Type -AssemblyName System.Speech
if ($Mode -eq 'generate') {
    $speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    try {
        $speaker.SelectVoice($Voice)
        $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,'Sixteen','Mono')
        $speaker.SetOutputToWaveFile($Path,$format)
        $speaker.Speak($Text)
    } finally { $speaker.Dispose() }
} else {
    $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new('MS-1033-80-DESK')
    try {
        $engine.UpdateRecognizerSetting('AdaptationOn',0)
        $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
        if ($Mode -eq 'commands') {
            $choices = [System.Speech.Recognition.Choices]::new([string[]]($Text | ConvertFrom-Json))
            $builder = [System.Speech.Recognition.GrammarBuilder]::new()
            $builder.Culture = $engine.RecognizerInfo.Culture
            $builder.Append($choices)
            $grammar = [System.Speech.Recognition.Grammar]::new($builder)
            $grammar.Name = 'v1-command'
            $engine.LoadGrammar($grammar)
        }
        $engine.SetInputToWaveFile($Path)
        $rows = @(
            if ($null -ne ($r = $engine.Recognize())) {
                [ordered]@{text=$r.Text; confidence=[double]$r.Confidence; grammar=$r.Grammar.Name;
                    start_ms=$r.Audio.AudioPosition.TotalMilliseconds;
                    duration_ms=$r.Audio.Duration.TotalMilliseconds}
            }
        )
        [ordered]@{engine=$engine.RecognizerInfo.Id; segments=$rows} | ConvertTo-Json -Depth 4 -Compress
    } finally { $engine.Dispose() }
}
