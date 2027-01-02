#!/usr/bin/env python3
"""
Automated Lean Release Distribution Builder for eSim-OpenROAD Integration.
FOSSEE, IIT Bombay | Autumn Internship 2026

Builds standalone, clean distribution packages (.tar.gz and .zip) under 15 MB
by enforcing strict packaging hygiene boundaries and eliminating repository bloat:
  - Excludes large git clones (eSim-source, eSim-2.6-source) [~1.7 GB]
  - Excludes developer scratch and experimental branches [~745 MB]
  - Excludes Windows installer binaries (*.exe, eSim-2.6-installer.exe) [~344 MB]
  - Excludes intermediate physical design runs (openroad_out/) [~115 MB]
  - Excludes local run results (results/gds, results/reports, results/logs) [~99 MB]
  - Excludes segregated developer references (docs/developer_reference/) [per R5]
  - Excludes python cache (__pycache__, *.pyc), pytest cache, agent metadata (.agents/)
  - Enforces hard budget ceiling: fails build if archive > 15 MB (default target < 2 MB uncompressed).
"""

import os
import sys
import re
import stat
import tarfile
import zipfile
import hashlib
import argparse
from pathlib import Path

# Package Metadata
PACKAGE_NAME = "eSim_OpenROAD_Integration"
VERSION = "2.6.0"
MAX_ALLOWED_MB = 15.0
MAX_UNCOMPRESSED_MB = 30.0

# Directory exclusion set (exact matches or sub-path components)
EXCLUDE_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "env",
    "venv",
    "eSim-source",
    "eSim-2.6-source",
    "esim_projects",
    "scratch",
    "openroad_out",
    "developer_reference",
    ".agents",
    "dist",
    "build",
    "designs",
    ".idea",
    ".vscode",
    "checkpoints",
    "micrographs",
}

# File extension exclusions
EXCLUDE_EXTS = {
    ".pyc",
    ".pyo",
    ".pyd",
    ".exe",
    ".EXE",
    ".dll",
    ".DLL",
    ".bin",
    ".so",
    ".docx",
    ".pptx",
    ".odb",
}

# Specific file exclusions
EXCLUDE_FILES = {
    "unicode_report.txt",
    "unicode_report_bridge.txt",
    "results.png",
    "openroad_execution.log",
}

# Executable file patterns (given 0o755 permission in tarball)
EXECUTABLE_PATTERNS = {
    "install.sh",
    "setup.sh",
    "build_distribution.py",
    "create_release.sh",
}


