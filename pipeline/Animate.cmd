@echo off
rem Home Acting and Production Studio - animated shorts from drawings (double-click to run)
setlocal
cd /d "%~dp0"
set PY=C:\HomeActingStudio\tools\eval-venv\Scripts\python.exe

echo.
echo   ANIMATED SHORTS  -  projects live in %~dp0animate\
echo.
dir /b /ad animate 2>nul | findstr /v /b "_"
echo.
set /p PROJ=Project name (new or existing, no spaces):
if "%PROJ%"=="" goto :eof

echo.
echo   1 = Create the project folder (then add drawings and write script.txt)
echo   2 = Make voices and lines  (a few minutes - listen before rendering)
echo   3 = Render and finish      (about 2 hours per minute of film, resumable)
echo   4 = Everything (2 + 3)
echo   5 = Save a character's voice to the voice bank (reuse it in other projects as NAME = @bankname)
echo.
set /p STEP=Choose 1-5:

if "%STEP%"=="1" (
  "%PY%" animate.py new %PROJ%
  start "" "%~dp0animate\%PROJ%"
  start "" notepad "%~dp0animate\%PROJ%\script.txt"
)
if "%STEP%"=="2" (
  "%PY%" animate.py art %PROJ% && "%PY%" animate.py voices %PROJ% && "%PY%" animate.py lines %PROJ% && start "" "%~dp0animate\%PROJ%\lines"
)
if "%STEP%"=="3" (
  "%PY%" animate.py render %PROJ% && "%PY%" animate.py stitch %PROJ% && start "" "%~dp0animate\%PROJ%\%PROJ%_final.mp4"
)
if "%STEP%"=="4" (
  "%PY%" animate.py all %PROJ% && start "" "%~dp0animate\%PROJ%\%PROJ%_final.mp4"
)
if "%STEP%"=="5" (
  "%PY%" animate.py bank
  set /p CHAR=Character name in %PROJ% ^(e.g. WIZARD^):
  set /p BNAME=Name to save it under ^(letters, digits, _ -^):
)
if "%STEP%"=="5" "%PY%" animate.py keep %PROJ% %CHAR% --as %BNAME%
echo.
pause
