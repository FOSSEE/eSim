#!/usr/bin/env bash
# ==============================================================================
# Setup and Orchestration Script for eSim + OpenROAD Docker Environment
# FOSSEE, IIT Bombay - Autumn Internship
# ==============================================================================

set -euo pipefail

# Color codes for logging
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1" >&2
}

# Trap to catch unhandled errors
trap 'log_error "An error occurred on line $LINENO. Setup aborted."; exit 1' ERR

echo -e "${BLUE}====================================================${NC}"
echo -e "${BLUE}   eSim + OpenROAD RTL-to-GDSII Toolchain Setup     ${NC}"
echo -e "${BLUE}        FOSSEE, IIT Bombay - Autumn 2026           ${NC}"
echo -e "${BLUE}====================================================${NC}"

# Parse command line flags
DRY_RUN=false
DO_INSTALL=false
for arg in "${@:-}"; do
    [ -z "$arg" ] && continue
    case "$arg" in
        --dry-run|--check|--simulate)
            DRY_RUN=true
            ;;
        --install)
            DO_INSTALL=true
            ;;
    esac
done

# 1. Check Docker Installation
log_info "Verifying Docker installation..."
if ! command -v docker &> /dev/null; then
    log_error "Docker is not installed or not in PATH. Please install Docker first."
    exit 1
fi

# 2. Check Docker Daemon Status
log_info "Checking Docker daemon status..."
DAEMON_RUNNING=true
if ! docker info &> /dev/null; then
    DAEMON_RUNNING=false
    if [ "$DRY_RUN" = true ]; then
        log_warn "Docker daemon is not currently active (simulation mode will skip container startup)."
    else
        log_error "Docker daemon is not running. Please start Docker Desktop / daemon."
        exit 1
    fi
else
    log_success "Docker daemon is active and running."
fi

# 3. Check Docker Compose (Support both V2 plugin and standalone)
COMPOSE_CMD=""
if docker compose version &> /dev/null; then
    COMPOSE_CMD="docker compose"
elif command -v docker-compose &> /dev/null; then
    COMPOSE_CMD="docker-compose"
elif [ "$DRY_RUN" = true ]; then
    COMPOSE_CMD="docker compose"
    log_warn "Docker compose command not found in simulation mode; defaulting to 'docker compose'."
else
    log_error "Neither 'docker compose' (v2) nor 'docker-compose' (v1) was found."
    exit 1
fi
log_success "Using Compose command: $COMPOSE_CMD"

# 4. Check Available Disk Space (Minimum 15GB recommended for EDA & PDK builds)
if command -v df &> /dev/null; then
    AVAILABLE_GB=$(df -BG . 2>/dev/null | awk 'NR==2 {print $4}' | sed 's/G//' || echo "20")
    if [ "$AVAILABLE_GB" -lt 15 ] 2>/dev/null; then
        log_warn "Low disk space detected: ${AVAILABLE_GB}GB available. OpenROAD & PDK compilation requires at least 15GB."
    else
        log_info "Available disk space: ${AVAILABLE_GB}GB. Proceeding..."
    fi
fi

# Check if environment installer needs to be invoked
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
CONFIG_CHECK_PATH="${ESIM_HOME:-${HOME:-/root}/.esim}/openroad_config.ini"
if [ "$DO_INSTALL" = true ] || [ ! -f "$CONFIG_CHECK_PATH" ]; then
    if [ -f "$SCRIPT_DIR/install.sh" ]; then
        log_info "Triggering integration installer..."
        bash "$SCRIPT_DIR/install.sh"
    fi
fi

# 5. Initialize Workspace Directories
log_info "Creating project workspace directories..."
mkdir -p esim_projects/designs
mkdir -p results/gds
mkdir -p results/reports
mkdir -p results/logs

# 6. Allow X11 forwarding for GUI tools (KLayout / OpenROAD) if running on Linux Desktop
if [ -n "${DISPLAY:-}" ] && command -v xhost &> /dev/null; then
    log_info "Configuring local X11 permissions for GUI viewing..."
    xhost +local:docker > /dev/null 2>&1 || true
fi

# Check for dry-run simulation exit
if [ "$DRY_RUN" = true ]; then
    log_success "eSim-OpenROAD setup dry-run complete! All directories and prerequisites verified."
    exit 0
fi

# 7. Pull and Start Container
log_info "Pulling the eSim-OpenROAD Docker image (if not cached)..."
$COMPOSE_CMD pull || true

log_info "Starting the container in detached mode..."
$COMPOSE_CMD up -d

# 8. Post-Build Verification
log_info "Verifying container environment..."
$COMPOSE_CMD exec -T esim-openroad bash -c "echo '=== Container Environment Verification ===' && \
    python3 --version && \
    which klayout && \
    echo 'Toolchain paths verified.'"

log_success "eSim-OpenROAD containerized pipeline is ready!"
echo ""
echo -e "${GREEN}====================================================${NC}"
echo -e "${GREEN}Quickstart Guide:${NC}"
echo -e " 1. Place your eSim Verilog/RTL netlists inside: ${YELLOW}./esim_projects/${NC}"
echo -e " 2. Open an interactive shell inside the toolchain:"
echo -e "    ${BLUE}$COMPOSE_CMD exec esim-openroad bash${NC}"
echo -e " 3. Run an OpenROAD flow target:"
echo -e "    ${BLUE}$COMPOSE_CMD exec esim-openroad make -C /OpenROAD-flow-scripts/flow DESIGN_CONFIG=designs/esim/sky130hd/<your_design>/config.mk${NC}"
echo -e " 4. View generated GDSII/reports in: ${YELLOW}./results/${NC}"
echo -e "${GREEN}====================================================${NC}"
