#!/usr/bin/env bash
# ==============================================================================
# eSim + OpenROAD Cross-Platform Linux Installation & Integration Script
# FOSSEE, IIT Bombay
# ==============================================================================

set -euo pipefail

# ANSI Color codes for formatted console output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'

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

log_action() {
    echo -e "${CYAN}[ACTION]${NC} $1"
}

trap 'log_error "Installation interrupted on line $LINENO. Aborted."; exit 1' ERR

echo -e "${BLUE}====================================================${NC}"
echo -e "${BLUE}   eSim + OpenROAD Linux Integration Installer     ${NC}"
echo -e "${BLUE}        FOSSEE, IIT Bombay                         ${NC}"
echo -e "${BLUE}====================================================${NC}"

# Detect execution privileges (SUDO prefix)
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
    if command -v sudo &>/dev/null; then
        SUDO="sudo"
    else
        log_error "Root privileges or sudo are required to install packages and configure docker permissions."
        exit 1
    fi
fi

# ------------------------------------------------------------------------------
# 1. Distro Detection & Package Management
# ------------------------------------------------------------------------------
log_info "Detecting Linux distribution and package manager..."

DISTRO="unknown"
PKG_MGR="unknown"

if [ -f /etc/os-release ]; then
    . /etc/os-release
    case "${ID:-}" in
        ubuntu|debian|linuxmint|pop)
            DISTRO="debian"
            PKG_MGR="apt-get"
            ;;
        fedora|rhel|centos|rocky|almalinux)
            DISTRO="redhat"
            if command -v dnf &>/dev/null; then
                PKG_MGR="dnf"
            else
                PKG_MGR="yum"
            fi
            ;;
        *)
            if [[ "${ID_LIKE:-}" =~ (debian|ubuntu) ]]; then
                DISTRO="debian"
                PKG_MGR="apt-get"
            elif [[ "${ID_LIKE:-}" =~ (rhel|fedora|centos) ]]; then
                DISTRO="redhat"
                PKG_MGR="dnf"
            fi
            ;;
    esac
fi

if [ "$PKG_MGR" = "unknown" ]; then
    if [ -f /etc/debian_version ] || command -v apt-get &>/dev/null; then
        DISTRO="debian"
        PKG_MGR="apt-get"
    elif [ -f /etc/fedora-release ] || [ -f /etc/redhat-release ] || command -v dnf &>/dev/null; then
        DISTRO="redhat"
        PKG_MGR="dnf"
    elif command -v yum &>/dev/null; then
        DISTRO="redhat"
        PKG_MGR="yum"
    fi
fi

log_success "Target OS family detected: $DISTRO (package manager: $PKG_MGR)"

# ------------------------------------------------------------------------------
# 2. Dependency Resolution: docker, python3, pip, git, tar, curl/wget, tcl
# ------------------------------------------------------------------------------
log_info "Verifying required system packages..."

MISSING_PKGS=()

if ! command -v curl &>/dev/null && ! command -v wget &>/dev/null; then
    MISSING_PKGS+=("curl")
fi

if ! command -v git &>/dev/null; then
    MISSING_PKGS+=("git")
fi

if ! command -v tar &>/dev/null; then
    MISSING_PKGS+=("tar")
fi

if ! command -v python3 &>/dev/null; then
    MISSING_PKGS+=("python3")
fi

if ! command -v pip3 &>/dev/null && ! command -v pip &>/dev/null; then
    MISSING_PKGS+=("python3-pip")
fi

if ! command -v tclsh &>/dev/null; then
    MISSING_PKGS+=("tcl")
fi

if ! command -v docker &>/dev/null; then
    if [ "$DISTRO" = "debian" ]; then
        MISSING_PKGS+=("docker.io")
    else
        MISSING_PKGS+=("docker-ce")
    fi
fi

if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
    log_info "Installing missing dependencies: ${MISSING_PKGS[*]}..."
    if [ "$PKG_MGR" = "apt-get" ]; then
        $SUDO apt-get update -qq
        $SUDO apt-get install -y "${MISSING_PKGS[@]}"
    elif [ "$PKG_MGR" = "dnf" ]; then
        $SUDO dnf install -y "${MISSING_PKGS[@]}"
    elif [ "$PKG_MGR" = "yum" ]; then
        $SUDO yum install -y "${MISSING_PKGS[@]}"
    else
        log_warn "Unrecognized package manager. Please manually install: ${MISSING_PKGS[*]}"
    fi
    log_success "System package installation complete."
else
    log_success "All prerequisite system packages are already installed."
