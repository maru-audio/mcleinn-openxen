<#
Restart one service without disturbing the rest of the playing session.
Called by the root play-<service>.bat files; -Stop stops without restarting.
Dependencies must already be running (for example, piano before xentool).
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('piano', 'xenharm', 'xentool', 'studio', 'mridangam', 'tabla', 'tanpura', 'tutor')]
    [string]$Service,
    [Parameter(Position = 1)][ValidateRange(1, 999)][int]$Edo = 31,
    [switch]$Stop
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$TcpPort = switch ($Service) {
    xenharm { 3199 }
    studio { 9101 }
    tutor { 9097 }
}
$SynthPort = switch ($Service) {
    piano { if ($env:XENTOOL_SC_SERVER_PORT) { [int]$env:XENTOOL_SC_SERVER_PORT } else { 57110 } }
    mridangam { 57140 }
    tabla { 57142 }
    tanpura { 57144 }
}
$Patch = if ($Service -eq 'piano') { 'midi_piano_xentool.scd' } else { "$Service.scd" }
$Processes = @(Get-CimInstance Win32_Process)
$Targets = @($Processes | Where-Object {
    ($Service -eq 'xentool' -and $_.Name -eq 'xentool.exe') -or
    ($SynthPort -and $_.Name -eq 'sclang.exe' -and $_.CommandLine -match [regex]::Escape($Patch)) -or
    ($Service -eq 'tutor' -and $_.Name -in 'python.exe', 'pythonw.exe' -and $_.CommandLine -match '-m\s+tutor\b') -or
    # the watcher of a SuperCollider program (sc_run.ps1) would start it again
    ($SynthPort -and $_.Name -eq 'powershell.exe' -and $_.CommandLine -match "sc_run\.ps1`"?\s+$Service\b")
} | ForEach-Object { $_.ProcessId })
if ($TcpPort) {
    $Targets += @(Get-NetTCPConnection -State Listen -LocalPort $TcpPort -ErrorAction SilentlyContinue |
        ForEach-Object { $_.OwningProcess })
}
if ($SynthPort) {
    # Also find an orphaned sound server whose sclang parent has already exited.
    $Owners = @(Get-NetUDPEndpoint -LocalPort $SynthPort -ErrorAction SilentlyContinue |
        ForEach-Object { $_.OwningProcess })
    $Targets += @($Processes | Where-Object { $_.Name -eq 'scsynth.exe' -and $_.ProcessId -in $Owners } |
        ForEach-Object { $_.ProcessId })
}
Write-Host "Stopping $Service ..."
# its old tab or window closes, with whatever still runs in it
& (Join-Path $PSScriptRoot 'stop_tabs.ps1') $Service
foreach ($ProcessId in ($Targets | Sort-Object -Unique)) {
    if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { continue }   # gone with its tab
    # Stop children too: sclang owns scsynth, and py.exe may own a Python worker.
    & taskkill.exe /F /T /PID $ProcessId 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0 -and (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) {
        throw "Could not stop $Service process $ProcessId."
    }
}
if ($Targets.Count) { Start-Sleep -Seconds 2 }
if ($Stop) { return }

$Layout = ''
if ($Service -eq 'xentool') {
    & python (Join-Path $Repo 'host\layouts\from_lumatone.py') $Edo
    if ($LASTEXITCODE -ne 0) { throw "Could not build the $Edo notes-per-octave layout." }
    $Layout = Get-ChildItem (Join-Path $Repo 'build\layouts') -Filter "${Edo}ET-*.otn" |
        Sort-Object Name | Select-Object -First 1 -ExpandProperty FullName
    if (-not $Layout) { throw "No layout for $Edo notes per octave." }
}
$Tab = Join-Path $PSScriptRoot 'play_tab.bat'
# The third argument skips full-session startup delays; cmd /k keeps errors visible.
Start-Process -FilePath $env:ComSpec -ArgumentList "/k `"`"$Tab`" $Service `"$Layout`" individual`"" -WorkingDirectory $Repo
