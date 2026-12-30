@echo off
rem Run every scenario (all markets), retry what failed twice (10 min apart),
rem and write the output to logs\monthly_<date>_<time>.log.
rem Used by the Windows scheduled task (scripts\register_task.ps1); can also be run by hand.
rem Extra arguments are passed on, e.g.:  scripts\run_monthly.bat -k "VTB_*"
rem Exit code: 0 all done, 1 some scenarios still failed, 3 account blocked or logged out.
setlocal
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
if not exist logs mkdir logs
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set TS=%%i
set LOG=logs\monthly_%TS%.log
"%PY%" -m weplan_export run --retries 2 --retry-wait 600 %* > "%LOG%" 2>&1
set CODE=%ERRORLEVEL%
echo.>> "%LOG%"
echo Exit code: %CODE% >> "%LOG%"
exit /b %CODE%
