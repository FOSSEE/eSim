"""Development-only resource/state policy. Standard library; no import-time I/O.

This is an application boundary, not a security sandbox against hostile code or
concurrent filesystem replacement. No production-home fallback is provided.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import stat


class IsolationError(ValueError):
    """A path is outside this explicitly selected development session."""


def _absolute(path):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise IsolationError('An absolute path without parent traversal is required')
    return path


def _contained(path, root):
    path, root = _absolute(path), _absolute(root)
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise IsolationError('Path is outside the development boundary') from exc
    # lstat-style symlink checks before resolve/open; no escaping links accepted.
    for part in (path, *path.parents):
        if part.exists() and not (stat.S_ISREG(part.lstat().st_mode) or stat.S_ISDIR(part.lstat().st_mode)):
            raise IsolationError('Special state files are not accepted')
        if part.is_symlink():
            raise IsolationError('Symlinked state paths are not accepted')
        if part == root:
            break
    if path.exists() and path.is_file() and path.stat().st_nlink != 1:
        raise IsolationError('Hard-linked state files are not accepted')
    return path


def _join(root, parts):
    for part in parts:
        p = Path(part)
        if p.is_absolute() or '..' in p.parts:
            raise IsolationError('Absolute components and parent traversal are forbidden')
    return root.joinpath(*parts)


def discover_resources(module_file, *, frozen=False, executable=None):
    """Recognize a source root or a future Contents/Resources data layout.

    No CWD, HOME, /usr/local or ambiguous _MEIPASS fallback. The frozen data
    layout must explicitly contain VERSION, src, images and library.
    """
    if frozen:
        if not executable:
            raise IsolationError('Frozen resource discovery needs an executable')
        exe = _absolute(executable)
        if exe.parent.name != 'MacOS' or exe.parent.parent.name != 'Contents':
            raise IsolationError('Expected Contents/MacOS executable layout')
        root = exe.parent.parent / 'Resources'
    else:
        root = _absolute(module_file).parent.parent.parent
    if not (root / 'VERSION').is_file() or any(
            not (root / name).is_dir() for name in ('src', 'images', 'library')):
        raise IsolationError('Incomplete eSim resource layout')
    return root.resolve()


@dataclass(frozen=True)
class RuntimePaths:
    resources: Path
    state: Path
    sandbox: Path

    def __post_init__(self):
        resources = _absolute(self.resources).resolve()
        sandbox = _absolute(self.sandbox)
        # Sandbox ancestors must not redirect validation outside the workspace.
        for part in (sandbox, *sandbox.parents):
            if part.is_symlink():
                raise IsolationError('Sandbox boundary must not be a symlink')
        marker = sandbox / '.esim-development-sandbox'
        if marker.is_symlink() or not marker.is_file():
            raise IsolationError('Development sandbox marker is required')
        state = _contained(self.state, sandbox)
        if state == sandbox:
            raise IsolationError('Select a dedicated session below the sandbox')
        if resources == state or resources in state.parents or state in resources.parents:
            raise IsolationError('Resources and writable state must be disjoint')
        object.__setattr__(self, 'resources', resources.resolve())
        object.__setattr__(self, 'sandbox', sandbox)
        object.__setattr__(self, 'state', state)

    def resource(self, *parts, required=False):
        path = _join(self.resources, parts)
        if not path.resolve().is_relative_to(self.resources):
            raise IsolationError('Resource link escapes the declared root')
        if required and not path.exists():
            raise FileNotFoundError(str(path))
        return str(path)

    def _validate_boundary(self):
        for part in (self.sandbox, *self.sandbox.parents):
            if part.is_symlink():
                raise IsolationError('Sandbox boundary changed to a symlink')
        marker = self.sandbox / '.esim-development-sandbox'
        if marker.is_symlink() or not marker.is_file():
            raise IsolationError('Development sandbox marker is unavailable')
        _contained(self.state, self.sandbox)

    def writable(self, *parts):
        self._validate_boundary()
        return str(_contained(_join(self.state, parts), self.state))

    def require_state(self, path):
        self._validate_boundary()
        return str(_contained(path, self.state))

    def require_project(self, path):
        self._validate_boundary()
        return str(_contained(path, Path(self.writable('projects'))))

    def prepare(self):
        # Only an explicit call creates files/directories; importing never does.
        for parts in [('home', '.esim'), ('home', '.nghdl'), ('projects',),
                      ('models',), ('outputs',), ('cache',), ('tmp',)]:
            Path(self.writable(*parts)).mkdir(parents=True, exist_ok=True)


# M1 intentionally exposes no external tools, project editing or HDL features.
# Extending this requires a reviewed implementation milestone, not an env flag.
OPTIONAL_FEATURES = ('managed_projects', 'project_import', 'external_view', 'projects', 'snapshots', 'editor', 'kicad', 'spice',
                     'models', 'hdl', 'pdk', 'modelica', 'converters', 'doctor', 'enhanced_editor')


def require_feature(feature):
    """Guard a callback before any optional import, file access or tool launch."""
    from functools import wraps
    def decorate(function):
        @wraps(function)
        def isolated(*args, **kwargs):
            if feature in OPTIONAL_FEATURES:
                from configuration.capabilities import available, reason
                if available(feature):
                    return function(*args, **kwargs)
                raise IsolationError(reason(feature))
            raise IsolationError('Unknown development feature: ' + feature)
        isolated.__esim_feature__ = feature
        return isolated
    return decorate
