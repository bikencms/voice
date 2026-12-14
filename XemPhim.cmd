@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "try { if ((Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8765/voice.js -TimeoutSec 2).StatusCode -eq 200) {exit 0} } catch {} exit 1"
if not errorlevel 1 (
 start "" http://127.0.0.1:8765/
 exit /b
)
python serve_player.py
pause
