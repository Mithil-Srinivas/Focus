# Shows live status for Focus backend, llama-server, and desktop widget.

$LogDir = Join-Path $PSScriptRoot "logs"

function Show-Service {
    param([string]$Label, [bool]$Ok, [string]$Detail)
    $tag = if ($Ok) { "[RUNNING]" } else { "[STOPPED]" }
    $color = if ($Ok) { "Green" } else { "Yellow" }
    Write-Host ("{0,-10} {1,-16} {2}" -f $tag, $Label, $Detail) -ForegroundColor $color
}

$backendHealth = $null
try {
    $backendHealth = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
} catch {}
Show-Service "Backend" ($null -ne $backendHealth) $(if ($backendHealth) { "http://127.0.0.1:8000/health OK" } else { "port 8000 not responding" })

$llamaListening = $null -ne (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue)
Show-Service "llama-server" $llamaListening $(if ($llamaListening) { "port 8080 listening" } else { "not running locally (remote server OK)" })

$desktopProc = Get-Process -Name "focus-desktop" -ErrorAction SilentlyContinue
Show-Service "Desktop App" ($null -ne $desktopProc) $(if ($desktopProc) { "PID $($desktopProc.Id -join ', ')" } else { "not running" })

$launcherLog = Join-Path $LogDir "launcher.log"
if (Test-Path $launcherLog) {
    Write-Host "`n--- Recent launcher.log ---" -ForegroundColor Cyan
    Get-Content $launcherLog -Tail 10
} else {
    Write-Host "`nNo launcher.log found yet (start-focus.ps1 has not run)." -ForegroundColor DarkGray
}

foreach ($errFile in @("backend.err.log", "llama-server.err.log")) {
    $path = Join-Path $LogDir $errFile
    if ((Test-Path $path) -and ((Get-Item $path).Length -gt 0)) {
        Write-Host "`n--- Recent $errFile ---" -ForegroundColor Red
        Get-Content $path -Tail 8
    }
}
