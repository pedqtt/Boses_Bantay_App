@echo off
title Build the Boses Bantay setup app
cd /d "%~dp0.."
set "PY=services\chatbot\rag-bot\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=py -3"
echo Building BosesBantay-Setup.exe ...
%PY% installer\build_package.py
if errorlevel 1 goto failed
%PY% installer\build_exe.py
if errorlevel 1 goto failed
echo.
echo Done. Your app is: %CD%\dist\BosesBantay-Setup.exe
explorer "%CD%\dist"
pause
exit /b 0
:failed
echo.
echo The build stopped. Copy the message above and send it to Claude.
pause
exit /b 1
