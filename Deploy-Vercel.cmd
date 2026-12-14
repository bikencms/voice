@echo off
setlocal
cd /d "%~dp0"
python prepare_vercel.py
if errorlevel 1 goto failed
cd cinevoice-player
call :vc whoami
if errorlevel 1 (
  call :vc login
  if errorlevel 1 goto failed
)
echo Publishing the player, video links and speech API to Vercel.
echo Press Ctrl+C to cancel or any key to deploy.
pause
call :vc deploy --prod --yes
if errorlevel 1 goto failed
echo Deployment complete.
pause
exit /b 0
:vc
call npx.cmd --yes --package=node@22 --package=vercel@69.1.0 -- vercel %*
exit /b %errorlevel%
:failed
echo Deployment stopped. Check the error above.
pause
exit /b 1
