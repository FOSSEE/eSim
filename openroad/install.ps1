# ==============================================================================
# eSim + OpenROAD Windows Automated Installer
# FOSSEE, IIT Bombay
# ==============================================================================

[CmdletBinding()]
param(
    [string]$CustomEsimPath = ""
)

$ErrorActionPreference = "Stop"

Write-Host "====================================================" -ForegroundColor Cyan
Write-Host "   eSim + OpenROAD Windows Integration Installer   " -ForegroundColor Cyan
Write-Host "        FOSSEE, IIT Bombay                         " -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor Cyan

# 1. Detect eSim Installation Root
$Candidates = @(
    $CustomEsimPath,
    $env:ESIM_HOME,
    "C:\FOSSEE\eSim",
    "C:\eSim",
    "D:\FOSSEE\eSim",
    "$env:USERPROFILE\eSim",
    "$env:LOCALAPPDATA\Programs\eSim"
)

$EsimRoot = ""
foreach ($cand in $Candidates) {
    if (-not [string]::IsNullOrWhiteSpace($cand) -and (Test-Path $cand)) {
        if ((Test-Path (Join-Path $cand "src\maker")) -or (Test-Path (Join-Path $cand "src\frontEnd"))) {
            $EsimRoot = $cand
            break
        }
    }
}

if (-not $EsimRoot) {
    Write-Host "[WARN] eSim 2.6 installation not found in standard directories." -ForegroundColor Yellow
    $Choice = Read-Host "Would you like to open the official FOSSEE eSim 2.6 download page, or enter a custom path? (D = Download page / P = Enter path / Q = Quit) [P]"
    if ($Choice -match "^[Dd]$") {
        Start-Process "https://esim.fossee.in/downloads"
        Write-Host "[INFO] Please install eSim 2.6 and re-run this installer." -ForegroundColor Cyan
        exit 0
    }
    $UserInput = Read-Host "Enter your eSim installation directory (e.g. C:\FOSSEE\eSim)"
    if (-not [string]::IsNullOrWhiteSpace($UserInput) -and (Test-Path $UserInput)) {
        $EsimRoot = $UserInput
    } else {
        Write-Host "[ERROR] Valid eSim installation root required. Aborting." -ForegroundColor Red
        exit 1
    }
}

Write-Host "[INFO] Detected eSim installation root: $EsimRoot" -ForegroundColor Green

# 2. Workspace Directories
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PkgDir = Join-Path $ScriptDir "package"
if (-not (Test-Path $PkgDir)) { $PkgDir = $ScriptDir }

$WorkspacePath = Join-Path $EsimRoot "_openroad_workspace"
$DesignsDir = Join-Path $WorkspacePath "esim_projects\designs"
$GdsDir = Join-Path $WorkspacePath "results\gds"
$ReportsDir = Join-Path $WorkspacePath "results\reports"
$LogsDir = Join-Path $WorkspacePath "results\logs"

New-Item -ItemType Directory -Force -Path $DesignsDir | Out-Null
New-Item -ItemType Directory -Force -Path $GdsDir | Out-Null
New-Item -ItemType Directory -Force -Path $ReportsDir | Out-Null
New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

# 3. Write openroad_config.ini
$ConfigFile = Join-Path $EsimRoot "openroad_config.ini"
$ConfigContent = @"
# eSim-OpenROAD Integration Configuration
[openroad]
workspace_root = $WorkspacePath
container_name = esim_openroad_pipeline
image_name     = ghcr.io/fossee/esim-openroad-flow:v2.6
platform       = sky130hd
"@
Set-Content -Path $ConfigFile -Value $ConfigContent -Encoding UTF8
Write-Host "[SUCCESS] Generated configuration: $ConfigFile" -ForegroundColor Green

