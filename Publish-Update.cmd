@echo off
setlocal
title Publish a Boses Bantay update
cd /d "%~dp0"
rem Builds the host package, writes its SHA-256 fingerprint, and publishes both to the GitHub release "host-latest".
rem Every computer then offers the update on the Services App "Updates" button. Run this on the administrator's computer.
if not defined BOSES_BANTAY_ENV_FILE set "BOSES_BANTAY_ENV_FILE=%CD%\..\.env"
"%CD%\services\chatbot\rag-bot\.venv\Scripts\python.exe" installer\build_package.py
if errorlevel 1 (echo The package could not be built. Read the message above. & pause & exit /b 1)
set "ZIP=%CD%\dist\BosesBantay-Host-Setup.zip"
powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 -LiteralPath '%ZIP%').Hash.ToLower() | Set-Content -NoNewline -Encoding ascii -LiteralPath '%ZIP%.sha256'"
if errorlevel 1 (echo Could not write the fingerprint. & pause & exit /b 1)
where gh >nul 2>nul
if errorlevel 1 goto manual
gh auth status >nul 2>nul
if errorlevel 1 (echo Sign in to GitHub: & gh auth login)
gh release view host-latest --repo pedqtt/Boses_Bantay_App >nul 2>nul
if errorlevel 1 (
  gh release create host-latest "%ZIP%" "%ZIP%.sha256" --repo pedqtt/Boses_Bantay_App --title "Boses Bantay host update" --notes "The latest host package. Computers update from the Services App Updates button; it is verified against the .sha256 file before it is installed."
) else (
  gh release upload host-latest "%ZIP%" "%ZIP%.sha256" --repo pedqtt/Boses_Bantay_App --clobber
)
if errorlevel 1 goto manual
echo.
echo Published. Computers will see the update when they press "Check for updates".
pause
exit /b 0
:manual
echo.
echo Could not publish automatically. Open the release page, set the tag to host-latest, and attach BOTH files:
echo   %ZIP%
echo   %ZIP%.sha256
start "" "https://github.com/pedqtt/Boses_Bantay_App/releases/new?tag=host-latest&title=Boses%%20Bantay%%20host%%20update"
explorer /select,"%ZIP%"
pause
