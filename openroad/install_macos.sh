#!/usr/bin/env bash
# ==============================================================================
# eSim + OpenROAD macOS Installation & Integration Script
# FOSSEE, IIT Bombay
# ==============================================================================

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'

log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1" >&2; }

echo -e "${BLUE}====================================================${NC}"
echo -e "${BLUE}   eSim + OpenROAD macOS Integration Installer     ${NC}"
echo -e "${BLUE}        FOSSEE, IIT Bombay                         ${NC}"
echo -e "${BLUE}====================================================${NC}"

# 1. Check Docker for Mac
log_info "Verifying Docker Desktop on macOS..."
if ! command -v docker &>/dev/null; then
    if command -v brew &>/dev/null && [ -t 0 ]; then
        read -r -p "Docker not found. Install Docker Desktop via Homebrew? [Y/n]: " INSTALL_DOCKER
        if [[ -z "$INSTALL_DOCKER" || "$INSTALL_DOCKER" =~ ^[Yy]$ ]]; then
            brew install --cask docker || true
        fi
    else
        log_warn "Docker is not found in PATH. Please install Docker Desktop for Mac from https://www.docker.com/products/docker-desktop/"
    fi
fi

# 2. Discover eSim on macOS
ESIM_FOUND=""
if [ -n "${ESIM_HOME:-}" ] && [ -d "$ESIM_HOME" ]; then
    ESIM_FOUND="$ESIM_HOME"
fi

if [ -z "$ESIM_FOUND" ]; then
    MACOS_CANDIDATES=(
        "/Applications/eSim.app/Contents/Resources"
        "/Applications/eSim.app"
        "$HOME/Applications/eSim.app"
        "$HOME/Library/Application Support/eSim"
        "$HOME/eSim"
        "$HOME/.esim"
        "/usr/local/share/eSim"
    )
    for c in "${MACOS_CANDIDATES[@]}"; do
        if [ -d "$c/src/maker" ] || [ -d "$c/src/frontEnd" ] || [ -d "$c" ]; then
            ESIM_FOUND="$c"
            break
        fi
    done
fi

if [ -z "$ESIM_FOUND" ]; then
    ESIM_FOUND="$HOME/.esim"
    log_warn "eSim installation not found in /Applications. Initializing user directory: $ESIM_FOUND"
    mkdir -p "$ESIM_FOUND"
fi

export ESIM_HOME="$ESIM_FOUND"
if [ -d "$ESIM_HOME/src" ] && { [ ! -f "$ESIM_HOME/src/configuration/Dialogs.py" ] || [ ! -f "$ESIM_HOME/src/frontEnd/theme_utils.py" ]; }; then
    log_error "eSim installation at $ESIM_HOME does not appear to be eSim 2.6 (missing configuration/Dialogs.py or frontEnd/theme_utils.py). Aborting."
    exit 1
fi
log_success "eSim root configured: $ESIM_HOME"

# 3. Workspace directories
WORKSPACE_PATH="$ESIM_HOME/_openroad_workspace"
mkdir -p "$WORKSPACE_PATH/esim_projects/designs"
mkdir -p "$WORKSPACE_PATH/results/gds"
mkdir -p "$WORKSPACE_PATH/results/reports"
mkdir -p "$WORKSPACE_PATH/results/logs"

# 4. Generate openroad_config.ini
CONFIG_FILE="$ESIM_HOME/openroad_config.ini"
cat <<EOF > "$CONFIG_FILE"
# eSim-OpenROAD Integration Configuration
[openroad]
workspace_root = $WORKSPACE_PATH
container_name = esim_openroad_pipeline
image_name     = ghcr.io/fossee/esim-openroad-flow:v2.6
platform       = sky130hd
EOF
chmod 644 "$CONFIG_FILE"
log_success "Wrote configuration to: $CONFIG_FILE"

# 5. Deploy Modules
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_DIR="$SCRIPT_DIR/package"
[ ! -d "$PKG_DIR" ] && PKG_DIR="$SCRIPT_DIR"

MAKER_DIR="$ESIM_HOME/src/maker"
FRONTEND_DIR="$ESIM_HOME/src/frontEnd"
IMAGES_DIR="$ESIM_HOME/images"