# 4. Deploy FrontEnd Modules
$FrontEndDir = Join-Path $EsimRoot "src\frontEnd"
$DialogsPy = Join-Path $EsimRoot "src\configuration\Dialogs.py"
$ThemePy = Join-Path $FrontEndDir "theme_utils.py"
if ((Test-Path (Join-Path $EsimRoot "src")) -and ((-not (Test-Path $DialogsPy)) -or (-not (Test-Path $ThemePy)))) {
    Write-Host "[ERROR] eSim installation at $EsimRoot is not eSim 2.6 (missing src\configuration\Dialogs.py or src\frontEnd\theme_utils.py). Aborting without changes." -ForegroundColor Red
    exit 1
}
if (Test-Path $FrontEndDir) {
    Write-Host "[INFO] Deploying GUI frontEnd modules..." -ForegroundColor Cyan
    foreach ($mod in @("Application.py", "DockArea.py")) {
        $srcFile = Join-Path $PkgDir $mod
        if (-not (Test-Path $srcFile)) { $srcFile = Join-Path $ScriptDir $mod }
        if (-not (Test-Path $srcFile)) { $srcFile = Join-Path (Split-Path -Parent $ScriptDir) "src\frontEnd\$mod" }
        if (Test-Path $srcFile) {
            $destFile = Join-Path $FrontEndDir $mod
            if (Test-Path $destFile) {
                Copy-Item $destFile "$destFile.bak" -Force
            }
            Copy-Item $srcFile $destFile -Force
            Write-Host "  -> Installed: src\frontEnd\$mod" -ForegroundColor Green
        }
    }
}

# 5. Deploy Toolbar Icon
$ImagesDir = Join-Path $EsimRoot "images"
$IconFile = Join-Path $PkgDir "OpenROAD.png"
if (-not (Test-Path $IconFile)) { $IconFile = Join-Path $ScriptDir "OpenROAD.png" }
if (-not (Test-Path $IconFile)) { $IconFile = Join-Path (Split-Path -Parent $ScriptDir) "images\OpenROAD.png" }
if (Test-Path $IconFile) {
    if (-not (Test-Path $ImagesDir)) { New-Item -ItemType Directory -Force -Path $ImagesDir | Out-Null }
    Copy-Item $IconFile (Join-Path $ImagesDir "OpenROAD.png") -Force
    if (Test-Path $FrontEndDir) {
        $FrontEndImages = Join-Path $FrontEndDir "images"
        if (-not (Test-Path $FrontEndImages)) { New-Item -ItemType Directory -Force -Path $FrontEndImages | Out-Null }
        Copy-Item $IconFile (Join-Path $FrontEndImages "OpenROAD.png") -Force
    }
    Write-Host "  -> Installed: images\OpenROAD.png" -ForegroundColor Green
}

# 6. Deploy Maker Backend Modules
$MakerDir = Join-Path $EsimRoot "src\maker"
if (Test-Path $MakerDir) {
    Write-Host "[INFO] Deploying backend maker modules..." -ForegroundColor Cyan
    Copy-Item $ConfigFile (Join-Path $MakerDir "openroad_config.ini") -Force
    foreach ($mod in @("openroad_bridge.py", "OpenROADViewerDialog.py", "NgVeri.py")) {
        $srcFile = Join-Path $PkgDir $mod
        if (-not (Test-Path $srcFile)) { $srcFile = Join-Path $ScriptDir $mod }
        if (-not (Test-Path $srcFile)) { $srcFile = Join-Path (Split-Path -Parent $ScriptDir) "src\maker\$mod" }
        if (Test-Path $srcFile) {
            $destFile = Join-Path $MakerDir $mod
            if (Test-Path $destFile) {
                Copy-Item $destFile "$destFile.bak" -Force
            }
            Copy-Item $srcFile $destFile -Force
            Write-Host "  -> Installed: src\maker\$mod" -ForegroundColor Green
        }
    }

    $NetlistConverterDir = Join-Path $PkgDir "netlist_converter"
    if (-not (Test-Path $NetlistConverterDir)) { $NetlistConverterDir = Join-Path $ScriptDir "netlist_converter" }
    if (-not (Test-Path $NetlistConverterDir)) { $NetlistConverterDir = Join-Path (Split-Path -Parent $ScriptDir) "src\maker\netlist_converter" }
    if (Test-Path $NetlistConverterDir) {
        Copy-Item $NetlistConverterDir $MakerDir -Recurse -Force
        Write-Host "  -> Installed: src\maker\netlist_converter" -ForegroundColor Green
    }
}

