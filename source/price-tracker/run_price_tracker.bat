@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\python.exe" (
  set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
) else (
  for /f "delims=" %%P in ('py -3.12 -c "import sys; print(sys.executable)" 2^>nul') do set "PYTHON_EXE=%%P"
)

if not defined PYTHON_EXE (
  for /f "delims=" %%P in ('py -3.11 -c "import sys; print(sys.executable)" 2^>nul') do set "PYTHON_EXE=%%P"
)

if not defined PYTHON_EXE (
  echo Python 3.11+ was not found. Install Python 3.11 or newer, then recreate .venv.
  exit /b 1
)

set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
"%PYTHON_EXE%" -m pc_price_tracker run
if errorlevel 1 (
  echo.
  echo Price tracker failed. Check the console output above.
  exit /b 1
)
echo.
echo Done. Excel file is in the output folder.
