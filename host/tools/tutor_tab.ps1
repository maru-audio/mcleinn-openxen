<#
Start the tutor MCP server in the current console with the token from the user environment variable.
Used by play.ps1 for the "tutor" tab: a tab is started by Windows Terminal, not by the shell that ran play.ps1,
so it does not inherit a token that was set only there; and the token must never stand in a command line.
All arguments are passed on to `python -m tutor`.
#>
if (-not $env:OPENXEN_TUTOR_TOKEN) {
    $env:OPENXEN_TUTOR_TOKEN = [Environment]::GetEnvironmentVariable('OPENXEN_TUTOR_TOKEN', 'User')
}
Set-Location (Join-Path (Split-Path -Parent $PSScriptRoot) '.')
python -m tutor @args
