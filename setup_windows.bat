@echo off
cd /d %~dp0
echo Installing required libraries...
pip install -r requirements.txt
echo.
echo Done! Now run start_bot.bat
pause
