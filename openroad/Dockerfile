# ==============================================================================
# eSim + OpenROAD RTL-to-GDSII Flow Container
# Base: openroad/orfs:latest (Ubuntu 22.04 LTS x86_64 with OpenROAD & Yosys Toolchain)
# FOSSEE, IIT Bombay - Autumn Internship
# ==============================================================================
FROM openroad/orfs:latest

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=Etc/UTC \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

# Install additional eSim integration tools and utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
    iverilog \
    graphviz \
    x11-apps \
    nano \
    sudo \
    curl \
    && rm -rf /var/lib/apt/lists/* && apt-get clean

# Setup isolated python virtual environment for eSim / ORFS scripts
ENV VIRTUAL_ENV=/opt/venv
RUN python3 -m venv $VIRTUAL_ENV
ENV PATH="$VIRTUAL_ENV/bin:/OpenROAD-flow-scripts/flow/bin:/OpenROAD-flow-scripts/tools/install/OpenROAD/bin:/OpenROAD-flow-scripts/tools/install/yosys/bin:${PATH}"

# Pin setuptools<58.0.0 and install with --no-build-isolation to support legacy hdlparse (use_2to3)
RUN pip install --no-cache-dir "setuptools<58.0.0" wheel && \
    pip install --no-cache-dir --no-build-isolation hdlparse==1.0.4 && \
    pip install --no-cache-dir \
    numpy \
    scipy \
    pandas \
    matplotlib \
    pyyaml \
    click \
    jinja2

# Flow environment exports
ENV FLOW_HOME=/OpenROAD-flow-scripts/flow \
    ORFS_HOME=/OpenROAD-flow-scripts \
    OPENROAD_EXE=/OpenROAD-flow-scripts/tools/install/OpenROAD/bin/openroad \
    YOSYS_EXE=/OpenROAD-flow-scripts/tools/install/yosys/bin/yosys \
    KLAYOUT_EXE=/usr/bin/klayout

# Patch ORFS save_images.tcl for sharp high-resolution micrograph exports (F14)
RUN sed -i 's|set resolution \[expr $height / 1000\]|set img_dim 3000; if {[info exists ::env(GUI_IMAGE_PIXELS)]} { if {[string length $::env(GUI_IMAGE_PIXELS)] > 0} { set img_dim $::env(GUI_IMAGE_PIXELS) } }; set resolution [expr $height / $img_dim]|g' /OpenROAD-flow-scripts/flow/scripts/save_images.tcl && \
    sed -i 's|-width 1024 -height 1024|-width 2048 -height 2048|g' /OpenROAD-flow-scripts/flow/scripts/save_images.tcl

WORKDIR /workspace

# Auto-source environment on interactive shell
RUN echo "source /OpenROAD-flow-scripts/env.sh 2>/dev/null || true" >> /root/.bashrc

CMD ["/bin/bash"]
