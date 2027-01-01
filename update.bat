@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nosetup
echo === Updating TranscribAll components ===
echo Close TranscribAll (the start.bat window) before continuing.
pause

".venv\Scripts\python.exe" -m pip install --upgrade pip || goto fail
rem Everything stays at the tested versions except yt-dlp, which changes often to keep up with YouTube.
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt -c backend\constraints.txt || goto fail
".venv\Scripts\python.exe" -m pip install --upgrade "yt-dlp[default]" -c backend\constraints.txt || goto fail
".venv\Scripts\python.exe" -m pip show nvidia-cublas-cu12 >nul 2>&1 || goto checked
".venv\Scripts\python.exe" -m pip install -r backend\requirements-gpu.txt -c backend\constraints.txt || goto gpufail
:checked
".venv\Scripts\python.exe" -m pip check || goto fail
pushd backend
"..\.venv\Scripts\python.exe" -c "import transcriball.main" || goto failpop
popd

where npm >nul 2>&1 || goto nonpm
pushd frontend
call npm ci --no-fund --no-audit || goto failpop
call npm run build || goto failpop
popd
goto done

:nonpm
echo Node.js and npm are required to update the interface. Install Node.js LTS and retry.
goto fail

:done
echo Update complete.
pause
exit /b 0

:gpufail
echo GPU libraries failed to update. Check Diagnostics before using the GPU.
goto fail

:nosetup
echo Run setup.bat first.
goto fail
:failpop
popd
:fail
echo The update did not finish. See the messages above.
pause
exit /b 1
