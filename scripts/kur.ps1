# Mira kurulumu: Python paketleri, modeller ve sohbet modeli. Yeniden çalıştırılabilir; inmiş olanı yeniden indirmez.
#   KUR.bat            kur
#   KUR.bat -Kontrol   yalnız bilgisayara bak, hiçbir şey kurma
param([switch]$Kontrol)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$kok = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $kok
$py = Join-Path $kok '.venv\Scripts\python.exe'
$sohbet = 'qwen3:4b-instruct-2507-q4_K_M'

function Write-Step($metin) { Write-Host "`n== $metin" -ForegroundColor Magenta }
function Stop-Setup($metin) { Write-Host "`n$metin" -ForegroundColor Red; exit 1 }
function Invoke-Checked($hata, $program, [string[]]$arg) {
    & $program @arg
    if ($LASTEXITCODE -ne 0) { Stop-Setup "$hata İnterneti kontrol edip KUR.bat dosyasını yeniden çalıştırın." }
}
function Confirm-Install($ad, $kimlik) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return $false }
    if ((Read-Host "$ad bulunamadı. WinGet ile şimdi kurulsun mu? (E/H)") -notmatch '^[eEyY]') { return $false }
    & winget install --id $kimlik -e --source winget | Out-Host
    return $LASTEXITCODE -eq 0
}
function Find-Python {
    $adaylar = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $eski = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $yol = & py -3.11 -c 'import sys; print(sys.executable)' 2>$null
        if ($LASTEXITCODE -eq 0) { $adaylar += $yol }
        $ErrorActionPreference = $eski
    }
    $adaylar += "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe", "$env:ProgramFiles\Python311\python.exe"
    $adaylar | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
}
function Find-Ollama {
    $komut = Get-Command ollama -ErrorAction SilentlyContinue
    if ($komut) { return $komut.Source }
    $yol = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
    if (Test-Path -LiteralPath $yol) { return $yol }
}
function Get-NvidiaGB {
    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if (-not $smi) { return 0 }
    $satir = & $smi.Source --query-gpu=memory.total --format=csv,noheader,nounits | Select-Object -First 1
    if ($LASTEXITCODE -ne 0 -or $satir -notmatch '^\s*\d+') { return 0 }
    [math]::Round([int]$satir.Trim() / 1024, 1)
}

Write-Step 'Bilgisayar'
$gpu = Get-NvidiaGB
$ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
$bos = [math]::Round((Get-Item -LiteralPath $kok).PSDrive.Free / 1GB)
$python = Find-Python
$ollama = Find-Ollama
Write-Host "Bellek: $ram GB | Boş alan: $bos GB"
if ($gpu -ge 6) { Write-Host "NVIDIA ekran kartı: $gpu GB (uygun)" }
elseif ($gpu -gt 0) { Write-Host "NVIDIA ekran kartı: $gpu GB (az; Mira yavaş olabilir)" -ForegroundColor Yellow }
else { Write-Host 'NVIDIA ekran kartı yok: ses tanıma işlemcide çalışır ve belirgin biçimde yavaş olur.' -ForegroundColor Yellow }
Write-Host "Python 3.11: $(if ($python) { $python } else { 'yok' })"
Write-Host "Ollama: $(if ($ollama) { $ollama } else { 'yok' })"
if ($Kontrol) { Write-Host "`nYalnız kontrol edildi, hiçbir şey kurulmadı."; exit 0 }
if ($bos -lt 20 -and -not (Test-Path -LiteralPath $py)) { Stop-Setup 'En az 20 GB boş alan gerekli.' }

if (-not (Test-Path -LiteralPath $py)) {
    if (-not $python -and (Confirm-Install 'Python 3.11' 'Python.Python.3.11')) { $python = Find-Python }
    if (-not $python) { Stop-Setup 'Python 3.11 gerekli: https://www.python.org/downloads/ (kurduktan sonra KUR.bat dosyasını yeniden açın)' }
    Write-Step 'Python ortamı'
    Invoke-Checked 'Python ortamı oluşturulamadı.' $python @('-m', 'venv', '.venv')
}

Write-Step 'Python paketleri (birkaç GB, bağlantıya göre uzun sürebilir)'
$torch = @('-m', 'pip', 'install', 'torch')
if ($gpu -gt 0) { $torch += '--index-url', 'https://download.pytorch.org/whl/cu128' }
Invoke-Checked 'Torch kurulamadı.' $py $torch
Invoke-Checked 'Paketler kurulamadı.' $py @('-m', 'pip', 'install', '-r', 'requirements.txt')

Write-Step 'Ses modelleri (yaklaşık 3,6 GB)'
Invoke-Checked 'Modeller indirilemedi.' $py @('scripts\modelleri_indir.py')

Write-Step 'Sohbet modeli (yaklaşık 2,5 GB)'
if (-not $ollama -and (Confirm-Install 'Ollama' 'Ollama.Ollama')) { $ollama = Find-Ollama }
if ($ollama) { Invoke-Checked 'Sohbet modeli indirilemedi.' $ollama @('pull', $sohbet) }
else { Write-Host 'Ollama kurulmadı: komutlar çalışır, sohbet çalışmaz. https://ollama.com' -ForegroundColor Yellow }

Write-Step 'Son kontrol'
& $py 'scripts\check_env.py'
Write-Host "`nKurulum bitti. Mira'yı açmak için MIRA.bat dosyasına çift tıklayın." -ForegroundColor Green
