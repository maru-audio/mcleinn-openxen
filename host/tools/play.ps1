<#
Start a playing session: SuperCollider piano (default) or amsynth (Church Organ freexen) + xentool for the openxen
module(s), optionally a Wooting next to it. Default: 31 notes per octave.

    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1                 # openxen only
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -All            # + tutor, mridangam, tabla, tanpura: everything
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -Wooting        # + Wooting (--no-mts)
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -Edo 53
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -Synth amsynth   # amsynth (Church Organ freexen) instead of the SuperCollider piano
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -Tutor          # + tutor MCP server (this machine only)
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -TutorLan       # + tutor MCP server for the local network
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -TutorTailscale # + tutor MCP server for the tailnet only
    powershell -ExecutionPolicy Bypass -File host\tools\play.ps1 -Stop           # stop everything, clear notes

Every start is a fresh one: all running xentools, SuperColliders (sclang, scsynth), the tutor and the note-name
service are stopped first, then All Notes Off is sent so nothing keeps sounding. A SuperCollider that has run for
days may have lost its audio output without showing it; starting fresh avoids that.

Where Windows Terminal is installed, everything runs in ONE window with a named tab per program (piano, studio,
xenharm, xentool, tutor, mridangam, tabla, tanpura, wooting): the window is called "openxen" and is reused.
Without Windows Terminal (or with -NoTabs) each program gets a window of its own, as before.

Key behaviour (aftertouch mode, velocity, thresholds) comes from the openxen section of
%LOCALAPPDATA%\xentool\config\settings.json (currently: aftertouch_mode "depth").

