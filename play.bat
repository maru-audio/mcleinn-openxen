@echo off
REM Start a full openxen session in ONE new Windows Terminal window with a named tab per program:
REM piano, xenharm, xentool, studio, mridangam, tabla, tanpura, tutor.
REM
REM   play.bat            31 notes per octave (the default)
REM   play.bat 53         another tuning (the first layout build\layouts\<N>ET-*.otn)
REM   play.bat stop       stop everything and clear hanging notes
REM   play.bat status     what runs, and a chime from each SuperCollider program in turn
REM   play-tutor.bat etc. restart just one service; add -Stop to stop it without restarting
REM   play-xentool.bat 53 restart just xentool with another tuning (default: 31)
REM
REM Everything that runs is stopped first: every xentool (also a layout editor), every SuperCollider
REM (sclang, scsynth), the tutor and the note-name service. A SuperCollider left running for days can
REM lose its audio output without showing it; a fresh start avoids that.
REM The tabs are opened with one call, as xentool's scripts\run-all-*.bat do; each tab waits its turn
REM (host\tools\play_tab.bat). Without Windows Terminal each program gets a window of its own.
setlocal EnableDelayedExpansion
set "REPO=%~dp0"
set "TAB=%~dp0host\tools\play_tab.bat"
set "EDO=31"
if /i not "%~1"=="" if /i not "%~1"=="stop" set "EDO=%~1"

if /i "%~1"=="status" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%REPO%host\tools\play_status.ps1"
    exit /b 0
)

echo Stopping xentool, SuperCollider, tutor and note-name service ...
REM first close the tabs of earlier sessions with everything running in them (also tabs of single
REM restarts), then any watcher left over: sc_run.ps1 would start its program again
powershell -NoProfile -ExecutionPolicy Bypass -File "%REPO%host\tools\stop_tabs.ps1"
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -match 'sc_run\.ps1|play_status\.ps1' } | ForEach-Object { taskkill.exe /F /T /PID $_.ProcessId 2>&1 | Out-Null }"
taskkill /F /T /IM xentool.exe >nul 2>&1
taskkill /F /T /IM sclang.exe  >nul 2>&1
taskkill /F /T /IM scsynth.exe >nul 2>&1
REM the tutor (port 9097) and the note-name service (port 3199) are Python programs: found by their port
powershell -NoProfile -Command "Get-NetTCPConnection -State Listen -LocalPort 9097,3199 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }"
timeout /t 2 /nobreak >nul
tasklist /FI "IMAGENAME eq sclang.exe" 2>nul | "%SystemRoot%\System32\find.exe" /i "sclang.exe" >nul && echo WARNING: a SuperCollider is still running and could not be stopped.
tasklist /FI "IMAGENAME eq xentool.exe" 2>nul | "%SystemRoot%\System32\find.exe" /i "xentool.exe" >nul && echo WARNING: an xentool is still running and could not be stopped.
python "%REPO%host\tools\midi_panic.py"
if /i "%~1"=="stop" exit /b 0

python "%REPO%host\layouts\from_lumatone.py" %EDO% >nul 2>&1
set "OTN="
for %%F in ("%REPO%build\layouts\%EDO%ET-*.otn") do if not defined OTN set "OTN=%%~fF"
if not defined OTN (
    echo No layout for %EDO% notes per octave in %REPO%build\layouts
    pause
    exit /b 1
)
echo Layout: !OTN!
REM right after a Windows restart sockets can be refused for a while: wait until it is ready
powershell -NoProfile -ExecutionPolicy Bypass -File "%REPO%host\tools\play_status.ps1" -Ready

set "WT="
where wt >nul 2>&1 && set "WT=wt"
if not defined WT if exist "%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe" set "WT=%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe"

if defined WT (
    REM `;` separates the tabs for wt: escaped as ^; for cmd. `-w new` always opens a new window.
    "!WT!" -w new ^
        new-tab --title "piano"     --suppressApplicationTitle cmd /k "%TAB%" piano ^
^;      new-tab --title "xenharm"   --suppressApplicationTitle cmd /k "%TAB%" xenharm ^
^;      new-tab --title "xentool"   --suppressApplicationTitle cmd /k "%TAB%" xentool "!OTN!" ^
^;      new-tab --title "studio"    --suppressApplicationTitle cmd /k "%TAB%" studio ^
^;      new-tab --title "mridangam" --suppressApplicationTitle cmd /k "%TAB%" mridangam ^
^;      new-tab --title "tabla"     --suppressApplicationTitle cmd /k "%TAB%" tabla ^
^;      new-tab --title "tanpura"   --suppressApplicationTitle cmd /k "%TAB%" tanpura ^
^;      new-tab --title "tutor"     --suppressApplicationTitle cmd /k "%TAB%" tutor ^
^;      new-tab --title "status"    --suppressApplicationTitle cmd /k "%TAB%" status ^
^;      focus-tab -t 8
    echo Started: %EDO% notes per octave, in a new Windows Terminal window. The tabs start one after another over about 25 seconds.
    exit /b 0
)

echo Windows Terminal (wt.exe) not found: separate windows.
start "piano"     cmd /k "%TAB%" piano
start "xenharm"   cmd /k "%TAB%" xenharm
start "xentool"   cmd /k "%TAB%" xentool "!OTN!"
start "studio"    cmd /k "%TAB%" studio
start "mridangam" cmd /k "%TAB%" mridangam
start "tabla"     cmd /k "%TAB%" tabla
start "tanpura"   cmd /k "%TAB%" tanpura
start "tutor"     cmd /k "%TAB%" tutor
start "status"    cmd /k "%TAB%" status
exit /b 0
