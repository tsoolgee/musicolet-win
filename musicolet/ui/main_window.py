"""The main window: top bar, browse tabs, Now Playing page and the player bar."""
from __future__ import annotations

import ctypes
import os
import sqlite3
from ctypes import wintypes
from typing import Any, Sequence

from PySide6.QtCore import QPoint, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QCloseEvent, QDesktopServices, QIcon,
                           QKeySequence, QShortcut)
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QProgressBar, QPushButton, QStackedWidget,
                               QSystemTrayIcon, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from .. import backup as backup_mod
from .. import gestures, icons
from .. import updater
from ..config import settings
from ..db import db
from ..library import scanner
from ..playback import PlaybackController, format_time
from ..strings import T
from ..theme import ACCENTS, PALETTES, Theme
from .actions import add_to_playlist
from .common import IconButton, SeekSlider, art_pixmap, clear_art_cache, make_toast
from .dialogs import (EqualizerDialog, SettingsDialog, SleepTimerDialog,
                      TagEditorDialog, UpdateDialog)
from .nowplaying import NowPlayingPanel
from .search import SearchPage
from .tabs import BrowseTab, FoldersTab, PlaylistsTab, SongsTab

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
MEDIA_KEYS = {
    1: (0xB3, "toggle"),    # VK_MEDIA_PLAY_PAUSE
    2: (0xB0, "next"),      # VK_MEDIA_NEXT_TRACK
    3: (0xB1, "previous"),  # VK_MEDIA_PREV_TRACK
    4: (0xB2, "stop"),      # VK_MEDIA_STOP
}

PAGE_BROWSE, PAGE_SEARCH, PAGE_NOW = 0, 1, 2


class UpdateCheck(QThread):
    """Asks GitHub for the latest release off the GUI thread."""

    done = Signal(object, str)      # Release | None, error text

    def run(self) -> None:
        try:
            self.done.emit(updater.fetch_latest(), "")
        except Exception as exc:
            self.done.emit(None, str(exc))


def install_transport_holds(controller: Any, prev_button: QWidget,
                            play_button: QWidget, next_button: QWidget) -> list[Any]:
    """Tap skips, hold seeks; holding play stops. As on Android."""
    holds = []

    back = gestures.HoldRepeater(prev_button)
    back.tapped.connect(controller.previous)
    back.held.connect(lambda: controller.seek_relative(-5000))
    holds.append(back)

    forward = gestures.HoldRepeater(next_button)
    forward.tapped.connect(controller.next)
    forward.held.connect(lambda: controller.seek_relative(5000))
    holds.append(forward)

    play = gestures.HoldRepeater(play_button, delay=650, interval=100000)
    play.tapped.connect(controller.toggle)
    play.held.connect(controller.stop)
    holds.append(play)
    return holds


