@echo off
title Publish Boses Bantay setup to GitHub
cd /d "%~dp0"
set "EXE=%CD%\dist\BosesBantay-Setup.exe"
if not exist "%EXE%" (echo The setup app is missing. Run installer\Build-Setup-App.cmd first. & pause & exit /b 1)
where gh >nul 2>nul
if errorlevel 1 goto manual
gh auth status >nul 2>nul
if errorlevel 1 (echo Sign in to GitHub: & gh auth login)
gh release create installer-v1 "%EXE%" --repo pedqtt/Boses_Bantay_App --title "Boses Bantay Setup" --notes "One-click setup app for Boses Bantay host computers. Download BosesBantay-Setup.exe and double-click it."
if errorlevel 1 goto manual
echo.
echo Published. Opening the release page...
start "" "https://github.com/pedqtt/Boses_Bantay_App/releases"
pause
exit /b 0
:manual
echo.
echo Opening the GitHub release page and the folder with the file.
echo Drag BosesBantay-Setup.exe into the page, set the tag to installer-v1, then click Publish release.
start "" "https://github.com/pedqtt/Boses_Bantay_App/releases/new?tag=installer-v1&title=Boses%%20Bantay%%20Setup"
explorer /select,"%EXE%"
pause
