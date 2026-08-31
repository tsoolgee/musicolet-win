"""The browse tabs: Folders, Albums, Artists, Songs, Genres, Playlists."""
from __future__ import annotations

import os
import random
import sqlite3
from typing import Any, Callable, Sequence

from PySide6.QtCore import QModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QSizePolicy, QSplitter, QStackedWidget,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from .. import gestures, icons, library
from ..config import settings
from ..db import db
from ..library import Group
from ..strings import T
from .actions import song_context_menu
from .common import (GROUP_ROLE, EmptyState, GroupGrid, IconButton,
                     SelectionBar, SongListView, art_pixmap,
                     total_duration_text)

SORT_LABELS = [
    ("title", T.sort_title), ("artist", T.sort_artist), ("album", T.sort_album),
    ("year", T.sort_year), ("added", T.sort_added), ("duration", T.sort_duration),
    ("plays", T.sort_plays), ("path", T.sort_path),
]


def attach_selection(owner: Any, host: Any, view: SongListView,
                     layout: QVBoxLayout, position: int) -> SelectionBar:
    """Give a song list the contextual bar a long-press opens on Android."""
    bar = SelectionBar(view, host.theme, owner)
    layout.insertWidget(position, bar)

    def more() -> None:
        rows = view.checked_rows()
        if not rows:
            return
        menu = song_context_menu(
            host, owner, rows,
            playlist_id=getattr(owner, "playlist_id", None),
            on_change=host.refresh_views,
        )
        if menu is not None:
            menu.exec(bar.more_button.mapToGlobal(
                QPoint(0, bar.more_button.height())))

    bar.more_button.clicked.connect(more)
    return bar


