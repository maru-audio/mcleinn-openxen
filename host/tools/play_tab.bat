@echo off
REM One tab of the session that play.bat opens in Windows Terminal (same pattern as xentool's
REM scripts\_run-all-*.bat): each tab waits its turn, then runs one program in the foreground.
REM   play_tab.bat piano | studio | xenharm | xentool <layout.otn> | mridangam | tabla | tanpura | tutor | status
REM Values come as arguments, not as environment variables: a tab is started by the terminal and does
REM not see variables set in play.bat.
REM Third argument "individual" skips the delays when restarting just one service.
set "REPO=%~dp0..\.."
set "SCDIR=C:\Program Files\SuperCollider-3.12.1"
set "XENDIR=C:\Dev-Free\xentool"
goto %1

:piano
REM first and alone: it must get SuperCollider's first port (57120), where xentool sends the tuning.
REM The SuperCollider programs run through sc_run.ps1: chosen output device, started again if they
REM do not come up (host\synth\sc_start.scd, host\tools\sc_run.ps1).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0sc_run.ps1" piano %3
goto :eof

:xenharm
cd /d "%XENDIR%\xenharm_service"
py -3.12 server.py
goto :eof

:xentool
if /i not "%~3"=="individual" timeout /t 12 /nobreak >nul
REM xentool sends the tuning to the piano when it starts: wait until the piano is really up
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0play_status.ps1" -WaitFor piano -WaitSec 90
cd /d "%XENDIR%"
"%XENDIR%\target\release\xentool.exe" serve %2 --tune-supercollider --api
goto :eof

:studio
REM SuperCollider forgets the piano-studio settings on every restart: send them again if the studio
REM is running, else start it (it pushes its saved settings at startup).
if /i not "%~3"=="individual" timeout /t 15 /nobreak >nul
powershell -NoProfile -Command "try { $s = (Invoke-RestMethod 'http://127.0.0.1:9101/api/state' -TimeoutSec 2).state; Invoke-RestMethod -Method Post 'http://127.0.0.1:9101/api/batch' -ContentType 'application/json' -Body (@{ params = $s } | ConvertTo-Json) -TimeoutSec 3 | Out-Null; 'piano studio is already running: its settings were sent to the new synth'; exit 0 } catch { exit 1 }"
if errorlevel 1 (
    cd /d "%XENDIR%\supercollider\piano_studio"
    python server.py
)
goto :eof

:mridangam
if /i not "%~3"=="individual" timeout /t 14 /nobreak >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0sc_run.ps1" mridangam %3
goto :eof

:tabla
if /i not "%~3"=="individual" timeout /t 17 /nobreak >nul
if not exist "%REPO%\reference\music\tabla\kit\kit.scd" python "%REPO%\host\synth\tabla_kit.py"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0sc_run.ps1" tabla %3
goto :eof

:tanpura
if /i not "%~3"=="individual" timeout /t 20 /nobreak >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0sc_run.ps1" tanpura %3
goto :eof

:status
REM the session at a glance; chimes from each SuperCollider program in turn once everything is up
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0play_status.ps1" -Watch
goto :eof

:tutor
REM after xentool's API is up; on this machine's Tailscale address if there is one, else this machine only
if /i not "%~3"=="individual" timeout /t 22 /nobreak >nul
set "TSIP="
for /f "usebackq delims=" %%I in (`tailscale ip -4 2^>nul`) do if not defined TSIP set "TSIP=%%I"
if defined TSIP (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tutor_tab.ps1" --tilt 0 --mridangam --tabla --tanpura --host %TSIP%
) else (
    echo Tailscale gives no address: the tutor listens on this machine only.
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tutor_tab.ps1" --tilt 0 --mridangam --tabla --tanpura
)
goto :eof
