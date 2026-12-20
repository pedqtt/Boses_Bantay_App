@echo off
setlocal
title Push Boses Bantay to GitHub
echo Pushing as YOU. If a GitHub sign-in window or browser page opens, sign in there.
echo.
echo === Mobile app repo ===
cd /d "%~dp0"
for /f %%B in ('git branch --show-current') do set "APP_BRANCH=%%B"
if not defined APP_BRANCH (
  echo Could not find the current branch. Is Git installed?
  pause
  exit /b 1
)
echo Branch: %APP_BRANCH%
git push -u origin %APP_BRANCH%
echo.
echo === Web Admin repo ===
if not exist "%~dp0..\BosesBantay-Web-Admin\.git" (
  echo Web Admin folder not found next to this one. Skipping.
  goto done
)
cd /d "%~dp0..\BosesBantay-Web-Admin"
for /f %%B in ('git branch --show-current') do set "WEB_BRANCH=%%B"
echo Branch: %WEB_BRANCH%
git push -u origin %WEB_BRANCH%
:done
echo.
echo Finished. Read any message above, then press a key.
pause