class SongPage(QWidget):
    """Header + song list, reused for albums, artists, folders and playlists."""

    backRequested = Signal()

    def __init__(self, host: Any, show_back: bool = True, numbered: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme
        self.playlist_id: int | None = None
        self.extra_menu: Callable[[QMenu], None] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget()
        header.setObjectName("TopBar")
        h = QHBoxLayout(header)
        h.setContentsMargins(12, 12, 12, 12)
        h.setSpacing(14)

        if show_back:
            self.back = IconButton("back", T.back, 22, self.theme.c("text_dim"))
            self.back.clicked.connect(self.backRequested)
            h.addWidget(self.back, 0, Qt.AlignmentFlag.AlignTop)
        else:
            self.back = None

        self.cover = QLabel()
        self.cover.setFixedSize(96, 96)
        h.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(3)
        self.title = QLabel()
        self.title.setObjectName("BigTitle")
        self.title.setWordWrap(True)
        self.subtitle = QLabel()
        self.subtitle.setObjectName("Subtle")
        self.meta = QLabel()
        self.meta.setObjectName("Faint")
        info.addWidget(self.title)
        info.addWidget(self.subtitle)
        info.addWidget(self.meta)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.play_button = QPushButton(T.play)
        self.play_button.setProperty("accent", "true")
        self.play_button.setIcon(icons.icon("play", self.theme.c("on_accent"), 18))
        self.play_button.clicked.connect(self._play_all)
        self.shuffle_button = QPushButton(T.shuffle)
        self.shuffle_button.setIcon(icons.icon("shuffle", self.theme.c("text"), 18))
        self.shuffle_button.clicked.connect(self._shuffle_all)
        self.queue_button = QPushButton(T.add_to_queue)
        self.queue_button.setIcon(icons.icon("queue", self.theme.c("text"), 18))
        self.queue_button.clicked.connect(self._enqueue_all)
        self.more_button = IconButton("more", T.more, 20, self.theme.c("text_dim"))
        self.more_button.clicked.connect(self._show_more)
        buttons.addWidget(self.play_button)
        buttons.addWidget(self.shuffle_button)
        buttons.addWidget(self.queue_button)
        buttons.addWidget(self.more_button)
        buttons.addStretch(1)
        info.addSpacing(6)
        info.addLayout(buttons)
        h.addLayout(info, 1)
        header.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout.addWidget(header, 0)

        self.list = SongListView(self.theme, numbered=numbered)
        self.list.playRequested.connect(self._play_at)
        self.list.contextRequested.connect(self._context)
        self.selection = attach_selection(self, host, self.list, layout, 1)
        layout.addWidget(self.list, 1)
        self.empty = EmptyState(T.nothing_here, "song", self.theme)
        layout.addWidget(self.empty, 1)
        self.empty.hide()

        # Right button behaves like a finger: tap, hold, drag to scroll,
        # hold-then-drag to reorder, sideways to remove or to turn the page.
        self.touch = gestures.attach(self.list, swipe=False, reorder=False, page=True)
        self.touch.tapped.connect(self._tap)
        self.touch.longPressed.connect(self._long_press)
        self.touch.swiped.connect(lambda index, _d: self._swipe_remove(index.row()))
        self.touch.reordered.connect(self._reorder)
        self.touch.paged.connect(self.host.page_tab)

    # -- content ------------------------------------------------------------
    def set_content(self, title: str, subtitle: str, rows: Sequence[sqlite3.Row],
                    art_key: str = "", circular: bool = False,
                    playlist_id: int | None = None) -> None:
        self.playlist_id = playlist_id
        # Swiping a row aside, and dragging one to a new spot, only mean
        # something in a playlist; elsewhere the sideways drag turns the page.
        self.touch.swipe_enabled = playlist_id is not None
        self.touch.reorder_enabled = playlist_id is not None
        self.touch.page_enabled = playlist_id is None
        self.title.setText(title)
        self.subtitle.setText(subtitle)
        self.subtitle.setVisible(bool(subtitle))
        duration = total_duration_text(rows)
        self.meta.setText(T.song_count(len(rows)) +
                          (f"  ·  {duration}" if duration else ""))
        radius = 48 if circular else 8
        self.cover.setPixmap(art_pixmap(art_key, 96, radius, seed=title))
        self.list.set_rows(rows)
        has = bool(rows)
        self.list.setVisible(has)
        self.empty.setVisible(not has)
        for widget in (self.play_button, self.shuffle_button, self.queue_button):
            widget.setEnabled(has)
        self.sync_playing()

    def sync_playing(self) -> None:
        current = self.host.controller.current_song()
        self.list.song_model.set_playing(int(current["id"]) if current is not None else None)

    # -- actions ------------------------------------------------------------
    def _ids(self) -> list[int]:
        return self.list.all_ids()

    def _play_all(self) -> None:
        self.host.controller.set_shuffle(False)
        self.host.controller.play_songs(self._ids())

    def _shuffle_all(self) -> None:
        ids = self._ids()
        if not ids:
            return
        self.host.controller.set_shuffle(True)
        self.host.controller.play_songs(ids, random.randrange(len(ids)))

    def _enqueue_all(self) -> None:
        self.host.controller.enqueue(self._ids())

    def _play_at(self, position: int) -> None:
        self.host.controller.play_songs(self._ids(), position)

    def _swipe_remove(self, position: int) -> None:
        if self.playlist_id is None:
            return
        row = self.list.song_model.row_at(position)
        if row is None:
            return
        keep = [int(r["id"]) for i, r in enumerate(self.list.rows()) if i != position]
        db.set_playlist_songs(self.playlist_id, keep)
        self.host.refresh_views()
        self.host.toast(T.ctx_remove_playlist)

    def _tap(self, index: QModelIndex) -> None:
        if self.list.selection_mode:
            self.list.toggle_row(index.row())
            return
        self._play_at(index.row())

    def _reorder(self, src: int, dst: int) -> None:
        if self.playlist_id is None:
            return
        ids = self.list.all_ids()
        if not (0 <= src < len(ids)) or not (0 <= dst < len(ids)):
            return
        ids.insert(dst, ids.pop(src))
        db.set_playlist_songs(self.playlist_id, ids)
        self.host.refresh_views()

    def _long_press(self, index: QModelIndex, global_pos: QPoint) -> None:
        self.list.select_row(index.row())
        rows = self.list.selected_rows() or [self.list.song_model.rows[index.row()]]
        menu = song_context_menu(
            self.host, self, rows, playlist_id=self.playlist_id,
            on_change=self.host.refresh_views,
            on_multi_select=lambda: self.list.enter_selection(index.row()),
        )
        if menu is not None:
            menu.exec(global_pos)

    def _show_more(self) -> None:
        menu = QMenu(self)
        color = self.theme.c("text_dim")
        rows = self.list.rows()
        add = QAction(icons.icon("playlist_add", color, 18), T.add_all_to_playlist, menu)
        add.triggered.connect(lambda: self.host.add_rows_to_playlist(rows))
        menu.addAction(add)
        nxt = QAction(icons.icon("queue_add", color, 18), T.play_all_next, menu)
        nxt.triggered.connect(lambda: self.host.controller.play_next_of(self._ids()))
        menu.addAction(nxt)
        edit = QAction(icons.icon("edit", color, 18), T.edit_all_tags, menu)
        edit.triggered.connect(lambda: self.host.edit_tags(rows))
        menu.addAction(edit)
        if self.extra_menu is not None:
            menu.addSeparator()
            self.extra_menu(menu)
        menu.exec(self.more_button.mapToGlobal(QPoint(0, self.more_button.height())))

    def _context(self, point: QPoint) -> None:
        rows = self.list.selected_rows()
        if not rows:
            index = self.list.indexAt(point)
            if not index.isValid():
                return
            rows = [self.list.song_model.rows[index.row()]]
        menu = song_context_menu(
            self.host, self, rows, playlist_id=self.playlist_id,
            on_change=self.host.refresh_views,
        )
        if menu is not None:
            menu.exec(self.list.viewport().mapToGlobal(point))


class BrowseTab(QWidget):
    """A grid of groups that drills down into a SongPage."""

    def __init__(self, host: Any, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme
        self.kind = kind
        self.stack = QStackedWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

        circular = kind == "artists"
        browse = QWidget()
        bl = QVBoxLayout(browse)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("TopBar")
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(12, 8, 12, 8)
        self.count_label = QLabel()
        self.count_label.setObjectName("Subtle")
        hb.addWidget(self.count_label)
        hb.addStretch(1)
        shuffle_all = QPushButton(T.shuffle_all)
        shuffle_all.setProperty("flat", "true")
        shuffle_all.setIcon(icons.icon("shuffle", self.theme.c("text"), 18))
        shuffle_all.clicked.connect(self._shuffle_everything)
        self.sort_button = QToolButton()
        self.sort_button.setText(T.sort)
        self.sort_button.setIcon(icons.icon("sort", self.theme.c("text_dim"), 18))
        self.sort_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.sort_button.clicked.connect(self._sort_menu)
        hb.addWidget(shuffle_all)
        hb.addWidget(self.sort_button)
        bl.addWidget(bar)

        self.grid = GroupGrid(self.theme, tile=176, circular=circular)
        self.grid.opened.connect(self.open_group)
        bl.addWidget(self.grid, 1)
        self.browse = browse
        self.sort_key = settings["sort"].get(kind, "name")
        self.descending = bool(settings["sort"].get(kind + "_desc", False))
        self.page = SongPage(host)
        self.page.backRequested.connect(lambda: self.stack.setCurrentIndex(0))
        self.empty = EmptyState(T.no_music_found, "album", self.theme)

        self.stack.addWidget(self.browse)
        self.stack.addWidget(self.page)
        self.stack.addWidget(self.empty)
        self.current_group: Group | None = None

        self.touch = gestures.attach(self.grid, page=True)
        self.touch.tapped.connect(self._tap)
        self.touch.longPressed.connect(self._long_press)
        self.touch.paged.connect(self.host.page_tab)

    def refresh(self) -> None:
        groups = {
            "albums": library.albums,
            "artists": library.artists,
            "genres": library.genres,
        }[self.kind]()
        groups = self._sorted(groups)
        self.grid.set_groups(groups)
        total = sum(g.count for g in groups)
        self.count_label.setText(
            f"{len(groups)} {self._noun()}  ·  {T.song_count(total)}"
        )
        if not groups:
            self.stack.setCurrentIndex(2)
        elif self.stack.currentIndex() == 2:
            self.stack.setCurrentIndex(0)
        if self.stack.currentIndex() == 1 and self.current_group is not None:
            self.open_group(self.current_group)
        self.page.sync_playing()

    def _noun(self) -> str:
        return {"albums": T.tab_albums, "artists": T.tab_artists,
                "genres": T.tab_genres}[self.kind]

    def _sort_options(self) -> list[tuple[str, str]]:
        options = [("name", T.sort_name), ("count", T.sort_count),
                   ("duration", T.sort_total_time)]
        if self.kind == "albums":
            options.insert(1, ("artist", T.sort_artist))
            options.insert(2, ("year", T.sort_year))
        return options

    def _sorted(self, groups: list[Group]) -> list[Group]:
        keys = {
            "name": lambda g: g.name.lower(),
            "artist": lambda g: (g.subtitle.lower(), g.name.lower()),
            "year": lambda g: (-g.year, g.name.lower()),
            "count": lambda g: (-g.count, g.name.lower()),
            "duration": lambda g: (-g.duration, g.name.lower()),
        }
        key = keys.get(self.sort_key, keys["name"])
        result = sorted(groups, key=key)
        if self.descending:
            result.reverse()
        return result

    def _sort_menu(self) -> None:
        menu = QMenu(self)
        for key, label in self._sort_options():
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(key == self.sort_key)
            action.triggered.connect(lambda _=False, k=key: self._set_sort(k))
            menu.addAction(action)
        menu.addSeparator()
        desc = QAction(T.sort_descending, menu)
        desc.setCheckable(True)
        desc.setChecked(self.descending)
        desc.triggered.connect(self._toggle_desc)
        menu.addAction(desc)
        menu.exec(self.sort_button.mapToGlobal(QPoint(0, self.sort_button.height())))

    def _set_sort(self, key: str) -> None:
        self.sort_key = key
        sort = dict(settings["sort"])
        sort[self.kind] = key
        settings.set("sort", sort)
        settings.save()
        self.refresh()

    def _toggle_desc(self) -> None:
        self.descending = not self.descending
        sort = dict(settings["sort"])
        sort[self.kind + "_desc"] = self.descending
        settings.set("sort", sort)
        settings.save()
        self.refresh()

    def _shuffle_everything(self) -> None:
        rows = self._group_rows(self.grid.group_model.groups)
        if not rows:
            return
        ids = [int(r["id"]) for r in rows]
        self.host.controller.set_shuffle(True)
        self.host.controller.play_songs(ids, random.randrange(len(ids)))

    def open_group(self, group: Group) -> None:
        self.current_group = group
        if self.kind == "albums":
            rows = library.album_songs(group.extra["album"], group.extra["artist"])
            subtitle = group.subtitle + (f"  ·  {group.year}" if group.year else "")
        elif self.kind == "artists":
            rows = library.artist_songs(group.extra["artist"])
            subtitle = group.subtitle
        else:
            rows = library.genre_songs(group.extra["genre"])
            subtitle = ""
        self.page.set_content(group.name, subtitle, rows, group.art_key,
                              circular=self.kind == "artists")
        self.stack.setCurrentIndex(1)

    def show_grid(self) -> None:
        self.stack.setCurrentIndex(0 if self.grid.group_model.groups else 2)

    def open_named(self, name: str, artist: str = "") -> bool:
        for group in self.grid.group_model.groups:
            if self.kind == "albums":
                if group.extra["album"] == name and (not artist or group.extra["artist"] == artist):
                    self.open_group(group)
                    return True
            elif group.name == name or group.key == name:
                self.open_group(group)
                return True
        return False

    def _group_rows(self, groups: Sequence[Group]) -> list[sqlite3.Row]:
        rows: list[sqlite3.Row] = []
        for group in groups:
            if self.kind == "albums":
                rows += library.album_songs(group.extra["album"], group.extra["artist"])
            elif self.kind == "artists":
                rows += library.artist_songs(group.extra["artist"])
            else:
                rows += library.genre_songs(group.extra["genre"])
        return rows

    def _tap(self, index: QModelIndex) -> None:
        group = index.data(GROUP_ROLE)
        if group is not None:
            self.open_group(group)

    def _long_press(self, index: QModelIndex, global_pos: QPoint) -> None:
        self.grid.setCurrentIndex(index)
        groups = self.grid.selected_groups() or [index.data(GROUP_ROLE)]
        menu = song_context_menu(self.host, self, self._group_rows(groups),
                                 on_change=self.host.refresh_views)
        if menu is not None:
            menu.exec(global_pos)


class SongsTab(QWidget):
    def __init__(self, host: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme
        self.sort_key = settings["sort"].get("songs", "title")
        self.descending = bool(settings["sort"].get("songs_desc", False))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("TopBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 8, 12, 8)
        self.count_label = QLabel()
        self.count_label.setObjectName("Subtle")
        h.addWidget(self.count_label)
        h.addStretch(1)

        play_all = QPushButton(T.play_all)
        play_all.setIcon(icons.icon("play", self.theme.c("text"), 18))
        play_all.setProperty("flat", "true")
        play_all.clicked.connect(self._play_all)
        shuffle_all = QPushButton(T.shuffle_all)
        shuffle_all.setIcon(icons.icon("shuffle", self.theme.c("text"), 18))
        shuffle_all.setProperty("flat", "true")
        shuffle_all.clicked.connect(self._shuffle_all)
        self.sort_button = QToolButton()
        self.sort_button.setText(T.sort)
        self.sort_button.setIcon(icons.icon("sort", self.theme.c("text_dim"), 18))
        self.sort_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.sort_button.clicked.connect(self._sort_menu)
        h.addWidget(play_all)
        h.addWidget(shuffle_all)
        h.addWidget(self.sort_button)
        layout.addWidget(bar)

        self.list = SongListView(self.theme)
        self.list.playRequested.connect(
            lambda pos: self.host.controller.play_songs(self.list.all_ids(), pos)
        )
        self.list.contextRequested.connect(self._context)
        self.selection = attach_selection(self, host, self.list, layout, 1)
        layout.addWidget(self.list, 1)
        self.empty = EmptyState(T.no_music_yet, "song", self.theme)
        layout.addWidget(self.empty, 1)
        self.empty.hide()

        self.touch = gestures.attach(self.list, page=True)
        self.touch.tapped.connect(self._tap)
        self.touch.longPressed.connect(self._long_press)
        self.touch.paged.connect(self.host.page_tab)

    def refresh(self) -> None:
        rows = library.songs(self.sort_key, self.descending)
        self.list.set_rows(rows)
        duration = total_duration_text(rows)
        self.count_label.setText(T.song_count(len(rows)) +
                                 (f"  ·  {duration}" if duration else ""))
        self.list.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.sync_playing()

    def sync_playing(self) -> None:
        current = self.host.controller.current_song()
        self.list.song_model.set_playing(int(current["id"]) if current is not None else None)

    def _play_all(self) -> None:
        self.host.controller.set_shuffle(False)
        self.host.controller.play_songs(self.list.all_ids())

    def _shuffle_all(self) -> None:
        ids = self.list.all_ids()
        if not ids:
            return
        self.host.controller.set_shuffle(True)
        self.host.controller.play_songs(ids, random.randrange(len(ids)))

    def _sort_menu(self) -> None:
        menu = QMenu(self)
        for key, label in SORT_LABELS:
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(key == self.sort_key)
            action.triggered.connect(lambda _=False, k=key: self._set_sort(k))
            menu.addAction(action)
        menu.addSeparator()
        desc = QAction(T.sort_descending, menu)
        desc.setCheckable(True)
        desc.setChecked(self.descending)
        desc.triggered.connect(self._toggle_desc)
        menu.addAction(desc)
        menu.exec(self.sort_button.mapToGlobal(QPoint(0, self.sort_button.height())))

    def _set_sort(self, key: str) -> None:
        self.sort_key = key
        sort = dict(settings["sort"])
        sort["songs"] = key
        settings.set("sort", sort)
        settings.save()
        self.refresh()

    def _toggle_desc(self) -> None:
        self.descending = not self.descending
        sort = dict(settings["sort"])
        sort["songs_desc"] = self.descending
        settings.set("sort", sort)
        settings.save()
        self.refresh()

    def _tap(self, index: QModelIndex) -> None:
        if self.list.selection_mode:
            self.list.toggle_row(index.row())
            return
        self.host.controller.play_songs(self.list.all_ids(), index.row())

    def _long_press(self, index: QModelIndex, global_pos: QPoint) -> None:
        self.list.select_row(index.row())
        rows = self.list.selected_rows() or [self.list.song_model.rows[index.row()]]
        menu = song_context_menu(
            self.host, self, rows, on_change=self.host.refresh_views,
            on_multi_select=lambda: self.list.enter_selection(index.row()),
        )
        if menu is not None:
            menu.exec(global_pos)

    def _context(self, point: QPoint) -> None:
        rows = self.list.selected_rows()
        if not rows:
            index = self.list.indexAt(point)
            if not index.isValid():
                return
            rows = [self.list.song_model.rows[index.row()]]
        menu = song_context_menu(self.host, self, rows, on_change=self.host.refresh_views)
        if menu is not None:
            menu.exec(self.list.viewport().mapToGlobal(point))


class FoldersTab(QWidget):
    """Directory tree on one side, that folder's songs on the other."""

    def __init__(self, host: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme
        self.recursive = False
        self._counts: dict[str, int] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("TopBar")
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(10, 6, 6, 6)
        label = QLabel(T.folders_title)
        label.setObjectName("SectionTitle")
        hb.addWidget(label)
        hb.addStretch(1)
        self.recursive_button = IconButton("library", T.tip_include_subfolders, 18,
                                           self.theme.c("text_dim"))
        self.recursive_button.setCheckable(True)
        self.recursive_button.toggled.connect(self._toggle_recursive)
        hb.addWidget(self.recursive_button)
        lv.addWidget(bar)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAnimated(True)
        self.tree.currentItemChanged.connect(self._selection_changed)
        lv.addWidget(self.tree, 1)
        splitter.addWidget(left)

        self.page = SongPage(host, show_back=False)
        splitter.addWidget(self.page)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 5)
        splitter.setSizes([300, 700])
        self.splitter = splitter

        self.touch = gestures.attach(self.tree, page=True)
        self.touch.tapped.connect(self._tree_tap)
        self.touch.longPressed.connect(self._tree_long_press)
        self.touch.paged.connect(self.host.page_tab)

    # -- tree ---------------------------------------------------------------
    def refresh(self) -> None:
        selected = self.current_folder()
        expanded = self._expanded_paths()
        self._counts = library.folder_counts()
        self.tree.clear()
        nodes: dict[str, QTreeWidgetItem] = {}
        roots = sorted({os.path.abspath(f) for f in settings["folders"]}, key=str.lower)

        def ensure(path: str) -> QTreeWidgetItem | None:
            path = os.path.normpath(path)
            if path in nodes:
                return nodes[path]
            parent_path = os.path.dirname(path)
            if path in roots or parent_path == path or not parent_path:
                item = QTreeWidgetItem(self.tree)
            else:
                parent_item = ensure(parent_path)
                item = QTreeWidgetItem(parent_item) if parent_item is not None \
                    else QTreeWidgetItem(self.tree)
            item.setText(0, os.path.basename(path) or path)
            item.setData(0, Qt.ItemDataRole.UserRole, path)
            item.setIcon(0, icons.icon("folder", self.theme.c("text_dim"), 16))
            item.setToolTip(0, path)
            nodes[path] = item
            return item

        for root in roots:
            ensure(root)
        for folder in sorted(self._counts, key=str.lower):
            ensure(folder)

        totals: dict[str, int] = {}
        for folder, count in self._counts.items():
            path = os.path.normpath(folder)
            while True:
                totals[path] = totals.get(path, 0) + count
                parent_path = os.path.dirname(path)
                if parent_path == path or path in roots or parent_path not in nodes:
                    break
                path = parent_path

        for path, item in nodes.items():
            total = totals.get(path, 0)
            direct = self._counts.get(path, 0)
            if total:
                item.setText(0, f"{item.text(0)}   {total}")
            font = QFont(item.font(0))
            font.setBold(direct > 0)
            item.setFont(0, font)

        self.tree.sortItems(0, Qt.SortOrder.AscendingOrder)
        for path in expanded:
            if path in nodes:
                nodes[path].setExpanded(True)
        if not expanded:
            for root in roots:
                if root in nodes:
                    nodes[root].setExpanded(True)
        if selected and selected in nodes:
            self.tree.setCurrentItem(nodes[selected])
        elif self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        else:
            self.page.set_content(T.folders_title, "", [])
        self.page.sync_playing()

    def _expanded_paths(self) -> list[str]:
        result: list[str] = []

        def walk(item: QTreeWidgetItem) -> None:
            if item.isExpanded():
                result.append(item.data(0, Qt.ItemDataRole.UserRole))
            for i in range(item.childCount()):
                walk(item.child(i))

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return result

    def current_folder(self) -> str:
        item = self.tree.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else ""

    def _selection_changed(self) -> None:
        folder = self.current_folder()
        if not folder:
            return
        rows = library.folder_songs(folder, self.recursive)
        subtitle = folder
        if not rows:
            # A folder holding only subfolders still deserves a useful page,
            # and so does one whose stored path does not match exactly.
            rows = library.folder_songs(folder, True)
            if rows:
                subtitle = folder + "   ·   " + T.including_subfolders
        art = next((r["art_key"] for r in rows if r["art_key"]), "")
        self.page.set_content(os.path.basename(folder) or folder, subtitle, rows, art)

    def _toggle_recursive(self, on: bool) -> None:
        self.recursive = on
        self.recursive_button.setToolTip(
            T.including_subfolders if on else T.tip_include_subfolders
        )
        self._selection_changed()

    def open_folder(self, folder: str) -> None:
        folder = os.path.normpath(folder)

        def walk(item: QTreeWidgetItem) -> QTreeWidgetItem | None:
            if item.data(0, Qt.ItemDataRole.UserRole) == folder:
                return item
            for i in range(item.childCount()):
                hit = walk(item.child(i))
                if hit is not None:
                    return hit
            return None

        for i in range(self.tree.topLevelItemCount()):
            hit = walk(self.tree.topLevelItem(i))
            if hit is not None:
                self.tree.setCurrentItem(hit)
                self.tree.scrollToItem(hit)
                return

    def _tree_tap(self, index: QModelIndex) -> None:
        item = self.tree.itemFromIndex(index)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        item.setExpanded(not item.isExpanded())

    def _tree_long_press(self, index: QModelIndex, global_pos: QPoint) -> None:
        item = self.tree.itemFromIndex(index)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        folder = item.data(0, Qt.ItemDataRole.UserRole)
        rows = library.folder_songs(folder, True)
        menu = song_context_menu(self.host, self, rows, on_change=self.host.refresh_views)
        if menu is None:
            menu = QMenu(self)
        menu.addSeparator()
        action = QAction(icons.icon("open", self.theme.c("text_dim"), 18),
                         T.open_in_explorer, menu)
        action.triggered.connect(lambda: os.startfile(folder))  # noqa: S606
        menu.addAction(action)
        menu.exec(global_pos)

    def sync_playing(self) -> None:
        self.page.sync_playing()


SMART_LISTS = [
    ("recent_added", T.recently_added, "new", library.recently_added),
    ("recent_played", T.recently_played, "history", library.recently_played),
    ("most_played", T.most_played, "trending", library.most_played),
    ("bookmarks", T.resume_later, "bookmark", db.bookmarked_songs),
]


class PlaylistsTab(QWidget):
    def __init__(self, host: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.theme = host.theme

        self.stack = QStackedWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

        browse = QWidget()
        bl = QVBoxLayout(browse)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("TopBar")
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(12, 8, 12, 8)
        new = QPushButton(T.new_playlist)
        new.setProperty("accent", "true")
        new.setIcon(icons.icon("add", self.theme.c("on_accent"), 18))
        new.clicked.connect(self._new_playlist)
        imp = QPushButton(T.import_m3u)
        imp.setProperty("flat", "true")
        imp.clicked.connect(self._import)
        hb.addWidget(new)
        hb.addWidget(imp)
        hb.addStretch(1)
        bl.addWidget(bar)

        self.list = QListWidget()
        self.list.setIconSize(icons.size_hint(40))
        self.list.itemDoubleClicked.connect(self._open_item)
        self.list.itemActivated.connect(self._open_item)
        bl.addWidget(self.list, 1)
        self.stack.addWidget(browse)

        self.page = SongPage(host, numbered=True)
        self.page.backRequested.connect(self.show_list)
        self.page.extra_menu = self._page_menu
        self.stack.addWidget(self.page)
        self.current_playlist: int | None = None
        self.current_smart: str | None = None

        self.touch = gestures.attach(self.list, page=True)
        self.touch.tapped.connect(
            lambda index: self._open_item(self.list.itemFromIndex(index))
        )
        self.touch.longPressed.connect(self._long_press)
        self.touch.paged.connect(self.host.page_tab)

    def refresh(self) -> None:
        self.list.clear()
        bold = QFont()
        bold.setBold(True)
        header = QListWidgetItem(T.auto_playlists)
        header.setFlags(Qt.ItemFlag.NoItemFlags)
        header.setFont(bold)
        self.list.addItem(header)
        for key, label, icon_name, _fn in SMART_LISTS:
            item = QListWidgetItem(icons.icon(icon_name, self.theme.c("accent"), 22), label)
            item.setData(Qt.ItemDataRole.UserRole, ("smart", key))
            item.setSizeHint(icons.size_hint(44))
            self.list.addItem(item)

        rows = db.playlists()
        header2 = QListWidgetItem(T.your_playlists if rows else T.no_playlists)
        header2.setFlags(Qt.ItemFlag.NoItemFlags)
        header2.setFont(bold)
        self.list.addItem(header2)
        for row in rows:
            total = int(row["total"] or 0)
            extra = f" · {total // 60} " + T.minutes_only.format(m="").strip() if total else ""
            item = QListWidgetItem(
                icons.icon("playlist", self.theme.c("text_dim"), 22),
                f"{row['name']}    {T.song_count(int(row['n']))}{extra}",
            )
            item.setData(Qt.ItemDataRole.UserRole, ("playlist", int(row["id"])))
            item.setSizeHint(icons.size_hint(44))
            self.list.addItem(item)

        if self.stack.currentIndex() == 1:
            if self.current_playlist is not None:
                self.open_playlist(self.current_playlist)
            elif self.current_smart is not None:
                self.open_smart(self.current_smart)
        self.page.sync_playing()

    def show_list(self) -> None:
        self.current_playlist = None
        self.current_smart = None
        self.stack.setCurrentIndex(0)

    def _open_item(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        kind, value = data
        if kind == "smart":
            self.open_smart(value)
        else:
            self.open_playlist(int(value))

    def open_smart(self, key: str) -> None:
        for slug, label, _icon, fn in SMART_LISTS:
            if slug == key:
                rows = fn()
                self.current_smart = key
                self.current_playlist = None
                art = next((r["art_key"] for r in rows if r["art_key"]), "")
                self.page.set_content(label, T.auto_playlist, rows, art)
                self.stack.setCurrentIndex(1)
                return

    def open_playlist(self, pid: int) -> None:
        rows = db.playlist_songs(pid)
        info = db.one("SELECT name FROM playlists WHERE id=?", (pid,))
        if info is None:
            self.show_list()
            return
        self.current_playlist = pid
        self.current_smart = None
        art = next((r["art_key"] for r in rows if r["art_key"]), "")
        self.page.set_content(info["name"], T.playlist, rows, art, playlist_id=pid)
        self.stack.setCurrentIndex(1)

    def _new_playlist(self) -> None:
        name, ok = QInputDialog.getText(self, T.new_playlist, T.playlist_name)
        name = name.strip()
        if not ok or not name:
            return
        if db.playlist_id(name) is not None:
            QMessageBox.information(self, T.new_playlist, T.playlist_name_taken)
            return
        db.create_playlist(name)
        self.refresh()

    def _long_press(self, index: QModelIndex, global_pos: QPoint) -> None:
        item = self.list.itemFromIndex(index)
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data or data[0] != "playlist":
            return
        pid = int(data[1])
        rows = db.playlist_songs(pid)
        menu = QMenu(self)
        color = self.theme.c("text_dim")

        play = QAction(icons.icon("play", color, 18), T.ctx_play, menu)
        play.triggered.connect(
            lambda: self.host.controller.play_songs([int(r["id"]) for r in rows])
        )
        menu.addAction(play)
        enqueue = QAction(icons.icon("queue", color, 18), T.add_to_queue, menu)
        enqueue.triggered.connect(
            lambda: self.host.controller.enqueue([int(r["id"]) for r in rows])
        )
        menu.addAction(enqueue)
        menu.addSeparator()
        rename = QAction(icons.icon("edit", color, 18), T.rename_playlist, menu)
        rename.triggered.connect(lambda: self._rename(pid))
        menu.addAction(rename)
        export = QAction(icons.icon("save", color, 18), T.export_m3u, menu)
        export.triggered.connect(lambda: self._export(pid))
        menu.addAction(export)
        delete = QAction(icons.icon("delete", color, 18), T.delete_playlist, menu)
        delete.triggered.connect(lambda: self._delete(pid))
        menu.addAction(delete)
        menu.exec(global_pos)

    def _page_menu(self, menu: QMenu) -> None:
        if self.current_playlist is None:
            return
        pid = self.current_playlist
        color = self.theme.c("text_dim")
        rename = QAction(icons.icon("edit", color, 18), T.rename_playlist, menu)
        rename.triggered.connect(lambda: self._rename(pid))
        menu.addAction(rename)
        export = QAction(icons.icon("save", color, 18), T.export_m3u, menu)
        export.triggered.connect(lambda: self._export(pid))
        menu.addAction(export)
        delete = QAction(icons.icon("delete", color, 18), T.delete_playlist, menu)
        delete.triggered.connect(lambda: self._delete(pid))
        menu.addAction(delete)

    def _rename(self, pid: int) -> None:
        info = db.one("SELECT name FROM playlists WHERE id=?", (pid,))
        if info is None:
            return
        name, ok = QInputDialog.getText(self, T.rename_playlist, T.playlist_name,
                                        text=info["name"])
        name = name.strip()
        if ok and name:
            db.rename_playlist(pid, name)
            self.refresh()

    def _delete(self, pid: int) -> None:
        info = db.one("SELECT name FROM playlists WHERE id=?", (pid,))
        if info is None:
            return
        answer = QMessageBox.question(self, T.delete_playlist,
                                      T.delete_playlist_q.format(name=info["name"]))
        if answer == QMessageBox.StandardButton.Yes:
            db.delete_playlist(pid)
            self.show_list()
            self.refresh()

    def _export(self, pid: int) -> None:
        info = db.one("SELECT name FROM playlists WHERE id=?", (pid,))
        if info is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, T.export_m3u, info["name"] + ".m3u8", "Playlists (*.m3u8 *.m3u)"
        )
        if not path:
            return
        rows = db.playlist_songs(pid)
        lines = ["#EXTM3U"]
        for row in rows:
            lines.append(f"#EXTINF:{row['duration']},{row['artist']} - {row['title']}")
            lines.append(row["path"])
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines))
            self.host.toast(T.exported_n.format(n=len(rows)))
        except OSError as exc:
            QMessageBox.warning(self, T.export_m3u, str(exc))

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, T.import_m3u, "", "Playlists (*.m3u8 *.m3u)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            QMessageBox.warning(self, T.import_m3u, str(exc))
            return
        base = os.path.dirname(path)
        song_ids: list[int] = []
        missing = 0
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            candidate = line if os.path.isabs(line) else os.path.join(base, line)
            row = db.song_by_path(os.path.normpath(candidate))
            if row is None:
                missing += 1
            else:
                song_ids.append(int(row["id"]))
        if not song_ids:
            QMessageBox.information(self, T.import_m3u, T.import_nothing)
            return
        name = os.path.splitext(os.path.basename(path))[0]
        base_name = name
        suffix = 1
        while db.playlist_id(name) is not None:
            suffix += 1
            name = f"{base_name} ({suffix})"
        pid = db.create_playlist(name)
        db.add_to_playlist(pid, song_ids)
        self.refresh()
        self.host.toast(
            T.imported_missing.format(n=len(song_ids), m=missing) if missing
            else T.imported_n.format(n=len(song_ids))
        )

    def sync_playing(self) -> None:
        self.page.sync_playing()
