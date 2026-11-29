@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -Command "$p = @(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.ExecutablePath -like '%~dp0.venv\*' }); if ($p.Count) { 'Bot: RADI (' + $p.Count + ' proces)' } else { 'Bot: NE RADI' }"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
if exist "%STARTUP%\MuzickiBot.vbs" (echo Autostart: ukljucen) else (echo Autostart: iskljucen)
echo.
echo Poslednji redovi iz logs\bot.log:
echo -------------------------------------------
if exist logs\bot.log powershell -NoProfile -Command "Get-Content -Encoding UTF8 -Tail 15 'logs\bot.log'"
pause
