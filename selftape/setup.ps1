#Requires -Version 5.1
# One-time setup for Self-Tape Studio on a Windows machine. host-setup.ps1 runs it when needed.
# Needs Python 3.13 and ffmpeg. If they are missing, it offers to install them with winget (Windows' own package
# manager; winget shows the publishers' terms for you to accept).
# Models: if models\ was copied over with the studio, nothing is downloaded. Otherwise it fetches the Kokoro voice
# model (~350 MB, GitHub release) and Whisper small.en (~480 MB, Hugging Face).
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Update-Path {
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Test-Py313 {
  if (-not (Get-Command py -ErrorAction SilentlyContinue)) { return $false }
  & py -3.13 -c "pass" 2>$null
  return $LASTEXITCODE -eq 0
}
function Install-WithWinget([string]$id, [string]$what) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "$what is missing and winget isn't available. Install $what by hand, then run this again."
  }
  Write-Host "$what is missing. Installing it with winget ($id)..."
  winget install --id $id -e --source winget
  Update-Path
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) { Install-WithWinget 'Gyan.FFmpeg' 'ffmpeg' }
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  # winget puts ffmpeg's link in the user's WinGet\Links folder; a new window picks it up if this one didn't
  throw 'ffmpeg was installed but this window cannot see it yet. Close it, open a new Terminal (Admin), and run host-setup.ps1 again.'
}
if (-not (Test-Path .\venv\Scripts\python.exe)) {
  if (-not (Test-Py313)) { Install-WithWinget 'Python.Python.3.13' 'Python 3.13' }
  if (-not (Test-Py313)) { throw 'Python 3.13 was installed but this window cannot see it yet. Open a new Terminal (Admin) and run host-setup.ps1 again.' }
  py -3.13 -m venv venv
}
.\venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt
New-Item -ItemType Directory -Force models | Out-Null
$base = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0'
foreach ($f in 'kokoro-v1.0.onnx', 'voices-v1.0.bin') {
  if (-not (Test-Path "models\$f")) { Write-Host "Downloading $f"; curl.exe -fL -o "models\$f" "$base/$f" }
}
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'
if (Test-Path .\models\whisper) { $env:HF_HUB_OFFLINE = '1' }    # copied with the studio: don't go online
.\venv\Scripts\python.exe -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='int8', download_root='models/whisper'); print('Line checker model ready')"
Write-Host 'Setup complete. Double-click "Start Self-Tape Studio.cmd".'
