"""Regression tests for the Project Explorer context menu (issue #509).

The menu is built from the tree's selection. A right-click on empty space
left the previous selection in place, so it opened the menu of a project the
user had not clicked, and "Remove Project" / "Rename Project" acted on it.
These drive the real Qt event sequence (mouse press, then the context-menu
event) and pin that:

  * empty space opens no menu, with or without a previous selection,
  * a project or file row opens its own menu and becomes the current item,
  * the keyboard Menu key still opens the menu of the current item.
"""
import pytest

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest

from configuration.Appconfig import Appconfig
from frontEnd.ProjectExplorer import ProjectExplorer

PROJECT_MENU = [
    "Rename Project", "Remove Project", "Refresh",
    "Snapshot Project", "Open Snapshots…",
]
FILE_MENU = ["Open", "Snapshot"]


@pytest.fixture
def explorer(qapp, tmp_path, monkeypatch):
    """A ProjectExplorer holding two projects, isolated from real state."""
    monkeypatch.setattr(Appconfig, "project_explorer", {})
    monkeypatch.setitem(
        Appconfig.dictPath, "path", str(tmp_path / ".projectExplorer.txt"))
    monkeypatch.setitem(Appconfig.current_project, "ProjectName", None)

    widget = ProjectExplorer()
    widget.resize(300, 600)
    widget.show()
    for name in ("projA", "projB"):
        proj_dir = tmp_path / name
        proj_dir.mkdir()
        (proj_dir / (name + ".proj")).write_text("")
        widget.addTreeNode(str(proj_dir), [name + ".proj"])
    qapp.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


@pytest.fixture
def shown_menus(monkeypatch):
    """Record the actions of every menu openMenu would pop up."""
    shown = []

    def fake_exec(menu, *args, **kwargs):
        shown.append([a.text() for a in menu.actions() if a.text()])

    monkeypatch.setattr(QtWidgets.QMenu, "exec", fake_exec)
    return shown


def _right_click(qapp, tree, point):
    """Press, context-menu event, release: what a real right-click sends."""
    viewport = tree.viewport()
    QTest.mousePress(viewport, QtCore.Qt.MouseButton.RightButton, pos=point)
    event = QtGui.QContextMenuEvent(
        QtGui.QContextMenuEvent.Reason.Mouse, point,
        viewport.mapToGlobal(point))
    QtWidgets.QApplication.sendEvent(viewport, event)
    QTest.mouseRelease(viewport, QtCore.Qt.MouseButton.RightButton, pos=point)
    qapp.processEvents()


def _menu_key(qapp, tree):
    """The keyboard context-menu event Qt sends to the focused tree."""
    rect = tree.inputMethodQuery(QtCore.Qt.InputMethodQuery.ImCursorRectangle)
    point = rect.center()
    event = QtGui.QContextMenuEvent(
        QtGui.QContextMenuEvent.Reason.Keyboard, point,
        tree.mapToGlobal(point))
    QtWidgets.QApplication.sendEvent(tree, event)
    qapp.processEvents()


def _row_point(tree, item):
    return tree.visualItemRect(item).center()


def _empty_point(tree):
    point = QtCore.QPoint(10, tree.viewport().height() - 5)
    assert not tree.indexAt(point).isValid()
    return point


def test_empty_space_after_selecting_a_project_opens_no_menu(
        qapp, explorer, shown_menus):
    tree = explorer.treewidget
    tree.setCurrentItem(tree.topLevelItem(0))

    _right_click(qapp, tree, _empty_point(tree))

    assert shown_menus == []
    assert tree.selectedItems() == []
    assert not tree.currentIndex().isValid()


def test_empty_space_with_no_selection_opens_no_menu(
        qapp, explorer, shown_menus):
    tree = explorer.treewidget
    tree.clearSelection()
    tree.setCurrentIndex(QtCore.QModelIndex())

    _right_click(qapp, tree, _empty_point(tree))

    assert shown_menus == []


def test_project_row_opens_its_own_menu(qapp, explorer, shown_menus):
    tree = explorer.treewidget
    tree.setCurrentItem(tree.topLevelItem(0))
    project_b = tree.topLevelItem(1)

    _right_click(qapp, tree, _row_point(tree, project_b))

    assert shown_menus == [PROJECT_MENU]
    # Remove/Rename read currentIndex(): it must be the clicked project.
    assert tree.currentItem() is project_b


def test_file_row_opens_the_file_menu(qapp, explorer, shown_menus):
    tree = explorer.treewidget
    project_a = tree.topLevelItem(0)
    project_a.setExpanded(True)
    qapp.processEvents()
    proj_file = project_a.child(0)

    _right_click(qapp, tree, _row_point(tree, proj_file))

    assert shown_menus == [FILE_MENU]
    assert tree.currentItem() is proj_file


def test_menu_key_opens_the_menu_of_the_current_project(
        qapp, explorer, shown_menus):
    tree = explorer.treewidget
    project_b = tree.topLevelItem(1)
    tree.setCurrentItem(project_b)

    _menu_key(qapp, tree)

    assert shown_menus == [PROJECT_MENU]
    assert tree.currentItem() is project_b


def test_left_click_on_empty_space_keeps_the_selection(qapp, explorer):
    tree = explorer.treewidget
    project_a = tree.topLevelItem(0)
    tree.setCurrentItem(project_a)

    QTest.mouseClick(tree.viewport(), QtCore.Qt.MouseButton.LeftButton,
                     pos=_empty_point(tree))
    qapp.processEvents()

    assert tree.currentItem() is project_a
