"""Small actual Qt project/editor panel; native tools and arbitrary pickers absent."""
from PyQt6 import QtCore, QtWidgets
from .runtime_paths import IsolationError


class ProjectPanel(QtWidgets.QDockWidget):
    def __init__(self, window, session):
        super().__init__('Managed project workspace',window)
        self.session = session; self.setObjectName('managedProjectWorkspace')
        body=QtWidgets.QWidget(); layout=QtWidgets.QVBoxLayout(body)
        self.title=QtWidgets.QLabel();layout.addWidget(self.title)
        row=QtWidgets.QHBoxLayout();layout.addLayout(row)
        for title,callback in [('Workspace',self.workspace),('New project',self.new_project),
                               ('Open project',self.open_project),('New text file',self.new_file),
                               ('Save',self.save),('Close project',self.close_project)]:
            button=QtWidgets.QPushButton(title);button.clicked.connect(lambda checked=False,f=callback:self.invoke(f));row.addWidget(button)
        self.files=QtWidgets.QListWidget();self.files.itemDoubleClicked.connect(lambda item:self.invoke(lambda:self.open_file(item.text())))
        self.files.itemClicked.connect(lambda item:self.invoke(lambda:self.open_file(item.text())))
        layout.addWidget(self.files)
        self.editor=QtWidgets.QPlainTextEdit();self.editor.textChanged.connect(self.changed);layout.addWidget(self.editor)
        self.editor.setObjectName('managedTextEditor')
        self.editor.setPlaceholderText('Create or select a .txt or .cir file to start editing')
        self.wrap=QtWidgets.QCheckBox('Wrap text');self.wrap.setChecked(session.wrap)
        self.wrap.toggled.connect(lambda value:self.invoke(lambda:self.set_wrap(value)));layout.addWidget(self.wrap)
        self.setWidget(body);self.refresh()

    def invoke(self, operation):
        try:return operation()
        except (OSError,ValueError,RuntimeError) as error:
            QtWidgets.QMessageBox.critical(self,'Project operation stopped',str(error))
            # Do not refresh/clear the editor after failure. Persistence errors
            # leave the exact buffer visible and prohibit further project actions.
            if self.session.stopped:self.title.setText('STOPPED — preserve this buffer and diagnostics')
            return False

    def refresh(self, focus_editor=False):
        s=self.session
        current=s.document.path.name if s.document is not None else None
        self.title.setText(('Project: '+s.current.name+' — '+('Editing: '+current if current else 'Select a text file')) if s.current else 'Managed project workspace')
        self.title.setToolTip(str(s.current or s.workspace))
        self.files.blockSignals(True)
        self.files.clear();self.files.addItems(s.files())
        for index in range(self.files.count()):
            item=self.files.item(index)
            if not item.text().endswith(('.txt','.cir')):
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEnabled)
            if item.text()==current:self.files.setCurrentItem(item)
        self.files.blockSignals(False)
        self.editor.blockSignals(True);self.editor.setPlainText(s.text);self.editor.blockSignals(False)
        self.editor.setReadOnly(s.document is None)
        self.editor.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth if s.wrap else QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        if focus_editor and s.document is not None:
            self.editor.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)

    def workspace(self):
        # A reviewed in-window selection, never a personal-directory chooser.
        path,ok=QtWidgets.QInputDialog.getItem(self,'Workspace','Isolated workspace:',[str(self.session.workspace)],0,False)
        if ok:self.session.choose_workspace(path)

    def new_project(self):
        label,ok=QtWidgets.QInputDialog.getText(self,'New project','Project name:')
        if ok:self.session.create(label);self.refresh()

    def open_project(self):
        paths=self.session.projects()
        if not paths:
            QtWidgets.QMessageBox.information(self,'Open project','No managed projects yet.');return
        label,ok=QtWidgets.QInputDialog.getItem(self,'Open project','Managed projects:',[p.name for p in paths],0,False)
        if ok:self.session.open(self.session.workspace/label);self.refresh()

    def new_file(self):
        leaf,ok=QtWidgets.QInputDialog.getText(self,'New text file','Filename (.txt or .cir):')
        if ok:self.session.new_file(leaf);self.refresh(focus_editor=True)

    def open_file(self, leaf):
        if self.session.document is not None and self.session.document.path.name==leaf:
            self.editor.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
            return
        self.session.open_file(leaf);self.refresh(focus_editor=True)

    def changed(self):
        try:self.session.edit(self.editor.toPlainText())
        except (OSError,ValueError,RuntimeError) as error:
            # Do not save stale model text after the visible editor was refused.
            self.session.stopped=True;self.editor.setReadOnly(True)
            self.title.setText('STOPPED — copy/recover the visible buffer before exiting')
            QtWidgets.QMessageBox.critical(self,'Editor stopped',str(error))

    def save(self):
        self.session.save()
        self.editor.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)

    def set_wrap(self, value):
        self.session.set_wrap(value)
        self.editor.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.WidgetWidth if value else QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)

    def close_project(self):
        choice='cancel'
        if self.session.dirty:
            B=QtWidgets.QMessageBox.StandardButton
            reply=QtWidgets.QMessageBox.question(self,'Unsaved changes','Save changes before closing?',B.Save|B.Discard|B.Cancel,B.Cancel)
            choice={B.Save:'save',B.Discard:'discard',B.Cancel:'cancel'}.get(reply,'cancel')
        result=self.session.close(choice)
        if result:self.refresh()  # Only committed close may clear the editor.
        return result

    def closeEvent(self,event):
        # Closing the dock is subject to the same save/cancel/history transaction.
        if self.invoke(self.close_project):event.accept()
        else:event.ignore()
