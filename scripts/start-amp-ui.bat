@echo off
setlocal
set "ROOT=%~dp0.."
cd /d "%ROOT%"

if not exist "%ROOT%\guitar_amp_engine.py" (
  echo Missing guitar_amp_engine.py in %ROOT% >&2
  exit /b 1
)

set "PYTHON_CMD="
if exist "%ROOT%\.venv\Scripts\activate.bat" (
  call "%ROOT%\.venv\Scripts\activate.bat"
  set "PYTHON_CMD="%ROOT%\.venv\Scripts\python.exe""
) else (
  py -3 -c "import sys" >nul 2>&1
  if not errorlevel 1 (
    set "PYTHON_CMD=py -3"
  ) else (
    python -c "import sys" >nul 2>&1
    if not errorlevel 1 (
      set "PYTHON_CMD=python"
    )
  )
)

if "%PYTHON_CMD%"=="" (
  echo Python 3 was not found. Run scripts\install-windows.ps1 first. >&2
  exit /b 1
)

%PYTHON_CMD% -c "import fastapi, uvicorn, sounddevice, numpy" >nul 2>&1
if errorlevel 1 (
  echo Installing Python deps...
  %PYTHON_CMD% -m pip install -r "%ROOT%\requirements-amp-ui.txt"
  if errorlevel 1 exit /b 1
)

set "HOST=%AMP_UI_HOST%"
if "%HOST%"=="" set "HOST=127.0.0.1"
set "PORT=%AMP_UI_PORT%"
if "%PORT%"=="" set "PORT=8790"

echo Starting server on http://%HOST%:%PORT%/
echo iPhone Crowd Fx is http://%HOST%:%PORT%/crowd on this same server
echo Start on the page also starts the guitar controller, and Stop stops both.
%PYTHON_CMD% -m amp_ui --host %HOST% --port %PORT%
