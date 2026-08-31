"""The Now Playing panel: artwork, transport, the queue switcher and lyrics."""
from __future__ import annotations

import os
import re
import sqlite3
from typing import Any

from PySide6.QtCore import QModelIndex, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QInputDialog, QLabel,
                               QMenu, QScrollArea, QSizePolicy, QStackedWidget,
                               QTabWidget, QVBoxLayout, QWidget)

from .. import gestures, icons
from ..config import settings
from ..db import db
from ..playback import REPEAT_ALL, REPEAT_ONE, format_time
from ..strings import T
from .actions import song_context_menu
from .common import (EmptyState, IconButton, SeekSlider, SongListView, art_pixmap,
                     chip, set_chip_active, total_duration_text)

LRC_LINE = re.compile(r"\[(\d+):(\d+)(?:[.:](\d+))?\]")


def parse_lrc(text: str) -> list[tuple[int, str]]:
    """Return [(milliseconds, line)] for a synced lyrics file, else []."""
    out: list[tuple[int, str]] = []
    for raw in text.splitlines():
        stamps = list(LRC_LINE.finditer(raw))
        if not stamps:
            continue
        body = raw[stamps[-1].end():].strip()
        for stamp in stamps:
            minutes = int(stamp.group(1))
            seconds = int(stamp.group(2))
            frac = stamp.group(3) or "0"
            ms = (minutes * 60 + seconds) * 1000
            ms += int(frac.ljust(3, "0")[:3]) if len(frac) > 2 else int(frac) * 10
            out.append((ms, body))
    out.sort(key=lambda item: item[0])
    return out


def find_lyrics(row: sqlite3.Row) -> tuple[str, list[tuple[int, str]]]:
    """Embedded lyrics first, then a sidecar .lrc/.txt next to the audio file."""
    base = os.path.splitext(row["path"])[0]
    for ext in (".lrc", ".LRC"):
        candidate = base + ext
        if os.path.exists(candidate):
            try:
                with open(candidate, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            synced = parse_lrc(text)
            if synced:
                return "\n".join(line for _, line in synced), synced
            return text, []
    embedded = row["lyrics"] or ""
    if embedded:
        synced = parse_lrc(embedded)
        if synced:
            return "\n".join(line for _, line in synced), synced
        return embedded, []
    candidate = base + ".txt"
    if os.path.exists(candidate):
        try:
            with open(candidate, "r", encoding="utf-8", errors="replace") as fh:
                return fh.read(), []
        except OSError:
            pass
    return "", []


class QueueView(SongListView):
    """Queue list: left button drags to reorder, right button acts like a finger."""

    moveRequested = Signal(int, int)

    def __init__(self, theme: Any, parent: QWidget | None = None) -> None:
        super().__init__(theme, numbered=True, parent=parent)
        # Two ways to reorder, one per button: the left drags a row the way
        # any Windows list does, the right drags it by its handle.
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.delegate.handle = True

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802
        if event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: Any) -> None:  # noqa: N802
        if event.source() is self:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: Any) -> None:  # noqa: N802
        if event.source() is not self:
            event.ignore()
            return
        sources = self.selected_positions()
        if len(sources) != 1:
            event.ignore()
            return
        point = event.position().toPoint()
        index = self.indexAt(point)
        if index.isValid():
            rect = self.visualRect(index)
            target = index.row() + (1 if point.y() > rect.center().y() else 0)
        else:
            target = self.song_model.rowCount()
        src = sources[0]
        if target > src:
            target -= 1
        if target != src:
            self.moveRequested.emit(src, max(0, target))
        event.acceptProposedAction()