Tutor (docs/tutor.md): -Tutor starts xentool with its local API and the tutor MCP server on
http://127.0.0.1:9097/mcp. -TutorLan listens on all interfaces instead and needs a token in the
environment variable OPENXEN_TUTOR_TOKEN (the MCP client sends it as a bearer token).
-TutorTailscale listens on this machine's Tailscale address only (same token); other tailnet
machines reach it encrypted, the local network does not see it. The token may be stored as a
user environment variable; it is read from there if this shell does not have it yet.
-Mridangam: also start the mridangam sample player (host\synth\mridangam.scd, a second SuperCollider
instance) and let the tutor's rhythm tools use it.
-Tabla: the same for the tabla sample player (host\synth\tabla.scd, a SuperCollider instance of its
own; its kit is prepared once with python host\synth\tabla_kit.py).
-Tanpura: the same for the drone (host\synth\tanpura.scd, a SuperCollider instance of its own, so
that the drone is apart from the keyboard's instrument).
-Mridangam, -Tabla and -Tanpura start the tutor too (as -Tutor) if none of the tutor switches is given.
-All: -Mridangam -Tabla -Tanpura together (and so the tutor); combine with -TutorLan or -TutorTailscale as needed.
-Tilt: how the keyfield lies in front of the player: 0 = key rows level (a single module square
on the desk), 'lumatone' = the assembled case (16.1 degrees).
The note-name service (xentool's xenharm sidecar) is started as well: the layout editor's "Names" view and the
live view take their note names from it.
#>
param([int]$Edo = 31, [switch]$Wooting, [switch]$Stop,
      [ValidateSet('supercollider', 'amsynth')][string]$Synth = 'supercollider',
      [switch]$Tutor, [switch]$TutorLan, [switch]$TutorTailscale, [string]$Tilt = '0', [switch]$Mridangam, [switch]$Tabla, [switch]$Tanpura,
      [switch]$All, [switch]$NoTabs)

$Repo     = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Xentool  = 'C:\Dev-Free\xentool\target\release\xentool.exe'
$XenDir   = 'C:\Dev-Free\xentool'
$Amsynth  = 'C:\Dev-Free\amsynth_multichannel\win\x64\Release\amsynth_standalone.exe'
$Sclang   = 'C:\Program Files\SuperCollider-3.12.1\sclang.exe'
$ScPatch  = 'C:\Dev-Free\xentool\supercollider\midi_piano_xentool.scd'
$Layouts  = Join-Path $Repo "build\layouts"   # .otn converted from the freexen Lumatone presets
$Wtn      = "wtn\edo$Edo.wtn"
$Panic    = Join-Path $PSScriptRoot 'midi_panic.py'
$Window   = 'openxen'                          # the Windows Terminal window all tabs go to
$Tabs     = $false                             # one window with tabs: use play.bat in the repository root (this script's own tab mode opened several windows)
if ($All) { $Mridangam = $true; $Tabla = $true; $Tanpura = $true }

function Start-Part([string]$Title, [string]$Exe, [string[]]$Arguments, [string]$Dir, [switch]$Minimized) {
    # One program of the session: a named tab of the "openxen" Windows Terminal window, or a window of its own.
    # An argument with a space in it does not survive the terminal's own command line (tried: plain and escaped
    # quotes both fail), so such a program gets a window of its own. None of the paths used here has one.
    $plain = @($Arguments | ForEach-Object { $_.Trim('"') })
    if ($Tabs -and -not ($plain -match '\s')) {
        $wt = @('-w', $Window, 'new-tab', '--title', $Title, '--suppressApplicationTitle', '-d', "`"$Dir`"", '--', "`"$Exe`"") + $plain
        Start-Process -FilePath wt.exe -ArgumentList $wt
        Start-Sleep -Milliseconds 700           # tabs appear in the order they are asked for
    } elseif ($Minimized) {
        Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $Dir -WindowStyle Minimized
    } else {
        Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $Dir
    }
}

# ---- stop what runs: xentool, every SuperCollider, the tutor, the note-name service
Get-Process xentool, sclang, scsynth -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='py.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match '-m tutor\b' -or $_.CommandLine -match 'xenharm_service' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2          # SuperCollider's ports are free again before the new ones start
python $Panic
if ($Stop) { return }

python (Join-Path $Repo 'host\layouts\from_lumatone.py') $Edo | Out-Null
$Otn = (Get-ChildItem $Layouts -Filter "${Edo}ET-*.otn" | Sort-Object Name | Select-Object -First 1).FullName
if (-not $Otn) { throw "no ${Edo}ET layout in $Layouts" }
$ServeArgs = @('serve', "`"$Otn`"")
if ($Synth -eq 'amsynth') {
    if (-not (Get-Process amsynth_standalone -ErrorAction SilentlyContinue)) {
        Start-Process -FilePath $Amsynth -WorkingDirectory (Split-Path $Amsynth)
        Start-Sleep 3
    }
} else {
    # SuperCollider has no MTS-ESP client: xentool sends EDO and pitch offset over OSC
    Get-Process amsynth_standalone -ErrorAction SilentlyContinue | Stop-Process -Force
    # the piano first and alone: it must get SuperCollider's first port (57120), where xentool sends the tuning
    Start-Part 'piano' $Sclang @("`"$ScPatch`"") (Split-Path $Sclang)
    Start-Sleep 10
    $ServeArgs += '--tune-supercollider'
    # SuperCollider forgets the piano-studio settings on every restart: re-send the studio's
    # current state, or start the studio (it pushes its saved default at startup).
    try {
        $state = (Invoke-RestMethod 'http://127.0.0.1:9101/api/state' -TimeoutSec 2).state
        Invoke-RestMethod -Method Post 'http://127.0.0.1:9101/api/batch' -ContentType 'application/json' `
            -Body (@{ params = $state } | ConvertTo-Json) -TimeoutSec 2 | Out-Null
    } catch {
        Start-Part 'studio' 'python' @('server.py') 'C:\Dev-Free\xentool\supercollider\piano_studio'
    }
}
Start-Part 'xenharm' 'py' @('-3.12', 'server.py') (Join-Path $XenDir 'xenharm_service') -Minimized
$TutorNet = $TutorLan -or $TutorTailscale
if (($Mridangam -or $Tabla -or $Tanpura) -and -not $TutorNet) { $Tutor = $true }     # the drums are played by the tutor
$TutorHost = $null
if ($Tutor -or $TutorNet) {
    if ($TutorNet -and -not $env:OPENXEN_TUTOR_TOKEN) {
        $env:OPENXEN_TUTOR_TOKEN = [Environment]::GetEnvironmentVariable('OPENXEN_TUTOR_TOKEN', 'User')
    }
    if ($TutorNet -and -not $env:OPENXEN_TUTOR_TOKEN) { throw 'set OPENXEN_TUTOR_TOKEN before using -TutorLan or -TutorTailscale (any long random string)' }
    if ($TutorLan) { $TutorHost = '0.0.0.0' }
    elseif ($TutorTailscale) {
        $TutorHost = (& tailscale ip -4 | Select-Object -First 1)
        if (-not $TutorHost) { throw 'Tailscale is not running: no address from "tailscale ip -4"' }
    }
    $ServeArgs += '--api'
}
Start-Part 'xentool' $Xentool $ServeArgs $XenDir
if ($Tutor -or $TutorNet) {
    $TutorArgs = @('-m', 'tutor', '--tilt', $Tilt)
    if ($Mridangam) {
        Start-Part 'mridangam' $Sclang @("`"$(Join-Path $Repo 'host\synth\mridangam.scd')`"") (Split-Path $Sclang) -Minimized
        $TutorArgs += '--mridangam'
    }
    if ($Tabla) {
        if (-not (Test-Path (Join-Path $Repo 'reference\music\tabla\kit\kit.scd'))) { python (Join-Path $Repo 'host\synth\tabla_kit.py') }
        Start-Part 'tabla' $Sclang @("`"$(Join-Path $Repo 'host\synth\tabla.scd')`"") (Split-Path $Sclang) -Minimized
        $TutorArgs += '--tabla'
    }
    if ($Tanpura) {
        Start-Part 'tanpura' $Sclang @("`"$(Join-Path $Repo 'host\synth\tanpura.scd')`"") (Split-Path $Sclang) -Minimized
        $TutorArgs += '--tanpura'
    }
    if ($TutorHost) { $TutorArgs += @('--host', $TutorHost) }
    Start-Sleep 2          # xentool's API is up before the tutor asks for the keyboard
    if ($Tabs -and $TutorNet) {
        # a tab is started by the terminal, not by this shell, so it does not inherit a token set only here:
        # tutor_tab.ps1 takes it from the user environment variable (the token is never written into a command line)
        if (-not [Environment]::GetEnvironmentVariable('OPENXEN_TUTOR_TOKEN', 'User')) {
            Start-Process -FilePath python -ArgumentList $TutorArgs -WorkingDirectory (Join-Path $Repo 'host')      # token only in this shell: own window
        } else {
            $tab = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'tutor_tab.ps1')) + ($TutorArgs | Select-Object -Skip 2)
            Start-Part 'tutor' 'powershell' $tab (Join-Path $Repo 'host')
        }
    } else {
        Start-Part 'tutor' 'python' $TutorArgs (Join-Path $Repo 'host')
    }
}
if ($Wooting) {
    Start-Sleep 3          # the openxen instance registers the MTS-ESP tuning first
    Start-Part 'wooting' $Xentool @('serve', $Wtn, '--no-mts') $XenDir
}
"started: $Edo-EDO, $Synth, openxen ($(Split-Path $Otn -Leaf))" + $(if ($Wooting) { ' + Wooting (--no-mts)' } else { '' }) +
    $(if ($TutorTailscale) { " + tutor on http://${TutorHost}:9097/mcp (Tailscale, token)" } elseif ($TutorLan) { ' + tutor on port 9097 (local network, token)' } elseif ($Tutor) { ' + tutor on http://127.0.0.1:9097/mcp' } else { '' }) +
    $(if ($Mridangam -or $Tabla -or $Tanpura) { ' + ' + (@($(if ($Mridangam) { 'mridangam' }), $(if ($Tabla) { 'tabla' }), $(if ($Tanpura) { 'tanpura' })) -ne $null -join ', ') } else { '' }) +
    $(if ($Tabs) { " | tabs in the Windows Terminal window '$Window'" } else { '' })
