@echo off
rem Starts the chatbot and starts it again if it stops. Use Stop all in the Services App to end it.
cd /d "%~dp0services\chatbot\rag-bot"
start "" ".venv\Scripts\pythonw.exe" -c "import sys,runpy; sys.stdout=sys.stderr=open('.private/pilot.log','a',buffering=1); runpy.run_path('pilot_keeper.py', run_name='__main__')"
