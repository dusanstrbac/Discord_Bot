@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist logs mkdir logs
rem STOP fajl govori pozadinskoj petlji da ne pali bota ponovo
echo stop> logs\STOP
powershell -NoProfile -Command "$p = @(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.ExecutablePath -like '%~dp0.venv\*' }); if ($p.Count) { $p | ForEach-Object { taskkill /PID $_.ProcessId /T /F | Out-Null }; 'Bot je zaustavljen (' + $p.Count + ' proces).' } else { 'Bot trenutno ne radi.' }"
if exist logs\bot.pid del logs\bot.pid
if not "%~1"=="nopause" pause
