<#
Runs one SuperCollider program of the playing session (piano, mridangam, tabla, tanpura) in this
console and makes sure it really comes up: its sound server must answer and its sclang must own
its command port. Otherwise sclang and its server are stopped and started again, a few times.
Right after a Windows restart a socket can be refused for a moment ("bind: An attempt was made
to access a socket in a way forbidden"), and then the program used to stay silent.
  sc_run.ps1 tabla              as a tab of play.bat
  sc_run.ps1 tabla individual   restarted on its own: also chimes once it is up
The patch runs through host/synth/sc_start.scd, which picks the output device.
#>
param(
    [Parameter(Mandatory = $true, Position = 0)][ValidateSet('piano', 'mridangam', 'tabla', 'tanpura')][string]$Name,
    [Parameter(Position = 1)][string]$Mode = '',
    [int]$Tries = 5,
    [int]$TimeoutSec = 45
)
. (Join-Path $PSScriptRoot 'sc_common.ps1')
$p = $ScPrograms[$Name]
$start = Join-Path $ScRepo 'host\synth\sc_start.scd'

function Stop-Program([int]$ProcessId) {
    if ($ProcessId) { & taskkill.exe /F /T /PID $ProcessId 2>&1 | Out-Null }
    # a sound server whose sclang is gone: by its port, or by its command line while still starting
    Get-CimInstance Win32_Process -Filter "Name='scsynth.exe'" | Where-Object {
        $_.CommandLine -match "-u\s+$($p.Server)\b" } | ForEach-Object { & taskkill.exe /F /PID $_.ProcessId 2>&1 | Out-Null }
}

if ((Test-ScServer $p.Server) -and (Get-ScCommandOwner $p.Command)) {
    Write-Host "$Name is already running (another session?): not starting a second one." -ForegroundColor Yellow
    exit 0
}

for ($try = 1; $try -le $Tries; $try++) {
    if ($try -gt 1) { Write-Host "`n*** $Name did not come up: starting it again ($try of $Tries) ...`n" -ForegroundColor Yellow }
    Stop-Program 0
    $proc = Start-Process -FilePath (Join-Path $ScDir 'sclang.exe') -ArgumentList "`"$start`" `"$($p.Patch)`" $Name" `
        -WorkingDirectory $ScDir -NoNewWindow -PassThru
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $up = $false
    while ((Get-Date) -lt $deadline -and -not $proc.HasExited) {
        Start-Sleep -Seconds 1
        if ((Test-ScServer $p.Server) -and ((Get-ScCommandOwner $p.Command) -eq $proc.Id)) { $up = $true; break }
    }
    if ($up) {
        Write-Host "`n=== $Name is up: sound server on $($p.Server), commands on $($p.Command), output $(Get-ScDevice $Name)`n" -ForegroundColor Green
        if ($Mode -eq 'individual') { Start-Sleep -Milliseconds 500; Send-Osc $p.Command '/openxen/chime' @($p.Chime) }
        $proc.WaitForExit()
        Write-Host "`n$Name has stopped." -ForegroundColor Yellow
        exit 0
    }
    Stop-Program $proc.Id
    Start-Sleep -Seconds 3
}
Write-Host "`n*** $Name could not be started after $Tries tries. Its error is above.`n" -ForegroundColor Red
exit 1