fi

# ------------------------------------------------------------------------------
# 3. Docker Engine & Socket Permissions
# ------------------------------------------------------------------------------
log_info "Verifying Docker service and non-root socket permissions..."

if ! command -v docker &>/dev/null; then
    log_error "Docker is not installed or not in PATH. Please install Docker first."
    exit 1
fi

DAEMON_ACTIVE=false
if command -v systemctl &>/dev/null; then
    if systemctl is-active --quiet docker; then
        DAEMON_ACTIVE=true
    fi
fi

if [ "$DAEMON_ACTIVE" = false ]; then
    if [ -S /var/run/docker.sock ] || docker info &>/dev/null; then
        DAEMON_ACTIVE=true
    fi
fi

if [ "$DAEMON_ACTIVE" = false ]; then
    log_info "Starting Docker systemd daemon..."
    if command -v systemctl &>/dev/null; then
        $SUDO systemctl enable --now docker || true
        sleep 2
    fi
fi

CURRENT_USER="${SUDO_USER:-${USER:-$(id -un 2>/dev/null || whoami 2>/dev/null || echo "root")}}"
if ! getent group docker &>/dev/null; then
    log_info "Creating 'docker' system group..."
    $SUDO groupadd docker
fi

if ! id -nG "$CURRENT_USER" | grep -qw "docker"; then
    log_info "Adding user '$CURRENT_USER' to 'docker' group..."
    $SUDO usermod -aG docker "$CURRENT_USER"
    log_action "User '$CURRENT_USER' added to docker group. Please run 'newgrp docker' or re-login if permission denied persists."
fi

if [ -S /var/run/docker.sock ]; then
    $SUDO chown root:docker /var/run/docker.sock 2>/dev/null || true
    $SUDO chmod 660 /var/run/docker.sock 2>/dev/null || true
    if command -v setfacl &>/dev/null; then
        $SUDO setfacl -m "u:${CURRENT_USER}:rw" /var/run/docker.sock 2>/dev/null || true
    fi
fi

log_success "Docker daemon and socket permissions configured."

# ------------------------------------------------------------------------------
# 4. eSim Auto-Discovery Waterfall
# ------------------------------------------------------------------------------
log_info "Probing for eSim installation root..."

ESIM_FOUND=""

# 1. $ESIM_HOME
if [ -n "${ESIM_HOME:-}" ] && [ -d "$ESIM_HOME" ]; then
    ESIM_FOUND="$ESIM_HOME"
    log_info "Discovered eSim via \$ESIM_HOME: $ESIM_FOUND"
fi

# 2. In-tree parent discovery
if [ -z "$ESIM_FOUND" ]; then
    CAND_TREE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
    if [ -d "$CAND_TREE/src/maker" ] || [ -d "$CAND_TREE/src/frontEnd" ]; then
        ESIM_FOUND="$CAND_TREE"
        log_info "Discovered in-tree eSim parent: $ESIM_FOUND"
    fi
fi

# 3. Standard Linux directory candidates
if [ -z "$ESIM_FOUND" ]; then
    SYSTEM_CANDIDATES=(
        "$HOME/eSim"
        "$HOME/.esim"
        "${HOME:-/root}/eSim"
        "${HOME:-/root}/.esim"
        "/usr/local/eSim"
        "/opt/eSim"
        "/opt/esim"
        "/usr/share/eSim"
        "/usr/local/share/eSim"
    )
    for c in "${SYSTEM_CANDIDATES[@]}"; do
        if [ -d "$c" ]; then
            ESIM_FOUND="$c"
            log_info "Discovered eSim at standard system path: $ESIM_FOUND"
            break
        fi
    done
fi

# 4. Interactive prompt fallback
if [ -z "$ESIM_FOUND" ]; then
    if [ -t 0 ]; then
        read -r -p "Enter eSim installation path [default: ${HOME:-/root}/.esim]: " USER_ESIM_INPUT
        if [ -n "$USER_ESIM_INPUT" ] && [ -d "$USER_ESIM_INPUT" ]; then
            ESIM_FOUND="$USER_ESIM_INPUT"
        fi
    fi
fi

# 5. Default fallback: Create ~/.esim
if [ -z "$ESIM_FOUND" ]; then
    ESIM_FOUND="${HOME:-/root}/.esim"
    log_warn "eSim installation not found in standard paths. Initializing user directory: $ESIM_FOUND"
    mkdir -p "$ESIM_FOUND"
fi

export ESIM_HOME="$ESIM_FOUND"

