@echo off
setlocal
title Boses Bantay host setup
cd /d "%~dp0"

rem Find Python 3.10-3.12 (3.13+ is not used: some pinned packages have no builds for it).
set "PYEXE="
for %%V in (3.12 3.11 3.10) do if not defined PYEXE for /f "delims=" %%P in ('py -%%V -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%P"

if not defined PYEXE (
  echo Python was not found. Installing Python 3.12 ^(one time^)...
  winget install -e --id Python.Python.3.12 --version 3.12.10 --silent --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)

rem No winget, or it failed: use the installer from python.org (this user only, no administrator).
if not defined PYEXE (
  echo Downloading Python from python.org...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; $f=Join-Path $env:TEMP 'bb-python-setup.exe'; Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile $f; Start-Process $f -ArgumentList '/quiet','InstallAllUsers=0','Include_launcher=0' -Wait; Remove-Item $f"
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)

if not defined PYEXE (
  echo.
  echo Could not install Python automatically.
  echo Install Python 3.12 from https://www.python.org/downloads/ and run this file again.
  pause
  exit /b 1
)

rem Prefer the setup window (needs tkinter, which the normal Python installer includes).
rem "Setup-BosesBantay.cmd --console [options]" runs the text version instead.
if /i "%~1"=="--console" goto console
"%PYEXE%" -c "import tkinter" >nul 2>nul
if errorlevel 1 goto console
set "PYW=%PYEXE:python.exe=pythonw.exe%"
if not exist "%PYW%" goto console
echo Opening the setup window...
start "" "%PYW%" "%~dp0setup_gui.py" %*
exit /b 0

:console
if /i "%~1"=="--console" (
  "%PYEXE%" "%~dp0setup_host.py" %2 %3 %4 %5 %6 %7 %8 %9
) else (
  "%PYEXE%" "%~dp0setup_host.py" %*
)
echo.
pause
exit /b %ERRORLEVEL%
