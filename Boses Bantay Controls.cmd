@echo off
setlocal
set "BOSES_PROJECT_DIR=%~dp0"
if exist "%BOSES_PROJECT_DIR%services\chatbot\rag-bot\open_controls.py" goto found
set "BOSES_PROJECT_DIR=%USERPROFILE%\Downloads\BOSES_BANTAY\Boses_Bantay_App\"
:found
set "CONTROL_PYTHON=%BOSES_PROJECT_DIR%services\chatbot\rag-bot\.venv\Scripts\python.exe"
if not exist "%BOSES_PROJECT_DIR%services\chatbot\rag-bot\open_controls.py" (
  echo Cannot find the Boses Bantay project folder.
  echo Put this launcher inside the Boses_Bantay_App folder.
  pause
  exit /b 1
)
if not exist "%CONTROL_PYTHON%" (
  echo The Services App Python environment is missing in "%BOSES_PROJECT_DIR%".
  echo Run the Services App setup first, then try again.
  pause
  exit /b 1
)
"%CONTROL_PYTHON%" "%BOSES_PROJECT_DIR%services\chatbot\rag-bot\open_controls.py" %*
if errorlevel 1 (
  pause
  exit /b 1
)
exit /b 0
