"""Managed KiCad workflow for a future explicitly approved external toolset.

No PATH/shell lookup and no default process launcher. Actual editor/CLI execution
must be supplied by an independently authorized, bounded launcher. Unreviewed
schematics (including unexpected editor rewrites) fail closed before export.
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import uuid

from ..project_candidate.runtime_paths import IsolationError
from ..simulation_candidate.basic import validated_xml, MAX_XML


@dataclass(frozen=True)
class Executable:
    path: Path
    sha256: str

    def check(self):
        p = Path(self.path)
        if not p.is_absolute() or '..' in p.parts or not re.fullmatch('[0-9a-f]{64}', self.sha256):
            raise IsolationError('Explicit absolute executable and SHA-256 required')
        for item in (p, *p.parents):
            if item.is_symlink(): raise IsolationError('Symlinked executable path refused')
        info = p.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_mode & 0o111
                or info.st_mode & 0o022 or info.st_uid not in {0, os.getuid()}):
            raise IsolationError('Unsafe external executable ownership/type/permissions')
        if hashlib.sha256(p.read_bytes()).hexdigest() != self.sha256:
            raise IsolationError('External executable identity changed')
        with p.open('rb') as handle:
            header = handle.read(4096)
        if header[:4] == b'\xcf\xfa\xed\xfe':
            compatible = len(header) >= 8 and struct.unpack_from('<I', header, 4)[0] == 0x0100000c
        elif header[:4] in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
            count = struct.unpack_from('>I', header, 4)[0]
            width = 32 if header[:4] == b'\xca\xfe\xba\xbf' else 20
            if not 1 <= count <= 16 or len(header) < 8 + count*width:
                raise IsolationError('Invalid Universal Mach-O header')
            compatible = False
            for i in range(count):
                offset = 8+i*width; cpu = struct.unpack_from('>I', header, offset)[0]
                start, size = struct.unpack_from('>QQ' if width == 32 else '>II', header, offset+8)
                if start < 8+count*width or size < 8 or start+size > info.st_size:
                    raise IsolationError('Invalid Universal Mach-O slice extent')
                if cpu == 0x0100000c:
                    with p.open('rb') as handle: handle.seek(start); arm = handle.read(8)
                    compatible = arm == b'\xcf\xfa\xed\xfe\x0c\x00\x00\x01'
        else:
            compatible = False
        if not compatible: raise IsolationError('ARM64 executable slice required')
        return p


@dataclass(frozen=True)
class Toolset:
    version: tuple
    cli: Executable
    editor: Executable

    def check(self):
        if (type(self.version) is not tuple or len(self.version) != 3
                or any(type(n) is not int or n < 0 for n in self.version)
                or self.version[0] not in {7, 8, 9, 10}):
            raise IsolationError('KiCad 7–10 explicit version evidence required')
        self.cli.check(); self.editor.check()


@dataclass(frozen=True)
class Request:
    role: str
    argv: tuple
    cwd: Path
    home: Path
    timeout_seconds: int
    executable_sha256: str
    expected_output: Path = None

    def environment(self):
        """An allowlist for the future authorized launcher, never inherited HOME."""
        return {'PATH':'/usr/bin:/bin', 'HOME':str(self.home),
                'CFFIXED_USER_HOME':str(self.home), 'TMPDIR':str(self.home/'tmp'),
                'XDG_CONFIG_HOME':str(self.home/'config'), 'XDG_CACHE_HOME':str(self.home/'cache'),
                'KICAD_CONFIG_HOME':str(self.home/'config'),
                'KICAD_DOCUMENTS_HOME':str(self.home/'documents'),
                'KICAD_DISABLE_UPDATE_CHECK':'1','LANG':'C','LC_ALL':'C'}


class SchematicWorkflow:
    def __init__(self, project, tools=None, approved_schematic_hashes=(), launcher=None,
                 xml_validator=validated_xml):
        self.project = project; self.tools = tools
        self.approved_schematic_hashes = frozenset(approved_schematic_hashes)
        self.launcher = launcher
        self.xml_validator = xml_validator

    def provision(self, data):
        """Install only an already reviewed fixture, never an invented empty file."""
        p=self.project;p.check()
        if p.current is None or p.dirty:raise IsolationError('Open project and clean text buffer required')
        if (not isinstance(data,bytes) or len(data)>8*1024*1024
                or hashlib.sha256(data).hexdigest() not in self.approved_schematic_hashes
                or not data.lstrip().startswith(b'(kicad_sch')):
            raise IsolationError('Only an explicitly reviewed schematic may be provisioned')
        path=p.store.project_file(p.current,p.current.name+'.kicad_sch')
        p.store.write(path,data)
        return path

    def schematic(self):
        p = self.project; p.check()
        if p.current is None or p.dirty:
            raise IsolationError('Open a project and save the text editor before KiCad operations')
        source = p.store.project_file(p.current, p.current.name+'.kicad_sch')
        info = source.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise IsolationError('Owned, singly linked schematic required')
        if source.stat().st_size > 8*1024*1024: raise IsolationError('Schematic size limit exceeded')
        data = p.store.read(source)
        if (hashlib.sha256(data).hexdigest() not in self.approved_schematic_hashes
                or not data.lstrip().startswith(b'(kicad_sch')):
            raise IsolationError('Schematic bytes need explicit resource review before native access')
        return source

    def _admit(self):
        if self.tools is None or self.launcher is None:
            raise IsolationError('External KiCad not qualified/authorized; no process launched')
        self.tools.check()
        return self.schematic()

    def _job(self):
        job = self.project.store.target('outputs', 'kicad-'+uuid.uuid4().hex)
        job.mkdir(mode=0o700); home = job/'home'; home.mkdir(mode=0o700)
        for leaf in ('tmp','config','cache','documents'):(home/leaf).mkdir(mode=0o700)
        return job, home

    def edit(self):
        if getattr(self,'editor_enabled',True) is not True:
            raise IsolationError('Editor execution is outside this GUI session grant')
        source = self._admit(); job, home = self._job()
        request = Request('schematic-editor', (str(self.tools.editor.path), str(source)),
                          source.parent, home, 300, self.tools.editor.sha256)
        self.project.busy = True
        try:
            result = self.launcher(request)
            if result.returncode != 0: raise IsolationError('Schematic editor did not exit normally')
        except BaseException:
            self.project.stop_with_draft()
            raise
        finally:
            self.project.busy = False
        # Editor saves may legitimately rewrite a schematic; never silently add
        # that new identity to an approved manifest. Preserve it for review.
        try: return self.schematic()
        except BaseException:
            self.project.stop_with_draft()
            raise

    def export(self, destination='netlist.xml'):
        source = self._admit()
        target = self.project.store.project_file(self.project.current, destination)
        if target.suffix != '.xml' or target.exists():
            raise IsolationError('New managed XML destination required')
        job, home = self._job(); output = job/'export.xml'
        request = Request('xml-export', (str(self.tools.cli.path), 'sch', 'export', 'netlist',
                          '--format', 'kicadxml', '-o', str(output), str(source)),
                          job, home, 60, self.tools.cli.sha256, output)
        self.project.busy = True
        try:
            result = self.launcher(request)
            if result.returncode != 0: raise IsolationError('KiCad XML export failed; diagnostics retained')
            output = self.project.store.check(output)
            if output.stat().st_size > MAX_XML: raise IsolationError('Oversized KiCad XML output')
            raw = self.project.store.read(output)
            self.xml_validator(raw)  # Default remains the original strict validator.
            if hashlib.sha256(self.project.store.read(source)).hexdigest() not in self.approved_schematic_hashes:
                raise IsolationError('Schematic changed during export; refusing stale output')
            self.project.store.write(target, raw)
            return target
        except BaseException:
            self.project.stop_with_draft()
            raise
        finally:
            self.project.busy = False
