@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nosetup
set "PYTHONPATH=%~dp0backend"
set "PYTHONUTF8=1"
".venv\Scripts\python.exe" -m transcriball %*
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" (
    echo TranscribAll failed to start or stopped unexpectedly. See the error above and the data folder's logs.
    pause
)
exit /b %RESULT%

:nosetup
echo TranscribAll is not installed yet. Run setup.bat first.
pause
exit /b 1
