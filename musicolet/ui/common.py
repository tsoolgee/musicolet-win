"""Shared view models, delegates and small widgets.

Everything here is written to work in a right-to-left layout: the delegates
paint from the leading edge rather than from a hard-coded left.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from typing import Any, Iterable, Sequence

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QPoint, QRect, QRectF,
                            QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient,
                           QPainter, QPainterPath, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGraphicsDropShadowEffect,
                               QHBoxLayout, QLabel, QListView, QSlider, QStyle,
                               QStyledItemDelegate, QToolButton, QVBoxLayout,
                               QWidget)

from .. import icons
from ..library import Group
from ..playback import format_time
from ..strings import T
from ..tags import art_path

# ---------------------------------------------------------------------------
# Album art

_ART_CACHE: dict[tuple[str, int, int, int], QPixmap] = {}
_PLACEHOLDER_COLORS = [
    ("#5b6b8c", "#39435a"), ("#8c5b6b", "#5a3943"), ("#5b8c6b", "#395a43"),
    ("#8c7f5b", "#5a5139"), ("#6b5b8c", "#43395a"), ("#5b8c8c", "#395a5a"),
    ("#8c6b5b", "#5a4339"), ("#7a8c5b", "#4d5a39"),
]


def _corner_path(width: float, height: float, radius: float,
                 top_only: bool = False) -> QPainterPath:
    """A rounded rectangle, optionally rounded along the top edge only."""
    path = QPainterPath()
    if not top_only:
        path.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
        return path
    r = min(radius, width / 2, height / 2)
    path.moveTo(0, height)
    path.lineTo(0, r)
    path.quadTo(0, 0, r, 0)
    path.lineTo(width - r, 0)
    path.quadTo(width, 0, width, r)
    path.lineTo(width, height)
    path.closeSubpath()
    return path


def rounded(pm: QPixmap, size: int, radius: int, top_only: bool = False,
            height: int | None = None) -> QPixmap:
    """Scale-crop to a box and round the corners."""
    height = height or size
    scaled = pm.scaled(size, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - size) // 2)
    y = max(0, (scaled.height() - height) // 2)
    scaled = scaled.copy(x, y, size, height)
    out = QPixmap(size, height)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setClipPath(_corner_path(size, height, radius, top_only))
    p.drawPixmap(0, 0, scaled)
    p.end()
    return out


def placeholder_art(seed: str, size: int, radius: int, top_only: bool = False,
                    height: int | None = None) -> QPixmap:
    height = height or size
    digest = hashlib.md5(seed.encode("utf-8", "ignore")).digest()
    top, bottom = _PLACEHOLDER_COLORS[digest[0] % len(_PLACEHOLDER_COLORS)]
    pm = QPixmap(size, height)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, size, height)
    grad.setColorAt(0, QColor(top))
    grad.setColorAt(1, QColor(bottom))
    p.fillPath(_corner_path(size, height, radius, top_only), QBrush(grad))
    inner = int(min(size, height) * 0.5)
    note = icons.pixmap("song", "#ffffff", inner, 2.0)
    p.setOpacity(0.30)
    p.drawPixmap((size - inner) // 2, (height - inner) // 2, note)
    p.end()
    return pm


def art_pixmap(art_key: str, size: int, radius: int = 6, seed: str = "",
               top_only: bool = False, height: int | None = None) -> QPixmap:
    key = (art_key or ("ph:" + seed), size, radius * 100 + (1 if top_only else 0),
           height or size)
    cached = _ART_CACHE.get(key)
    if cached is not None:
        return cached
    pm: QPixmap | None = None
    path = art_path(art_key)
    if path is not None:
        raw = QPixmap(str(path))
        if not raw.isNull():
            pm = rounded(raw, size, radius, top_only, height)
    if pm is None:
        pm = placeholder_art(seed or art_key or "?", size, radius, top_only, height)
    if len(_ART_CACHE) > 900:
        _ART_CACHE.clear()
    _ART_CACHE[key] = pm
    return pm


def clear_art_cache() -> None:
    _ART_CACHE.clear()


# ---------------------------------------------------------------------------
# Song list

TITLE_ROLE = Qt.ItemDataRole.UserRole + 1
ROW_ROLE = Qt.ItemDataRole.UserRole + 2
ID_ROLE = Qt.ItemDataRole.UserRole + 3


class SongListModel(QAbstractListModel):
    def __init__(self, rows: Sequence[sqlite3.Row] | None = None,
                 numbered: bool = False) -> None:
        super().__init__()
        self.rows: list[Any] = list(rows or [])
        self.numbered = numbered
        self.playing_id: int | None = None
        self.playing_position: int = -1     # used by the queue view
        self.selection_mode = False
        self.selected: set[int] = set()     # row numbers, not song ids

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        row = self.rows[index.row()]
        if role == ROW_ROLE:
            return row
        if role == ID_ROLE:
            return int(row["id"])
        if role in (Qt.ItemDataRole.DisplayRole, TITLE_ROLE):
            return row["title"]
        if role == Qt.ItemDataRole.ToolTipRole:
            return row["path"]
        return None

    def set_rows(self, rows: Sequence[Any]) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.selected = {r for r in self.selected if r < len(self.rows)}
        self.endResetModel()

    def refresh_rows(self) -> None:
        if self.rows:
            self.dataChanged.emit(self.index(0), self.index(len(self.rows) - 1),
                                  [Qt.ItemDataRole.DisplayRole])

    def ids(self) -> list[int]:
        return [int(r["id"]) for r in self.rows]

    def row_at(self, index: int) -> Any | None:
        if 0 <= index < len(self.rows):
            return self.rows[index]
        return None

    def set_playing(self, song_id: int | None, position: int = -1) -> None:
        self.playing_id = song_id
        self.playing_position = position
        if self.rows:
            top = self.index(0)
            bottom = self.index(len(self.rows) - 1)
            self.dataChanged.emit(top, bottom, [Qt.ItemDataRole.DisplayRole])


class SongDelegate(QStyledItemDelegate):
    """A song row, laid out the way layout_item_song lays it out in the APK.

    Leading edge first: the drag handle, whose own description in the APK
    reads "hold from here and drag up/down to change order", then 50dp of
    album art, the title at 16sp over a smaller second line, and on the
    trailing edge the duration and the options button. A row ticked in
    multi-select shows the tick over the artwork, as it does on Android.
    """

    ART = 50
    HANDLE = 30
    MENU = 32
    GAP = 12

    def __init__(self, theme: Any, parent: QWidget | None = None,
                 art: bool = True, numbered: bool = False) -> None:
        super().__init__(parent)
        self.theme = theme
        self.art = art
        self.numbered = numbered
        self.row_height = 64
        self.art_size = self.ART
        self.swipe_row = -1
        self.swipe_dx = 0
        self.swipe_label = T.swipe_remove
        self.drop_row = -1
        self.handle = False          # queue rows get a drag handle
        self.handle_width = self.HANDLE
        self.menu_width = self.MENU

    def sizeHint(self, option: Any, index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(320, self.row_height)

    @staticmethod
    def slot(rect: QRect, offset: int, width: int, rtl: bool) -> QRect:
        """A sub-rectangle `offset` px in from the leading edge."""
        x = rect.right() - offset - width + 1 if rtl else rect.left() + offset
        return QRect(x, rect.top(), width, rect.height())

    def paint(self, painter: QPainter, option: Any, index: QModelIndex) -> None:  # noqa: N802
        row = index.data(ROW_ROLE)
        if row is None:
            return
        model = index.model()
        rtl = option.direction == Qt.LayoutDirection.RightToLeft
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = option.rect.adjusted(4, 1, -4, -1)

        if index.row() == self.swipe_row and self.swipe_dx:
            self._paint_swipe_backdrop(painter, rect)
            painter.translate(self.swipe_dx, 0)

        state = option.state
        selected = bool(state & QStyle.StateFlag.State_Selected)
        hovered = bool(state & QStyle.StateFlag.State_MouseOver)
        ticked = (getattr(model, "selection_mode", False)
                  and index.row() in model.selected)

        is_playing = False
        if getattr(model, "playing_position", -1) >= 0:
            is_playing = index.row() == model.playing_position
        elif getattr(model, "playing_id", None) is not None:
            is_playing = int(row["id"]) == model.playing_id

        if ticked or selected:
            self._fill(painter, rect, self.theme.c("selected"))
        elif hovered or (index.row() == self.swipe_row and self.swipe_dx):
            self._fill(painter, rect, self.theme.c("hover") if hovered
                       else self.theme.c("surface2"))

        lead = 4
        if self.handle:
            grip = self.slot(rect, lead, self.HANDLE, rtl)
            painter.drawPixmap(
                grip.left() + (self.HANDLE - 18) // 2,
                rect.top() + (rect.height() - 18) // 2,
                icons.pixmap("list", self.theme.c("text_faint"), 18, 2.0),
            )
            lead += self.HANDLE

        if self.numbered:
            painter.setPen(QColor(self.theme.c("accent") if is_playing
                                  else self.theme.c("text_faint")))
            painter.setFont(self._font(painter, 9.5))
            painter.drawText(
                self.slot(rect, lead, 24, rtl),
                int(Qt.AlignmentFlag.AlignVCenter |
                    (Qt.AlignmentFlag.AlignLeft if rtl else Qt.AlignmentFlag.AlignRight)),
                str(index.row() + 1),
            )
            lead += 30

        if self.art:
            pm = art_pixmap(row["art_key"], self.ART, 6,
                            seed=(row["album"] or row["title"] or ""))
            art_rect = self.slot(rect, lead, self.ART, rtl)
            top = rect.top() + (rect.height() - self.ART) // 2
            painter.drawPixmap(art_rect.left(), top, pm)
            if ticked or is_playing:
                path = QPainterPath()
                path.addRoundedRect(
                    QRectF(art_rect.left(), top, self.ART, self.ART), 6, 6)
                painter.fillPath(path, QColor(0, 0, 0, 150))
                glyph = "check" if ticked else "equalizer"
                painter.drawPixmap(art_rect.left() + (self.ART - 24) // 2,
                                   top + (self.ART - 24) // 2,
                                   icons.pixmap(glyph, self.theme.c("accent"), 24, 2.0))
            lead += self.ART + self.GAP

        duration = format_time(int(row["duration"]) * 1000)
        small = self._font(painter, 9.0)
        dur_width = QFontMetrics(small).horizontalAdvance(duration) + 12
        trail = dur_width + self.MENU
        text_width = max(24, rect.width() - lead - trail - 4)
        text_align = (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)

        title_font = self._font(painter, 12.0, bold=is_playing)
        painter.setFont(title_font)
        painter.setPen(QColor(self.theme.c("accent") if is_playing
                              else self.theme.c("text")))
        fm = QFontMetrics(title_font)
        title_rect = self.slot(rect, lead, text_width, rtl)
        title_rect.setTop(rect.top() + 9)
        title_rect.setHeight(fm.height())
        painter.drawText(title_rect, int(text_align | Qt.AlignmentFlag.AlignVCenter),
                         fm.elidedText(row["title"] or row["filename"],
                                       Qt.TextElideMode.ElideRight, text_width))

        painter.setFont(small)
        painter.setPen(QColor(self.theme.c("text_dim")))
        fm2 = QFontMetrics(small)
        parts = [p for p in (row["artist"], row["album"]) if p]
        subtitle = "  ·  ".join(parts) or os.path.basename(row["folder"])
        sub_rect = self.slot(rect, lead, text_width, rtl)
        sub_rect.setTop(rect.top() + 9 + fm.height())
        sub_rect.setHeight(fm2.height())
        painter.drawText(sub_rect, int(text_align | Qt.AlignmentFlag.AlignVCenter),
                         fm2.elidedText(subtitle, Qt.TextElideMode.ElideRight,
                                        text_width))

        painter.setPen(QColor(self.theme.c("text_faint")))
        dur_rect = self.slot(rect, rect.width() - trail, dur_width, rtl)
        painter.drawText(
            dur_rect,
            int(Qt.AlignmentFlag.AlignVCenter |
                (Qt.AlignmentFlag.AlignLeft if rtl else Qt.AlignmentFlag.AlignRight)),
            duration,
        )

        menu_rect = self.slot(rect, rect.width() - self.MENU, self.MENU, rtl)
        painter.drawPixmap(
            menu_rect.left() + (self.MENU - 18) // 2,
            rect.top() + (rect.height() - 18) // 2,
            icons.pixmap("more", self.theme.c("text_faint"), 18, 2.0),
        )
        painter.restore()

        if self.drop_row >= 0:
            self._paint_drop_line(painter, option, index)

    # -- painting helpers ---------------------------------------------------
    def _paint_swipe_backdrop(self, painter: QPainter, rect: QRect) -> None:
        strength = min(1.0, abs(self.swipe_dx) / 96.0)
        colour = QColor("#c2372f")
        colour.setAlphaF(0.35 + 0.5 * strength)
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 8, 8)
        painter.fillPath(path, colour)
        trash = icons.pixmap("delete", "#ffffff", 20, 2.0)
        y = rect.top() + (rect.height() - 20) // 2
        painter.drawPixmap(rect.left() + 16, y, trash)
        painter.drawPixmap(rect.right() - 36, y, trash)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(self._font(painter, 9.0, bold=True))
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), self.swipe_label)

    def _paint_drop_line(self, painter: QPainter, option: Any,
                         index: QModelIndex) -> None:
        rect = option.rect
        model = index.model()
        last = model.rowCount() - 1 if model is not None else -1
        y = None
        if index.row() == self.drop_row:
            y = rect.top()
        elif self.drop_row > last and index.row() == last:
            y = rect.bottom()
        if y is None:
            return
        painter.save()
        pen = painter.pen()
        pen.setColor(QColor(self.theme.c("accent")))
        pen.setWidth(3)
        painter.setPen(pen)
        painter.drawLine(rect.left() + 6, y, rect.right() - 6, y)
        painter.restore()

    @staticmethod
    def _fill(painter: QPainter, rect: QRect, color: str) -> None:
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 8, 8)
        painter.fillPath(path, QColor(color))

    @staticmethod
    def _font(painter: QPainter, size: float, bold: bool = False) -> QFont:
        f = QFont(painter.font())
        f.setPointSizeF(size)
        f.setBold(bold)
        return f


class SongListView(QListView):
    """List of songs. Left button behaves like Windows, right button like a finger."""

    playRequested = Signal(int)          # row position
    contextRequested = Signal(QPoint)
    selectionChanged = Signal(int)       # how many rows are ticked

    def __init__(self, theme: Any, numbered: bool = False, art: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.song_model = SongListModel(numbered=numbered)
        self.setModel(self.song_model)
        self.delegate = SongDelegate(theme, self, art=art, numbered=numbered)
        self.setItemDelegate(self.delegate)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._anchor_row = -1
        self.doubleClicked.connect(lambda idx: self.playRequested.emit(idx.row()))
        # While the contextual bar is up, a left click ticks the row - the same
        # thing a checkbox column would do in any Windows list.
        self.clicked.connect(self._left_clicked)

    def set_rows(self, rows: Sequence[Any]) -> None:
        self.song_model.set_rows(rows)

    def rows(self) -> list[Any]:
        return self.song_model.rows

    def selected_positions(self) -> list[int]:
        return sorted(i.row() for i in self.selectionModel().selectedIndexes())

    def selected_rows(self) -> list[Any]:
        return [self.song_model.rows[i] for i in self.selected_positions()]

    def selected_ids(self) -> list[int]:
        return [int(r["id"]) for r in self.selected_rows()]

    def all_ids(self) -> list[int]:
        return self.song_model.ids()

    def select_row(self, row: int) -> None:
        if 0 <= row < self.song_model.rowCount():
            index = self.song_model.index(row)
            self.setCurrentIndex(index)

    def _left_clicked(self, index: QModelIndex) -> None:
        if self.selection_mode and index.isValid():
            self.toggle_row(index.row())

    def on_handle(self, pos: QPoint) -> bool:
        """True when a press landed on a row-s drag handle, on the leading edge."""
        if not self.delegate.handle:
            return False
        index = self.indexAt(pos)
        if not index.isValid():
            return False
        rect = self.visualRect(index)
        width = self.delegate.handle_width + 6
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            return pos.x() >= rect.right() - width
        return pos.x() <= rect.left() + width

    def on_menu_button(self, pos: QPoint) -> bool:
        """True when a press landed on the row-s options button."""
        index = self.indexAt(pos)
        if not index.isValid():
            return False
        rect = self.visualRect(index)
        width = self.delegate.menu_width + 6
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            return pos.x() <= rect.left() + width
        return pos.x() >= rect.right() - width

    # -- multi-select, the way a long-press starts it on Android -----------
    @property
    def selection_mode(self) -> bool:
        return self.song_model.selection_mode

    def enter_selection(self, row: int = -1) -> None:
        self.song_model.selection_mode = True
        self.song_model.selected.clear()
        if row >= 0:
            self.song_model.selected.add(row)
        self._anchor_row = row
        self.song_model.refresh_rows()
        self.selectionChanged.emit(len(self.song_model.selected))

    def exit_selection(self) -> None:
        self.song_model.selection_mode = False
        self.song_model.selected.clear()
        self.song_model.refresh_rows()
        self.selectionChanged.emit(0)

    def toggle_row(self, row: int) -> None:
        chosen = self.song_model.selected
        if row in chosen:
            chosen.discard(row)
        else:
            chosen.add(row)
            self._anchor_row = row
        self.song_model.refresh_rows()
        self.selectionChanged.emit(len(chosen))

    def select_all(self) -> None:
        self.song_model.selected = set(range(len(self.song_model.rows)))
        self.song_model.refresh_rows()
        self.selectionChanged.emit(len(self.song_model.selected))

    def clear_selection(self) -> None:
        self.song_model.selected.clear()
        self.song_model.refresh_rows()
        self.selectionChanged.emit(0)

    def invert_selection(self) -> None:
        every = set(range(len(self.song_model.rows)))
        self.song_model.selected = every - self.song_model.selected
        self.song_model.refresh_rows()
        self.selectionChanged.emit(len(self.song_model.selected))

    def select_in_between(self) -> None:
        """Fill in everything between the first and last picked row."""
        chosen = self.song_model.selected
        if len(chosen) < 2:
            return
        self.song_model.selected = set(range(min(chosen), max(chosen) + 1))
        self.song_model.refresh_rows()
        self.selectionChanged.emit(len(self.song_model.selected))

    def checked_rows(self) -> list[Any]:
        return [self.song_model.rows[i]
                for i in sorted(self.song_model.selected)
                if i < len(self.song_model.rows)]

    def checked_ids(self) -> list[int]:
        return [int(r["id"]) for r in self.checked_rows()]

    def scroll_to_playing(self) -> None:
        model = self.song_model
        target = -1
        if model.playing_position >= 0:
            target = model.playing_position
        elif model.playing_id is not None:
            for i, r in enumerate(model.rows):
                if int(r["id"]) == model.playing_id:
                    target = i
                    break
        if target >= 0:
            self.scrollTo(model.index(target), QAbstractItemView.ScrollHint.PositionAtCenter)

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if self.on_menu_button(pos) and self.indexAt(pos).isValid():
                self.setCurrentIndex(self.indexAt(pos))
                self.contextRequested.emit(pos)
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            positions = self.selected_positions()
            if positions:
                self.playRequested.emit(positions[0])
                return
        if event.key() == Qt.Key.Key_Menu:
            index = self.currentIndex()
            if index.isValid():
                self.contextRequested.emit(self.visualRect(index).center())
                return
        super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# Group grid (albums / artists / genres)

GROUP_ROLE = Qt.ItemDataRole.UserRole + 10


class GroupModel(QAbstractListModel):
    def __init__(self, groups: Sequence[Group] | None = None) -> None:
        super().__init__()
        self.groups: list[Group] = list(groups or [])

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.groups)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or index.row() >= len(self.groups):
            return None
        g = self.groups[index.row()]
        if role == GROUP_ROLE:
            return g
        if role == Qt.ItemDataRole.DisplayRole:
            return g.name
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{g.name}\n{g.subtitle}\n{g.count} {T.songs_word}"
        return None

    def set_groups(self, groups: Sequence[Group]) -> None:
        self.beginResetModel()
        self.groups = list(groups)
        self.endResetModel()


class GroupDelegate(QStyledItemDelegate):
    """A card, the way Musicolet draws an album.

    The measurements come from the APK's own `layout_item_grid_with_thumbnail`:
    a card holding an image flush to its top edge with only the top corners
    rounded (8dp), then the title and a smaller subtitle inside the card.
    """

    CARD_MARGIN = 5
    CARD_RADIUS = 10
    ART_RADIUS = 8
    TEXT_PAD = 7

    def __init__(self, theme: Any, parent: QWidget | None = None,
                 tile: int = 168, circular: bool = False) -> None:
        super().__init__(parent)
        self.theme = theme
        self.tile = tile
        self.circular = circular

    def _art_size(self) -> int:
        return self.tile - 2 * self.CARD_MARGIN

    def sizeHint(self, option: Any, index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(self.tile, self._art_size() + 2 * self.CARD_MARGIN + 46)

    def paint(self, painter: QPainter, option: Any, index: QModelIndex) -> None:  # noqa: N802
        g: Group = index.data(GROUP_ROLE)
        if g is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = option.rect.adjusted(self.CARD_MARGIN, self.CARD_MARGIN,
                                    -self.CARD_MARGIN, -self.CARD_MARGIN)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rtl = option.direction == Qt.LayoutDirection.RightToLeft

        card = QPainterPath()
        card.addRoundedRect(QRectF(rect), self.CARD_RADIUS, self.CARD_RADIUS)
        if selected:
            painter.fillPath(card, QColor(self.theme.c("selected")))
        elif hovered:
            painter.fillPath(card, QColor(self.theme.c("surface3")))
        else:
            painter.fillPath(card, QColor(self.theme.c("surface")))
        painter.setPen(QColor(self.theme.c("border")))
        painter.drawPath(card)

        art = rect.width()
        if self.circular:
            # Artists keep the round portrait Musicolet gives them.
            inset = 8
            size = art - 2 * inset
            pm = art_pixmap(g.art_key, size, size // 2, seed=g.name)
            painter.drawPixmap(rect.left() + inset, rect.top() + inset, pm)
            text_top = rect.top() + inset + size + 6
        else:
            pm = art_pixmap(g.art_key, art, self.ART_RADIUS, seed=g.name,
                            top_only=True)
            painter.drawPixmap(rect.left(), rect.top(), pm)
            text_top = rect.top() + art + 5

        align = (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
        if self.circular:
            align = Qt.AlignmentFlag.AlignHCenter
        width = rect.width() - 2 * self.TEXT_PAD

        name_font = QFont(painter.font())
        name_font.setPointSizeF(10.0)
        name_font.setBold(True)
        painter.setFont(name_font)
        painter.setPen(QColor(self.theme.c("text")))
        fm = QFontMetrics(name_font)
        painter.drawText(
            QRect(rect.left() + self.TEXT_PAD, text_top, width, fm.height()),
            int(align),
            fm.elidedText(g.name, Qt.TextElideMode.ElideRight, width),
        )

        sub_font = QFont(painter.font())
        sub_font.setPointSizeF(8.6)
        sub_font.setBold(False)
        painter.setFont(sub_font)
        painter.setPen(QColor(self.theme.c("text_dim")))
        fm2 = QFontMetrics(sub_font)
        painter.drawText(
            QRect(rect.left() + self.TEXT_PAD, text_top + fm.height(), width,
                  fm2.height()),
            int(align),
            fm2.elidedText(g.subtitle, Qt.TextElideMode.ElideRight, width),
        )
        painter.restore()


class GroupGrid(QListView):
    opened = Signal(object)
    contextRequested = Signal(QPoint)

    def __init__(self, theme: Any, tile: int = 168, circular: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.group_model = GroupModel()
        self.setModel(self.group_model)
        self.delegate = GroupDelegate(theme, self, tile, circular)
        self.setItemDelegate(self.delegate)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.setWordWrap(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(28)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.doubleClicked.connect(self._open)

    def _open(self, index: QModelIndex) -> None:
        g = index.data(GROUP_ROLE)
        if g is not None:
            self.opened.emit(g)

    def open_row(self, row: int) -> None:
        if 0 <= row < self.group_model.rowCount():
            self._open(self.group_model.index(row))

    def set_groups(self, groups: Sequence[Group]) -> None:
        self.group_model.set_groups(groups)

    def selected_groups(self) -> list[Group]:
        return [i.data(GROUP_ROLE) for i in self.selectionModel().selectedIndexes()]

    def group_at_row(self, row: int) -> Group | None:
        if 0 <= row < len(self.group_model.groups):
            return self.group_model.groups[row]
        return None




# ---------------------------------------------------------------------------
# Small widgets


class IconButton(QToolButton):
    def __init__(self, name: str, tooltip: str = "", size: int = 22,
                 color: str = "#e8e8e8", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = name
        self._color = color
        self._size = size
        self.setIcon(icons.icon(name, color, size))
        self.setIconSize(QSize(size, size))
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)

    def set_icon(self, name: str | None = None, color: str | None = None) -> None:
        if name:
            self._name = name
        if color:
            self._color = color
        self.setIcon(icons.icon(self._name, self._color, self._size))


class SeekSlider(QSlider):
    """Slider that jumps straight to the clicked position."""

    clickedValue = Signal(int)

    def __init__(self, orientation: Qt.Orientation = Qt.Orientation.Horizontal,
                 parent: QWidget | None = None) -> None:
        super().__init__(orientation, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dragging = False

    @property
    def dragging(self) -> bool:
        return self._dragging

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > self.minimum():
            self._dragging = True
            self._jump(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        if self._dragging:
            self._jump(event)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            self._jump(event)
            self.clickedValue.emit(self.value())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _jump(self, event: Any) -> None:
        span = self.maximum() - self.minimum()
        if span <= 0:
            return
        if self.orientation() == Qt.Orientation.Horizontal:
            frac = event.position().x() / max(1, self.width())
            if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
                frac = 1.0 - frac
        else:
            frac = 1.0 - event.position().y() / max(1, self.height())
        self.setValue(int(self.minimum() + span * max(0.0, min(1.0, frac))))


class Toast(QLabel):
    """Transient message shown near the bottom of the window."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, msec: int = 2600) -> None:
        if not text:
            return
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            self.setFixedWidth(min(max(220, self.sizeHint().width() + 40),
                                   max(240, parent.width() - 60)))
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        self._timer.start(msec)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 108
        self.move(max(10, x), max(10, y))


