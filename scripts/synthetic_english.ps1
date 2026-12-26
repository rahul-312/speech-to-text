param([Parameter(Mandatory)][string]$Output)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$root = (New-Item -ItemType Directory -Path $Output).FullName
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,16,1)
$lines = [System.Collections.Generic.List[string]]::new()
$starts = @('please call me', 'we can meet', 'send the report', 'check the address',
    'book a ticket', 'start the meeting', 'i will be there', 'please come back',
    'let us talk', 'open the file', 'share the project', 'can you help me')
$ends = @('today', 'tomorrow', 'in the morning', 'after lunch', 'at five',
    'next week', 'on friday', 'this evening', 'before dinner')
try {
    for ($i = 0; $i -lt $starts.Count; $i++) {
        for ($j = 0; $j -lt $ends.Count; $j++) {
            $held = ($i % $ends.Count) -eq $j
            $name = if ($held) { 'Microsoft Zira Desktop' } else { 'Microsoft David Desktop' }
            $split = if ($held) { 'validation' } else { 'train' }
            $voice.SelectVoice($name)
            $voice.Rate = ($i + $j) % 3 - 1
            $text = $starts[$i] + ' ' + $ends[$j]
            $file = "en-$i-$j.wav"
            $voice.SetOutputToWaveFile((Join-Path $root $file), $format)
            $voice.Speak($text)
            $voice.SetOutputToNull()
            $lines.Add((@{path=$file; split=$split; text=$text; voice=$name} | ConvertTo-Json -Compress))
        }
    }
    [IO.File]::WriteAllLines((Join-Path $root 'prompts.jsonl'), $lines)
} finally {
    $voice.Dispose()
}
