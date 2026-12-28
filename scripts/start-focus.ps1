# Starts Focus backend, optional local llama-server, and the desktop widget silently (no cmd windows).
# Logs are written to scripts\logs\.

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

function Test-PortListening {
    param([int]$Port)
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return $null -ne $conn
}

# 1. Start local llama-server (if installed locally and port is free).
if (-not $SkipLlama) {
    $llamaExe = Get-Command "llama-server" -ErrorAction SilentlyContinue
    if ($llamaExe -and -not (Test-PortListening -Port $LlamaPort)) {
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
        Start-Process -FilePath $llamaExe.Source `
            -ArgumentList $llamaArgs `
            -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $LogDir "llama-server.log") `
            -RedirectStandardError (Join-Path $LogDir "llama-server.err.log")
    }
}

# 2. Start Focus FastAPI backend (hidden, LAN-accessible on 0.0.0.0).
$BackendDir = Join-Path $RepoRoot "backend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
if ((Test-Path $PythonExe) -and -not (Test-PortListening -Port $BackendPort)) {
    Start-Process -FilePath $PythonExe `
        -WorkingDirectory $BackendDir `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "$BackendPort") `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $LogDir "backend.log") `
        -RedirectStandardError (Join-Path $LogDir "backend.err.log")
}

# 3. Start standalone Windows desktop widget (wait briefly for backend socket).
if (-not $SkipDesktop) {
    $DesktopExe = Join-Path $RepoRoot "desktop\src-tauri\target\release\focus-desktop.exe"
    $running = Get-Process -Name "focus-desktop" -ErrorAction SilentlyContinue
    if ((Test-Path $DesktopExe) -and -not $running) {
        Start-Sleep -Seconds 2
        Start-Process -FilePath $DesktopExe -WorkingDirectory (Split-Path -Parent $DesktopExe)
    }
}
