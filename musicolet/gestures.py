"""Right mouse button = a finger.

Musicolet is a touch app, so on Windows the right button stands in for the
finger and does everything a finger does on Android:

    short press            tap - play the song, open the album, follow the link
    press and hold         long-press - the action menu
    hold, then drag        pick the row up and move it
    drag up or down        scroll the list, with a flick that keeps going
    drag sideways on a row swipe it away (only where removal makes sense)
    drag sideways on a page turn to the next page, like a ViewPager

The left button is left alone: it selects, it opens on a double click, it
drags the way any other Windows list does.
"""
from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import (QEvent, QModelIndex, QObject, QPoint, Qt, QTimer,
                            Signal)
from PySide6.QtWidgets import QAbstractItemView, QWidget

LONG_PRESS_MS = 400          # how long the finger rests before it "holds"
MOVE_SLOP = 8                # px of travel before a press becomes a drag
SWIPE_COMMIT = 92            # px sideways that commits a row swipe
PAGE_COMMIT = 110            # px sideways that turns the page
FLICK_INTERVAL = 15          # ms between inertia steps
FLICK_FRICTION = 0.93        # how fast a flick dies down
FLICK_MIN = 12               # px/s below which the flick stops

(IDLE, PRESSED, HELD, SCROLLING, HSCROLLING, SWIPING, REORDERING,
 PAGING) = range(8)

# The right button is the finger. The left button belongs to Windows.
FINGER = Qt.MouseButton.RightButton


class _Velocity:
    """Keeps just enough recent motion to turn a release into a flick."""

    def __init__(self) -> None:
        self.samples: list[tuple[float, int]] = []

    def clear(self) -> None:
        self.samples.clear()

    def add(self, position: int) -> None:
        now = time.monotonic()
        self.samples.append((now, position))
        cutoff = now - 0.12
        while len(self.samples) > 2 and self.samples[0][0] < cutoff:
            self.samples.pop(0)

    def per_second(self) -> float:
        if len(self.samples) < 2:
            return 0.0
        (t0, p0), (t1, p1) = self.samples[0], self.samples[-1]
        span = t1 - t0
        if span <= 0.001:
            return 0.0
        return (p1 - p0) / span


