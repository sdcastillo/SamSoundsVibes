$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not (Test-Path (Join-Path $RepoRoot "guitar_amp_engine.py"))) {
    Write-Error "Missing guitar_amp_engine.py in $RepoRoot"
    exit 1
}

$VenvActivate = Join-Path $RepoRoot ".venv\Scripts\Activate.ps1"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$PythonCmd = $null
$PythonPrefix = @()

if (Test-Path $VenvPython) {
    if (Test-Path $VenvActivate) {
        . $VenvActivate
    }
    $PythonCmd = $VenvPython
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -c "import sys" 2>$null
    if ($LASTEXITCODE -eq 0) {
        $PythonCmd = "py"
        $PythonPrefix = @("-3")
    }
}

if (-not $PythonCmd -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python -c "import sys" 2>$null
    if ($LASTEXITCODE -eq 0) {
        $PythonCmd = "python"
    }
}

if (-not $PythonCmd) {
    Write-Error "Python 3 was not found. Run .\scripts\install-windows.ps1 first."
    exit 1
}

& $PythonCmd @PythonPrefix -c "import fastapi, uvicorn, sounddevice, numpy" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing Python deps..."
    & $PythonCmd @PythonPrefix -m pip install -r (Join-Path $RepoRoot "requirements-amp-ui.txt")
    if ($LASTEXITCODE -ne 0) {
        exit 1
    }
}

$HostAddr = if ($env:AMP_UI_HOST -and $env:AMP_UI_HOST.Trim()) { $env:AMP_UI_HOST.Trim() } else { "127.0.0.1" }
$Port = if ($env:AMP_UI_PORT -and $env:AMP_UI_PORT.Trim()) { $env:AMP_UI_PORT.Trim() } else { "8790" }

Write-Host "Starting server on http://${HostAddr}:${Port}/"
Write-Host "iPhone Crowd Fx is http://${HostAddr}:${Port}/crowd on this same server"
Write-Host "Start on the page also starts the guitar controller, and Stop stops both."
& $PythonCmd @PythonPrefix -m amp_ui --host $HostAddr --port $Port
