@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
if exist "%STARTUP%\MuzickiBot.vbs" del "%STARTUP%\MuzickiBot.vbs"
echo Autostart je ISKLJUCEN.
call "%~dp0zaustavi_bota.bat" nopause
pause