class TouchEmulator(QObject):
    """Turns right-button activity over an item view into touch gestures."""

    tapped = Signal(QModelIndex)
    longPressed = Signal(QModelIndex, QPoint)
    swiped = Signal(QModelIndex, int)      # index, direction (-1 left, +1 right)
    reordered = Signal(int, int)           # source row, destination row
    emptyLongPressed = Signal(QPoint)
    paged = Signal(int)                    # -1 previous page, +1 next page

    def __init__(self, view: QAbstractItemView, *, swipe: bool = False,
                 reorder: bool = False, scroll: bool = True, page: bool = False,
                 parent: QObject | None = None) -> None:
        super().__init__(parent or view)
        self.view = view
        self.swipe_enabled = swipe
        self.reorder_enabled = reorder
        self.scroll_enabled = scroll
        self.page_enabled = page

        self._state = IDLE
        self._press_pos = QPoint()
        self._press_global = QPoint()
        self._last_pos = QPoint()
        self._row = -1
        self._target = -1
        self._velocity = _Velocity()
        self._flick_speed = 0.0
        # Rows can offer a drag handle; pressing it picks the row up at once,
        # which is how a list reorders under a finger.
        self.handle_test: Any = getattr(view, "on_handle", None)
        self._on_handle = False
        # Rows can also offer an options button; tapping it is the same thing
        # as holding the row, so it goes straight to the action menu.
        self.menu_test: Any = getattr(view, "on_menu_button", None)
        self._on_menu = False

        view.viewport().installEventFilter(self)
        # We drive the menu ourselves, so Qt must not pop its own.
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(LONG_PRESS_MS)
        self._timer.timeout.connect(self._fire_long_press)

        self._flick = QTimer(self)
        self._flick.setInterval(FLICK_INTERVAL)
        self._flick.timeout.connect(self._step_flick)

    # -- helpers ------------------------------------------------------------
    def _index(self) -> QModelIndex:
        return self.view.indexAt(self._press_pos)

    def _bar(self) -> Any:
        return self.view.verticalScrollBar()

    def _hbar(self) -> Any:
        return self.view.horizontalScrollBar()

    def _can_scroll(self) -> bool:
        bar = self._bar()
        return self.scroll_enabled and bar is not None and bar.maximum() > 0

    def _can_scroll_sideways(self) -> bool:
        bar = self._hbar()
        return self.scroll_enabled and bar is not None and bar.maximum() > 0

    def stop_flick(self) -> None:
        self._flick.stop()
        self._flick_speed = 0.0

    def _reset(self, repaint: bool = True) -> None:
        self._timer.stop()
        self._state = IDLE
        self._row = -1
        self._target = -1
        self._on_handle = False
        self._on_menu = False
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
            self._row = index.row()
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

    # -- inertia ------------------------------------------------------------
    def _start_flick(self) -> None:
        speed = -self._velocity.per_second()
        if abs(speed) < 60:
            return
        self._flick_speed = speed
        self._flick.start()

    def _step_flick(self) -> None:
        bar = self._bar()
        if bar is None or abs(self._flick_speed) < FLICK_MIN:
            self.stop_flick()
            return
        step = self._flick_speed * (FLICK_INTERVAL / 1000.0)
        before = bar.value()
        bar.setValue(int(round(before + step)))
        if bar.value() == before:          # hit the top or the bottom
            self.stop_flick()
            return
        self._flick_speed *= FLICK_FRICTION

    def _scroll_by(self, dy: int) -> None:
        bar = self._bar()
        if bar is not None:
            bar.setValue(bar.value() - dy)

    # -- the filter ---------------------------------------------------------
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()

        if kind == QEvent.Type.MouseButtonPress:
            if not (event.button() & FINGER):
                return False
            self.stop_flick()
            self._press_pos = event.position().toPoint()
            self._last_pos = self._press_pos
            self._press_global = event.globalPosition().toPoint()
            index = self._index()
            self._row = index.row() if index.isValid() else -1
            self._velocity.clear()
            self._velocity.add(self._press_pos.y())
            self._state = PRESSED
            self._on_handle = bool(
                self.reorder_enabled and self._row >= 0
                and self.handle_test is not None
                and self.handle_test(self._press_pos)
            )
            self._on_menu = bool(
                self._row >= 0 and self.menu_test is not None
                and self.menu_test(self._press_pos)
            )
            if not self._on_handle:
                self._timer.start()
            return True

        if kind == QEvent.Type.MouseMove:
            if self._state == IDLE or not (event.buttons() & FINGER):
                return False
            pos = event.position().toPoint()
            dx = pos.x() - self._press_pos.x()
            dy = pos.y() - self._press_pos.y()

            if self._state == PRESSED:
                if max(abs(dx), abs(dy)) < MOVE_SLOP:
                    return True
                self._timer.stop()
                if self._on_handle:
                    self._state = REORDERING
                elif abs(dy) >= abs(dx):
                    self._state = SCROLLING if self._can_scroll() else HELD
                elif self._can_scroll_sideways():
                    # Content that genuinely runs off the side scrolls under
                    # the finger; only a view with nowhere to go turns a page.
                    self._state = HSCROLLING
                elif self.swipe_enabled and self._row >= 0:
                    self._state = SWIPING
                elif self.page_enabled:
                    self._state = PAGING
                else:
                    self._state = HELD

            if self._state == SCROLLING:
                self._scroll_by(pos.y() - self._last_pos.y())
                self._velocity.add(pos.y())
            elif self._state == HSCROLLING:
                bar = self._hbar()
                if bar is not None:
                    step = pos.x() - self._last_pos.x()
                    # A right-to-left view counts its scroll the other way.
                    if self.view.layoutDirection() == Qt.LayoutDirection.RightToLeft:
                        step = -step
                    bar.setValue(bar.value() - step)
            elif self._state == SWIPING:
                self._set_swipe(dx)
            elif self._state == REORDERING:
                self._target = self._drop_row_at(pos)
                self._set_drop(self._target)
            self._last_pos = pos
            return True

        if kind == QEvent.Type.MouseButtonRelease:
            if not (event.button() & FINGER):
                return False
            state, row, target = self._state, self._row, self._target
            on_menu = self._on_menu
            released = event.position().toPoint()
            dx = released.x() - self._press_pos.x()
            index = self._index()
            global_pos = event.globalPosition().toPoint()
            self._reset()

            if state == PRESSED and index.isValid():
                if on_menu:
                    self.longPressed.emit(index, global_pos)
                else:
                    self.tapped.emit(index)
            elif state == SCROLLING:
                self._start_flick()
            elif state == SWIPING and abs(dx) >= SWIPE_COMMIT and index.isValid():
                self.swiped.emit(index, 1 if dx > 0 else -1)
            elif state == PAGING and abs(dx) >= PAGE_COMMIT:
                self.paged.emit(1 if dx > 0 else -1)
            elif state == REORDERING and row >= 0 and target >= 0:
                dst = target - 1 if target > row else target
                if dst != row and dst >= 0:
                    self.reordered.emit(row, dst)
            return True

        if kind in (QEvent.Type.MouseButtonDblClick, QEvent.Type.ContextMenu):
            # A quick double tap is just two taps, and the long-press already
            # opened the menu; never let Qt add its own on top.
            return True

        # A Leave must not abort anything: a real press grabs the mouse, so the
        # finger stays down even when the pointer slides off the widget.
        return False


