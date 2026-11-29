@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
  echo Prvo pokreni install.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
echo Proveravam azuriranja za yt-dlp ...
python -m pip install -U --quiet --disable-pip-version-check "yt-dlp[default]" yt-dlp-ejs
echo Pokrecem bota... (zatvori ovaj prozor ili pritisni Ctrl+C da ga ugasis)
python bot.py
pause
