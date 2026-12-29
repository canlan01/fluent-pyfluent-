@echo off
rem Use the existing project virtual environment and keep paths with spaces intact.
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PY=%~dp0..\..\fluent_env\Scripts\python.exe"
if not exist "%PY%" (
    echo Cannot find fluent_env. Keep mesh_tool inside Fluent_Project.
    pause
    exit /b 1
)
rem Forward the first dropped file. The Python menu also accepts pasted paths.
"%PY%" "%~dp0menu.py" "%~1"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
