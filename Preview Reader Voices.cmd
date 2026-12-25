@echo off
cd /d "%~dp0"
start "" http://127.0.0.1:8794
"C:\HomeActingStudio\selftape\venv\Scripts\python.exe" -B tests\reader_studio.py
if errorlevel 1 pause
