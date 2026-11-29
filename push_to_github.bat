@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 goto usepy
where python >nul 2>nul
if errorlevel 1 goto nopy
python push_to_github.py %*
endlocal & exit /b %errorlevel%
:usepy
py -3 push_to_github.py %*
endlocal & exit /b %errorlevel%
:nopy
echo [ERROR] Python 3.10+ not found in PATH.
echo Install Python, or run with an explicit interpreter:
echo   C:\Python311\python.exe push_to_github.py --yes
endlocal & exit /b 1
