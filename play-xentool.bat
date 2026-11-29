@echo off
REM Optional tuning: play-xentool.bat 53 (default: 31). Use -Stop to stop only.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0host\tools\play_service.ps1" xentool %*
exit /b %errorlevel%
