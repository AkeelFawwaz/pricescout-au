@echo off
rem Runs the PriceScout daily price check and appends its output to logs\track.log.
rem Called by the scheduled task that scripts\register_daily_task.ps1 creates.
cd /d "%~dp0.."
if not exist logs mkdir logs
echo ==== %DATE% %TIME% ==== >> "logs\track.log"
".venv\Scripts\python.exe" -m pricescout.track >> "logs\track.log" 2>&1
exit /b %ERRORLEVEL%
