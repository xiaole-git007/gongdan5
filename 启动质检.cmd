@echo off
cd /d "%~dp0"
setlocal
set "PY=python"
if exist "D:\jieshiqi\envs\yolo\python.exe" set "PY=D:\jieshiqi\envs\yolo\python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -X utf8 launch.py %*
if errorlevel 1 pause
