@echo off
title Push Boses Bantay to GitHub
echo Pushing as YOU. If a GitHub sign-in window or browser page opens, sign in there.
echo.
echo === Mobile app repo ===
cd /d "C:\Users\Paul Braganza\Downloads\BOSES BANTAY\boses-bantay-mobile"
git push -u origin feature/redundant-services
echo.
echo === Web Admin repo ===
cd /d "C:\Users\Paul Braganza\OneDrive\Documents\ChatGPT\NEW BOSES BANTAY\BosesBantay-Web-Admin"
git push -u origin feature/computer-registry
echo.
echo Finished. Read any message above, then press a key.
pause
