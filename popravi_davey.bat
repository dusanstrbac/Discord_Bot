@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Prvo pokreni install.bat
  pause
  exit /b 1
)
if not exist logs mkdir logs
echo === Popravka davey biblioteke === > logs\popravka.log
echo Dostupne verzije davey: >> logs\popravka.log
.venv\Scripts\python.exe -m pip index versions davey >> logs\popravka.log 2>&1
echo. >> logs\popravka.log
echo Instaliram davey 0.1.x ... >> logs\popravka.log
.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps "davey>=0.1.6,<0.2" >> logs\popravka.log 2>&1
echo. >> logs\popravka.log
echo Rezultat: >> logs\popravka.log
.venv\Scripts\python.exe -m pip show davey >> logs\popravka.log 2>&1
.venv\Scripts\python.exe -m discord --version >> logs\popravka.log 2>&1
type logs\popravka.log
echo.
echo Gotovo. Javi Claude-u da je skripta zavrsena.
pause
