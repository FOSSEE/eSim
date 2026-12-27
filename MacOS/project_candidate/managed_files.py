"""Pure development file operations. No Qt, tools or import-time I/O.

Only this session's explicitly created projects acquire write authority.
This policy cannot contain hostile Python/native tools or filesystem races;
it is not an operating-system sandbox. External viewing never grants writes.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import uuid
from .runtime_paths import IsolationError, _contained

class ConflictError(IsolationError):
    """The destination exists or changed since it was opened."""

def name(value):
    value = str(value)
    if (not value or value in ('.', '..') or value.strip() != value
            or any(c in value for c in '/\\:')
            or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or value.startswith('.') or value.endswith('.')):
        raise IsolationError('A plain, non-hidden filename is required')
    return value

def digest(data):
    return hashlib.sha256(data).hexdigest()

def read_bytes(path, max_bytes=None):
    """Bounded read when a UI supplies a limit; callers validate path/type."""
    path = Path(path)
    if max_bytes is not None and path.stat().st_size > max_bytes:
        raise IsolationError('Text file exceeds the 16 MiB editor limit')
    with path.open('rb') as handle:
        data = handle.read() if max_bytes is None else handle.read(max_bytes + 1)
    if max_bytes is not None and len(data) > max_bytes:
        raise IsolationError('Text file grew beyond the editor limit')
    return data

class Store:
    def __init__(self, runtime=None):
        if runtime is None:
            raise IsolationError("Explicit isolated runtime required")
        self.runtime = runtime

    def target(self, area, *parts):
        if area not in ('projects', 'models', 'outputs', 'cache', 'tmp'):
            raise IsolationError('Unknown managed area')
        for part in parts:
            name(part)
        return Path(self.runtime.writable(area, *parts))

    def check(self, path):
        p = Path(self.runtime.require_state(path))
        if p == self.runtime.state:
            raise IsolationError('The session root is not a file destination')
        for item in (p, *p.parents):
            if item.exists():
                info = item.lstat()
                if info.st_uid != os.getuid():
                    raise IsolationError("Foreign-owned state path")
                mode = info.st_mode
                if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                    raise IsolationError('Special files are forbidden')
            if item == self.runtime.state:
                break
        return p

    def read(self, path):
        p = self.check(path)
        if not p.is_file():
            raise IsolationError('Expected a regular file')
        return p.read_bytes()

    def write(self, path, data, *, expected=None):
        """Create exclusively; replace only a caller's digest-matched version.

        Same-directory staging, fsync and cleanup. No recursive rollback.
        Check-and-replace is not an adversarial concurrent-writer guarantee.
        """
        p = self.check(path)
        if not isinstance(data, bytes):
            raise TypeError('Writes require bytes')
        p.parent.mkdir(parents=True, exist_ok=True)
        self.check(p)
        def unchanged():
            self.check(p)
            if expected is None:
                if p.exists():
                    raise ConflictError('Destination already exists')
            elif not p.is_file() or digest(self.read(p)) != expected:
                raise ConflictError('Destination changed; reopen or save a new copy')
        unchanged()
        fd, tmp = tempfile.mkstemp(prefix='.esim-write-', dir=p.parent)
        try:
            with os.fdopen(fd, 'wb') as handle:
                handle.write(data); handle.flush(); os.fsync(handle.fileno())
            unchanged()
            if expected is None:
                # Unlike replace(), link() fails rather than overwrites a new file.
                os.link(tmp, p)
            else:
                os.replace(tmp, p)
        finally:
            if os.path.lexists(tmp):
                os.unlink(tmp)
        return digest(data)

    def owner(self):
        return digest(str(self.runtime.state).encode())

    def project(self, directory):
        p = Path(self.runtime.require_project(directory))
        root = self.target('projects')
        if p.parent != root:
            raise IsolationError('Only direct managed project directories are accepted')
        marker = self.check(p / '.esim-project.json')
        try:
            info = json.loads(self.read(marker))
        except (OSError, ValueError) as exc:
            raise IsolationError('Project has no valid development ownership marker') from exc
        if info != {'schema': 1, 'session': self.owner(), 'name': p.name}:
            raise IsolationError('Project belongs to another session or is not managed')
        return p

    def project_file(self, directory, relative):
        project = self.project(directory)
        name(relative)
        return self.check(project / relative)

    def create_project(self, label, workspace=None):
        label = name(label)
        if workspace is not None and Path(self.runtime.require_project(workspace)) != self.target('projects'):
            raise IsolationError('Use the explicitly provisioned project root')
        return self.create_project_files(label, {
            label + '.proj': ('schematicFile ' + label + '.kicad_sch\n').encode()})

    def create_project_files(self, label, files):
        """Publish a new flat project; marker last; rollback only owned bytes."""
        label = name(label)
        if not files or sum(str(k).endswith('.proj') for k in files) != 1:
            raise IsolationError('Exactly one project anchor is required')
        for leaf, data in files.items():
            name(leaf)
            if not isinstance(data, bytes):
                raise TypeError('Project artifacts require bytes')
        root = self.target('projects')
        root.mkdir(parents=True, exist_ok=True)
        p = self.target('projects', label)
        p.mkdir()
        created = []
        try:
            for leaf, data in files.items():
                file = self.check(p / leaf)
                self.write(file, data); created.append((file, digest(data)))
            marker = p / '.esim-project.json'
            data = json.dumps({'schema': 1, 'session': self.owner(), 'name': label}).encode()
            self.write(marker, data); created.append((marker, digest(data)))
            return self.project(p)
        except BaseException:
            for file, expected in reversed(created):
                try:
                    if digest(self.read(file)) == expected:
                        self.check(file).unlink()
                except (OSError, IsolationError):
                    pass
            try:
                self.check(p).rmdir()
            except (OSError, IsolationError):
                pass
            raise


    def document(self, path, *, external_read=False, max_bytes=None):
        p = Path(path)
        if external_read:
            # Explicit view-only API, never used automatically by startup.
            # Reject links, account configuration components and special files.
            if any(c in p.parts for c in ('.esim', '.nghdl', 'Preferences')):
                raise IsolationError('User configuration cannot be viewed here')
            if not p.is_absolute() or '..' in p.parts:
                raise IsolationError('Explicit absolute view path required')
            for item in (p, *p.parents):
                if item.is_symlink():
                    raise IsolationError('External symlink views are forbidden')
            if not p.is_file() or p.stat().st_nlink != 1:
                raise IsolationError('View requires an unlinked regular file')
            data = read_bytes(p, max_bytes)
            return Document(self, p, digest(data), False), data
        self.project(p.parent)
        self.project_file(p.parent, p.name)
        self.check(p)
        if not p.is_file():
            raise IsolationError('Expected a regular file')
        data = read_bytes(p, max_bytes)
        return Document(self, p, digest(data), True), data

    def autosave(self, document, data):
        document.authorize()
        record = {'schema': 1, 'project': document.path.parent.name,
                  'file': document.path.name, 'base': document.version,
                  'text': data}
        target = self.target('cache', 'recovery', uuid.uuid4().hex + '.json')
        self.write(target, json.dumps(record).encode())
        return target

    def recovery(self, path):
        root = self.target('cache', 'recovery')
        p = _contained(path, root)
        record = json.loads(self.read(p))
        if not isinstance(record, dict) or set(record) != {'schema','project','file','base','text'}:
            raise IsolationError('Invalid recovery record')
        if record['schema'] != 1 or not isinstance(record['text'], str):
            raise IsolationError('Invalid recovery payload')
        project = self.target('projects', name(record['project']))
        target = self.project_file(project, record['file'])
        document, _ = self.document(target)
        if document.version != record['base']:
            raise ConflictError('Recovery base differs from current file')
        # Returning a draft does not alter the project. Explicit save required.
        return document, record['text']

    def publish(self, kind, label, files):
        if kind not in ('deviceModelLibrary', 'SubcircuitLibrary'):
            raise IsolationError('Unsupported model output category')
        label = name(label)
        for leaf, data in files.items():
            name(leaf)
            if not isinstance(data, bytes):
                raise TypeError('Model artifacts require bytes')
        parent = self.target('models', kind)
        parent.mkdir(parents=True, exist_ok=True)
        output = self.target('models', kind, label)
        output.mkdir()
        created = []
        try:
            for leaf, data in files.items():
                file = output / leaf
                self.write(file, data); created.append((file, digest(data)))
            return output
        except BaseException:
            for file, expected in reversed(created):
                try:
                    if digest(self.read(file)) == expected:
                        self.check(file).unlink()
                except (OSError, IsolationError):
                    pass
            try:
                self.check(output).rmdir()
            except (OSError, IsolationError):
                pass
            raise

    def simulation_run(self, directory, netlist):
        project = self.project(directory)
        source = self.project_file(project, netlist)
        data = self.read(source)
        parent = self.target('outputs', project.name)
        parent.mkdir(parents=True, exist_ok=True)
        run = self.target('outputs', project.name, uuid.uuid4().hex)
        run.mkdir()
        try:
            self.write(run / 'input.cir', data)
        except BaseException:
            try:
                self.check(run).rmdir()
            except OSError:
                pass
            raise
        return {'directory': run, 'input': run / 'input.cir',
                'raw': run / 'simulation.raw', 'log': run / 'simulation.log'}

@dataclass
class Document:
    store: Store
    path: Path
    version: str
    writable: bool

    def authorize(self):
        if not self.writable:
            raise IsolationError('External document is view-only; opening grants no write permission')
        self.store.project_file(self.path.parent, self.path.name)

    def reload(self):
        fresh, data = self.store.document(self.path, external_read=not self.writable)
        self.version = fresh.version
        return data

    def save(self, data):
        self.authorize()
        self.version = self.store.write(self.path, data, expected=self.version)

    def save_as(self, directory, filename, data):
        target = self.store.project_file(directory, filename)
        self.store.write(target, data)  # Explicit new copy only; never overwrite.
        return self.store.document(target)[0]