class NowPlayingPanel(QWidget):
    """Cover + controls on one side, queue and lyrics on the other."""

    def __init__(self, host: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.controller = host.controller
        self.theme = host.theme
        self.setObjectName("NowPlaying")
        self._row: sqlite3.Row | None = None
        self._synced: list[tuple[int, str]] = []
        self._lyric_index = -1

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_left(), 3)
        layout.addWidget(self._build_right(), 4)

        self.controller.currentChanged.connect(self.set_song)
        self.controller.playingChanged.connect(self.set_playing)
        self.controller.positionChanged.connect(self.set_position)
        self.controller.queueChanged.connect(lambda _: self.refresh_queue())
        self.controller.activeQueueChanged.connect(lambda _: self.refresh_queue())
        self.controller.modeChanged.connect(self.sync_modes)

        self.set_song(self.controller.current_song())
        self.sync_modes()
        self.refresh_queue()

    # -- construction -------------------------------------------------------
    def _build_left(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(28, 24, 24, 22)
        layout.setSpacing(14)

        self.cover = QLabel()
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setMinimumSize(180, 180)
        self.cover.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.cover.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cover.setToolTip(T.art_tap_title)
        self.cover.mouseReleaseEvent = self._cover_clicked  # type: ignore[method-assign]
        layout.addWidget(self.cover, 1)

        self.title = QLabel(T.nothing_playing)
        font = QFont(self.title.font())
        font.setPointSizeF(15)
        font.setBold(True)
        self.title.setFont(font)
        self.title.setWordWrap(True)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title)

        self.artist = QLabel("")
        self.artist.setObjectName("Subtle")
        self.artist.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.artist.setWordWrap(True)
        layout.addWidget(self.artist)

        self.album = QLabel("")
        self.album.setObjectName("Faint")
        self.album.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.album.setWordWrap(True)
        layout.addWidget(self.album)

        # The timeline and transport keep their universal left-to-right sense.
        self.seek = SeekSlider()
        self.seek.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.seek.setRange(0, 0)
        self.seek.clickedValue.connect(self.controller.seek)
        layout.addWidget(self.seek)

        times = QHBoxLayout()
        self.elapsed = QLabel("0:00")
        self.elapsed.setObjectName("Faint")
        self.remaining = QLabel("0:00")
        self.remaining.setObjectName("Faint")
        times_box = QWidget()
        times_box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        times_wrap = QHBoxLayout(times_box)
        times_wrap.setContentsMargins(0, 0, 0, 0)
        times_wrap.addLayout(times)
        times.addWidget(self.elapsed)
        times.addStretch(1)
        times.addWidget(self.remaining)
        layout.addWidget(times_box)

        controls_box = QWidget()
        controls_box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        controls = QHBoxLayout(controls_box)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(10)
        dim = self.theme.c("text_dim")
        text = self.theme.c("text")
        self.shuffle_button = IconButton("shuffle", T.tip_shuffle, 22, dim)
        self.shuffle_button.setCheckable(True)
        self.shuffle_button.clicked.connect(
            lambda: self.controller.set_shuffle(not self.controller.shuffle)
        )
        self.rewind_button = IconButton("rewind", T.tip_rewind, 22, dim)
        self.rewind_button.clicked.connect(lambda: self.controller.seek_relative(-10000))
        self.prev_button = IconButton("prev", T.tip_prev_hold, 30, text)
        self.play_button = IconButton("play", T.tip_play_hold, 34, self.theme.c("accent"))
        self.play_button.setFixedSize(QSize(62, 62))
        self.play_button.setStyleSheet(
            "QToolButton { background: %s; border-radius: 31px; }"
            "QToolButton:hover { background: %s; }"
            % (self.theme.c("surface2"), self.theme.c("surface3"))
        )
        self.next_button = IconButton("next", T.tip_next_hold, 30, text)
        self.forward_button = IconButton("forward", T.tip_forward, 22, dim)
        self.forward_button.clicked.connect(lambda: self.controller.seek_relative(10000))
        from .main_window import install_transport_holds
        self.holds = install_transport_holds(
            self.controller, self.prev_button, self.play_button, self.next_button
        )
        self.repeat_button = IconButton("repeat", T.tip_repeat, 22, dim)
        self.repeat_button.setCheckable(True)
        self.repeat_button.clicked.connect(self.controller.cycle_repeat)

        controls.addStretch(1)
        for widget in (self.shuffle_button, self.rewind_button, self.prev_button,
                       self.play_button, self.next_button, self.forward_button,
                       self.repeat_button):
            controls.addWidget(widget)
        controls.addStretch(1)
        layout.addWidget(controls_box)

        extras = QHBoxLayout()
        extras.setSpacing(6)
        extras.addStretch(1)
        self.eq_button = IconButton("equalizer", T.eq_title, 19, dim)
        self.eq_button.clicked.connect(self.host.open_equalizer)
        self.timer_button = IconButton("timer", T.tip_sleep, 19, dim)
        self.timer_button.clicked.connect(self.host.open_sleep_timer)
        self.playlist_button = IconButton("playlist_add", T.tip_add_playlist, 19, dim)
        self.playlist_button.clicked.connect(self._add_current_to_playlist)
        self.info_button = IconButton("info", T.tip_song_info, 19, dim)
        self.info_button.clicked.connect(self._show_info)
        for widget in (self.eq_button, self.timer_button, self.playlist_button,
                       self.info_button):
            extras.addWidget(widget)
        extras.addStretch(1)
        layout.addLayout(extras)
        return panel

    def _build_right(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        chips = QWidget()
        chips.setObjectName("TopBar")
        row = QHBoxLayout(chips)
        row.setContentsMargins(12, 9, 12, 9)
        row.setSpacing(7)
        self.queue_chips: list[Any] = []
        for q in self.controller.queues:
            button = chip(q.display_name, q.index == self.controller.active)
            button.clicked.connect(
                lambda _=False, index=q.index: self.controller.set_active_queue(index)
            )
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda point, index=q.index: self._queue_chip_menu(index, point)
            )
            row.addWidget(button)
            self.queue_chips.append(button)
        row.addStretch(1)
        self.queue_meta = QLabel("")
        self.queue_meta.setObjectName("Faint")
        row.addWidget(self.queue_meta)
        self.queue_menu_button = IconButton("more", T.queue_options, 19,
                                            self.theme.c("text_dim"))
        self.queue_menu_button.clicked.connect(self._queue_menu)
        row.addWidget(self.queue_menu_button)
        layout.addWidget(chips)

        self.tabs = QTabWidget()
        self.queue_view = QueueView(self.theme)
        self.queue_view.playRequested.connect(self.controller.play_at)
        self.queue_view.moveRequested.connect(self.controller.move_in_queue)
        self.queue_view.contextRequested.connect(self._queue_context)
        self.tabs.addTab(self.queue_view, T.queue)

        # In the queue the finger can do everything: tap, hold, drag to scroll,
        # hold-then-drag to reorder, swipe a row out.
        self.touch = gestures.attach(self.queue_view, swipe=True, reorder=True)
        self.touch.tapped.connect(lambda index: self.controller.play_at(index.row()))
        self.touch.longPressed.connect(self._queue_long_press)
        self.touch.swiped.connect(
            lambda index, _d: self.controller.remove_from_queue([index.row()])
        )
        self.touch.reordered.connect(self.controller.move_in_queue)

        self.lyrics_page = QWidget()
        lyrics_layout = QVBoxLayout(self.lyrics_page)
        lyrics_layout.setContentsMargins(0, 0, 0, 0)
        self.lyrics_stack = QStackedWidget()
        self.lyrics_scroll = QScrollArea()
        self.lyrics_scroll.setWidgetResizable(True)
        self.lyrics_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.lyrics_label = QLabel("")
        self.lyrics_label.setWordWrap(True)
        self.lyrics_label.setAlignment(Qt.AlignmentFlag.AlignHCenter |
                                       Qt.AlignmentFlag.AlignTop)
        self.lyrics_label.setContentsMargins(24, 20, 24, 40)
        self.lyrics_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.lyrics_scroll.setWidget(self.lyrics_label)
        self.lyrics_empty = EmptyState(T.no_lyrics, "lyrics", self.theme)
        self.lyrics_stack.addWidget(self.lyrics_scroll)
        self.lyrics_stack.addWidget(self.lyrics_empty)
        lyrics_layout.addWidget(self.lyrics_stack)
        self.tabs.addTab(self.lyrics_page, T.lyrics)
        self.tabs.setTabVisible(1, bool(settings["show_lyrics"]))
        layout.addWidget(self.tabs, 1)

        # Lyrics scroll under the finger too, and a sideways drag over the
        # panel turns between the queue and the lyrics.
        self.lyrics_scroller = gestures.TouchScroller(self.lyrics_scroll)
        self.page_swipe = gestures.PageSwiper(self.lyrics_label)
        self.page_swipe.paged.connect(self._page_tabs)
        return panel

    def _page_tabs(self, direction: int) -> None:
        if not self.tabs.isTabVisible(1):
            return
        self.tabs.setCurrentIndex(0 if self.tabs.currentIndex() == 1 else 1)

    # -- state --------------------------------------------------------------
    def set_song(self, row: sqlite3.Row | None) -> None:
        self._row = row
        if row is None:
            self.title.setText(T.nothing_playing)
            self.artist.setText("")
            self.album.setText("")
            self.cover.setPixmap(art_pixmap("", self._cover_size(), 14, seed="idle"))
            self.seek.setRange(0, 0)
            self.elapsed.setText("0:00")
            self.remaining.setText("0:00")
            self._set_lyrics("", [])
            self.refresh_queue()
            return
        self.title.setText(row["title"] or row["filename"])
        self.artist.setText(row["artist"] or T.unknown_artist)
        self.album.setText(row["album"] or "")
        self.update_cover()
        text, synced = find_lyrics(row)
        self._set_lyrics(text, synced)
        self.refresh_queue()

    def _cover_size(self) -> int:
        return max(160, min(self.cover.width(), self.cover.height()))

    def update_cover(self) -> None:
        row = self._row
        size = self._cover_size()
        if row is None:
            self.cover.setPixmap(art_pixmap("", size, 14, seed="idle"))
        else:
            self.cover.setPixmap(
                art_pixmap(row["art_key"], size, 14, seed=row["album"] or row["title"])
            )

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.update_cover()

    def set_playing(self, playing: bool) -> None:
        self.play_button.set_icon("pause" if playing else "play")

    def set_position(self, position: int, duration: int) -> None:
        if duration > 0:
            if self.seek.maximum() != duration:
                self.seek.setRange(0, duration)
            if not self.seek.dragging:
                self.seek.setValue(position)
            self.remaining.setText("-" + format_time(max(0, duration - position)))
        self.elapsed.setText(format_time(position))
        self._highlight_lyrics(position)

    def sync_modes(self) -> None:
        accent = self.theme.c("accent")
        dim = self.theme.c("text_dim")
        self.shuffle_button.setChecked(self.controller.shuffle)
        self.shuffle_button.set_icon(color=accent if self.controller.shuffle else dim)
        repeat = self.controller.repeat
        self.repeat_button.setChecked(repeat != "off")
        self.repeat_button.set_icon(
            "repeat_one" if repeat == REPEAT_ONE else "repeat",
            accent if repeat != "off" else dim,
        )
        self.repeat_button.setToolTip(
            {"off": T.repeat_off, REPEAT_ALL: T.repeat_all, REPEAT_ONE: T.repeat_one}[repeat]
        )

    def refresh_queue(self) -> None:
        for button, q in zip(self.queue_chips, self.controller.queues):
            label = q.display_name
            if len(q):
                label += f"  {len(q)}"
            button.setText(label)
            set_chip_active(button, q.index == self.controller.active)
        rows = self.controller.current_rows()
        self.queue_view.set_rows(rows)
        self.queue_view.song_model.set_playing(None, self.controller.queue.current)
        duration = total_duration_text(rows)
        self.queue_meta.setText(
            T.in_queue.format(n=len(rows)) + (f"  ·  {duration}" if duration else "")
        )
        self.tabs.setTabText(0, T.queue_tab.format(n=len(rows)) if rows else T.queue)

    def scroll_to_playing(self) -> None:
        self.queue_view.scroll_to_playing()

    def apply_settings(self) -> None:
        self.tabs.setTabVisible(1, bool(settings["show_lyrics"]))

    # -- lyrics -------------------------------------------------------------
    def _set_lyrics(self, text: str, synced: list[tuple[int, str]]) -> None:
        self._synced = synced
        self._lyric_index = -1
        if not text.strip():
            self.lyrics_stack.setCurrentIndex(1)
            self.lyrics_label.setText("")
            return
        self.lyrics_stack.setCurrentIndex(0)
        if synced:
            self._render_synced(-1)
        else:
            self.lyrics_label.setTextFormat(Qt.TextFormat.PlainText)
            self.lyrics_label.setText(text)
        self.lyrics_scroll.verticalScrollBar().setValue(0)

    def _render_synced(self, active: int) -> None:
        accent = self.theme.c("accent")
        dim = self.theme.c("text_dim")
        parts = []
        for i, (_ms, line) in enumerate(self._synced):
            body = line or "&nbsp;"
            if i == active:
                parts.append(
                    f'<div style="color:{accent};font-size:13pt;font-weight:600;'
                    f'margin:7px 0;">{body}</div>'
                )
            else:
                parts.append(
                    f'<div style="color:{dim};font-size:11pt;margin:7px 0;">{body}</div>'
                )
        self.lyrics_label.setTextFormat(Qt.TextFormat.RichText)
        self.lyrics_label.setText("".join(parts))

    def _highlight_lyrics(self, position: int) -> None:
        if not self._synced:
            return
        index = -1
        for i, (ms, _line) in enumerate(self._synced):
            if ms <= position:
                index = i
            else:
                break
        if index == self._lyric_index:
            return
        self._lyric_index = index
        self._render_synced(index)
        if index >= 0 and len(self._synced) > 1:
            bar = self.lyrics_scroll.verticalScrollBar()
            frac = index / max(1, len(self._synced) - 1)
            target = int(frac * bar.maximum())
            bar.setValue(max(0, target - self.lyrics_scroll.height() // 3))

    # -- menus --------------------------------------------------------------
    def _queue_menu_for(self, positions: list[int]) -> QMenu | None:
        rows = [self.queue_view.song_model.rows[p] for p in positions
                if 0 <= p < len(self.queue_view.song_model.rows)]
        if not rows:
            return None
        menu = song_context_menu(
            self.host, self, rows, queue_positions=positions,
            on_change=self.refresh_queue,
        )
        if menu is not None and len(positions) == 1:
            menu.addSeparator()
            src = positions[0]
            up = QAction(T.move_up, menu)
            up.setEnabled(src > 0)
            up.triggered.connect(lambda: self.controller.move_in_queue(src, src - 1))
            menu.addAction(up)
            down = QAction(T.move_down, menu)
            down.setEnabled(src < len(self.queue_view.song_model.rows) - 1)
            down.triggered.connect(lambda: self.controller.move_in_queue(src, src + 1))
            menu.addAction(down)
        return menu

    def _queue_long_press(self, index: QModelIndex, global_pos: QPoint) -> None:
        self.queue_view.select_row(index.row())
        menu = self._queue_menu_for([index.row()])
        if menu is not None:
            menu.exec(global_pos)

    def _queue_context(self, point: QPoint) -> None:
        positions = self.queue_view.selected_positions()
        if not positions:
            index = self.queue_view.indexAt(point)
            if not index.isValid():
                return
            positions = [index.row()]
        menu = self._queue_menu_for(positions)
        if menu is not None:
            menu.exec(self.queue_view.viewport().mapToGlobal(point))

    def _queue_menu(self) -> None:
        menu = QMenu(self)
        color = self.theme.c("text_dim")
        controller = self.controller

        jump = QAction(icons.icon("song", color, 18), T.scroll_to_current, menu)
        jump.triggered.connect(self.scroll_to_playing)
        menu.addAction(jump)
        save = QAction(icons.icon("playlist_add", color, 18), T.save_queue_as_playlist, menu)
        save.triggered.connect(self._save_queue_as_playlist)
        menu.addAction(save)
        rename = QAction(icons.icon("edit", color, 18), T.rename_queue, menu)
        rename.triggered.connect(lambda: self._rename_queue(controller.active))
        menu.addAction(rename)
        menu.addSeparator()
        clear = QAction(icons.icon("delete", color, 18), T.clear_queue, menu)
        clear.triggered.connect(lambda: controller.clear_queue())
        menu.addAction(clear)
        menu.exec(self.queue_menu_button.mapToGlobal(
            QPoint(0, self.queue_menu_button.height())
        ))

    def _queue_chip_menu(self, index: int, point: QPoint) -> None:
        menu = QMenu(self)
        color = self.theme.c("text_dim")
        switch = QAction(T.switch_to_queue, menu)
        switch.triggered.connect(lambda: self.controller.set_active_queue(index))
        menu.addAction(switch)
        rename = QAction(icons.icon("edit", color, 18), T.rename, menu)
        rename.triggered.connect(lambda: self._rename_queue(index))
        menu.addAction(rename)
        clear = QAction(icons.icon("delete", color, 18), T.clear, menu)
        clear.triggered.connect(lambda: self.controller.clear_queue(index))
        menu.addAction(clear)
        menu.exec(self.queue_chips[index].mapToGlobal(point))

    def _rename_queue(self, index: int) -> None:
        q = self.controller.queues[index]
        name, ok = QInputDialog.getText(self, T.rename_queue, T.queue_name_blank,
                                        text=q.name)
        if ok:
            self.controller.rename_queue(index, name)

    def _save_queue_as_playlist(self) -> None:
        rows = self.controller.current_rows()
        if not rows:
            self.host.toast(T.queue_empty)
            return
        name, ok = QInputDialog.getText(self, T.save_queue_as_playlist, T.playlist_name,
                                        text=self.controller.queue.display_name)
        name = name.strip()
        if not ok or not name:
            return
        pid = db.playlist_id(name)
        if pid is None:
            pid = db.create_playlist(name)
        db.set_playlist_songs(pid, [int(r["id"]) for r in rows])
        self.host.refresh_views()
        self.host.toast(T.saved_to_playlist.format(n=len(rows), name=name))

    # -- tapping the album art ----------------------------------------------
    def _cover_clicked(self, event: Any) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        action = settings["art_tap_action"]
        if action == "ask":
            from .dialogs import ArtTapDialog
            dialog = ArtTapDialog(self)
            if dialog.exec() != ArtTapDialog.DialogCode.Accepted or not dialog.choice:
                return
            action = dialog.choice
            self.host.toast(T.art_tap_saved.format(name=T.art_tap_actions[action]))
        self.run_art_action(action)

    def run_art_action(self, action: str) -> None:
        if action == "playpause":
            self.controller.toggle()
        elif action == "next":
            self.controller.next()
        elif action == "previous":
            self.controller.previous()
        elif action == "lyrics":
            if self.tabs.isTabVisible(1):
                self.tabs.setCurrentIndex(1)
            else:
                self.host.toast(T.no_lyrics.splitlines()[0])
        elif action == "queue":
            self.tabs.setCurrentIndex(0)
        elif action == "info":
            self._show_info()

    def _add_current_to_playlist(self) -> None:
        if self._row is None:
            return
        self.host.add_rows_to_playlist([self._row])

    def _show_info(self) -> None:
        if self._row is None:
            return
        from .dialogs import SongInfoDialog
        SongInfoDialog(self._row, self).exec()