# 7. Check & Auto-Install Docker Engine + Pull Image
Write-Host "[INFO] Checking Docker Desktop installation..." -ForegroundColor Cyan
$HasDocker = [bool](Get-Command docker -ErrorAction SilentlyContinue)
if (-not $HasDocker) {
    Write-Host "[WARN] Docker Desktop is not installed." -ForegroundColor Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $InstallDocker = Read-Host "Install Docker Desktop automatically via winget? [Y/n]"
        if ($InstallDocker -eq "" -or $InstallDocker -match "^[Yy]$") {
            Write-Host "[INFO] Installing Docker Desktop via winget..." -ForegroundColor Cyan
            winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
            $HasDocker = [bool](Get-Command docker -ErrorAction SilentlyContinue)
        }
    } else {
        Write-Host "[WARN] winget not found. Please install Docker Desktop from https://www.docker.com/products/docker-desktop/" -ForegroundColor Yellow
    }
}

if ($HasDocker) {
    docker info 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $DockerExe = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
        if (Test-Path $DockerExe) {
            Write-Host "[INFO] Starting Docker Desktop..." -ForegroundColor Cyan
            Start-Process $DockerExe
            for ($i = 0; $i -lt 15; $i++) {
                Start-Sleep -Seconds 3
                docker info 2>&1 | Out-Null
                if ($LASTEXITCODE -eq 0) { break }
            }
        }
    }
    docker info 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[SUCCESS] Docker engine is running." -ForegroundColor Green
        Write-Host "[INFO] Pulling OpenROAD container image (ghcr.io/fossee/esim-openroad-flow:v2.6)..." -ForegroundColor Cyan
        $ImageTag = "ghcr.io/fossee/esim-openroad-flow:v2.6"
        docker pull $ImageTag 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0 -and (Test-Path (Join-Path $ScriptDir "Dockerfile"))) {
            Write-Host "[INFO] Official registry image not cached; building locally from openroad/Dockerfile..." -ForegroundColor Yellow
            docker build -t $ImageTag $ScriptDir
        }
        $CurMount = docker inspect esim_openroad_pipeline --format "{{range .Mounts}}{{if eq .Destination \`"/workspace\`"}}{{.Source}}{{end}}{{end}}" 2>$null
        if ($CurMount -and ($CurMount.Trim() -ne $WorkspacePath)) {
            Write-Host "[WARN] Recreating esim_openroad_pipeline container for workspace: $WorkspacePath" -ForegroundColor Yellow
            docker rm -f esim_openroad_pipeline 2>&1 | Out-Null
        }
        $ExistingCtn = docker ps -a --filter "name=^/esim_openroad_pipeline$" --format "{{.Names}}" 2>$null
        if (-not $ExistingCtn) {
            Write-Host "[INFO] Initializing esim_openroad_pipeline container..." -ForegroundColor Cyan
            docker run -d --name esim_openroad_pipeline --restart unless-stopped -v "${WorkspacePath}:/workspace" $ImageTag tail -f /dev/null | Out-Null
        } else {
            docker start esim_openroad_pipeline 2>&1 | Out-Null
        }
        Write-Host "[SUCCESS] OpenROAD container is ready!" -ForegroundColor Green
    } else {
        Write-Host "[WARN] Docker Desktop is not responding yet. Please start Docker Desktop, then run .\setup.ps1" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "====================================================" -ForegroundColor Green
Write-Host "   eSim + OpenROAD Setup Successful                 " -ForegroundColor Green
Write-Host "====================================================" -ForegroundColor Green
Write-Host "Configuration : $ConfigFile"
Write-Host "Workspace     : $WorkspacePath"
Write-Host "Container     : esim_openroad_pipeline"
Write-Host ""
Write-Host "To initialize or pull the OpenROAD container image, run:" -ForegroundColor Cyan
Write-Host "  .\setup.ps1" -ForegroundColor Yellow
Write-Host "Then launch eSim to access the OpenROAD toolbar button!" -ForegroundColor Green
Write-Host "====================================================" -ForegroundColor Green
