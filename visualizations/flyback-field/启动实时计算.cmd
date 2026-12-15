@echo off
setlocal
if not defined POWER_DESIGN_ROOT for %%D in ("%~dp0..\..\..\..\power supply converter control loop") do set "POWER_DESIGN_ROOT=%%~fD"
set "FLUX_PY=%POWER_DESIGN_ROOT%\.venv-web\Scripts\python.exe"
if not exist "%FLUX_PY%" set "FLUX_PY=python"
if "%~1"=="" (
  "%FLUX_PY%" -B -X utf8 "%~dp0live.py"
) else (
  "%FLUX_PY%" -B -X utf8 "%~dp0live.py" --project "%~f1"
)
if errorlevel 1 pause
