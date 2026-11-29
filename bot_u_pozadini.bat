@echo off
rem Pokrece bota bez prozora i ponovo ga pali ako se ugasi. U logs\konzola.log se upisuju samo padovi bota. Ne pokreci rucno - koristi ukljuci_autostart.bat
cd /d "%~dp0"
if not exist logs mkdir logs
if exist logs\STOP del logs\STOP
:petlja
if exist logs\konzola.log for %%A in (logs\konzola.log) do if %%~zA GTR 5000000 del logs\konzola.log
.venv\Scripts\python.exe -m pip install -U --quiet --disable-pip-version-check "yt-dlp[default]" yt-dlp-ejs >> logs\konzola.log 2>&1
.venv\Scripts\python.exe bot.py >> logs\konzola.log 2>&1
set KOD=%errorlevel%
if exist logs\STOP goto kraj
if "%KOD%"=="3" goto kraj
echo [%date% %time%] Bot se ugasio (kod %KOD%) - ponovo pokretanje za 15 sekundi >> logs\konzola.log
ping -n 16 127.0.0.1 >nul
goto petlja
:kraj
