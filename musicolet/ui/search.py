"""Search results page - songs, albums, artists and folders in one view."""
from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QModelIndex, QPoint, Qt, QTimer
from PySide6.QtWidgets import (QLabel, QListWidget, QListWidgetItem, QSizePolicy,
                               QVBoxLayout, QWidget)

from .. import gestures, icons, library
from ..strings import T
from .actions import song_context_menu
from .common import EmptyState, SongListView


class SearchPage(QWidget):
    def __init__(self, host: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme
        self.query = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.summary = QLabel("")
        self.summary.setObjectName("Subtle")
        self.summary.setContentsMargins(14, 10, 14, 6)
        self.summary.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.summary)

        self.groups = QListWidget()
        self.groups.setMaximumHeight(0)
        self.groups.setIconSize(icons.size_hint(32))
        self.groups.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.groups.itemDoubleClicked.connect(self._open_group)
        layout.addWidget(self.groups)

        self.songs = SongListView(self.theme)
        self.songs.playRequested.connect(
            lambda pos: self.host.controller.play_songs(self.songs.all_ids(), pos)
        )
        self.songs.contextRequested.connect(self._context)
        layout.addWidget(self.songs, 1)

        self.empty = EmptyState(T.search_hint, "search", self.theme)
        layout.addWidget(self.empty, 1)

        self.touch = gestures.attach(self.songs)
        self.touch.tapped.connect(
            lambda index: self.host.controller.play_songs(self.songs.all_ids(), index.row())
        )
        self.touch.longPressed.connect(self._long_press)

        self.group_touch = gestures.attach(self.groups)
        self.group_touch.tapped.connect(
            lambda index: self._open_group(self.groups.itemFromIndex(index))
        )

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(160)
        self._debounce.timeout.connect(self._run)

    def set_query(self, text: str) -> None:
        self.query = text
        self._debounce.start()

    def _run(self) -> None:
        text = self.query.strip()
        if not text:
            self.songs.set_rows([])
            self.groups.clear()
            self.groups.setMaximumHeight(0)
            self.summary.setText("")
            self.songs.hide()
            self.empty.set_text(T.search_hint)
            self.empty.show()
            return

        result = library.search(text)
        songs = result["songs"]
        self.songs.set_rows(songs)
        self.sync_playing()

        self.groups.clear()
        for group in result["albums"][:12]:
            item = QListWidgetItem(
                icons.icon("album", self.theme.c("text_dim"), 22),
                f"{group.name}   ·   {group.subtitle}   ({group.count})",
            )
            item.setData(Qt.ItemDataRole.UserRole, ("album", group))
            self.groups.addItem(item)
        for group in result["artists"][:12]:
            item = QListWidgetItem(
                icons.icon("artist", self.theme.c("text_dim"), 22),
                f"{group.name}   ({T.song_count(group.count)})",
            )
            item.setData(Qt.ItemDataRole.UserRole, ("artist", group))
            self.groups.addItem(item)
        for folder in result["folders"][:8]:
            item = QListWidgetItem(
                icons.icon("folder", self.theme.c("text_dim"), 22),
                os.path.basename(folder) + "   ·   " + folder,
            )
            item.setData(Qt.ItemDataRole.UserRole, ("folder", folder))
            self.groups.addItem(item)

        count = self.groups.count()
        self.groups.setMaximumHeight(min(4, count) * 38 + (6 if count else 0))

        total = len(songs) + count
        self.summary.setText(T.search_summary.format(
            songs=len(songs), albums=len(result["albums"]),
            artists=len(result["artists"]), q=text,
        ))
        has = total > 0
        # Keep the song list in the layout whenever anything matched, so the
        # results stay pinned to the top of the page.
        self.songs.setVisible(has)
        self.empty.setVisible(not has)
        if not has:
            self.empty.set_text(T.search_none.format(q=text))

    def _open_group(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        kind, value = data
        if kind == "album":
            self.host.open_album(value.extra["album"], value.extra["artist"])
        elif kind == "artist":
            self.host.open_artist(value.extra["artist"])
        else:
            self.host.open_folder(value)

    def _long_press(self, index: QModelIndex, global_pos: QPoint) -> None:
        self.songs.select_row(index.row())
        rows = self.songs.selected_rows() or [self.songs.song_model.rows[index.row()]]
        menu = song_context_menu(self.host, self, rows, on_change=self.host.refresh_views)
        if menu is not None:
            menu.exec(global_pos)

    def _context(self, point: QPoint) -> None:
        rows = self.songs.selected_rows()
        if not rows:
            index = self.songs.indexAt(point)
            if not index.isValid():
                return
            rows = [self.songs.song_model.rows[index.row()]]
        menu = song_context_menu(self.host, self, rows, on_change=self.host.refresh_views)
        if menu is not None:
            menu.exec(self.songs.viewport().mapToGlobal(point))

    def sync_playing(self) -> None:
        current = self.host.controller.current_song()
        self.songs.song_model.set_playing(
            int(current["id"]) if current is not None else None
        )
