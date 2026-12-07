@echo off
setlocal
cd /d "%~dp0"
echo PC Price Tracker browser mode
echo Working directory: %CD%
echo.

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
  pause
  exit /b 1
)

echo Python executable:
echo %PYTHON_EXE%
"%PYTHON_EXE%" --version
if errorlevel 1 (
  echo.
  echo The virtual environment seems broken.
  echo Recreate it with:
  echo   py -3.12 -m venv .venv
  echo   .\.venv\Scripts\Activate.ps1
  echo   python -m pip install -r requirements.txt
  echo   python -m pip install -e .
  pause
  exit /b 1
)

echo.
echo Checking Playwright...
"%PYTHON_EXE%" -c "import playwright; print('Playwright package: OK')" 2>nul
if errorlevel 1 (
  echo Playwright is not installed in this venv.
  echo Run:
  echo   "%PYTHON_EXE%" -m pip install -r requirements.txt
  echo   "%PYTHON_EXE%" -m playwright install chromium
  pause
  exit /b 1
)

echo.
echo Starting browser scrape...
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
"%PYTHON_EXE%" -m pc_price_tracker run --browser --stores wildberries,ozon
if errorlevel 1 (
  echo.
  echo Browser price tracker failed. Check the console output above.
  pause
  exit /b 1
)
echo.
echo Done. Excel file is in the output folder.
pause
