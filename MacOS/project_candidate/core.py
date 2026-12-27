"""Project operations used by the actual candidate UI; no Qt or native tools.

The injected Store supplies existing ownership/path/atomic-write protections.
Closing persists first, then releases the buffer; no editor is hidden on failure.
"""
import json
from pathlib import Path
from .managed_files import digest, name
from .runtime_paths import IsolationError

TEXT_LIMIT = 16 * 1024 * 1024


class ProjectSession:
    def __init__(self, store):
        self.store = store
        self.workspace = store.target('projects')
        self.history = Path(store.runtime.writable('home','.esim','project-session.json'))
        self.current = None; self.document = None; self.text = ''; self.saved_text = ''
        self.recent = []; self.wrap = False; self.stopped = False; self.busy = False
        self.recovery_path = None; self.recovery_error = None
        self.history_version = None
        if self.history.exists():
            raw = store.read(self.history)
            data = json.loads(raw)
            if (type(data) is not dict or set(data) != {'schema','workspace','current','recent','wrap'}
                    or data['schema'] != 1 or data['workspace'] != str(self.workspace)
                    or type(data['recent']) is not list or len(data['recent']) > 20
                    or type(data['wrap']) is not bool):
                raise IsolationError('Unexpected project configuration')
            for item in data['recent']:
                if type(item) is not str:raise IsolationError('Invalid recent project')
                self.store.project(Path(item))
            if data['current'] is not None:
                self.store.project(Path(data['current']))
            self.recent = list(dict.fromkeys(data['recent'])); self.wrap = data['wrap']
            self.history_version = digest(raw)
        # A persisted current path is evidence, not automatic restoration authority.

    def check(self):
        if self.stopped:raise IsolationError('Session stopped after persistence failure; preserve evidence')
        if self.busy:raise IsolationError('Reentrant project transition refused')

    @property
    def dirty(self):
        return self.document is not None and self.text != self.saved_text

    def _persist(self, current, recent=None, wrap=None):
        recent = self.recent if recent is None else recent
        wrap = self.wrap if wrap is None else wrap
        data = {'schema':1,'workspace':str(self.workspace),'current':str(current) if current else None,
                'recent':recent,'wrap':wrap}
        try:
            version = self.store.write(self.history,json.dumps(data,sort_keys=True).encode(),
                                       expected=self.history_version)
        except (OSError,ValueError,RuntimeError):
            self.stop_with_draft()
            raise
        self.history_version = version; self.recent = list(recent); self.wrap = wrap

    def stop_with_draft(self):
        self.stopped = True
        if self.dirty:
            try:self.recovery_path = self.store.autosave(self.document,self.text)
            except (OSError,ValueError,RuntimeError) as error:self.recovery_error = str(error)

    def choose_workspace(self, path):
        self.check()
        if Path(self.store.runtime.require_project(path)) != self.workspace:
            raise IsolationError('Only this isolated managed workspace is permitted')
        self._persist(self.current)
        return self.workspace

    def _activate(self, directory):
        project = self.store.project(directory)
        anchor = self.store.project_file(project,project.name+'.proj')
        if self.store.read(anchor) != ('schematicFile '+project.name+'.kicad_sch\n').encode():
            raise IsolationError('Unsupported project metadata')
        recent = [str(project)]+[p for p in self.recent if p != str(project)]
        self._persist(project,recent[:20])
        self.current = project
        return project

    def create(self, label):
        self.check()
        if self.current is not None:raise IsolationError('Close the active project first')
        self.busy = True
        try:return self._activate(self.store.create_project(name(label)))
        finally:self.busy = False

    def open(self, directory):
        self.check()
        if self.current is not None:raise IsolationError('Close the active project first')
        self.busy = True
        try:return self._activate(directory)
        finally:self.busy = False

    def projects(self):
        self.check(); result = []
        for path in sorted(self.workspace.iterdir()):
            self.store.project(path)  # Unexpected foreign/symlink entry is not silently skipped.
            result.append(path)
        return result

    def files(self):
        self.check()
        if self.current is None:return []
        project = self.store.project(self.current); result = []
        for path in sorted(project.iterdir()):
            if path.name == '.esim-project.json':continue
            self.store.project_file(project,path.name)
            if not path.is_file():raise IsolationError('Nested/special project resources outside text scope')
            result.append(path.name)
        return result

    def _text_path(self, leaf):
        if self.current is None:raise IsolationError('No active project')
        leaf = name(leaf)
        if Path(leaf).suffix not in {'.txt','.cir'}:
            raise IsolationError('Only text and SPICE input text may be edited; tools remain disabled')
        return self.store.project_file(self.current,leaf)

    def new_file(self, leaf):
        self.check()
        if self.dirty:raise IsolationError('Save or close the current buffer first')
        path = self._text_path(leaf); self.store.write(path,b'')
        return self.open_file(leaf)

    def open_file(self, leaf):
        self.check()
        if self.dirty:raise IsolationError('Unsaved buffer must be saved or explicitly closed')
        document, raw = self.store.document(self._text_path(leaf),max_bytes=TEXT_LIMIT)
        text = raw.decode('utf-8')  # Decode before replacing a live buffer.
        self.document = document; self.text = self.saved_text = text
        return text

    def edit(self, text):
        self.check()
        if self.document is None or type(text) is not str:raise IsolationError('No editable buffer')
        if len(text.encode('utf-8')) > TEXT_LIMIT:raise IsolationError('Text limit exceeded')
        self.text = text

    def save(self):
        self.check()
        if self.document is None:raise IsolationError('No editable buffer')
        self._text_path(self.document.path.name)
        try:self.document.save(self.text.encode('utf-8'))
        except (OSError,ValueError,RuntimeError):
            self.stop_with_draft()
            raise
        self.saved_text = self.text
        return True

    def set_wrap(self, enabled):
        self.check()
        if type(enabled) is not bool:raise IsolationError('Invalid editor preference')
        self._persist(self.current,wrap=enabled)

    def close(self, decision='cancel'):
        self.check()
        if self.current is None:return True
        if self.dirty:
            if decision == 'cancel':return False
            if decision == 'save':self.save()  # Save failure preserves buffer/project.
            elif decision != 'discard':raise IsolationError('Explicit save/discard/cancel required')
        self.busy = True
        try:
            self._persist(None)  # History failure latches STOP before any UI/buffer teardown.
            self.current = None; self.document = None; self.text = self.saved_text = ''
            return True
        finally:self.busy = False
