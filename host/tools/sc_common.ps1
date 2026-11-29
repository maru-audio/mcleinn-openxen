<#
Shared by sc_run.ps1 and play_status.ps1 (dot-sourced): the SuperCollider programs of a playing
session, and small OSC checks.
  Server  the program's sound server (scsynth), answers /status
  Command the port its sclang listens on: xentool's tuning port for the piano, the OSC command
          port for the drums; the chime (/openxen/chime, host/synth/sc_start.scd) goes there too
#>
$ScDir = 'C:\Program Files\SuperCollider-3.12.1'
$ScRepo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ScPrograms = [ordered]@{
    piano     = @{ Patch = 'C:\Dev-Free\xentool\supercollider\midi_piano_xentool.scd'; Server = 57110; Command = 57120; Chime = 523.25 }
    mridangam = @{ Patch = (Join-Path $ScRepo 'host\synth\mridangam.scd'); Server = 57140; Command = 57141; Chime = 659.26 }
    tabla     = @{ Patch = (Join-Path $ScRepo 'host\synth\tabla.scd'); Server = 57142; Command = 57143; Chime = 783.99 }
    tanpura   = @{ Patch = (Join-Path $ScRepo 'host\synth\tanpura.scd'); Server = 57144; Command = 57145; Chime = 1046.5 }
}

function ConvertTo-OscBytes([string]$Address, [float[]]$Floats = @()) {
    $pad = { param([byte[]]$b) $n = 4 - ($b.Length % 4); $b + (New-Object byte[] $n) }
    $bytes = & $pad ([Text.Encoding]::ASCII.GetBytes($Address))
    $bytes += & $pad ([Text.Encoding]::ASCII.GetBytes(',' + ('f' * $Floats.Count)))
    foreach ($f in $Floats) { $fb = [BitConverter]::GetBytes($f); [Array]::Reverse($fb); $bytes += $fb }
    [byte[]]$bytes
}

function Send-Osc([int]$Port, [string]$Address, [float[]]$Floats = @()) {
    $u = New-Object Net.Sockets.UdpClient
    try { $m = ConvertTo-OscBytes $Address $Floats; [void]$u.Send($m, $m.Length, '127.0.0.1', $Port) } finally { $u.Close() }
}

# $true when a sound server answers /status on this port
function Test-ScServer([int]$Port) {
    $u = New-Object Net.Sockets.UdpClient
    try {
        $u.Client.ReceiveTimeout = 700
        $m = ConvertTo-OscBytes '/status'
        [void]$u.Send($m, $m.Length, '127.0.0.1', $Port)
        $ep = New-Object Net.IPEndPoint([Net.IPAddress]::Any, 0)
        $r = $u.Receive([ref]$ep)
        [Text.Encoding]::ASCII.GetString($r, 0, [Math]::Min(13, $r.Length)) -eq '/status.reply'
    } catch { $false } finally { $u.Close() }
}

# the sclang that owns the command port (its process id), or $null
function Get-ScCommandOwner([int]$Port) {
    Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue |
        Where-Object { (Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).Name -eq 'sclang' } |
        Select-Object -First 1 -ExpandProperty OwningProcess
}

# number of synths running on a sound server, or -1
function Get-ScSynthCount([int]$Port) {
    $u = New-Object Net.Sockets.UdpClient
    try {
        $u.Client.ReceiveTimeout = 700
        $m = ConvertTo-OscBytes '/status'
        [void]$u.Send($m, $m.Length, '127.0.0.1', $Port)
        $ep = New-Object Net.IPEndPoint([Net.IPAddress]::Any, 0)
        $r = $u.Receive([ref]$ep)
        $t = [Array]::IndexOf($r, [byte][char]','); $n = 0; while ($r[$t + $n] -ne 0) { $n++ }
        $off = $t + ([Math]::Floor($n / 4) + 1) * 4 + 8    # third argument: synths
        $b = $r[$off..($off + 3)]; [Array]::Reverse($b); [BitConverter]::ToInt32([byte[]]$b, 0)
    } catch { -1 } finally { $u.Close() }
}

Add-Type -Namespace OpenXen -Name WinMM -MemberDefinition @'
[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
public struct MIDIOUTCAPS { public ushort wMid, wPid; public uint vDriverVersion;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string szPname;
    public ushort wTechnology, wVoices, wNotes, wChannelMask; public uint dwSupport; }
[DllImport("winmm.dll")] public static extern int midiOutGetNumDevs();
[DllImport("winmm.dll", CharSet = CharSet.Unicode)] public static extern int midiOutGetDevCapsW(IntPtr id, ref MIDIOUTCAPS caps, int size);
[DllImport("winmm.dll")] public static extern int midiOutOpen(out IntPtr h, int id, IntPtr cb, IntPtr inst, int flags);
[DllImport("winmm.dll")] public static extern int midiOutShortMsg(IntPtr h, int msg);
[DllImport("winmm.dll")] public static extern int midiOutClose(IntPtr h);
'@ -ErrorAction SilentlyContinue

# Plays one note into "loopMIDI Port", the way xentool reaches the piano, and checks that the
# piano starts a synth for it. Returns 'OK' or what is wrong.
function Test-PianoMidi([string]$PortName = 'loopMIDI Port') {
    $dev = -1
    for ($i = 0; $i -lt [OpenXen.WinMM]::midiOutGetNumDevs(); $i++) {
        $c = New-Object OpenXen.WinMM+MIDIOUTCAPS
        [void][OpenXen.WinMM]::midiOutGetDevCapsW([IntPtr]$i, [ref]$c, [Runtime.InteropServices.Marshal]::SizeOf($c))
        if ($c.szPname.StartsWith($PortName)) { $dev = $i }
    }
    if ($dev -lt 0) { return "no MIDI port '$PortName' (is loopMIDI running?)" }
    $h = [IntPtr]::Zero
    if ([OpenXen.WinMM]::midiOutOpen([ref]$h, $dev, [IntPtr]::Zero, [IntPtr]::Zero, 0)) { return "cannot open '$PortName'" }
    try {
        $before = Get-ScSynthCount $ScPrograms.piano.Server
        if ($before -lt 0) { return 'piano sound server does not answer' }
        $note = 0x90 -bor (3) -bor (40 -shl 8)        # channel 4, note 40: middle of the keyboard
        [void][OpenXen.WinMM]::midiOutShortMsg($h, $note -bor (80 -shl 16))
        Start-Sleep -Milliseconds 300
        $during = Get-ScSynthCount $ScPrograms.piano.Server
        Start-Sleep -Milliseconds 500
        [void][OpenXen.WinMM]::midiOutShortMsg($h, $note)   # velocity 0 = note off
        if ($during -gt $before) { 'OK' } else { "piano gets no MIDI from '$PortName' (restart loopMIDI, then play.bat)" }
    } finally { [void][OpenXen.WinMM]::midiOutClose($h) }
}

function Get-ScDevice([string]$Name) {
    $f = Join-Path $ScRepo "build\run\sc-$Name.txt"
    if (Test-Path $f) { (Get-Content $f -Raw).Trim() } else { '?' }
}
