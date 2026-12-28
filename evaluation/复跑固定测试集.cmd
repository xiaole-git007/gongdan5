@echo off
setlocal
cd /d "%~dp0.."
set "PY=D:\jieshiqi\envs\yolo\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -B -X utf8 evaluation\run.py --out runtime\evaluation-local
if errorlevel 1 goto failed
"%PY%" -B -X utf8 evaluation\verify.py --rerun runtime\evaluation-local
if errorlevel 1 goto failed
echo PASS. Results in runtime\evaluation-local
pause
exit /b 0
:failed
echo FAILED. Check error above.
pause
exit /b 1
