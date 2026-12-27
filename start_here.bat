@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -c "import flask, requests, xlsxwriter, bs4" 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
)
".venv\Scripts\python.exe" webapp.py --open
if not errorlevel 1 exit /b 0
:failed
echo Sprawdz instalacje Python 3.10+ i polaczenie z siecia.
pause
exit /b 1
