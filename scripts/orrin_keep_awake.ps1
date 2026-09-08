# orrin_keep_awake.ps1 - hold the Windows host awake for this process's lifetime.
#
# The WSL counterpart to macOS `caffeinate -dimsu`. A staging life runs unattended
# for hours-to-days, and WSL2 has no way to assert against the Windows power
# manager from inside Linux: a Linux-side systemd-inhibit holds nothing, because
# WSL2 is itself suspended when the *host* sleeps. run_orrin.sh launches this via
# powershell.exe interop and kills it in cleanup(), so the assertion is bound to
# the wrapper's lifetime exactly as caffeinate is on macOS.
#
# ASCII-only on purpose: Windows PowerShell 5.1 decodes .ps1 as the system ANSI
# codepage unless the file carries a UTF-8 BOM, so any non-ASCII byte here would
# corrupt a string literal at parse time.

$ErrorActionPreference = 'Stop'

$sig = @'
[DllImport("kernel32.dll", SetLastError = true)]
public static extern uint SetThreadExecutionState(uint esFlags);
'@
$api = Add-Type -MemberDefinition $sig -Name PowerApi -Namespace Orrin -PassThru

# ES_CONTINUOUS makes the assertion persist until this thread clears it or dies,
# rather than resetting the idle timer once. SYSTEM_REQUIRED blocks system sleep
# (caffeinate -s) and DISPLAY_REQUIRED blocks display sleep (caffeinate -d).
# There is no host-side analogue of -m/-u; system sleep is the one that would
# actually freeze the cognitive loop mid-cycle, and it is covered.
$ES_CONTINUOUS       = [uint32]2147483648  # 0x80000000
$ES_SYSTEM_REQUIRED  = [uint32]1           # 0x00000001
$ES_DISPLAY_REQUIRED = [uint32]2           # 0x00000002
$flags = [uint32]($ES_CONTINUOUS -bor $ES_SYSTEM_REQUIRED -bor $ES_DISPLAY_REQUIRED)

if ($api::SetThreadExecutionState($flags) -eq 0) {
    Write-Error 'SetThreadExecutionState failed - host sleep is NOT inhibited.'
    exit 1
}
Write-Output "[keep-awake] engaged (pid $PID) - system+display sleep inhibited"

try {
    while ($true) { Start-Sleep -Seconds 60 }
} finally {
    # Drop back to ES_CONTINUOUS alone, clearing the sleep assertions. A kill
    # does this implicitly (the flags die with the thread); this is the clean path.
    [void]$api::SetThreadExecutionState($ES_CONTINUOUS)
}