class UpdateBanner(QWidget):
    """A strip under the top bar: impossible to miss, easy to dismiss."""

    installRequested = Signal()
    dismissed = Signal()

    def __init__(self, host: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("UpdateBanner")
        self.theme = host.theme
        self.release: Any = None
        self.hide()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(10)

        icon = QLabel()
        icon.setPixmap(icons.pixmap("new", self.theme.c("accent"), 20, 2.0))
        layout.addWidget(icon)

        self.label = QLabel("")
        self.label.setWordWrap(True)
        layout.addWidget(self.label, 1)

        self.notes_button = QPushButton(T.update_banner_notes)
        self.notes_button.setProperty("flat", "true")
        self.notes_button.clicked.connect(self._open_page)
        layout.addWidget(self.notes_button)

        self.install_button = QPushButton(T.update_banner_button)
        self.install_button.setProperty("accent", "true")
        self.install_button.setIcon(icons.icon("save", self.theme.c("on_accent"), 18))
        self.install_button.clicked.connect(self.installRequested)
        layout.addWidget(self.install_button)

        self.dismiss_button = QPushButton(T.update_banner_dismiss)
        self.dismiss_button.setProperty("flat", "true")
        self.dismiss_button.clicked.connect(self._dismiss)
        layout.addWidget(self.dismiss_button)

    def show_release(self, release: Any) -> None:
        self.release = release
        self.label.setText(T.update_banner.format(
            v=release.version, c=updater.__version__))
        self.show()

    def _open_page(self) -> None:
        if self.release is not None:
            QDesktopServices.openUrl(QUrl(self.release.url))

    def _dismiss(self) -> None:
        self.hide()
        self.dismissed.emit()


class PlayerBar(QWidget):
    """The always-visible mini player along the bottom."""

    expandRequested = Signal()

    def __init__(self, host: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host
        self.controller = host.controller
        self.theme = host.theme
        self.setObjectName("PlayerBar")
        self.setFixedHeight(78)
        self._muted_volume = 0

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 14, 8)
        layout.setSpacing(14)

        # -- artwork + titles
        left = QWidget()
        left.setCursor(Qt.CursorShape.PointingHandCursor)
        left.setMinimumWidth(210)
        left.setMaximumWidth(340)
        left.mousePressEvent = lambda _event: self.expandRequested.emit()  # type: ignore
        ll = QHBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(10)
        self.cover = QLabel()
        self.cover.setFixedSize(50, 50)
        ll.addWidget(self.cover)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.setContentsMargins(0, 4, 0, 4)
        self.title = QLabel(T.nothing_playing)
        self.title.setStyleSheet("font-weight: 600;")
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("Faint")
        titles.addStretch(1)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        titles.addStretch(1)
        ll.addLayout(titles, 1)
        layout.addWidget(left, 3)

        # -- transport + seek. Media controls stay left-to-right: the timeline
        #    metaphor is the same in every language.
        centre_box = QWidget()
        centre_box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        centre = QVBoxLayout(centre_box)
        centre.setContentsMargins(0, 0, 0, 0)
        centre.setSpacing(2)
        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        dim = self.theme.c("text_dim")
        text = self.theme.c("text")
        self.shuffle_button = IconButton("shuffle", T.tip_shuffle, 18, dim)
        self.shuffle_button.clicked.connect(
            lambda: self.controller.set_shuffle(not self.controller.shuffle)
        )
        self.prev_button = IconButton("prev", T.tip_prev_hold, 24, text)
        self.play_button = IconButton("play", T.tip_play_hold, 26, self.theme.c("accent"))
        self.play_button.setFixedSize(QSize(44, 44))
        self.play_button.setStyleSheet(
            "QToolButton { background: %s; border-radius: 22px; }"
            "QToolButton:hover { background: %s; }"
            % (self.theme.c("surface2"), self.theme.c("surface3"))
        )
        self.next_button = IconButton("next", T.tip_next_hold, 24, text)
        self.holds = install_transport_holds(
            self.controller, self.prev_button, self.play_button, self.next_button
        )
        self.repeat_button = IconButton("repeat", T.tip_repeat, 18, dim)
        self.repeat_button.clicked.connect(self.controller.cycle_repeat)
        buttons.addStretch(1)
        for widget in (self.shuffle_button, self.prev_button, self.play_button,
                       self.next_button, self.repeat_button):
            buttons.addWidget(widget)
        buttons.addStretch(1)
        centre.addLayout(buttons)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.elapsed = QLabel("0:00")
        self.elapsed.setObjectName("Faint")
        self.elapsed.setFixedWidth(44)
        self.elapsed.setAlignment(Qt.AlignmentFlag.AlignRight |
                                  Qt.AlignmentFlag.AlignVCenter)
        self.seek = SeekSlider()
        self.seek.setRange(0, 0)
        self.seek.clickedValue.connect(self.controller.seek)
        self.total = QLabel("0:00")
        self.total.setObjectName("Faint")
        self.total.setFixedWidth(44)
        seek_row.addWidget(self.elapsed)
        seek_row.addWidget(self.seek, 1)
        seek_row.addWidget(self.total)
        centre.addLayout(seek_row)
        layout.addWidget(centre_box, 5)

        # -- volume + queue
        right = QHBoxLayout()
        right.setSpacing(4)
        right.addStretch(1)
        self.volume_button = IconButton("volume", T.tip_mute, 18, dim)
        self.volume_button.clicked.connect(self.toggle_mute)
        self.volume = SeekSlider()
        self.volume.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.volume.setRange(0, 100)
        self.volume.setValue(int(settings["volume"]))
        self.volume.setFixedWidth(96)
        self.volume.valueChanged.connect(self._volume_changed)
        self.queue_button = IconButton("queue", T.tip_now_playing, 19, dim)
        self.queue_button.clicked.connect(self.expandRequested)
        self.timer_button = IconButton("timer", T.tip_sleep, 18, dim)
        self.timer_button.clicked.connect(self.host.open_sleep_timer)
        right.addWidget(self.volume_button)
        right.addWidget(self.volume)
        right.addWidget(self.timer_button)
        right.addWidget(self.queue_button)
        layout.addLayout(right, 3)

        self.controller.currentChanged.connect(self.set_song)
        self.controller.playingChanged.connect(self.set_playing)
        self.controller.positionChanged.connect(self.set_position)
        self.controller.modeChanged.connect(self.sync_modes)
        self.controller.sleepTimerChanged.connect(self._sleep_changed)
        self.set_song(self.controller.current_song())
        self.sync_modes()

    def set_song(self, row: sqlite3.Row | None) -> None:
        if row is None:
            self.title.setText(T.nothing_playing)
            self.subtitle.setText("")
            self.cover.setPixmap(art_pixmap("", 50, 7, seed="idle"))
            self.seek.setRange(0, 0)
            self.elapsed.setText("0:00")
            self.total.setText("0:00")
            return
        name = row["title"] or row["filename"]
        self.title.setText(self._elide(name, self.title.width() or 200))
        self.title.setToolTip(name)
        parts = [p for p in (row["artist"], row["album"]) if p]
        self.subtitle.setText(self._elide("  ·  ".join(parts), self.subtitle.width() or 200))
        self.cover.setPixmap(
            art_pixmap(row["art_key"], 50, 7, seed=row["album"] or row["title"])
        )

    @staticmethod
    def _elide(text: str, width: int) -> str:
        limit = max(18, width // 7)
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def set_playing(self, playing: bool) -> None:
        self.play_button.set_icon("pause" if playing else "play")

    def set_position(self, position: int, duration: int) -> None:
        if duration > 0:
            if self.seek.maximum() != duration:
                self.seek.setRange(0, duration)
            if not self.seek.dragging:
                self.seek.setValue(position)
            self.total.setText(format_time(duration))
        self.elapsed.setText(format_time(position))

    def sync_modes(self) -> None:
        accent = self.theme.c("accent")
        dim = self.theme.c("text_dim")
        self.shuffle_button.set_icon(color=accent if self.controller.shuffle else dim)
        repeat = self.controller.repeat
        self.repeat_button.set_icon(
            "repeat_one" if repeat == "one" else "repeat",
            accent if repeat != "off" else dim,
        )

    def _volume_changed(self, value: int) -> None:
        self.controller.set_volume(value)
        self.volume_button.set_icon("mute" if value == 0 else "volume")

    def toggle_mute(self) -> None:
        if self.volume.value() > 0:
            self._muted_volume = self.volume.value()
            self.volume.setValue(0)
        else:
            self.volume.setValue(self._muted_volume or 60)

    def _sleep_changed(self, seconds: int) -> None:
        accent = self.theme.c("accent")
        dim = self.theme.c("text_dim")
        self.timer_button.set_icon(color=accent if seconds > 0 else dim)
        self.timer_button.setToolTip(
            T.sleep_left.format(m=seconds // 60, s=seconds % 60) if seconds > 0
            else T.tip_sleep
        )


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.theme = Theme(settings["theme"], settings["accent"])
        self.controller = PlaybackController()
        self._hotkeys_registered: list[int] = []

        self.setWindowTitle(T.app_title)
        self.setWindowIcon(icons.app_icon())
        self.resize(1180, 760)
        self.setMinimumSize(900, 580)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_top_bar())
        self.update_banner = UpdateBanner(self)
        self.update_banner.installRequested.connect(self._install_update)
        layout.addWidget(self.update_banner)

        self.stack = QStackedWidget()
        self.tabs = self._build_tabs()
        self.search_page = SearchPage(self)
        self.now_playing = NowPlayingPanel(self)
        self.stack.addWidget(self.tabs)
        self.stack.addWidget(self.search_page)
        self.stack.addWidget(self.now_playing)
        layout.addWidget(self.stack, 1)

        self.player_bar = PlayerBar(self)
        self.player_bar.expandRequested.connect(self.toggle_now_playing)
        layout.addWidget(self.player_bar)
        self.setCentralWidget(central)

        self.toast_label = make_toast(central, self.theme)
        self._build_shortcuts()
        self._build_tray()

        self.controller.message.connect(self.toast)
        self.controller.currentChanged.connect(self._on_song_changed)
        self.controller.queueChanged.connect(lambda _: self._sync_lists())
        scanner.started.connect(self._scan_started)
        scanner.progress.connect(self._scan_progress)
        scanner.finished.connect(self._scan_finished)

        self.apply_theme()
        self.refresh_views()
        self.register_media_keys()
        QTimer.singleShot(400, self._first_run)
        # Always look for a newer build at startup, whatever else happens.
        if settings["auto_update"]:
            QTimer.singleShot(2500, lambda: self.check_updates(True))

    # -- construction -------------------------------------------------------
    def _build_top_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(56)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 8, 12, 8)
        layout.setSpacing(10)

        self.logo_button = QToolButton()
        self.logo_button.setIcon(QIcon(icons.logo_pixmap(28)))
        self.logo_button.setIconSize(QSize(28, 28))
        self.logo_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.logo_button.setText(" " + T.app_name)
        self.logo_button.setStyleSheet("font-weight: 700; font-size: 12pt;")
        self.logo_button.setToolTip(T.tip_options)
        self.logo_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logo_button.clicked.connect(self.open_options_menu)
        layout.addWidget(self.logo_button)
        layout.addSpacing(12)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(T.search_placeholder)
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setMaximumWidth(460)
        self.search_box.textChanged.connect(self._search_changed)
        layout.addWidget(self.search_box, 1)

        layout.addStretch(1)
        self.scan_progress = QProgressBar()
        self.scan_progress.setFixedWidth(150)
        self.scan_progress.setTextVisible(False)
        self.scan_progress.hide()
        self.scan_label = QLabel("")
        self.scan_label.setObjectName("Faint")
        self.scan_label.hide()
        layout.addWidget(self.scan_label)
        layout.addWidget(self.scan_progress)

        from .. import __version__
        self.version_chip = QPushButton(f"{T.beta_label} {__version__}")
        self.version_chip.setObjectName("Chip")
        self.version_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.version_chip.setToolTip(T.beta_tip.format(v=__version__))
        self.version_chip.clicked.connect(lambda: self.check_updates(False))
        layout.addWidget(self.version_chip)

        credit = QLabel(
            f'<a href="{T.author_url}" style="color:{self.theme.c("accent")};">'
            f'{T.author_credit}</a>'
        )
        credit.setObjectName("Credit")
        credit.setTextFormat(Qt.TextFormat.RichText)
        credit.setToolTip(T.author_tip)
        credit.setOpenExternalLinks(False)
        credit.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        credit.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(credit)

        dim = self.theme.c("text_dim")
        self.forum_button = IconButton("lyrics", T.forum_tip, 20, dim)
        self.forum_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(T.forum_url))
        )
        layout.addWidget(self.forum_button)
        self.refresh_button = IconButton("refresh", T.tip_rescan, 20, dim)
        self.refresh_button.clicked.connect(lambda: self.start_scan(False))
        self.eq_button = IconButton("equalizer", T.tip_equalizer, 20, dim)
        self.eq_button.clicked.connect(self.open_equalizer)
        self.settings_button = IconButton("settings", T.tip_settings, 20, dim)
        self.settings_button.clicked.connect(self.open_settings)
        for widget in (self.refresh_button, self.eq_button, self.settings_button):
            layout.addWidget(widget)
        return bar

    def _build_tabs(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        self.folders_tab = FoldersTab(self)
        self.albums_tab = BrowseTab(self, "albums")
        self.artists_tab = BrowseTab(self, "artists")
        self.songs_tab = SongsTab(self)
        self.genres_tab = BrowseTab(self, "genres")
        self.playlists_tab = PlaylistsTab(self)
        dim = self.theme.c("text_dim")
        tabs.addTab(self.folders_tab, icons.icon("folder", dim, 18), T.tab_folders)
        tabs.addTab(self.albums_tab, icons.icon("album", dim, 18), T.tab_albums)
        tabs.addTab(self.artists_tab, icons.icon("artist", dim, 18), T.tab_artists)
        tabs.addTab(self.songs_tab, icons.icon("song", dim, 18), T.tab_songs)
        tabs.addTab(self.genres_tab, icons.icon("genre", dim, 18), T.tab_genres)
        tabs.addTab(self.playlists_tab, icons.icon("playlist", dim, 18), T.tab_playlists)
        tabs.setCurrentIndex(min(5, max(0, int(settings["last_tab"]))))
        tabs.currentChanged.connect(self._tab_changed)
        return tabs

    def _build_shortcuts(self) -> None:
        def add(sequence: str, handler: Any) -> None:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(handler)

        add("Space", self._space_pressed)
        add("Ctrl+Right", self.controller.next)
        add("Ctrl+Left", self.controller.previous)
        add("Ctrl+Up", lambda: self._nudge_volume(5))
        add("Ctrl+Down", lambda: self._nudge_volume(-5))
        add("Right", lambda: self.controller.seek_relative(5000))
        add("Left", lambda: self.controller.seek_relative(-5000))
        add("Ctrl+F", self._focus_search)
        add("Ctrl+P", self.toggle_now_playing)
        add("Ctrl+E", self.open_equalizer)
        add("Ctrl+,", self.open_settings)
        add("F5", lambda: self.start_scan(False))
        add("Esc", self._escape)
        add("S", lambda: self.controller.set_shuffle(not self.controller.shuffle))
        add("R", self.controller.cycle_repeat)
        add("M", self.player_bar.toggle_mute)
        add("Ctrl+Q", self.quit_app)

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(icons.app_icon(), self)
        self.tray.setToolTip(T.app_title)
        menu = QMenu()
        self.tray_play = QAction(T.tray_play, menu)
        self.tray_play.triggered.connect(self.controller.toggle)
        menu.addAction(self.tray_play)
        nxt = QAction(T.tray_next, menu)
        nxt.triggered.connect(self.controller.next)
        menu.addAction(nxt)
        prv = QAction(T.tray_prev, menu)
        prv.triggered.connect(self.controller.previous)
        menu.addAction(prv)
        menu.addSeparator()
        show = QAction(T.tray_show, menu)
        show.triggered.connect(self._restore_window)
        menu.addAction(show)
        quit_action = QAction(T.tray_quit, menu)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    # -- host interface used by tabs and dialogs ----------------------------
    def toast(self, message: str) -> None:
        if message:
            self.toast_label.show_message(message)

    def refresh_views(self) -> None:
        self.folders_tab.refresh()
        self.albums_tab.refresh()
        self.artists_tab.refresh()
        self.songs_tab.refresh()
        self.genres_tab.refresh()
        self.playlists_tab.refresh()
        self.now_playing.refresh_queue()
        self.search_page.sync_playing()

    def open_album(self, album: str, artist: str) -> None:
        self.stack.setCurrentIndex(PAGE_BROWSE)
        self.tabs.setCurrentWidget(self.albums_tab)
        if not self.albums_tab.open_named(album, artist):
            self.toast(T.album_not_found)

    def open_artist(self, artist: str) -> None:
        self.stack.setCurrentIndex(PAGE_BROWSE)
        self.tabs.setCurrentWidget(self.artists_tab)
        if not self.artists_tab.open_named(artist):
            self.toast(T.artist_not_found)

    def open_folder(self, folder: str) -> None:
        self.stack.setCurrentIndex(PAGE_BROWSE)
        self.tabs.setCurrentWidget(self.folders_tab)
        self.folders_tab.open_folder(folder)

    def add_rows_to_playlist(self, rows: Sequence[sqlite3.Row]) -> None:
        if not rows:
            return
        message = add_to_playlist(self, [int(r["id"]) for r in rows])
        if message:
            self.playlists_tab.refresh()
            self.toast(message)

    def edit_tags(self, rows: Sequence[sqlite3.Row]) -> None:
        if not rows:
            return
        dialog = TagEditorDialog(rows, self)
        dialog.saved.connect(self.refresh_views)
        dialog.exec()

    def open_equalizer(self) -> None:
        EqualizerDialog(self.controller, self).exec()

    def open_sleep_timer(self) -> None:
        SleepTimerDialog(self.controller, self).exec()

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.controller, self)
        dialog.changed.connect(self._settings_changed)
        dialog.rescanRequested.connect(self.start_scan)
        dialog.exec()

    # -- the big options menu ------------------------------------------------
    def build_options_menu(self) -> QMenu:
        menu = QMenu(self)
        color = self.theme.c("text_dim")

        def act(parent: QMenu, label: str, icon_name: str, handler: Any) -> QAction:
            action = QAction(icons.icon(icon_name, color, 18), label, parent)
            action.triggered.connect(lambda: handler())
            parent.addAction(action)
            return action

        act(menu, T.m_scan, "refresh", lambda: self.start_scan(False))
        act(menu, T.m_full_scan, "library", lambda: self.start_scan(True))
        menu.addSeparator()
        act(menu, T.m_equalizer, "equalizer", self.open_equalizer)
        act(menu, T.m_sleep, "timer", self.open_sleep_timer)
        menu.addSeparator()

        theme_menu = QMenu(T.m_theme, menu)
        theme_menu.setIcon(icons.icon("album", color, 18))
        for key in PALETTES:
            action = QAction(T.themes.get(key, key), theme_menu)
            action.setCheckable(True)
            action.setChecked(key == settings["theme"])
            action.triggered.connect(lambda _=False, k=key: self._set_theme(k, None))
            theme_menu.addAction(action)
        menu.addMenu(theme_menu)

        accent_menu = QMenu(T.m_accent, menu)
        accent_menu.setIcon(icons.icon("heart", color, 18))
        for label, value in ACCENTS:
            action = QAction(T.accents.get(label, label), accent_menu)
            action.setCheckable(True)
            action.setChecked(value == settings["accent"])
            action.triggered.connect(lambda _=False, v=value: self._set_theme(None, v))
            accent_menu.addAction(action)
        menu.addMenu(accent_menu)

        art_menu = QMenu(T.s_art_tap, menu)
        art_menu.setIcon(icons.icon("open", color, 18))
        from .dialogs import ART_TAP_ORDER
        for key in ["ask"] + ART_TAP_ORDER:
            action = QAction(T.art_tap_actions[key], art_menu)
            action.setCheckable(True)
            action.setChecked(key == settings["art_tap_action"])
            action.triggered.connect(lambda _=False, k=key: self._set_art_tap(k))
            art_menu.addAction(action)
        menu.addMenu(art_menu)

        backup_menu = QMenu(T.m_backup, menu)
        backup_menu.setIcon(icons.icon("save", color, 18))
        act(backup_menu, T.m_backup_save, "save", self.save_backup)
        act(backup_menu, T.m_backup_load, "open", self.restore_backup)
        menu.addMenu(backup_menu)

        menu.addSeparator()
        act(menu, T.m_settings, "settings", self.open_settings)
        act(menu, T.m_update, "refresh", lambda: self.check_updates(False))
        act(menu, T.m_help, "info", self._show_gesture_help)
        act(menu, T.forum_label, "lyrics",
            lambda: QDesktopServices.openUrl(QUrl(T.forum_url)))
        act(menu, T.m_about, "info", self._show_about)
        menu.addSeparator()
        act(menu, T.m_hide_tray, "minimize", self.hide)
        act(menu, T.m_exit, "close", self.quit_app)
        return menu

    def open_options_menu(self) -> None:
        self.build_options_menu().exec(
            self.logo_button.mapToGlobal(QPoint(0, self.logo_button.height()))
        )

    def _set_theme(self, name: str | None, accent: str | None) -> None:
        if name:
            settings.set("theme", name)
        if accent:
            settings.set("accent", accent)
        settings.save()
        self._settings_changed()

    def _set_art_tap(self, key: str) -> None:
        settings.set("art_tap_action", key)
        settings.save()
        self.toast(T.art_tap_saved.format(name=T.art_tap_actions[key]))

    def _show_gesture_help(self) -> None:
        QMessageBox.information(self, T.gestures_title, T.gestures_help)

    def _show_about(self) -> None:
        dialog = SettingsDialog(self.controller, self)
        dialog.changed.connect(self._settings_changed)
        dialog.rescanRequested.connect(self.start_scan)
        tabs = dialog.findChild(QTabWidget)
        if tabs is not None:
            tabs.setCurrentIndex(tabs.count() - 1)
        dialog.exec()

    # -- updates --------------------------------------------------------------
    def check_updates(self, silent: bool = True) -> None:
        if getattr(self, "_update_thread", None) is not None:
            return
        if not silent:
            self.toast(T.update_checking)
        thread = UpdateCheck(self)
        thread.done.connect(lambda release, error: self._update_result(
            release, error, silent))
        thread.finished.connect(lambda: setattr(self, "_update_thread", None))
        self._update_thread = thread
        thread.start()

    def _update_result(self, release: Any, error: str, silent: bool) -> None:
        if error or release is None:
            if not silent:
                QMessageBox.warning(self, T.update_title,
                                    T.update_check_failed.format(err=error or "-"))
            return
        if not updater.is_newer(release.version):
            if not silent:
                QMessageBox.information(
                    self, T.update_title,
                    T.update_none.format(v=updater.__version__))
            return
        self.update_banner.show_release(release)
        if silent:
            return
        self._install_update()

    def _install_update(self) -> None:
        release = self.update_banner.release
        if release is None:
            return
        dialog = UpdateDialog(release, self)
        if dialog.exec() == UpdateDialog.DialogCode.Accepted and dialog.downloaded:
            self.toast(T.update_ready)
            updater.apply_update(dialog.downloaded)
            self.quit_app()

    def save_backup(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, T.m_backup_save, T.backup_default_name, T.backup_filter
        )
        if not path:
            return
        self.controller.persist_all()
        try:
            result = backup_mod.export_backup(path)
        except Exception as exc:
            QMessageBox.warning(self, T.m_backup, str(exc))
            return
        self.toast(T.backup_saved.format(p=result["playlists"], q=result["queues"],
                                         s=result["stats"]))

    def restore_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, T.m_backup_load, "", T.backup_filter
        )
        if not path:
            return
        answer = QMessageBox.question(self, T.m_backup, T.backup_confirm)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = backup_mod.import_backup(path)
        except Exception as exc:
            QMessageBox.warning(self, T.backup_failed, str(exc))
            return
        self.controller.reload_queues()
        self.refresh_views()
        message = T.backup_restored.format(p=result["playlists"], q=result["queues"],
                                           b=result["bookmarks"])
        if result["missing"]:
            message += T.backup_missing.format(n=result["missing"])
        self.toast(message)

    # -- navigation ---------------------------------------------------------
    def toggle_now_playing(self) -> None:
        if self.stack.currentIndex() == PAGE_NOW:
            self.stack.setCurrentIndex(PAGE_BROWSE)
        else:
            self.stack.setCurrentIndex(PAGE_NOW)
            self.now_playing.update_cover()
            QTimer.singleShot(60, self.now_playing.scroll_to_playing)

    def page_tab(self, direction: int) -> None:
        """Turn to the next browse tab, the way a ViewPager would.

        `direction` is which way the finger went: +1 dragged right.
        The page follows the finger, so the tab that appears is the one the
        finger is pulling in from the far side. Left-to-right tabs sit to the
        right of each other, so dragging right goes back a tab; in a
        right-to-left layout they sit the other way, so dragging right goes on.
        """
        if self.stack.currentIndex() != PAGE_BROWSE:
            return
        if self.layoutDirection() != Qt.LayoutDirection.RightToLeft:
            direction = -direction
        index = self.tabs.currentIndex() + direction
        if 0 <= index < self.tabs.count():
            self.tabs.setCurrentIndex(index)

    def _escape(self) -> None:
        # Selection mode swallows the first Escape, as a contextual bar should.
        for page in (self.songs_tab, self.folders_tab.page, self.albums_tab.page,
                     self.artists_tab.page, self.genres_tab.page,
                     self.playlists_tab.page, self.search_page):
            view = getattr(page, "list", None) or getattr(page, "songs", None)
            if view is not None and getattr(view, "selection_mode", False):
                view.exit_selection()
                return
        if self.search_box.hasFocus() or self.stack.currentIndex() == PAGE_SEARCH:
            self.search_box.clear()
            self.search_box.clearFocus()
            self.stack.setCurrentIndex(PAGE_BROWSE)
        elif self.stack.currentIndex() == PAGE_NOW:
            self.stack.setCurrentIndex(PAGE_BROWSE)

    def _focus_search(self) -> None:
        self.stack.setCurrentIndex(PAGE_SEARCH)
        self.search_box.setFocus()
        self.search_box.selectAll()

    def _search_changed(self, text: str) -> None:
        if text.strip():
            if self.stack.currentIndex() != PAGE_SEARCH:
                self.stack.setCurrentIndex(PAGE_SEARCH)
            self.search_page.set_query(text)
        elif self.stack.currentIndex() == PAGE_SEARCH:
            self.search_page.set_query("")
            self.stack.setCurrentIndex(PAGE_BROWSE)

    def _tab_changed(self, index: int) -> None:
        settings.set("last_tab", index)
        settings.save()

    def _space_pressed(self) -> None:
        if isinstance(QApplication.focusWidget(), QLineEdit):
            return
        self.controller.toggle()

    def _nudge_volume(self, delta: int) -> None:
        self.player_bar.volume.setValue(
            max(0, min(100, self.player_bar.volume.value() + delta))
        )

    def _on_song_changed(self, row: sqlite3.Row | None) -> None:
        self._sync_lists()
        if row is None:
            self.setWindowTitle(T.app_title)
            self.tray.setToolTip(T.app_title)
            return
        label = f"{row['title']} - {row['artist'] or T.unknown_artist}"
        self.setWindowTitle(f"{label}  ·  {T.app_name}")
        self.tray.setToolTip(label)

    def _sync_lists(self) -> None:
        self.songs_tab.sync_playing()
        self.folders_tab.sync_playing()
        self.albums_tab.page.sync_playing()
        self.artists_tab.page.sync_playing()
        self.genres_tab.page.sync_playing()
        self.playlists_tab.sync_playing()
        self.search_page.sync_playing()
        self.now_playing.refresh_queue()

    # -- scanning -----------------------------------------------------------
    def start_scan(self, full: bool = False) -> None:
        if scanner.running:
            self.toast(T.scan_running)
            return
        if not scanner.start(full):
            self.toast(T.add_folder_first)

    def _scan_started(self) -> None:
        self.scan_progress.setRange(0, 0)
        self.scan_progress.show()
        self.scan_label.setText(T.scanning)
        self.scan_label.show()

    def _scan_progress(self, done: int, total: int, path: str) -> None:
        if total:
            self.scan_progress.setRange(0, total)
            self.scan_progress.setValue(done)
            self.scan_label.setText(T.scanning_n.format(done=done, total=total))
        else:
            self.scan_label.setText(T.scanning)

    def _scan_finished(self, added: int, updated: int, removed: int) -> None:
        self.scan_progress.hide()
        self.scan_label.hide()
        clear_art_cache()
        self.refresh_views()
        if added or updated or removed:
            parts = []
            if added:
                parts.append(T.scan_added.format(n=added))
            if updated:
                parts.append(T.scan_updated.format(n=updated))
            if removed:
                parts.append(T.scan_removed.format(n=removed))
            self.toast(T.library_updated.format(details=", ".join(parts)))
        else:
            self.toast(T.library_up_to_date)

    def _first_run(self) -> None:
        if db.count() == 0 and not scanner.running:
            folders = [f for f in settings["folders"] if os.path.isdir(f)]
            if not folders:
                answer = QMessageBox.question(
                    self, T.app_title, T.first_run_q,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if answer == QMessageBox.StandardButton.Yes:
                    path = QFileDialog.getExistingDirectory(self, T.choose_music_folder)
                    if path:
                        settings.set("folders", [path])
                        settings.save()
                        self.start_scan(True)
                return
            self.start_scan(True)
        elif settings["scan_on_start"]:
            self.start_scan(False)

    # -- settings / theme ---------------------------------------------------
    def _settings_changed(self) -> None:
        theme = Theme(settings["theme"], settings["accent"])
        if (theme.name, theme.accent) != (self.theme.name, self.theme.accent):
            QMessageBox.information(self, T.s_appearance, T.s_theme_restart)
            self.theme.name = theme.name
            self.theme.accent = theme.accent
            self.theme.colors = theme.colors
            self.apply_theme()
        self.now_playing.apply_settings()
        self.register_media_keys()

    def apply_theme(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(self.theme.stylesheet())

    # -- media keys ---------------------------------------------------------
    def register_media_keys(self) -> None:
        self.unregister_media_keys()
        if not settings["media_keys"]:
            return
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            for hotkey_id, (vk, _action) in MEDIA_KEYS.items():
                if user32.RegisterHotKey(hwnd, hotkey_id, MOD_NOREPEAT, vk):
                    self._hotkeys_registered.append(hotkey_id)
        except Exception:
            self._hotkeys_registered = []

    def unregister_media_keys(self) -> None:
        if not self._hotkeys_registered:
            return
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            for hotkey_id in self._hotkeys_registered:
                user32.UnregisterHotKey(hwnd, hotkey_id)
        except Exception:
            pass
        self._hotkeys_registered = []

    def nativeEvent(self, event_type: Any, message: Any) -> tuple[bool, int]:  # noqa: N802
        try:
            if event_type == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    entry = MEDIA_KEYS.get(int(msg.wParam))
                    if entry is not None:
                        getattr(self.controller, entry[1])()
                        return True, 0
        except Exception:
            pass
        return False, 0

    # -- tray / lifecycle ---------------------------------------------------
    def _tray_activated(self, reason: Any) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self._restore_window()

    def _restore_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if settings["tray_on_close"] and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.showMessage(
                T.app_title, T.tray_hidden,
                QSystemTrayIcon.MessageIcon.Information, 2500,
            )
            return
        self._shutdown()
        event.accept()

    def quit_app(self) -> None:
        self._shutdown()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _shutdown(self) -> None:
        self.unregister_media_keys()
        scanner.stop()
        self.controller.shutdown()
        settings.set("last_tab", self.tabs.currentIndex())
        settings.save()
        self.tray.hide()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.toast_label.reposition()
