@echo off
setlocal
cd /d "%~dp0"
echo === TranscribAll setup ===

if exist ".venv\Scripts\python.exe" goto venvready
set "PY="
for %%V in (3.11 3.12 3.13) do if not defined PY py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY goto nopython

echo Creating an isolated Python environment in .venv ...
%PY% -m venv .venv || goto fail
:venvready

echo Installing Python packages into .venv (your global Python is not changed) ...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto fail
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt -c backend\constraints.txt -c backend\constraints-ytdlp.txt || goto fail
where nvidia-smi >nul 2>&1 || goto gpudone
call :gpucheck >nul 2>&1 && goto gpudone
echo.
echo An NVIDIA GPU was found. GPU transcription needs the CUDA libraries (about 1.2 GB download).
echo Without them TranscribAll works normally on the CPU.
set "GPU=N"
set /p "GPU=Download and install them now? [y/N] "
if /i not "%GPU%"=="y" goto gpudone
".venv\Scripts\python.exe" -m pip install -r backend\requirements-gpu.txt -c backend\constraints.txt || echo GPU libraries failed to install; the CPU will be used.
call :gpucheck || echo The GPU libraries are not complete; the CPU will be used.
:gpudone
".venv\Scripts\python.exe" -m pip check || goto fail
pushd backend
"..\.venv\Scripts\python.exe" -c "import transcriball.main" || goto failpop
popd

where ffmpeg >nul 2>&1 || echo WARNING: FFmpeg not found. Install it with:  winget install Gyan.FFmpeg
where node >nul 2>&1 || where deno >nul 2>&1 || echo WARNING: yt-dlp needs a JavaScript runtime. Install it with:  winget install OpenJS.NodeJS.LTS

where npm >nul 2>&1 || goto nonpm
echo Building the web interface ...
pushd frontend
call npm ci --no-fund --no-audit || goto failpop
call npm run build || goto failpop
popd
goto done

:nonpm
if exist "frontend\dist\index.html" goto done
echo Node.js is required to build the web interface:  winget install OpenJS.NodeJS.LTS
goto fail

:done
echo.
echo Setup complete. Run start.bat to open TranscribAll.
echo Whisper models are not downloaded yet; TranscribAll asks before downloading one.
pause
exit /b 0

:nopython
echo Python 3.11 or newer is required:  winget install Python.Python.3.12
goto fail
:failpop
popd
:fail
echo.
echo Setup did not finish. See the messages above.
pause
exit /b 1

:gpucheck
pushd backend
"..\.venv\Scripts\python.exe" -m transcriball.hardware
set "CHECK=%errorlevel%"
popd
exit /b %CHECK%
