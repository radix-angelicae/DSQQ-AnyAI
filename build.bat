@echo off
setlocal EnableExtensions
title QQBotAI Builder
cd /d "%~dp0"

rem All build-time downloads use this proxy by default. Override with:
rem   set DSQQ_PROXY=http://127.0.0.1:7890
rem or pass --proxy / --no-proxy to build\build.py
rem Force a specific interpreter with: set DSQQ_PY=C:\Python311\python.exe
rem Bootstrap downloads portable Python 3.12.10 only when no system Python 3.11+ exists.
rem This file is intentionally pure ASCII and uses no parenthesized blocks:
rem UTF-8 plus codepage switching breaks cmd parsing on some Chinese Windows setups.
if not defined DSQQ_PROXY set "DSQQ_PROXY=http://127.0.0.1:10808"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

echo ==========================================================
echo   QQBotAI - one-click builder for Windows 11
echo   Download proxy: %DSQQ_PROXY%
echo   Needs Python 3.11+ or an automatic portable bootstrap
echo   Extra args: --no-proxy / --skip-download / --proxy URL
echo              --strict-plugins / --fresh-stage
echo   Chinese instructions: see README.md in this folder
echo ==========================================================
echo.

del .dsqq_py_probe >nul 2>&1
del .dsqq_build_ok >nul 2>&1
set "PYRUN="
set "BOOTDIR=.tmp\py312"
set "BOOTPY=.tmp\py312\python.exe"
set "BOOTZIP=.tmp\py312.zip"
set "BOOTURL=https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"

if defined DSQQ_PY goto :probeCustom

:probe312
py -3.12 build\probe.py >nul 2>&1
if not exist .dsqq_py_probe goto :probe3
set "PYRUN=py -3.12"
goto :havePy

:probe3
py -3 build\probe.py >nul 2>&1
if not exist .dsqq_py_probe goto :probePython
set "PYRUN=py -3"
goto :havePy

:probePython
python build\probe.py >nul 2>&1
if not exist .dsqq_py_probe goto :probePy
set "PYRUN=python"
goto :havePy

:probePy
py build\probe.py >nul 2>&1
if not exist .dsqq_py_probe goto :noPython
set "PYRUN=py"
goto :havePy

:probeCustom
set PYRUN="%DSQQ_PY%"
"%DSQQ_PY%" build\probe.py >nul 2>&1
if not exist .dsqq_py_probe goto :bootFail
goto :havePy

:noPython
echo [INFO] No system Python 3.11+ found. Bootstrapping portable Python 3.12.10...
echo         This is a one-time ~11 MB download; the exe still ships Python 3.12.10.
goto :bootstrap

:bootstrap
mkdir .tmp >nul 2>&1
mkdir .tmp\py312 >nul 2>&1
if exist %BOOTPY% goto :bootReady
echo   Downloading via proxy %DSQQ_PROXY%
curl.exe -L -f -sS --proxy %DSQQ_PROXY% -o %BOOTZIP% %BOOTURL%
if errorlevel 1 goto :bootDirect
if not exist %BOOTZIP% goto :bootDirect
goto :bootUnzip

:bootDirect
echo   Proxy download failed. Retrying direct connection...
curl.exe -L -f -sS -o %BOOTZIP% %BOOTURL%
if errorlevel 1 goto :bootFail
if not exist %BOOTZIP% goto :bootFail
goto :bootUnzip

:bootUnzip
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '.tmp\py312.zip' -DestinationPath '.tmp\py312' -Force"
if not exist %BOOTPY% goto :bootFail
goto :bootReady

:bootReady
"%BOOTPY%" build\probe.py >nul 2>&1
if not exist .dsqq_py_probe goto :bootFail
set PYRUN="%BOOTPY%"
echo Using bundled portable Python: %BOOTPY%
goto :havePy

:havePy
echo Using Python launcher: %PYRUN%
echo.
%PYRUN% build\build.py %*
if errorlevel 1 goto :fail
if not exist .dsqq_build_ok goto :fail
goto :ok

:bootFail
echo [ERROR] Portable Python bootstrap failed.
echo         Option A: install Python 3.11+ from https://www.python.org/downloads/
echo                  and check "Add python.exe to PATH" during setup.
echo         Option B: download the zip below, save it as .tmp\py312.zip,
echo                  then double-click this bat again.
echo         %BOOTURL%
set "RC=1"
goto :end

:fail
echo.
echo [FAILED] Build did not finish. No exe was produced this run.
echo          Do not look in the dist folder - check the messages above.
echo          Rerun to retry: a complete stage is reused automatically.
echo          Pip errors now retry with other mirrors; --no-proxy also helps.
echo          If GitHub downloads hang, check the proxy on port 10808.
set "RC=1"
goto :end

:ok
echo.
echo [DONE] The exe is in the dist folder. Size and sha256 are printed above.
echo         Optional items may have warnings - see BUILD-WARNINGS.txt if present.
set "RC=0"
goto :end

:end
del .dsqq_py_probe >nul 2>&1
del .dsqq_build_ok >nul 2>&1
echo.
pause
endlocal & exit /b %RC%
