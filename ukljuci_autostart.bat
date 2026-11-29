@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Prvo pokreni install.bat
  pause
  exit /b 1
)
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
echo CreateObject("WScript.Shell").Run """%~dp0pokreni_skriveno.vbs""", 0, False> "%STARTUP%\MuzickiBot.vbs"
if not exist "%STARTUP%\MuzickiBot.vbs" (
  echo GRESKA: ne mogu da upisem u Startup folder.
  pause
  exit /b 1
)
echo Autostart je UKLJUCEN - bot ce se sam pokretati kad se prijavis na Windows.
echo Gasim eventualno vec pokrenutog bota...
call "%~dp0zaustavi_bota.bat" nopause
ping -n 3 127.0.0.1 >nul
echo Pokrecem bota u pozadini sada...
wscript "%~dp0pokreni_skriveno.vbs"
echo.
echo Gotovo! Bot radi u pozadini (bez prozora).
echo  - status:        status_bota.bat
echo  - zaustavi:      zaustavi_bota.bat
echo  - iskljuci auto: iskljuci_autostart.bat
pause
