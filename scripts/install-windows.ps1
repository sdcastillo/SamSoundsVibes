$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not (Test-Path (Join-Path $RepoRoot "guitar_amp_engine.py"))) {
    Write-Error "Missing guitar_amp_engine.py in $RepoRoot"
    exit 1
}

function Resolve-Python3 {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try {
            $out = & py -3 -c "import sys; assert sys.version_info >= (3, 9); print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) {
                return @{ Cmd = "py"; Prefix = @("-3") }
            }
        } catch {}
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        try {
            $out = & python -c "import sys; assert sys.version_info >= (3, 9); print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) {
                return @{ Cmd = "python"; Prefix = @() }
            }
        } catch {}
    }
    return $null
}

$Py = Resolve-Python3
if (-not $Py) {
    Write-Error "Python 3.9+ was not found. Install Python 3 from https://www.python.org/downloads/ (or 'winget install Python.Python.3.12') and re-run this script."
    exit 1
}

$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating virtual environment at $VenvDir..."
    & $Py.Cmd @($Py.Prefix) -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to create .venv."
        exit 1
    }
}

$Reqs = Join-Path $RepoRoot "requirements-amp-ui.txt"
if (Test-Path $Reqs) {
    Write-Host "Installing Python dependencies from requirements-amp-ui.txt..."
    & $VenvPython -m pip install -r $Reqs
    if ($LASTEXITCODE -ne 0) {
        Write-Error "pip install failed."
        exit 1
    }
} else {
    Write-Warning "No requirements-amp-ui.txt in $RepoRoot; skipped pip install."
}

Write-Host ""
Write-Host "Windows MVP dependencies are installed in .venv."
Write-Host ""
Write-Host "Next, from this repo:"
Write-Host "  .\scripts\start-amp-ui.bat"
Write-Host "  (or: .\scripts\start-amp-ui.ps1)"
Write-Host ""
Write-Host "Optional — clone the guitar gesture controller for chord/note cues:"
Write-Host "  git clone https://github.com/sdcastillo/neural_guitar_controller ..\neural_guitar_controller"
Write-Host ""
Write-Host "Then open http://127.0.0.1:8790/ (or /crowd) and press Start."