def make_toast(parent: QWidget, theme: Any) -> Toast:
    toast = Toast(parent)
    toast.setStyleSheet(
        "background: %s; color: %s; border-radius: 9px; padding: 10px 16px;"
        "border: 1px solid %s; font-size: 10pt;"
        % (theme.c("surface3"), theme.c("text"), theme.c("border"))
    )
    effect = QGraphicsDropShadowEffect(toast)
    effect.setBlurRadius(24)
    effect.setOffset(0, 4)
    effect.setColor(QColor(0, 0, 0, 160))
    toast.setGraphicsEffect(effect)
    return toast


class SelectionBar(QWidget):
    """The contextual bar a long-press brings up, as on Android."""

    def __init__(self, view: Any, theme: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.view = view
        self.theme = theme
        self.setObjectName("SelectionBar")
        self.hide()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

        self.close_button = IconButton("close", T.sel_done, 20, theme.c("text"))
        self.close_button.clicked.connect(view.exit_selection)
        layout.addWidget(self.close_button)

        self.count = QLabel(T.sel_none_yet)
        self.count.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.count)
        layout.addStretch(1)

        for icon_name, tip, handler in (
            ("check", T.sel_all, view.select_all),
            ("sort", T.sel_between, view.select_in_between),
            ("refresh", T.sel_invert, view.invert_selection),
            ("close", T.sel_clear, view.clear_selection),
        ):
            button = IconButton(icon_name, tip, 19, theme.c("text_dim"))
            button.clicked.connect(handler)
            layout.addWidget(button)

        self.more_button = IconButton("more", T.sel_more, 20, theme.c("text"))
        layout.addWidget(self.more_button)
        view.selectionChanged.connect(self.set_count)

    def set_count(self, count: int) -> None:
        self.count.setText(T.sel_count.format(n=count) if count else T.sel_none_yet)
        self.setVisible(self.view.selection_mode)
        self.more_button.setEnabled(count > 0)