class PageSwiper(QObject):
    """Right-drag sideways over a plain widget to turn to the next page."""

    paged = Signal(int)          # -1 previous, +1 next

    def __init__(self, widget: QWidget, parent: QObject | None = None) -> None:
        super().__init__(parent or widget)
        self.widget = widget
        self._pressed = False
        self._start = QPoint()
        widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress:
            if event.button() & FINGER:
                self._pressed = True
                self._start = event.position().toPoint()
                return True
            return False
        if kind == QEvent.Type.MouseButtonRelease and self._pressed:
            self._pressed = False
            if not (event.button() & FINGER):
                return False
            dx = event.position().toPoint().x() - self._start.x()
            dy = event.position().toPoint().y() - self._start.y()
            if abs(dx) >= PAGE_COMMIT and abs(dx) > abs(dy):
                self.paged.emit(1 if dx > 0 else -1)
            return True
        if kind == QEvent.Type.ContextMenu:
            return True
        return False


class TouchScroller(QObject):
    """Right-drag to scroll any plain scroll area, with the same flick."""

    def __init__(self, area: Any, parent: QObject | None = None) -> None:
        super().__init__(parent or area)
        self.area = area
        self._pressed = False
        self._last = QPoint()
        self._velocity = _Velocity()
        self._speed = 0.0
        area.viewport().installEventFilter(self)
        self._flick = QTimer(self)
        self._flick.setInterval(FLICK_INTERVAL)
        self._flick.timeout.connect(self._step)

    def _bar(self) -> Any:
        return self.area.verticalScrollBar()

    def _step(self) -> None:
        bar = self._bar()
        if bar is None or abs(self._speed) < FLICK_MIN:
            self._flick.stop()
            return
        before = bar.value()
        bar.setValue(int(round(before + self._speed * (FLICK_INTERVAL / 1000.0))))
        if bar.value() == before:
            self._flick.stop()
            return
        self._speed *= FLICK_FRICTION

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress:
            if not (event.button() & FINGER):
                return False
            self._flick.stop()
            self._pressed = True
            self._last = event.position().toPoint()
            self._velocity.clear()
            self._velocity.add(self._last.y())
            return True
        if kind == QEvent.Type.MouseMove and self._pressed:
            pos = event.position().toPoint()
            bar = self._bar()
            if bar is not None:
                bar.setValue(bar.value() - (pos.y() - self._last.y()))
            self._velocity.add(pos.y())
            self._last = pos
            return True
        if kind == QEvent.Type.MouseButtonRelease and self._pressed:
            self._pressed = False
            if not (event.button() & FINGER):
                return False
            speed = -self._velocity.per_second()
            if abs(speed) >= 60:
                self._speed = speed
                self._flick.start()
            return True
        if kind == QEvent.Type.ContextMenu:
            return True
        return False


class HoldRepeater(QObject):
    """Press and hold a button to repeat an action - how Musicolet seeks.

    A short press fires `tapped`; holding fires `held` every `interval` ms
    until the button is let go.
    """

    tapped = Signal()
    held = Signal()
    holdFinished = Signal()

    def __init__(self, button: QWidget, delay: int = 500, interval: int = 220,
                 parent: QObject | None = None) -> None:
        super().__init__(parent or button)
        self.button = button
        self._holding = False
        self._timer = QTimer(self)
        self._timer.setInterval(interval)
        self._timer.timeout.connect(self.held)
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(delay)
        self._delay.timeout.connect(self._begin)
        button.installEventFilter(self)

    def _begin(self) -> None:
        self._holding = True
        self.held.emit()
        self._timer.start()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress:
            if event.button() in (Qt.MouseButton.LeftButton,
                                  Qt.MouseButton.RightButton):
                self._holding = False
                self._delay.start()
            return False
        if kind == QEvent.Type.MouseButtonRelease:
            if event.button() in (Qt.MouseButton.LeftButton,
                                  Qt.MouseButton.RightButton):
                # Either button works here: a transport button that seeks when
                # you keep it down is ordinary player behaviour, not a gesture.
                self._delay.stop()
                self._timer.stop()
                if self._holding:
                    self._holding = False
                    self.holdFinished.emit()
                else:
                    self.tapped.emit()
                return True
            return False
        return False


def attach(view: QAbstractItemView, *, swipe: bool = False, reorder: bool = False,
           scroll: bool = True, page: bool = False) -> TouchEmulator:
    return TouchEmulator(view, swipe=swipe, reorder=reorder, scroll=scroll,
                         page=page)
