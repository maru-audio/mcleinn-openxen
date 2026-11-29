@echo off
REM One tab of the session that play.bat opens in Windows Terminal (same pattern as xentool's
REM scripts\_run-all-*.bat): each tab waits its turn, then runs one program in the foreground.
REM   play_tab.bat piano | studio | xenharm | xentool <layout.otn> | mridangam | tabla | tanpura | tutor
REM Values come as arguments, not as environment variables: a tab is started by the terminal and does
REM not see variables set in play.bat.
set "REPO=%~dp0..\.."
set "SCDIR=C:\Program Files\SuperCollider-3.12.1"
set "XENDIR=C:\Dev-Free\xentool"
goto %1

:piano
REM first and alone: it must get SuperCollider's first port (57120), where xentool sends the tuning
cd /d "%SCDIR%"
"%SCDIR%\sclang.exe" "%XENDIR%\supercollider\midi_piano_xentool.scd"
goto :eof

:xenharm
cd /d "%XENDIR%\xenharm_service"
py -3.12 server.py
goto :eof

:xentool
timeout /t 12 /nobreak >nul
cd /d "%XENDIR%"
"%XENDIR%\target\release\xentool.exe" serve %2 --tune-supercollider --api
goto :eof

:studio
REM SuperCollider forgets the piano-studio settings on every restart: send them again if the studio
REM is running, else start it (it pushes its saved settings at startup).
timeout /t 15 /nobreak >nul
powershell -NoProfile -Command "try { $s = (Invoke-RestMethod 'http://127.0.0.1:9101/api/state' -TimeoutSec 2).state; Invoke-RestMethod -Method Post 'http://127.0.0.1:9101/api/batch' -ContentType 'application/json' -Body (@{ params = $s } | ConvertTo-Json) -TimeoutSec 3 | Out-Null; 'piano studio is already running: its settings were sent to the new synth'; exit 0 } catch { exit 1 }"
if errorlevel 1 (
    cd /d "%XENDIR%\supercollider\piano_studio"
    python server.py
)
goto :eof

:mridangam
timeout /t 14 /nobreak >nul
cd /d "%SCDIR%"
"%SCDIR%\sclang.exe" "%REPO%\host\synth\mridangam.scd"
goto :eof

:tabla
timeout /t 17 /nobreak >nul
if not exist "%REPO%\reference\music\tabla\kit\kit.scd" python "%REPO%\host\synth\tabla_kit.py"
cd /d "%SCDIR%"
"%SCDIR%\sclang.exe" "%REPO%\host\synth\tabla.scd"
goto :eof

:tanpura
timeout /t 20 /nobreak >nul
cd /d "%SCDIR%"
"%SCDIR%\sclang.exe" "%REPO%\host\synth\tanpura.scd"
goto :eof

:tutor
REM after xentool's API is up; on this machine's Tailscale address if there is one, else this machine only
timeout /t 22 /nobreak >nul
set "TSIP="
for /f "usebackq delims=" %%I in (`tailscale ip -4 2^>nul`) do if not defined TSIP set "TSIP=%%I"
if defined TSIP (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tutor_tab.ps1" --tilt 0 --mridangam --tabla --tanpura --host %TSIP%
) else (
    echo Tailscale gives no address: the tutor listens on this machine only.
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tutor_tab.ps1" --tilt 0 --mridangam --tabla --tanpura
)
goto :eof
