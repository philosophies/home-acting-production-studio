@echo off
rem Opens the Ryzen ComfyUI page, starting ComfyUI there first if it is off.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Open-RyzenComfy.ps1"
if errorlevel 1 pause
