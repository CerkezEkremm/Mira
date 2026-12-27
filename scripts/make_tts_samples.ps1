# Windows'un Türkçe sesiyle (OneCore, ör. Tolga) örnek komut wav'ları üretir. Yalnızca duman testi içindir.
param([string]$OutDir = "benchmarks\samples_tts")
New-Item -ItemType Directory -Force $OutDir | Out-Null
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-Op($op, [type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(); $task.Result }

$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Language -eq 'tr-TR' } | Select-Object -First 1
if (-not $voice) { throw "Türkçe ses bulunamadı" }
$synth.Voice = $voice
$cumleler = @(
    "Sesi yüzde otuz yap.",
    "Chrome'u aç.",
    "Not Defteri'ni kapat.",
    "İşlemci kullanımı ne kadar?",
    "Bilgisayarın pil durumu nedir?",
    "Müziğin sesini biraz kıs."
)
$i = 0
foreach ($c in $cumleler) {
    $i++
    $stream = Wait-Op ($synth.SynthesizeTextToStreamAsync($c)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
    $reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
    $n = [uint32]$stream.Size
    $null = Wait-Op ($reader.LoadAsync($n)) ([uint32])
    $bytes = New-Object byte[] $n
    $reader.ReadBytes($bytes)
    $path = Join-Path $OutDir ("{0:D2}.wav" -f $i)
    [IO.File]::WriteAllBytes((Resolve-Path $OutDir).Path + "\" + ("{0:D2}.wav" -f $i), $bytes)
    Set-Content -Encoding utf8 -Path ($path -replace '\.wav$', '.txt') -Value $c
}
"$i örnek yazıldı: $OutDir ($($voice.DisplayName))"
