"""Right mouse button = a finger on Android.

Musicolet is a touch app, so on Windows the right button stands in for the
finger: a short right-click is a tap, holding it is a long-press, dragging it
sideways is a swipe and dragging it up or down reorders. The left button keeps
its ordinary Windows behaviour (click to select, double-click to open).
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import (QEvent, QModelIndex, QObject, QPoint, Qt, QTimer,
                            Signal)
from PySide6.QtWidgets import QAbstractItemView

LONG_PRESS_MS = 400          # how long the finger rests before it "holds"
MOVE_SLOP = 8                # px of travel before a press becomes a drag
SWIPE_COMMIT = 92            # px sideways that commits the swipe

IDLE, PRESSED, HELD, SWIPING, REORDERING = range(5)


class TouchEmulator(QObject):
    """Turns right-button mouse activity into touch-style gestures."""

    tapped = Signal(QModelIndex)
    longPressed = Signal(QModelIndex, QPoint)
    swiped = Signal(QModelIndex, int)      # index, direction (-1 left, +1 right)
    reordered = Signal(int, int)           # source row, destination row
    emptyLongPressed = Signal(QPoint)

    def __init__(self, view: QAbstractItemView, *, swipe: bool = False,
                 reorder: bool = False, parent: QObject | None = None) -> None:
        super().__init__(parent or view)
        self.view = view
        self.swipe_enabled = swipe
        self.reorder_enabled = reorder
        self._state = IDLE
        self._press_pos = QPoint()
        self._press_global = QPoint()
        self._row = -1
        self._target = -1
        view.viewport().installEventFilter(self)
        # We drive the menu ourselves, so Qt must not pop its own.
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(LONG_PRESS_MS)
        self._timer.timeout.connect(self._fire_long_press)

    # -- helpers ------------------------------------------------------------
    def _index(self) -> QModelIndex:
        return self.view.indexAt(self._press_pos)

    def _reset(self, repaint: bool = True) -> None:
        self._timer.stop()
        self._state = IDLE
        self._row = -1
        self._target = -1
        delegate = self.view.itemDelegate()
        if repaint and delegate is not None:
            if hasattr(delegate, "swipe_row"):
                delegate.swipe_row = -1
                delegate.swipe_dx = 0
            if hasattr(delegate, "drop_row"):
                delegate.drop_row = -1
            self.view.viewport().update()

    def _fire_long_press(self) -> None:
        if self._state != PRESSED:
            return
        self._state = HELD
        index = self._index()
        if index.isValid():
            self.longPressed.emit(index, self._press_global)
        else:
            self.emptyLongPressed.emit(self._press_global)

    def _set_swipe(self, dx: int) -> None:
        delegate = self.view.itemDelegate()
        if delegate is not None and hasattr(delegate, "swipe_row"):
            delegate.swipe_row = self._row
            delegate.swipe_dx = dx
            self.view.viewport().update()

    def _set_drop(self, row: int) -> None:
        delegate = self.view.itemDelegate()
        if delegate is not None and hasattr(delegate, "drop_row"):
            delegate.drop_row = row
            self.view.viewport().update()

    def _drop_row_at(self, pos: QPoint) -> int:
        index = self.view.indexAt(pos)
        if not index.isValid():
            model = self.view.model()
            return model.rowCount() if model is not None else -1
        rect = self.view.visualRect(index)
        row = index.row()
        return row + 1 if pos.y() > rect.center().y() else row

    # -- the filter ---------------------------------------------------------
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()

        if kind == QEvent.Type.MouseButtonPress:
            if event.button() != Qt.MouseButton.RightButton:
                return False
            self._press_pos = event.position().toPoint()
            self._press_global = event.globalPosition().toPoint()
            index = self._index()
            self._row = index.row() if index.isValid() else -1
            self._state = PRESSED
            self._timer.start()
            return True

        if kind == QEvent.Type.MouseMove:
            if self._state == IDLE or not (event.buttons() & Qt.MouseButton.RightButton):
                return False
            pos = event.position().toPoint()
            dx = pos.x() - self._press_pos.x()
            dy = pos.y() - self._press_pos.y()
            if self._state == PRESSED:
                if max(abs(dx), abs(dy)) < MOVE_SLOP:
                    return True
                self._timer.stop()
                if abs(dx) > abs(dy) and self.swipe_enabled and self._row >= 0:
                    self._state = SWIPING
                elif abs(dy) >= abs(dx) and self.reorder_enabled and self._row >= 0:
                    self._state = REORDERING
                else:
                    self._state = HELD      # nothing to drag; swallow the gesture
                    return True
            if self._state == SWIPING:
                self._set_swipe(dx)
            elif self._state == REORDERING:
                self._target = self._drop_row_at(pos)
                self._set_drop(self._target)
            return True

        if kind == QEvent.Type.MouseButtonRelease:
            if event.button() != Qt.MouseButton.RightButton:
                return False
            state, row, target = self._state, self._row, self._target
            dx = event.position().toPoint().x() - self._press_pos.x()
            index = self._index()
            self._reset()
            if state == PRESSED and index.isValid():
                self.tapped.emit(index)
            elif state == SWIPING and abs(dx) >= SWIPE_COMMIT and index.isValid():
                self.swiped.emit(index, 1 if dx > 0 else -1)
            elif state == REORDERING and row >= 0 and target >= 0:
                dst = target - 1 if target > row else target
                if dst != row and dst >= 0:
                    self.reordered.emit(row, dst)
            return True

        if kind == QEvent.Type.ContextMenu:
            # The long-press already opened the menu; never let Qt open another.
            return True

        if kind == QEvent.Type.Leave and self._state != IDLE:
            self._reset()
            return False

        return False


def attach(view: QAbstractItemView, *, swipe: bool = False,
           reorder: bool = False) -> TouchEmulator:
    return TouchEmulator(view, swipe=swipe, reorder=reorder)