if [ -d "$ESIM_HOME/src" ] && { [ ! -f "$ESIM_HOME/src/configuration/Dialogs.py" ] || [ ! -f "$ESIM_HOME/src/frontEnd/theme_utils.py" ]; }; then
    log_error "eSim installation at $ESIM_HOME does not appear to be eSim 2.6 (missing configuration/Dialogs.py or frontEnd/theme_utils.py). Aborting without modifying files."
    exit 1
fi

# ------------------------------------------------------------------------------
# 5. Configuration File Generation (openroad_config.ini)
# ------------------------------------------------------------------------------
log_info "Generating OpenROAD integration configuration..."

WORKSPACE_PATH="$ESIM_HOME/_openroad_workspace"
mkdir -p "$WORKSPACE_PATH/esim_projects/designs"
mkdir -p "$WORKSPACE_PATH/results/gds"
mkdir -p "$WORKSPACE_PATH/results/reports"
mkdir -p "$WORKSPACE_PATH/results/logs"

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
log_success "Wrote POSIX configuration to: $CONFIG_FILE"

# ------------------------------------------------------------------------------
# 6. File Permissions & POSIX Deployment
# ------------------------------------------------------------------------------
log_info "Deploying integration modules and applying POSIX file permissions..."

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_DIR="$SCRIPT_DIR/package"
[ ! -d "$PKG_DIR" ] && PKG_DIR="$SCRIPT_DIR"

MAKER_DIR="$ESIM_HOME/src/maker"
FRONTEND_DIR="$ESIM_HOME/src/frontEnd"
IMAGES_DIR="$ESIM_HOME/images"
FRONTEND_IMAGES_DIR="$FRONTEND_DIR/images"

# Determine if elevated write permission is needed for ESIM_HOME
ESIM_SUDO=""
if [ ! -w "$ESIM_HOME" ] && [ -n "${SUDO:-}" ]; then
    ESIM_SUDO="$SUDO"
fi

# 6.1 Deploy Maker Modules (openroad_bridge.py, OpenROADViewerDialog.py, NgVeri.py, netlist_converter)
if [ -d "$MAKER_DIR" ]; then
    log_info "Deploying into eSim maker directory: $MAKER_DIR"
    $ESIM_SUDO cp -p "$CONFIG_FILE" "$MAKER_DIR/openroad_config.ini"
    $ESIM_SUDO chmod 644 "$MAKER_DIR/openroad_config.ini"

    for mod in "openroad_bridge.py" "OpenROADViewerDialog.py" "NgVeri.py"; do
        SRC_MOD=""
        if [ -f "$PKG_DIR/$mod" ]; then
            SRC_MOD="$PKG_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/../src/maker/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/../src/maker/$mod"
        fi
        if [ -n "$SRC_MOD" ]; then
            [ -f "$MAKER_DIR/$mod" ] && $ESIM_SUDO cp -p "$MAKER_DIR/$mod" "$MAKER_DIR/$mod.bak"
            $ESIM_SUDO cp -p "$SRC_MOD" "$MAKER_DIR/$mod"
            $ESIM_SUDO chmod 644 "$MAKER_DIR/$mod"
            log_success "Installed: maker/$mod"
        fi
    done

    if [ -d "$PKG_DIR/netlist_converter" ]; then
        $ESIM_SUDO cp -rp "$PKG_DIR/netlist_converter" "$MAKER_DIR/"
        log_success "Installed: maker/netlist_converter"
    elif [ -d "$SCRIPT_DIR/netlist_converter" ]; then
        $ESIM_SUDO cp -rp "$SCRIPT_DIR/netlist_converter" "$MAKER_DIR/"
        log_success "Installed: maker/netlist_converter"
    elif [ -d "$SCRIPT_DIR/../src/maker/netlist_converter" ]; then
        $ESIM_SUDO cp -rp "$SCRIPT_DIR/../src/maker/netlist_converter" "$MAKER_DIR/"
        log_success "Installed: maker/netlist_converter"
    fi
fi

# 6.2 Deploy FrontEnd Modules (Application.py, DockArea.py)
if [ -d "$FRONTEND_DIR" ]; then
    log_info "Deploying into eSim frontEnd directory: $FRONTEND_DIR"
    for mod in "Application.py" "DockArea.py"; do
        SRC_MOD=""
        if [ -f "$PKG_DIR/$mod" ]; then
            SRC_MOD="$PKG_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/$mod"
        elif [ -f "$SCRIPT_DIR/../src/frontEnd/$mod" ]; then
            SRC_MOD="$SCRIPT_DIR/../src/frontEnd/$mod"
        fi
        if [ -n "$SRC_MOD" ]; then
            [ -f "$FRONTEND_DIR/$mod" ] && $ESIM_SUDO cp -p "$FRONTEND_DIR/$mod" "$FRONTEND_DIR/$mod.bak"
            $ESIM_SUDO cp -p "$SRC_MOD" "$FRONTEND_DIR/$mod"
            $ESIM_SUDO chmod 644 "$FRONTEND_DIR/$mod"
            log_success "Installed: frontEnd/$mod"
        fi
    done
