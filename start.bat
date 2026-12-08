@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo First run: setting up the app, this takes a minute...
    python -m venv .venv || goto :error
    ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || goto :error
)
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b

:error
echo Setup failed. Make sure Python 3 is installed and on your PATH.
pause