class EmptyState(QWidget):
    def __init__(self, text: str, icon_name: str = "song", theme: Any = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(12)
        art = QLabel()
        color = theme.c("text_faint") if theme else "#666"
        art.setPixmap(icons.pixmap(icon_name, color, 56, 2.0))
        art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel(text)
        label.setObjectName("Empty")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        layout.addWidget(art)
        layout.addWidget(label)
        self.label = label

    def set_text(self, text: str) -> None:
        self.label.setText(text)


def hline(theme: Any) -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    line.setStyleSheet("background: %s; border: none;" % theme.c("border"))
    return line


def chip(text: str, active: bool = False) -> QToolButton:
    button = QToolButton()
    button.setObjectName("Chip")
    button.setText(text)
    button.setCheckable(True)
    button.setChecked(active)
    button.setProperty("active", "true" if active else "false")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def set_chip_active(button: QToolButton, active: bool) -> None:
    button.setProperty("active", "true" if active else "false")
    button.setChecked(active)
    button.style().unpolish(button)
    button.style().polish(button)


def total_duration_text(rows: Iterable[Any]) -> str:
    total = sum(int(r["duration"]) for r in rows)
    if total <= 0:
        return ""
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    if hours:
        return T.hours_minutes.format(h=hours, m=minutes)
    return T.minutes_only.format(m=minutes)