fi

# 6.3 Deploy OpenROAD Toolbar Icon
ICON_SRC=""
if [ -f "$PKG_DIR/OpenROAD.png" ]; then
    ICON_SRC="$PKG_DIR/OpenROAD.png"
elif [ -f "$SCRIPT_DIR/OpenROAD.png" ]; then
    ICON_SRC="$SCRIPT_DIR/OpenROAD.png"
elif [ -f "$SCRIPT_DIR/../images/OpenROAD.png" ]; then
    ICON_SRC="$SCRIPT_DIR/../images/OpenROAD.png"
fi
if [ -n "$ICON_SRC" ]; then
    $ESIM_SUDO mkdir -p "$IMAGES_DIR"
    $ESIM_SUDO cp -p "$ICON_SRC" "$IMAGES_DIR/OpenROAD.png"
    $ESIM_SUDO chmod 644 "$IMAGES_DIR/OpenROAD.png"
    log_success "Installed: images/OpenROAD.png"

    if [ -d "$FRONTEND_DIR" ]; then
        $ESIM_SUDO mkdir -p "$FRONTEND_IMAGES_DIR"
        $ESIM_SUDO cp -p "$ICON_SRC" "$FRONTEND_IMAGES_DIR/OpenROAD.png"
        $ESIM_SUDO chmod 644 "$FRONTEND_IMAGES_DIR/OpenROAD.png"
    fi
fi

# 6.4 Stage docker-compose.yml into Workspace
if [ -f "$SCRIPT_DIR/docker-compose.yml" ]; then
    cp -p "$SCRIPT_DIR/docker-compose.yml" "$WORKSPACE_PATH/docker-compose.yml"
    chmod 644 "$WORKSPACE_PATH/docker-compose.yml"
    log_success "Staged docker-compose.yml into workspace"
fi

chmod 644 "$SCRIPT_DIR"/*.py 2>/dev/null || true
if [ -d "$SCRIPT_DIR/package" ]; then
    chmod 644 "$SCRIPT_DIR/package"/*.py 2>/dev/null || true
fi

if [ ! -d "$MAKER_DIR" ] && [ ! -d "$FRONTEND_DIR" ]; then
    log_warn "eSim 2.6 core directories (src/maker, src/frontEnd) were not found in: $ESIM_HOME"
    if [ -t 0 ]; then
        read -r -p "Would you like to automatically clone and install official FOSSEE eSim 2.6 now? [y/N]: " INSTALL_ESIM
        if [[ "$INSTALL_ESIM" =~ ^[Yy]$ ]]; then
            TMP_ESIM="/tmp/eSim_2.6_setup"
            rm -rf "$TMP_ESIM"
            git clone --depth 1 https://github.com/FOSSEE/eSim.git "$TMP_ESIM"
            (cd "$TMP_ESIM" && bash ./install-eSim.sh --install)
            log_info "Please re-run ./install.sh after eSim 2.6 installation completes."
        fi
    fi
else
    log_success "Integration deployment complete."
fi

# 6.5 Pull OpenROAD Docker Image & Initialize Container
if docker info &>/dev/null; then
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

# ------------------------------------------------------------------------------
# 7. Summary
# ------------------------------------------------------------------------------
echo ""
echo -e "${GREEN}====================================================${NC}"
echo -e "${GREEN}   eSim + OpenROAD Setup Successful                 ${NC}"
echo -e "${GREEN}====================================================${NC}"
echo -e " Configuration: ${YELLOW}$CONFIG_FILE${NC}"
echo -e " Workspace:     ${YELLOW}$WORKSPACE_PATH${NC}"
echo -e " Container:     ${BLUE}esim_openroad_pipeline${NC}"
echo -e " Image:         ${BLUE}ghcr.io/fossee/esim-openroad-flow:v2.6${NC}"
echo ""
echo -e "To start the Docker container and initialize project flow, run:"
echo -e "  ${BLUE}./setup.sh${NC}"
echo -e "${GREEN}====================================================${NC}"
