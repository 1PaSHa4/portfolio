@echo off
cd /d "%~dp0"
python -c "import sqlite3" >nul 2>nul
if errorlevel 1 goto use_py
python -B serve.py --open
goto done

:use_py
py -3 -B serve.py --open

:done
if errorlevel 1 pause
