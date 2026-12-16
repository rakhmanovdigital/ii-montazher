# Площадка монтажа для Windows. Без прав администратора: всё ставится в папку .montazh текущей папки.
$ErrorActionPreference = "Stop"
$Raw = if ($env:MONTAZH_RAW) { $env:MONTAZH_RAW } else { "https://raw.githubusercontent.com/rakhmanovdigital/montazh-start/main" }
New-Item -ItemType Directory -Force -Path ".montazh" | Out-Null

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
$local = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
if (-not $uv -and (Test-Path $local)) { $uv = $local }
if (-not $uv) {
  Write-Host "• Ставлю uv — помощник, который поставит Python (без прав администратора)…"
  $env:UV_NO_MODIFY_PATH = "1"
  powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex" | Out-Null
  $uv = $local
}
$env:UV_BIN = $uv

$here = if ($PSScriptRoot) { $PSScriptRoot } else { "" }
if ($here -and (Test-Path (Join-Path $here "ustanovka.py"))) {
  Copy-Item (Join-Path $here "ustanovka.py") ".montazh\ustanovka.py" -Force
} else {
  Invoke-WebRequest -UseBasicParsing "$Raw/ustanovka.py" -OutFile ".montazh\ustanovka.py"
}

$env:PYTHONIOENCODING = "utf-8"
& $uv run --python 3.12 --no-project ".montazh\ustanovka.py" @args
