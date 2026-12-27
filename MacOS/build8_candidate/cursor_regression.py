"""Prepared native coverage; call only inside the freshly authorized GUI lane.

No toolbar is disabled, made immovable or permanently assigned another cursor.
The temporary event observer and input/cursor state are restored in finally.
"""
import json
from pathlib import Path


def exercise(window,app,evidence):
    from PyQt6 import QtCore,QtGui,QtWidgets
    result={'status':'FAIL','mouse_moves':0,'hover_moves':0,'cursor_operations':0,'toolbars':[]}
    bars=[window.topToolbar,window.lefttoolbar]
    old=[(bar,bar.hasMouseTracking(),bar.cursor()) for bar in bars];cursor=window.cursor()
    class Observer(QtCore.QObject):
        def eventFilter(self,obj,event):
            if event.type()==QtCore.QEvent.Type.MouseMove:result['mouse_moves']+=1
            if event.type()==QtCore.QEvent.Type.HoverMove:result['hover_moves']+=1
            return False
    observer=Observer()
    try:
        assert window.isVisible() and window.windowHandle().isExposed()
        for bar in bars:
            assert bar.isVisible() and bar.isMovable()
            option=QtWidgets.QStyleOptionToolBar();option.initFrom(bar);option.rect=bar.rect()
            option.features=QtWidgets.QStyleOptionToolBar.ToolBarFeature.Movable
            option.toolBarArea=window.toolBarArea(bar)
            if bar.orientation()==QtCore.Qt.Orientation.Horizontal:option.state|=QtWidgets.QStyle.StateFlag.State_Horizontal
            rect=bar.style().subElementRect(QtWidgets.QStyle.SubElement.SE_ToolBarHandle,option,bar)
            assert not rect.isEmpty()
            bar.setMouseTracking(True);bar.installEventFilter(observer)
            pos=QtCore.QPointF(rect.center());globalpos=QtCore.QPointF(bar.mapToGlobal(rect.center()))
            QtCore.QCoreApplication.sendEvent(bar,QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove,pos,globalpos,QtCore.Qt.MouseButton.NoButton,QtCore.Qt.MouseButton.NoButton,QtCore.Qt.KeyboardModifier.NoModifier))
            QtCore.QCoreApplication.sendEvent(bar,QtGui.QHoverEvent(QtCore.QEvent.Type.HoverMove,pos,QtCore.QPointF(-1,-1),QtCore.Qt.KeyboardModifier.NoModifier))
            assert bar.cursor().shape()==QtCore.Qt.CursorShape.SizeAllCursor
            result['toolbars'].append({'name':bar.objectName(),'movable':bar.isMovable(),'size_all_selected':True,'handle':[rect.x(),rect.y(),rect.width(),rect.height()]})
        image=QtGui.QImage(32,32,QtGui.QImage.Format.Format_ARGB32_Premultiplied);image.fill(QtGui.QColor('orange'))
        image.setColorSpace(QtGui.QColorSpace(QtGui.QColorSpace.NamedColorSpace.DisplayP3))
        assert image.colorSpace().isValid()
        cursors=[QtGui.QCursor(shape) for shape in (QtCore.Qt.CursorShape.SizeAllCursor,QtCore.Qt.CursorShape.WaitCursor,QtCore.Qt.CursorShape.BusyCursor,QtCore.Qt.CursorShape.BlankCursor)]
        cursors.append(QtGui.QCursor(QtGui.QPixmap.fromImage(image),4,4))
        for _ in range(12):
            for value in cursors:
                window.setCursor(value);app.processEvents();assert window.cursor().shape()==value.shape()
                result['cursor_operations']+=1
        assert result['mouse_moves']>=2 and result['hover_moves']>=2 and result['cursor_operations']==60
        result['status']='PASS'
    finally:
        for bar,tracking,previous in old:
            bar.removeEventFilter(observer);bar.setMouseTracking(tracking);bar.setCursor(previous)
        window.setCursor(cursor)
        (Path(evidence)/'cursor-regression.json').write_text(json.dumps(result,indent=2))
    return result
