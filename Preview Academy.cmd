@echo off
cd /d "%~dp0"
"C:\HomeActingStudio\selftape\venv\Scripts\python.exe" -B tests\browser.py --preview
if errorlevel 1 pause
