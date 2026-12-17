@echo off
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo error: Python 3 not found in PATH
    exit /b 1
)

if "%HOST%"=="" set "HOST=127.0.0.1"
if "%PORT%"=="" set "PORT=8766"

echo VPA DB Library: http://%HOST%:%PORT%/
start "" cmd /c "timeout /t 1 /nobreak >nul & start http://%HOST%:%PORT%/"

%PY% web\server.py --host %HOST% --port %PORT% %*
endlocal
