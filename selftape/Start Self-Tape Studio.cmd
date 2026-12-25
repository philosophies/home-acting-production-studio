@echo off
title Self-Tape Studio
cd /d "%~dp0"
start "" /b cmd /c "timeout /t 4 /nobreak >nul & start http://127.0.0.1:8650"
venv\Scripts\python.exe app.py
pause
