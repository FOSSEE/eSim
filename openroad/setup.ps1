# ==============================================================================
# Setup and Orchestration Script for eSim + OpenROAD Docker Environment (PowerShell)
# FOSSEE, IIT Bombay - Autumn Internship
# ==============================================================================

$ErrorActionPreference = "Stop"

function Write-Info { param($msg) Write-Host "[INFO] $msg" -ForegroundColor Cyan }
function Write-Success { param($msg) Write-Host "[SUCCESS] $msg" -ForegroundColor Green }
function Write-Warn { param($msg) Write-Host "[WARN] $msg" -ForegroundColor Yellow }
function Write-Err { param($msg) Write-Host "[ERROR] $msg" -ForegroundColor Red }

Write-Host "====================================================" -ForegroundColor Cyan
Write-Host "   eSim + OpenROAD RTL-to-GDSII Toolchain Setup     " -ForegroundColor Cyan
Write-Host "        FOSSEE, IIT Bombay - Autumn 2026           " -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor Cyan

# 1. Verify Docker CLI
Write-Info "Verifying Docker installation..."
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Err "Docker is not installed or not in PATH. Please install Docker Desktop."
    exit 1
}

# 2. Check Docker Daemon
Write-Info "Checking Docker daemon status..."
docker info 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Err "Docker daemon is not running. Please launch Docker Desktop."
    exit 1
}
Write-Success "Docker daemon is active and running."

# 3. Determine Compose Command
$ComposeCmd = @("docker", "compose")
$testCompose = docker compose version 2>&1
if ($LASTEXITCODE -ne 0) {
    if (Get-Command docker-compose -ErrorAction SilentlyContinue) {
        $ComposeCmd = @("docker-compose")
    } else {
        Write-Err "Neither 'docker compose' (v2) nor 'docker-compose' (v1) was found."
        exit 1
    }
}
Write-Success "Using Compose: $($ComposeCmd -join ' ')"

# 4. Create Workspace Directories
Write-Info "Initializing workspace directories..."
$dirs = @(
    "esim_projects/designs",
    "results/gds",
    "results/reports",
    "results/logs"
)
foreach ($d in $dirs) {
    if (-not (Test-Path $d)) {
        New-Item -ItemType Directory -Path $d -Force | Out-Null
    }
}

# 5. Build and Start Container
Write-Info "Building the eSim-OpenROAD Docker image (this may take a few minutes on first run)..."
& $ComposeCmd build --pull
if ($LASTEXITCODE -ne 0) {
    Write-Err "Docker build failed."
    exit 1
}

Write-Info "Starting container in detached mode..."
& $ComposeCmd up -d
if ($LASTEXITCODE -ne 0) {
    Write-Err "Docker container start failed."
    exit 1
}

# 6. Verification
Write-Info "Verifying container environment..."
& $ComposeCmd exec esim-openroad bash -c "echo '=== Container Environment Verification ===' && python3 --version && which klayout && echo 'Toolchain paths verified.'"

Write-Success "eSim-OpenROAD containerized pipeline is ready!"
Write-Host ""
Write-Host "====================================================" -ForegroundColor Green
Write-Host "Quickstart Guide:" -ForegroundColor Green
Write-Host " 1. Place your eSim Verilog/RTL netlists inside: ./esim_projects/" -ForegroundColor Yellow
Write-Host " 2. Open an interactive shell inside the toolchain:"
Write-Host "    $($ComposeCmd -join ' ') exec esim-openroad bash" -ForegroundColor Cyan
Write-Host " 3. Run an OpenROAD flow target:"
Write-Host "    $($ComposeCmd -join ' ') exec esim-openroad make -C /OpenROAD-flow-scripts/flow DESIGN_CONFIG=designs/esim/sky130hd/<your_design>/config.mk" -ForegroundColor Cyan
Write-Host " 4. View generated GDSII/reports in: ./results/" -ForegroundColor Yellow
Write-Host "====================================================" -ForegroundColor Green
