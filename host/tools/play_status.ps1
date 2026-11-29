<#
What of the playing session runs, and a chime from each SuperCollider program in turn.
  play_status.ps1               one status, then the chimes (play.bat status)
  play_status.ps1 -Watch        the status tab of play.bat: waits until everything is up (at most
                                -WaitSec), chimes piano, mridangam, tabla, tanpura one after another,
                                then shows the status every 5 seconds
  play_status.ps1 -Ready        before a session: wait until Windows has been up for a minute and
                                the SuperCollider ports can be opened (at most two minutes)
  play_status.ps1 -WaitFor piano   wait until that program is up (at most -WaitSec)
#>
param([switch]$Watch, [switch]$Ready, [string]$WaitFor = '', [int]$WaitSec = 120)
. (Join-Path $PSScriptRoot 'sc_common.ps1')

function Test-Tcp([int]$Port) { [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) }
function Test-ScUp([string]$Name) { $p = $ScPrograms[$Name]; (Test-ScServer $p.Server) -and [bool](Get-ScCommandOwner $p.Command) }

if ($Ready) {
    $deadline = (Get-Date).AddSeconds(120)
    $ports = @($ScPrograms.Values | ForEach-Object { $_.Server; $_.Command }) + 57121, 57122, 57123
    while ((Get-Date) -lt $deadline) {
        $uptime = (Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
        # a port some program holds is in use, not refused: only free ports that cannot be opened count
        $blocked = @($ports | Where-Object { -not (Get-NetUDPEndpoint -LocalPort $_ -ErrorAction SilentlyContinue) } | Where-Object {
            try { $u = New-Object Net.Sockets.UdpClient($_); $u.Close(); $false } catch { $true } })
        if ($uptime.TotalSeconds -ge 60 -and -not $blocked) { exit 0 }
        Write-Host ("Waiting for Windows: up {0:N0} s, ports not yet free: {1}" -f $uptime.TotalSeconds, ($blocked -join ' '))
        Start-Sleep -Seconds 3
    }
    Write-Host 'Windows is still not ready after two minutes: starting anyway.' -ForegroundColor Yellow
    exit 0
}

if ($WaitFor) {
    $deadline = (Get-Date).AddSeconds($WaitSec)
    while ((Get-Date) -lt $deadline) { if (Test-ScUp $WaitFor) { exit 0 }; Start-Sleep -Seconds 1 }
    Write-Host "$WaitFor is not up after $WaitSec s: going on anyway." -ForegroundColor Yellow
    exit 1
}

function Get-Status {
    $rows = foreach ($n in $ScPrograms.Keys) {
        $p = $ScPrograms[$n]
        $srv = Test-ScServer $p.Server; $cmd = [bool](Get-ScCommandOwner $p.Command)
        [pscustomobject]@{ Name = $n; Up = ($srv -and $cmd)
            Text = if ($srv -and $cmd) { "OK   output $(Get-ScDevice $n)" } elseif ($srv) { "NOT READY (no command port $($p.Command))" } else { "NOT RUNNING (no sound server on $($p.Server))" } }
    }
    $boards = try { @((Invoke-RestMethod 'http://127.0.0.1:9098/api/boards' -TimeoutSec 2).modules).Count } catch { -1 }
    $rows += [pscustomobject]@{ Name = 'xentool'; Up = ($boards -ge 0); Text = if ($boards -ge 0) { "OK   $boards keyboard modules" } else { 'NOT RUNNING' } }
    foreach ($s in @(@('studio', 9101), @('xenharm', 3199), @('tutor', 9097))) {
        $ok = Test-Tcp $s[1]
        $rows += [pscustomobject]@{ Name = $s[0]; Up = $ok; Text = if ($ok) { 'OK' } else { 'NOT RUNNING' } }
    }
    $rows
}

function Show-Status($rows) {
    Write-Host ("openxen session  {0:HH:mm:ss}" -f (Get-Date))
    foreach ($r in $rows) { Write-Host ("  {0,-10} {1}" -f $r.Name, $r.Text) -ForegroundColor $(if ($r.Up) { 'Green' } else { 'Red' }) }
}

# The piano is tested with a real note through loopMIDI (xentool's way to it), the drums with
# the chime of host/synth/sc_start.scd.
$script:MidiCheck = 'not checked yet'
function Invoke-Chimes {
    $heard = foreach ($n in $ScPrograms.Keys) {
        $p = $ScPrograms[$n]
        if (-not (Test-ScUp $n)) { continue }
        if ($n -eq 'piano') {
            $r = Test-PianoMidi
            $script:MidiCheck = "{0}  ({1:HH:mm:ss})" -f $r, (Get-Date)
            if ($r -ne 'OK') { continue }
        } else { Send-Osc $p.Command '/openxen/chime' @($p.Chime) }
        Start-Sleep -Milliseconds 900
        $n
    }
    Write-Host "Chimes: $(if ($heard) { $heard -join ', ' } else { 'none' })"
    Write-Host "MIDI to piano: $script:MidiCheck" -ForegroundColor $(if ($script:MidiCheck.StartsWith('OK')) { 'Green' } else { 'Red' })
}

if (-not $Watch) { Show-Status (Get-Status); Invoke-Chimes; exit 0 }

$deadline = (Get-Date).AddSeconds($WaitSec)
do {
    $rows = Get-Status
    Clear-Host; Show-Status $rows; Write-Host "`nStarting ... (chimes once everything is up)"
    if (-not ($rows | Where-Object { -not $_.Up })) { break }
    Start-Sleep -Seconds 3
} while ((Get-Date) -lt $deadline)
Invoke-Chimes
$chimes = "Chimed at {0:HH:mm:ss}" -f (Get-Date)
while ($true) {
    Start-Sleep -Seconds 5
    $rows = Get-Status
    Clear-Host; Show-Status $rows
    Write-Host ("  {0,-10} {1}" -f 'MIDI', $script:MidiCheck) -ForegroundColor $(if ($script:MidiCheck.StartsWith('OK')) { 'Green' } else { 'Red' })
    Write-Host "`n$chimes.  play.bat status checks and chimes again."
}
