@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Instalacija muzickog bota ===
if not exist .venv (
  echo Kreiram virtuelno okruzenje .venv ...
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
if not exist .venv\Scripts\activate.bat (
  echo GRESKA: Python nije pronadjen. Instaliraj Python i oznaci "Add python.exe to PATH".
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install "davey>=0.1.6,<0.2"
if not exist .env copy .env.example .env >nul
echo.
echo Gotovo! Otvori fajl .env, upisi DISCORD_TOKEN i pokreni start.bat
pause
