@echo off
setlocal
cd /d "%~dp0"
if not "%PYTHON%"=="" (
  "%PYTHON%" run.py run %*
  goto :finished
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 run.py run %*
  goto :finished
)
python run.py run %*
:finished
if errorlevel 1 (
  echo.
  echo GSI did not start. Install Python 3.12+ or set PYTHON to its executable path.
  pause
)