def compute_sha256(filepath: Path) -> str:
    """Compute hex SHA256 digest of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def should_exclude(rel_path: Path) -> bool:
    """
    Check if a relative path should be excluded based on hygiene rules.
    Satisfies test_f02_01 to test_f02_05 and boundary tests test_f02_b01 to test_f02_b05.
    """
    parts = rel_path.parts

    # 1. Directory component check
    for idx, part in enumerate(parts):
        if part in EXCLUDE_DIRS:
            return True
        # Hidden files/dirs (except .gitkeep)
        if part.startswith(".") and part != ".gitkeep":
            return True

    # 2. Specific file check
    filename = parts[-1]
    if filename in EXCLUDE_FILES:
        return True

    # 3. Extension check (case-insensitive per test_f02_b05)
    ext = Path(filename).suffix.lower()
    if ext in EXCLUDE_EXTS:
        return True

    # 4. Results folder: exclude actual generated outputs, preserve .gitkeep placeholders
    if "results" in parts and filename != ".gitkeep":
        return True

    return False


def sanitize_filename(name: str) -> str:
    """Sanitize filename to ASCII/POSIX safe character set per test_f02_b03."""
    return re.sub(r"[^a-zA-Z0-9_.\-/]", "_", name)


def collect_distribution_files(source_dir: Path):
    """
    Traverse source directory with pruning to efficiently collect distribution files.
    Returns list of tuples: (relative_path_posix, absolute_path, file_size)
    """
    collected = []
    total_uncompressed_bytes = 0

    for root, dirs, files in os.walk(source_dir, topdown=True):
        root_path = Path(root)

        # Prune excluded directories immediately to avoid scanning GBs of bloat
        pruned_dirs = []
        for d in dirs:
            if d in EXCLUDE_DIRS:
                if d == "openroad_out":
                    try:
                        rel_root = root_path.relative_to(source_dir)
                        if "esim_projects" in rel_root.parts:
                            pruned_dirs.append(d)
                            continue
                    except ValueError:
                        pass
                continue
            if d.startswith(".") and d != ".gitkeep":
                continue
            pruned_dirs.append(d)
        dirs[:] = pruned_dirs

        for file_name in files:
            file_path = root_path / file_name

            # Skip broken / dangling symlinks per test_f02_b04
            if file_path.is_symlink() and not file_path.exists():
                continue

            try:
                rel = file_path.relative_to(source_dir)
            except ValueError:
                continue

            if should_exclude(rel):
                continue

            try:
                st = file_path.stat()
                file_size = st.st_size
            except OSError:
                continue

            # Skip zero-byte temporary scratch files per test_f02_b02 (allow zero-byte .gitkeep)
            if file_size == 0 and file_name != ".gitkeep":
                continue

            # Convert to POSIX forward slashes
            rel_posix = rel.as_posix()
            collected.append((rel_posix, file_path, file_size))
            total_uncompressed_bytes += file_size

    # Ensure empty results directories are present with .gitkeep
    for sub in ["results/gds", "results/reports", "results/logs"]:
        keep = source_dir / sub / ".gitkeep"
        rel_posix = f"{sub}/.gitkeep"
        if keep.exists():
            if not any(item[0] == rel_posix for item in collected):
                collected.append((rel_posix, keep, 0))

    return collected, total_uncompressed_bytes


def collect_monorepo_distribution_files(repo_root: Path):
    """
    Collect clean OpenROAD overlay distribution files directly from a FOSSEE/eSim
    repository checkout, mapping src/ and openroad/ assets into standalone installer layout.
    """
    collected = []
    total_bytes = 0

    def _add(rel_posix: str, abs_path: Path):
        nonlocal total_bytes
        if not abs_path.is_file():
            return
        sz = abs_path.stat().st_size
        if sz == 0 and abs_path.name != ".gitkeep":
            return
        collected.append((rel_posix, abs_path, sz))
        total_bytes += sz

    or_dir = repo_root / "openroad"
    for fn in [
        "Dockerfile", "docker-compose.yml", ".dockerignore",
        "install.bat", "install.ps1", "install.sh", "install_macos.sh",
        "setup.ps1", "setup.sh", "INSTALL_GUIDE.txt", "README.md", "build_distribution.py",
    ]:
        _add(fn, or_dir / fn)

    _add("LICENSE", repo_root / "LICENSE")
    _add("docs/OPENROAD_INTEGRATION.md", repo_root / "docs" / "OPENROAD_INTEGRATION.md")
    for img in sorted((repo_root / "docs" / "images").glob("openroad-*.png")):
        _add(f"docs/images/{img.name}", img)

    # Package payload mapped cleanly for install.{bat,ps1,sh,macos.sh}
    _add("package/Application.py", repo_root / "src" / "frontEnd" / "Application.py")
    _add("package/DockArea.py", repo_root / "src" / "frontEnd" / "DockArea.py")
    _add("package/NgVeri.py", repo_root / "src" / "maker" / "NgVeri.py")
    _add("package/openroad_bridge.py", repo_root / "src" / "maker" / "openroad_bridge.py")
    _add("package/OpenROADViewerDialog.py", repo_root / "src" / "maker" / "OpenROADViewerDialog.py")
    _add("package/OpenROAD.png", repo_root / "images" / "OpenROAD.png")
    _add("package/README.md", or_dir / "README.md")

    nc_dir = repo_root / "src" / "maker" / "netlist_converter"
    if nc_dir.exists():
        for py in sorted(nc_dir.glob("*.py")):
            _add(f"package/netlist_converter/{py.name}", py)

    return collected, total_bytes


def build_tar_archive(collected_files, output_path: Path, archive_prefix: str):
    """Build a standard .tar.gz archive with POSIX permissions and normalized paths."""
    with tarfile.open(output_path, "w:gz") as tar:
        for rel_posix, abs_path, _ in collected_files:
            arcname = f"{archive_prefix}/{rel_posix}"
            ti = tar.gettarinfo(name=str(abs_path), arcname=arcname)

            # Enforce standard POSIX permissions
            file_name = Path(rel_posix).name
            if file_name in EXECUTABLE_PATTERNS or rel_posix.endswith(".sh"):
                ti.mode = 0o755
            else:
                ti.mode = 0o644

            ti.uid = 0
            ti.gid = 0
            ti.uname = "esim"
            ti.gname = "esim"

            if abs_path.is_file():
                with open(abs_path, "rb") as f:
                    tar.addfile(ti, f)
            else:
                tar.addfile(ti)


def build_zip_archive(collected_files, output_path: Path, archive_prefix: str):
    """Build a standard .zip archive with Deflate compression and normalized forward slashes."""
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel_posix, abs_path, _ in collected_files:
            arcname = f"{archive_prefix}/{rel_posix}"
            file_name = Path(rel_posix).name

            # Set POSIX permissions inside zip info
            zinfo = zipfile.ZipInfo(arcname)
            zinfo.date_time = (2026, 10, 30, 0, 0, 0)
            zinfo.compress_type = zipfile.ZIP_DEFLATED

            if file_name in EXECUTABLE_PATTERNS or rel_posix.endswith(".sh"):
                zinfo.external_attr = (stat.S_IFREG | 0o755) << 16
            else:
                zinfo.external_attr = (stat.S_IFREG | 0o644) << 16

            with open(abs_path, "rb") as f:
                zf.writestr(zinfo, f.read())


def main():
    parser = argparse.ArgumentParser(description="eSim-OpenROAD Release Distribution Builder")
    parser.add_argument("--source-dir", type=Path, default=None,
                        help="Path to eSim_OpenROAD_Integration directory (default: auto-detect)")
    parser.add_argument("--output-dir", type=Path, default=None,
                        help="Destination directory for distribution archives (default: <source_dir>/dist)")
    parser.add_argument("--max-size-mb", type=float, default=MAX_ALLOWED_MB,
                        help=f"Maximum allowed archive size in MB (default: {MAX_ALLOWED_MB} MB)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Scan and validate packaging hygiene without generating archive files")
    args = parser.parse_args()

    # Auto-detect source directory (standalone vs FOSSEE/eSim monorepo)
    monorepo_root = None
    if args.source_dir is not None:
        source_dir = args.source_dir.resolve()
        if (source_dir / "src" / "maker" / "openroad_bridge.py").exists() and (source_dir / "openroad").exists():
            monorepo_root = source_dir
    else:
        cwd = Path.cwd()
        script_dir = Path(__file__).resolve().parent
        if (script_dir.parent / "src" / "maker" / "openroad_bridge.py").exists() and (script_dir / "install.sh").exists():
            monorepo_root = script_dir.parent
            source_dir = monorepo_root
        elif (cwd / "openroad_bridge.py").exists() and (cwd / "package").exists():
            source_dir = cwd
        elif (cwd / "eSim_OpenROAD_Integration").exists():
            source_dir = (cwd / "eSim_OpenROAD_Integration").resolve()
        else:
            if (script_dir / "openroad_bridge.py").exists():
                source_dir = script_dir
            elif (script_dir.parent / "openroad_bridge.py").exists():
                source_dir = script_dir.parent
            else:
                source_dir = script_dir

    if not source_dir.exists():
        print(f"[ERROR] Source directory does not exist: {source_dir}", file=sys.stderr)
        return 1

    dist_dir = (args.output_dir or (source_dir / "dist")).resolve()

    print("=" * 72)
    print("      eSim-OpenROAD Lean Release Distribution Builder (M3 / F2)")
    print("              FOSSEE, IIT Bombay - Autumn 2026")
    print("=" * 72)
    print(f"Source Directory     : {source_dir}")
    print(f"Output Directory     : {dist_dir}")
    print(f"Maximum Size Budget  : {args.max_size_mb:.2f} MB")
    print(f"Dry Run Mode         : {'ENABLED' if args.dry_run else 'DISABLED'}")
    print("-" * 72)

    # 1. Collect files
    if monorepo_root is not None:
        collected_files, uncompressed_bytes = collect_monorepo_distribution_files(monorepo_root)
    else:
        collected_files, uncompressed_bytes = collect_distribution_files(source_dir)
    uncompressed_mb = uncompressed_bytes / (1024 * 1024)

    print(f"[INFO] Discovered {len(collected_files)} clean distributable files.")
    print(f"[INFO] Total uncompressed footprint: {uncompressed_mb:.2f} MB ({uncompressed_bytes:,} bytes)")

    # 2. Verify uncompressed size is well within reasonable bounds
    if uncompressed_mb > MAX_UNCOMPRESSED_MB:
        print(f"[ERROR] Uncompressed payload ({uncompressed_mb:.2f} MB) exceeds maximum allowed budget ({MAX_UNCOMPRESSED_MB:.2f} MB)!", file=sys.stderr)
        return 1

    if args.dry_run:
        print("\n[SUCCESS] Dry-run audit passed. All packaging boundaries respected.")
        return 0

    # 3. Create output directory
    dist_dir.mkdir(parents=True, exist_ok=True)

    archive_base = f"{PACKAGE_NAME}-{VERSION}"
    tar_path = dist_dir / f"{archive_base}.tar.gz"
    zip_path = dist_dir / f"{archive_base}.zip"

    # 4. Build .tar.gz
    print(f"[INFO] Generating Linux distribution: {tar_path.name}...")
    build_tar_archive(collected_files, tar_path, archive_base)
    tar_size = tar_path.stat().st_size
    tar_mb = tar_size / (1024 * 1024)

    # 5. Build .zip
    print(f"[INFO] Generating Windows distribution: {zip_path.name}...")
    build_zip_archive(collected_files, zip_path, archive_base)
    zip_size = zip_path.stat().st_size
    zip_mb = zip_size / (1024 * 1024)

    # 6. Verify hard budget ceiling (< 15 MB)
    for path, size_mb in [(tar_path, tar_mb), (zip_path, zip_mb)]:
        if size_mb > args.max_size_mb:
            print(f"[ERROR] Package {path.name} ({size_mb:.2f} MB) exceeds hard limit of {args.max_size_mb:.2f} MB!", file=sys.stderr)
            return 1

    # 7. Write SHA256 checksums
    checksum_file = dist_dir / "SHA256SUMS"
    tar_sha = compute_sha256(tar_path)
    zip_sha = compute_sha256(zip_path)

    with open(checksum_file, "w", encoding="utf-8") as f:
        f.write(f"{tar_sha}  {tar_path.name}\n")
        f.write(f"{zip_sha}  {zip_path.name}\n")

    print("\n" + "=" * 72)
    print("                     DISTRIBUTION SUMMARY")
    print("=" * 72)
    print(f"File Count           : {len(collected_files)}")
    print(f"Uncompressed Payload : {uncompressed_mb:.2f} MB ({uncompressed_bytes:,} bytes)")
    print(f"Linux Tarball (.tar.gz): {tar_mb:.2f} MB ({tar_size:,} bytes) | Budget: {tar_mb/args.max_size_mb*100:.1f}%")
    print(f"  SHA256: {tar_sha}")
    print(f"Windows Archive (.zip): {zip_mb:.2f} MB ({zip_size:,} bytes) | Budget: {zip_mb/args.max_size_mb*100:.1f}%")
    print(f"  SHA256: {zip_sha}")
    print(f"Checksum File        : {checksum_file}")
    print("=" * 72)
    print("[SUCCESS] Distribution package built successfully within strict hygiene limits!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
