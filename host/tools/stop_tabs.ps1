<#
Closes the tabs (or windows) of earlier playing sessions, with everything still running in them.
  stop_tabs.ps1          every tab of play_tab.bat
  stop_tabs.ps1 tabla    only the tab of that service
Windows Terminal keeps a tab open ("You can now close this terminal ...") when its program ends
with an error code, and taskkill always ends with one. So the tab's cmd is ended with exit code 0,
then the programs that ran in it are stopped.
#>
param([string]$Service = '')
$ErrorActionPreference = 'Continue'    # a process already gone is fine (also when called from a 'Stop' script)
Add-Type -Namespace OpenXen -Name Proc -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern IntPtr OpenProcess(int access, bool inherit, int pid);
[DllImport("kernel32.dll")] public static extern bool TerminateProcess(IntPtr h, uint code);
[DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr h);
'@ -ErrorAction SilentlyContinue

$all = @(Get-CimInstance Win32_Process)
$pattern = if ($Service) { "play_tab\.bat`"?\s+$Service\b" } else { 'play_tab\.bat' }
foreach ($tab in @($all | Where-Object { $_.Name -eq 'cmd.exe' -and $_.CommandLine -match $pattern })) {
    # everything started from this tab, collected before the tab ends
    $inside = @(); $level = @($tab)
    while ($level) {
        $level = @(foreach ($p in $level) {
            $all | Where-Object { $_.ParentProcessId -eq $p.ProcessId -and $_.CreationDate -ge $p.CreationDate }
        })
        $inside += $level
    }
    $h = [OpenXen.Proc]::OpenProcess(1, $false, [int]$tab.ProcessId)    # PROCESS_TERMINATE
    if ($h -ne [IntPtr]::Zero) { [void][OpenXen.Proc]::TerminateProcess($h, 0); [void][OpenXen.Proc]::CloseHandle($h) }
    foreach ($p in $inside) { & taskkill.exe /F /PID $p.ProcessId 2>&1 | Out-Null }
}
