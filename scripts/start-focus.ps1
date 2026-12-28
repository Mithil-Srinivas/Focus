# Starts Focus backend, optional local llama-server, and the desktop widget silently (no cmd windows).
# Logs are written to scripts\logs\ (including launcher.log for startup diagnostics).

param(
    [switch]$SkipLlama,
    [switch]$SkipDesktop,
    [int]$LlamaThreads = 4,
    [int]$LlamaPort = 8080,
    [int]$BackendPort = 8000,
    [string]$LlamaModel = "LiquidAI/LFM3-1.7B-GGUF:Q4_K_M"
)

$ErrorActionPreference = "SilentlyContinue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $PSScriptRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LauncherLog = Join-Path $LogDir "launcher.log"

function Write-LaunchLog {
    param([string]$Message)
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $LauncherLog -Value "[$stamp] $Message"
}

function Test-PortListening {
    param([int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return $null -ne $conn
}

Write-LaunchLog "=== Focus launcher started ==="

# 1. Start local llama-server (if installed locally and port is free).
if ($SkipLlama) {
    Write-LaunchLog "llama-server: skipped (-SkipLlama)"
} else {
    $llamaExe = Get-Command "llama-server" -ErrorAction SilentlyContinue
    if (-not $llamaExe) {
        Write-LaunchLog "llama-server: not found on PATH (assuming remote server)"
    } elseif (Test-PortListening -Port $LlamaPort) {
        Write-LaunchLog "llama-server: port $LlamaPort already listening"
    } else {
        $llamaArgs = @(
            "-hf", $LlamaModel,
            "--host", "0.0.0.0",
            "--port", "$LlamaPort",
            "-c", "2048",
            "-np", "1",
            "-t", "$LlamaThreads",
            "-ngl", "0",
            "--reasoning-budget", "0",
            "--no-reasoning-preserve",
            "--jinja"
        )
        $proc = Start-Process -FilePath $llamaExe.Source `
            -ArgumentList $llamaArgs `
            -WindowStyle Hidden `
            -PassThru `
            -RedirectStandardOutput (Join-Path $LogDir "llama-server.log") `
            -RedirectStandardError (Join-Path $LogDir "llama-server.err.log")
        Write-LaunchLog "llama-server: started PID $($proc.Id)"
    }
}

# 2. Start Focus FastAPI backend (hidden, LAN-accessible on 0.0.0.0).
$BackendDir = Join-Path $RepoRoot "backend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-LaunchLog "backend: python venv not found at $PythonExe"
} elseif (Test-PortListening -Port $BackendPort) {
    Write-LaunchLog "backend: port $BackendPort already listening"
} else {
    $proc = Start-Process -FilePath $PythonExe `
        -WorkingDirectory $BackendDir `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "$BackendPort") `
        -WindowStyle Hidden `
        -PassThru `
        -RedirectStandardOutput (Join-Path $LogDir "backend.log") `
        -RedirectStandardError (Join-Path $LogDir "backend.err.log")
    Write-LaunchLog "backend: started PID $($proc.Id)"
}

# 3. Start standalone Windows desktop widget (wait briefly for backend socket).
if ($SkipDesktop) {
    Write-LaunchLog "desktop: skipped (-SkipDesktop)"
} else {
    $DesktopExe = Join-Path $RepoRoot "desktop\src-tauri\target\release\focus-desktop.exe"
    $running = Get-Process -Name "focus-desktop" -ErrorAction SilentlyContinue
    if (-not (Test-Path $DesktopExe)) {
        Write-LaunchLog "desktop: exe not found at $DesktopExe"
    } elseif ($running) {
        Write-LaunchLog "desktop: already running (PID $($running.Id -join ','))"
    } else {
        Start-Sleep -Seconds 2
        $proc = Start-Process -FilePath $DesktopExe -WorkingDirectory (Split-Path -Parent $DesktopExe) -PassThru
        Write-LaunchLog "desktop: started PID $($proc.Id)"
    }
}