if [ -d "$MAKER_DIR" ]; then
    cp -p "$CONFIG_FILE" "$MAKER_DIR/openroad_config.ini"
    for mod in "openroad_bridge.py" "OpenROADViewerDialog.py" "NgVeri.py"; do
        SRC_MOD=""
        if [ -f "$PKG_DIR/$mod" ]; then
            SRC_MOD="$PKG_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/../src/maker/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/../src/maker/$mod"
        fi
        [ -n "$SRC_MOD" ] && cp -p "$SRC_MOD" "$MAKER_DIR/$mod"
    done
    if [ -d "$PKG_DIR/netlist_converter" ]; then
        cp -rp "$PKG_DIR/netlist_converter" "$MAKER_DIR/"
    elif [ -d "$SCRIPT_DIR/../src/maker/netlist_converter" ]; then
        cp -rp "$SCRIPT_DIR/../src/maker/netlist_converter" "$MAKER_DIR/"
    fi
    log_success "Installed backend maker modules."
fi

if [ -d "$FRONTEND_DIR" ]; then
    for mod in "Application.py" "DockArea.py"; do
        SRC_MOD=""
        if [ -f "$PKG_DIR/$mod" ]; then
            SRC_MOD="$PKG_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/../src/frontEnd/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/../src/frontEnd/$mod"
        fi
        [ -n "$SRC_MOD" ] && cp -p "$SRC_MOD" "$FRONTEND_DIR/$mod"
    done
    log_success "Installed frontEnd GUI modules."
fi

ICON_SRC=""
if [ -f "$PKG_DIR/OpenROAD.png" ]; then
    ICON_SRC="$PKG_DIR/OpenROAD.png"
elif [ -f "$SCRIPT_DIR/../images/OpenROAD.png" ]; then
    ICON_SRC="$SCRIPT_DIR/../images/OpenROAD.png"
fi
if [ -n "$ICON_SRC" ]; then
    mkdir -p "$IMAGES_DIR"
    cp -p "$ICON_SRC" "$IMAGES_DIR/OpenROAD.png"
    if [ -d "$FRONTEND_DIR" ]; then
        mkdir -p "$FRONTEND_DIR/images"
        cp -p "$ICON_SRC" "$FRONTEND_DIR/images/OpenROAD.png"
    fi
    log_success "Installed OpenROAD toolbar icon."
fi

# 6. Pull OpenROAD Docker Image & Initialize Container
if command -v docker &>/dev/null && docker info &>/dev/null; then
    IMAGE_TAG="ghcr.io/fossee/esim-openroad-flow:v2.6"
    log_info "Pulling OpenROAD container image ($IMAGE_TAG)..."
    if ! docker pull "$IMAGE_TAG"; then
        if [ -f "$SCRIPT_DIR/Dockerfile" ]; then
            log_warn "Registry pull unavailable; building $IMAGE_TAG locally from openroad/Dockerfile..."
            docker build -t "$IMAGE_TAG" "$SCRIPT_DIR" || true
        fi
    fi
    CUR_MOUNT=$(docker inspect esim_openroad_pipeline --format '{{range .Mounts}}{{if eq .Destination "/workspace"}}{{.Source}}{{end}}{{end}}' 2>/dev/null || true)
    if [ -n "$CUR_MOUNT" ] && [ "$CUR_MOUNT" != "$WORKSPACE_PATH" ]; then
        log_warn "Recreating esim_openroad_pipeline container (previous mount '$CUR_MOUNT' != '$WORKSPACE_PATH')..."
        docker rm -f esim_openroad_pipeline >/dev/null 2>&1 || true
    fi
    if ! docker ps -a --format '{{.Names}}' | grep -q '^esim_openroad_pipeline$'; then
        log_info "Initializing esim_openroad_pipeline container..."
        docker run -d --name esim_openroad_pipeline --restart unless-stopped -v "$WORKSPACE_PATH:/workspace" "$IMAGE_TAG" tail -f /dev/null >/dev/null || true
    else
        docker start esim_openroad_pipeline >/dev/null 2>&1 || true
    fi
    log_success "OpenROAD Docker container is ready!"
fi

echo ""
echo -e "${GREEN}====================================================${NC}"
echo -e "${GREEN}   eSim + OpenROAD Setup Successful on macOS        ${NC}"
echo -e "${GREEN}====================================================${NC}"
echo -e " Configuration: ${YELLOW}$CONFIG_FILE${NC}"
echo -e " Workspace:     ${YELLOW}$WORKSPACE_PATH${NC}"
echo ""
echo -e "To start the Docker container, run:"
echo -e "  ${BLUE}./setup.sh${NC}"
echo -e "${GREEN}====================================================${NC}"
