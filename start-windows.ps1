# AnyLinkDownload: one-click start for Windows.
# Installs what's missing (Python, ffmpeg, Deno, cloudflared), updates yt-dlp, starts the site,
# and opens a free public link through Cloudflare Tunnel.
# Run with -LocalOnly to skip the public link.
param([switch]$LocalOnly, [int]$Port = 5000)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

function Ensure-Tool($command, $wingetId, $label) {
    if (Get-Command $command -ErrorAction SilentlyContinue) { return }
    Write-Host "Installing $label (one time only)..." -ForegroundColor Cyan
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "winget is missing. Install 'App Installer' from the Microsoft Store, then run this again."
    }
    winget install --id $wingetId -e --accept-source-agreements --accept-package-agreements --silent | Out-Host
    Refresh-Path
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
        throw "$label was installed but Windows can't find it yet. Close this window and double-click start-windows.bat again."
    }
}

Write-Host ""
Write-Host "=== AnyLinkDownload ===" -ForegroundColor Magenta

# The Microsoft Store 'python' stub doesn't count as a real Python.
function Find-RealPython {
    Get-Command python -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "*WindowsApps*" } | Select-Object -First 1
}
if (-not (Find-RealPython)) {
    Write-Host "Installing Python (one time only)..." -ForegroundColor Cyan
    winget install --id Python.Python.3.12 -e --accept-source-agreements --accept-package-agreements --silent | Out-Host
    Refresh-Path
}
$realPy = Find-RealPython
if (-not $realPy) { throw "Python was installed but Windows can't find it yet. Close this window and double-click start-windows.bat again." }
Ensure-Tool "ffmpeg" "Gyan.FFmpeg" "ffmpeg"
Ensure-Tool "deno" "DenoLand.Deno" "Deno (needed for YouTube)"
if (-not $LocalOnly) { Ensure-Tool "cloudflared" "Cloudflare.cloudflared" "Cloudflare Tunnel" }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Setting up Python packages (one time only)..." -ForegroundColor Cyan
    & $realPy.Source -m venv .venv
}
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
Write-Host "Updating yt-dlp and other packages..." -ForegroundColor Cyan
& $venvPy -m pip install -q --disable-pip-version-check -U -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Installing Python packages failed. Check your internet connection and try again." }

$env:PORT = "$Port"
$server = Start-Process -FilePath $venvPy -ArgumentList "serve.py" -PassThru -NoNewWindow
Start-Sleep -Seconds 3
Start-Process "http://localhost:$Port"
Write-Host ""
Write-Host "On this PC:  http://localhost:$Port" -ForegroundColor Green

try {
    if ($LocalOnly) {
        Write-Host "Keep this window open. Close it to stop the site."
        Wait-Process -Id $server.Id
    } else {
        Write-Host "Creating your public link (takes a few seconds)..." -ForegroundColor Cyan
        Write-Host "Look for the https://....trycloudflare.com address below and share that." -ForegroundColor Yellow
        Write-Host "Keep this window open. Close it to stop the site."
        Write-Host ""
        cloudflared tunnel --no-autoupdate --url "http://localhost:$Port"
    }
} finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
}
