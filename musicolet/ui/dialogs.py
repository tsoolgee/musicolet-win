"""Dialogs: sleep timer, equalizer, tag editor, settings, song info, playlist picker."""
from __future__ import annotations

import os
import sqlite3
from typing import Any, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSizePolicy, QSlider,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .. import icons
from .. import config
from ..config import settings
from ..db import db
from ..player import EQ_FREQUENCIES, EQ_PRESETS, vlc_available
from ..playback import format_time
from ..strings import T
from .. import updater
from ..tags import store_art, write_tags
from ..theme import ACCENTS, PALETTES
from .common import art_pixmap


ART_TAP_ORDER = ["playpause", "next", "previous", "lyrics", "queue", "info", "none"]


class ArtTapDialog(QDialog):
    """Asked once, the first time someone clicks the album art."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T.art_tap_title)
        self.setMinimumWidth(400)
        self.choice: str | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        question = QLabel(T.art_tap_question)
        question.setWordWrap(True)
        layout.addWidget(question)

        self.buttons: list[QPushButton] = []
        for key in ART_TAP_ORDER:
            button = QPushButton(T.art_tap_actions[key])
            button.setProperty("accent", "true" if key == "playpause" else None)
            button.clicked.connect(lambda _=False, k=key: self._pick(k))
            layout.addWidget(button)
            self.buttons.append(button)

        box = QDialogButtonBox()
        box.addButton(T.cancel, QDialogButtonBox.ButtonRole.RejectRole)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def _pick(self, key: str) -> None:
        self.choice = key
        settings.set("art_tap_action", key)
        settings.save()
        self.accept()


class UpdateDialog(QDialog):
    """Shows what is new, downloads the new .exe, then hands over to it."""

    def __init__(self, release: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.release = release
        self.downloaded = None
        self._cancelled = False
        self.setWindowTitle(T.update_title)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        headline = QLabel(T.update_found.format(v=release.version, c=updater.__version__))
        headline.setWordWrap(True)
        layout.addWidget(headline)

        if release.notes:
            layout.addWidget(QLabel(T.update_notes))
            notes = QPlainTextEdit(release.notes)
            notes.setReadOnly(True)
            notes.setMaximumHeight(170)
            layout.addWidget(notes)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setObjectName("Faint")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        buttons = QDialogButtonBox()
        self.install = buttons.addButton(T.update_download,
                                         QDialogButtonBox.ButtonRole.AcceptRole)
        self.install.setProperty("accent", "true")
        page = buttons.addButton(T.update_open_page, QDialogButtonBox.ButtonRole.ActionRole)
        page.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(release.url)))
        buttons.addButton(T.update_later, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._start)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if not updater.frozen() or not release.asset_url:
            self.install.setEnabled(False)
            self.status.setText(T.update_source_mode)

    def _start(self) -> None:
        self.install.setEnabled(False)
        self.progress.show()
        self.status.setText(T.update_checking)
        QApplication.processEvents()

        def on_progress(done: int, total: int) -> None:
            if total:
                self.progress.setValue(int(done * 100 / total))
            self.status.setText(T.update_downloading.format(
                done=done / 1048576, total=(total or done) / 1048576))
            QApplication.processEvents()

        try:
            path = updater.download(self.release, on_progress,
                                    lambda: self._cancelled)
        except Exception as exc:
            self.status.setText(T.update_failed.format(err=exc))
            self.install.setEnabled(True)
            return
        self.downloaded = path
        self.status.setText(T.update_restart)
        QApplication.processEvents()
        self.accept()

    def reject(self) -> None:  # noqa: D102
        self._cancelled = True
        super().reject()


class SleepTimerDialog(QDialog):
    def __init__(self, controller: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle(T.sleep_title)
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)

        running = controller.sleep_seconds_left > 0
        if running:
            left = controller.sleep_seconds_left
            layout.addWidget(QLabel(T.sleep_running.format(m=left // 60, s=left % 60)))

        presets = QHBoxLayout()
        for minutes in (10, 15, 30, 45, 60, 90):
            b = QPushButton(f"{minutes}")
            b.setProperty("flat", "true")
            b.clicked.connect(lambda _=False, m=minutes: self._set(m))
            presets.addWidget(b)
        layout.addLayout(presets)

        form = QFormLayout()
        self.spin = QSpinBox()
        self.spin.setRange(1, 600)
        self.spin.setValue(30)
        self.spin.setSuffix(T.sleep_minutes)
        form.addRow(T.sleep_stop_after, self.spin)
        layout.addLayout(form)

        self.finish = QCheckBox(T.sleep_finish_track)
        self.finish.setChecked(True)
        layout.addWidget(self.finish)

        buttons = QDialogButtonBox()
        start = buttons.addButton(T.sleep_start, QDialogButtonBox.ButtonRole.AcceptRole)
        start.setProperty("accent", "true")
        if running:
            cancel_timer = buttons.addButton(T.sleep_cancel,
                                             QDialogButtonBox.ButtonRole.DestructiveRole)
            cancel_timer.clicked.connect(self._cancel)
        buttons.addButton(T.close, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _set(self, minutes: int) -> None:
        self.spin.setValue(minutes)
        self._accept()

    def _accept(self) -> None:
        self.controller.start_sleep_timer(self.spin.value(), self.finish.isChecked())
        self.accept()

    def _cancel(self) -> None:
        self.controller.cancel_sleep_timer()
        self.reject()


class EqualizerDialog(QDialog):
    def __init__(self, controller: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle(T.eq_title)
        self.setMinimumWidth(580)
        self._loading = False

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        supported = controller.engine.supports_eq
        if not supported:
            note = QLabel(T.eq_no_support)
            note.setTextFormat(Qt.TextFormat.RichText)
            note.setWordWrap(True)
            note.setObjectName("Subtle")
            layout.addWidget(note)
            if not vlc_available():
                layout.addWidget(QLabel(T.eq_no_vlc))

        top = QHBoxLayout()
        self.enabled = QCheckBox(T.eq_enable)
        self.enabled.setChecked(bool(settings["eq_enabled"]))
        self.enabled.toggled.connect(self._apply)
        top.addWidget(self.enabled)
        top.addStretch(1)
        top.addWidget(QLabel(T.eq_preset))
        self.preset = QComboBox()
        self.preset.addItem(T.eq_custom, "")
        for key in EQ_PRESETS:
            self.preset.addItem(T.eq_presets.get(key, key), key)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        top.addWidget(self.preset)
        layout.addLayout(top)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.sliders: list[QSlider] = []
        self.value_labels: list[QLabel] = []
        bands = list(settings["eq_bands"]) or [0.0] * 10
        for i, freq in enumerate(EQ_FREQUENCIES):
            value = QLabel(f"{bands[i]:+.0f}")
            value.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            value.setObjectName("Faint")
            slider = QSlider(Qt.Orientation.Vertical)
            slider.setRange(-20, 20)
            slider.setValue(int(round(bands[i])))
            slider.setMinimumHeight(150)
            # Gains run either side of zero, so don't fill the groove from the bottom.
            slider.setStyleSheet("QSlider::add-page:vertical { background: transparent; }")
            slider.valueChanged.connect(self._slider_changed)
            label = QLabel(f"{freq // 1000}k" if freq >= 1000 else str(freq))
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            label.setObjectName("Faint")
            grid.addWidget(value, 0, i)
            grid.addWidget(slider, 1, i, Qt.AlignmentFlag.AlignHCenter)
            grid.addWidget(label, 2, i)
            self.sliders.append(slider)
            self.value_labels.append(value)
        layout.addLayout(grid)

        pre = QHBoxLayout()
        pre.addWidget(QLabel(T.eq_preamp))
        self.preamp = QSlider(Qt.Orientation.Horizontal)
        self.preamp.setRange(-20, 20)
        self.preamp.setValue(int(round(float(settings["eq_preamp"]))))
        self.preamp.valueChanged.connect(self._slider_changed)
        self.preamp_label = QLabel(f"{self.preamp.value():+d} dB")
        pre.addWidget(self.preamp, 1)
        pre.addWidget(self.preamp_label)
        layout.addLayout(pre)

        speed = QHBoxLayout()
        speed.addWidget(QLabel(T.eq_speed))
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 3.0)
        self.speed.setSingleStep(0.05)
        self.speed.setDecimals(2)
        self.speed.setValue(float(settings["speed"]))
        self.speed.valueChanged.connect(lambda v: controller.set_speed(v))
        reset = QPushButton("1.0x")
        reset.setProperty("flat", "true")
        reset.clicked.connect(lambda: self.speed.setValue(1.0))
        speed.addWidget(self.speed)
        speed.addWidget(reset)
        speed.addStretch(1)
        layout.addLayout(speed)

        buttons = QDialogButtonBox()
        flat = buttons.addButton(T.eq_reset, QDialogButtonBox.ButtonRole.ResetRole)
        flat.clicked.connect(lambda: self._apply_preset("Flat"))
        close = buttons.addButton(T.close, QDialogButtonBox.ButtonRole.AcceptRole)
        close.setProperty("accent", "true")
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        for widget in [self.enabled, self.preset, self.preamp, *self.sliders]:
            widget.setEnabled(supported)

    def _preset_changed(self) -> None:
        key = self.preset.currentData()
        if key:
            self._apply_preset(key)

    def _apply_preset(self, key: str) -> None:
        if key not in EQ_PRESETS:
            return
        self._loading = True
        for slider, gain in zip(self.sliders, EQ_PRESETS[key]):
            slider.setValue(int(round(gain)))
        self._loading = False
        self._slider_changed()

    def _slider_changed(self) -> None:
        for label, slider in zip(self.value_labels, self.sliders):
            label.setText(f"{slider.value():+d}")
        self.preamp_label.setText(f"{self.preamp.value():+d} dB")
        if not self._loading:
            self._apply()

    def _apply(self) -> None:
        bands = [float(s.value()) for s in self.sliders]
        self.controller.apply_eq(self.enabled.isChecked(), float(self.preamp.value()), bands)


class TagEditorDialog(QDialog):
    """Edit tags on one file, or apply shared fields to a whole selection."""

    saved = Signal()

    FIELDS = [
        ("title", T.f_title), ("artist", T.f_artist), ("album", T.f_album),
        ("albumartist", T.f_albumartist), ("genre", T.f_genre),
        ("composer", T.f_composer), ("year", T.f_year), ("track", T.f_track),
        ("disc", T.f_disc),
    ]

    def __init__(self, rows: Sequence[sqlite3.Row], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rows = list(rows)
        self.multi = len(self.rows) > 1
        self.new_art: bytes | None = None
        self.remove_art = False
        self.setWindowTitle(T.tags_title_multi.format(n=len(self.rows)) if self.multi
                            else T.tags_title)
        self.setMinimumWidth(580)

        layout = QVBoxLayout(self)
        header = QHBoxLayout()

        self.cover = QLabel()
        self.cover.setFixedSize(128, 128)
        self.cover.setPixmap(art_pixmap(self.rows[0]["art_key"], 128, 8,
                                        seed=self.rows[0]["album"] or ""))
        header.addWidget(self.cover)

        cover_side = QVBoxLayout()
        cover_side.addStretch(1)
        pick = QPushButton(T.tags_change_cover)
        pick.clicked.connect(self._pick_cover)
        drop = QPushButton(T.tags_remove_cover)
        drop.clicked.connect(self._drop_cover)
        cover_side.addWidget(pick)
        cover_side.addWidget(drop)
        if self.multi:
            info = QLabel(T.tags_multi_note.format(n=len(self.rows)))
        else:
            info = QLabel(os.path.basename(self.rows[0]["path"]))
            info.setToolTip(self.rows[0]["path"])
        info.setObjectName("Subtle")
        info.setWordWrap(True)
        cover_side.addWidget(info)
        cover_side.addStretch(1)
        header.addLayout(cover_side, 1)
        layout.addLayout(header)

        form = QFormLayout()
        form.setSpacing(8)
        self.inputs: dict[str, QLineEdit] = {}
        for key, label in self.FIELDS:
            if self.multi and key in ("title", "track", "disc"):
                continue
            edit = QLineEdit()
            values = {str(r[key] if r[key] not in (0, None) else "") for r in self.rows}
            if len(values) == 1:
                edit.setText(values.pop())
            else:
                edit.setPlaceholderText(T.tags_multiple_values)
            self.inputs[key] = edit
            form.addRow(label, edit)
        layout.addLayout(form)

        if not self.multi:
            layout.addWidget(QLabel(T.f_lyrics))
            self.lyrics = QPlainTextEdit(self.rows[0]["lyrics"] or "")
            self.lyrics.setMinimumHeight(120)
            layout.addWidget(self.lyrics)
        else:
            self.lyrics = None

        buttons = QDialogButtonBox()
        save = buttons.addButton(T.save, QDialogButtonBox.ButtonRole.AcceptRole)
        save.setProperty("accent", "true")
        buttons.addButton(T.cancel, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _pick_cover(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, T.tags_choose_image, "", T.tags_images_filter
        )
        if not path:
            return
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            QMessageBox.warning(self, T.tags_change_cover, str(exc))
            return
        self.new_art = data
        self.remove_art = False
        pm = QPixmap()
        pm.loadFromData(data)
        if not pm.isNull():
            self.cover.setPixmap(pm.scaled(128, 128, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))

    def _drop_cover(self) -> None:
        self.new_art = None
        self.remove_art = True
        self.cover.setPixmap(art_pixmap("", 128, 8, seed="removed"))

    def _save(self) -> None:
        values: dict[str, str] = {}
        for key, edit in self.inputs.items():
            text = edit.text().strip()
            if self.multi and not text and edit.placeholderText():
                continue
            values[key] = text
        if self.lyrics is not None:
            values["lyrics"] = self.lyrics.toPlainText()

        failures: list[str] = []
        for row in self.rows:
            try:
                write_tags(row["path"], values, self.new_art, self.remove_art)
            except Exception as exc:
                failures.append(f"{os.path.basename(row['path'])}: {exc}")

        art_key = store_art(self.new_art) if self.new_art else ""
        for row in self.rows:
            sets, params = [], []
            for key, value in values.items():
                if key == "lyrics":
                    continue
                sets.append(key + "=?")
                if key in ("year", "track", "disc"):
                    digits = "".join(ch for ch in value if ch.isdigit())
                    params.append(int(digits) if digits else 0)
                else:
                    params.append(value)
            if "lyrics" in values:
                sets.append("lyrics=?")
                params.append(values["lyrics"])
            if self.remove_art:
                sets.append("art_key=?")
                params.append("")
            elif art_key:
                sets.append("art_key=?")
                params.append(art_key)
            if sets:
                params.append(int(row["id"]))
                db.execute("UPDATE songs SET " + ", ".join(sets) + " WHERE id=?", params)

        if failures:
            QMessageBox.warning(
                self, T.tags_write_failed,
                "\n".join(failures[:12]) + ("\n..." if len(failures) > 12 else ""),
            )
        self.saved.emit()
        self.accept()


class SongInfoDialog(QDialog):
    def __init__(self, row: sqlite3.Row, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T.info_title)
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)

        head = QHBoxLayout()
        cover = QLabel()
        cover.setPixmap(art_pixmap(row["art_key"], 96, 8, seed=row["album"] or ""))
        head.addWidget(cover)
        title = QLabel(f"<b>{row['title']}</b><br>{row['artist'] or T.unknown_artist}")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        layout.addLayout(head)

        size_mb = int(row["size"]) / (1024 * 1024)
        fields = [
            (T.f_album, row["album"] or "-"),
            (T.f_albumartist, row["albumartist"] or "-"),
            (T.f_genre, row["genre"] or "-"),
            (T.f_composer, row["composer"] or "-"),
            (T.f_year, str(row["year"]) if row["year"] else "-"),
            (T.info_track_disc, f"{row['track'] or '-'} / {row['disc'] or '-'}"),
            (T.info_duration, format_time(int(row["duration"]) * 1000)),
            (T.info_bitrate, f"{int(row['bitrate']) // 1000} kbps" if row["bitrate"] else "-"),
            (T.info_samplerate, f"{row['samplerate']} Hz" if row["samplerate"] else "-"),
            (T.info_channels, str(row["channels"]) if row["channels"] else "-"),
            (T.info_size, f"{size_mb:.1f} MB"),
            (T.info_plays, str(row["play_count"])),
            (T.info_folder, row["folder"]),
            (T.info_file, row["filename"]),
        ]
        form = QFormLayout()
        for label, value in fields:
            field = QLabel(value)
            field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            field.setWordWrap(True)
            form.addRow(label, field)
        layout.addLayout(form)

        buttons = QDialogButtonBox()
        show = buttons.addButton(T.open_in_explorer, QDialogButtonBox.ButtonRole.ActionRole)
        show.clicked.connect(lambda: os.startfile(row["folder"]))  # noqa: S606
        ok = buttons.addButton(T.close, QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("accent", "true")
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


class PlaylistPicker(QDialog):
    """Pick an existing playlist or make a new one."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T.picker_title)
        self.setMinimumWidth(380)
        self.selected_id: int | None = None

        layout = QVBoxLayout(self)
        new = QPushButton(T.picker_new)
        new.setProperty("accent", "true")
        new.clicked.connect(self._new)
        layout.addWidget(new)

        self.list = QListWidget()
        for row in db.playlists():
            item = QListWidgetItem(f"{row['name']}  ({row['n']})")
            item.setData(Qt.ItemDataRole.UserRole, int(row["id"]))
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(lambda _: self._accept())
        layout.addWidget(self.list, 1)

        buttons = QDialogButtonBox()
        ok = buttons.addButton(T.ok, QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setProperty("accent", "true")
        buttons.addButton(T.cancel, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _new(self) -> None:
        name, ok = QInputDialog.getText(self, T.new_playlist, T.playlist_name)
        name = name.strip()
        if not ok or not name:
            return
        existing = db.playlist_id(name)
        self.selected_id = existing if existing is not None else db.create_playlist(name)
        self.accept()

    def _accept(self) -> None:
        item = self.list.currentItem()
        if item is None:
            self.reject()
            return
        self.selected_id = int(item.data(Qt.ItemDataRole.UserRole))
        self.accept()


class SettingsDialog(QDialog):
    changed = Signal()
    rescanRequested = Signal(bool)

    def __init__(self, controller: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle(T.settings_title)
        self.setMinimumSize(QSize(660, 560))

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._library_tab(), T.s_tab_library)
        tabs.addTab(self._appearance_tab(), T.s_tab_appearance)
        tabs.addTab(self._playback_tab(), T.s_tab_playback)
        tabs.addTab(self._about_tab(), T.s_tab_about)
        layout.addWidget(tabs, 1)

        buttons = QDialogButtonBox()
        close = buttons.addButton(T.close, QDialogButtonBox.ButtonRole.AcceptRole)
        close.setProperty("accent", "true")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

    # -- tabs ---------------------------------------------------------------
    def _library_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        layout.addWidget(QLabel(T.s_music_folders))
        self.folders = QListWidget()
        self.folders.addItems(settings["folders"])
        layout.addWidget(self.folders, 1)

        row = QHBoxLayout()
        add = QPushButton(T.s_add_folder)
        add.clicked.connect(self._add_folder)
        remove = QPushButton(T.s_remove)
        remove.clicked.connect(self._remove_folder)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout.addLayout(row)

        layout.addWidget(QLabel(T.s_excluded))
        self.excluded = QListWidget()
        self.excluded.addItems(settings["excluded_folders"])
        self.excluded.setMaximumHeight(96)
        layout.addWidget(self.excluded)
        row2 = QHBoxLayout()
        add_ex = QPushButton(T.s_exclude_folder)
        add_ex.clicked.connect(self._add_excluded)
        rm_ex = QPushButton(T.s_remove)
        rm_ex.clicked.connect(self._remove_excluded)
        row2.addWidget(add_ex)
        row2.addWidget(rm_ex)
        row2.addStretch(1)
        layout.addLayout(row2)

        form = QFormLayout()
        self.min_duration = QSpinBox()
        self.min_duration.setRange(0, 600)
        self.min_duration.setSuffix(T.s_seconds)
        self.min_duration.setValue(int(settings["min_duration"]))
        self.min_duration.valueChanged.connect(
            lambda v: (settings.set("min_duration", v), settings.save())
        )
        form.addRow(T.s_min_duration, self.min_duration)

        self.scan_start = QCheckBox(T.s_scan_start)
        self.scan_start.setChecked(bool(settings["scan_on_start"]))
        self.scan_start.toggled.connect(
            lambda v: (settings.set("scan_on_start", v), settings.save())
        )
        form.addRow("", self.scan_start)
        layout.addLayout(form)

        scan_row = QHBoxLayout()
        quick = QPushButton(T.s_scan_changes)
        quick.setProperty("accent", "true")
        quick.clicked.connect(lambda: self._rescan(False))
        full = QPushButton(T.s_full_rescan)
        full.clicked.connect(lambda: self._rescan(True))
        scan_row.addWidget(quick)
        scan_row.addWidget(full)
        scan_row.addStretch(1)
        layout.addLayout(scan_row)
        self.count_label = QLabel(T.s_indexed.format(n=db.count()))
        self.count_label.setObjectName("Subtle")
        layout.addWidget(self.count_label)

        layout.addWidget(QLabel(T.s_storage))
        self.storage_label = QLabel("")
        self.storage_label.setObjectName("Faint")
        self.storage_label.setWordWrap(True)
        self.storage_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.storage_label)
        storage_row = QHBoxLayout()
        self.storage_button = QPushButton("")
        self.storage_button.clicked.connect(self._switch_storage)
        storage_row.addWidget(self.storage_button)
        storage_row.addStretch(1)
        layout.addLayout(storage_row)
        explain = QLabel(T.s_storage_explain)
        explain.setObjectName("Faint")
        explain.setWordWrap(True)
        layout.addWidget(explain)
        self._refresh_storage()
        return page

    # -- where the data lives ------------------------------------------------
    def _refresh_storage(self) -> None:
        portable = config.is_portable()
        mode = T.s_storage_portable_now if portable else T.s_storage_roaming_now
        self.storage_label.setText(
            mode + "\n" + T.s_storage_now.format(path=config.DATA_DIR))
        self.storage_button.setText(
            T.s_storage_to_roaming if portable else T.s_storage_to_portable)

    def _switch_storage(self) -> None:
        to_portable = not config.is_portable()
        try:
            target = config.switch_storage(to_portable)
        except Exception as exc:
            QMessageBox.warning(self, T.s_storage, T.storage_failed.format(err=exc))
            return
        self._refresh_storage()
        QMessageBox.information(self, T.s_storage,
                                T.storage_moved.format(path=target))

    def _appearance_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self.theme_box = QComboBox()
        for name in PALETTES:
            self.theme_box.addItem(T.themes.get(name, name), name)
        idx = self.theme_box.findData(settings["theme"])
        self.theme_box.setCurrentIndex(max(0, idx))
        self.theme_box.currentIndexChanged.connect(self._theme_changed)
        form.addRow(T.s_theme, self.theme_box)

        self.accent_box = QComboBox()
        for label, value in ACCENTS:
            self.accent_box.addItem(T.accents.get(label, label), value)
        idx = self.accent_box.findData(settings["accent"])
        self.accent_box.setCurrentIndex(max(0, idx))
        self.accent_box.currentIndexChanged.connect(self._theme_changed)
        form.addRow(T.s_accent, self.accent_box)

        self.tray_close = QCheckBox(T.s_tray_close)
        self.tray_close.setChecked(bool(settings["tray_on_close"]))
        self.tray_close.toggled.connect(
            lambda v: (settings.set("tray_on_close", v), settings.save())
        )
        form.addRow("", self.tray_close)

        self.lyrics_toggle = QCheckBox(T.s_show_lyrics)
        self.lyrics_toggle.setChecked(bool(settings["show_lyrics"]))
        self.lyrics_toggle.toggled.connect(
            lambda v: (settings.set("show_lyrics", v), settings.save(), self.changed.emit())
        )
        form.addRow("", self.lyrics_toggle)

        self.art_tap = QComboBox()
        for key in ["ask"] + ART_TAP_ORDER:
            self.art_tap.addItem(T.art_tap_actions[key], key)
        idx = self.art_tap.findData(settings["art_tap_action"])
        self.art_tap.setCurrentIndex(max(0, idx))
        self.art_tap.currentIndexChanged.connect(
            lambda: (settings.set("art_tap_action", self.art_tap.currentData()),
                     settings.save())
        )
        form.addRow(T.s_art_tap, self.art_tap)

        self.invert_page = QCheckBox(T.s_invert_page_drag)
        self.invert_page.setChecked(bool(settings["invert_page_drag"]))
        self.invert_page.toggled.connect(
            lambda v: (settings.set("invert_page_drag", v), settings.save())
        )
        form.addRow("", self.invert_page)

        gestures = QLabel(T.gestures_help)
        gestures.setObjectName("Subtle")
        gestures.setWordWrap(True)
        form.addRow(T.gestures_title, gestures)
        return page

    def _playback_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self.backend = QComboBox()
        self.backend.addItem(T.s_engine_qt, "auto")
        self.backend.addItem(T.s_engine_vlc, "vlc")
        idx = self.backend.findData(settings["audio_backend"])
        self.backend.setCurrentIndex(max(0, idx))
        self.backend.currentIndexChanged.connect(self._backend_changed)
        form.addRow(T.s_audio_engine, self.backend)

        status = QLabel(T.s_vlc_found if vlc_available() else T.s_vlc_missing)
        status.setObjectName("Faint")
        status.setWordWrap(True)
        form.addRow("", status)

        self.queue_count = QSpinBox()
        self.queue_count.setRange(1, 9)
        self.queue_count.setValue(int(settings["queue_count"]))
        self.queue_count.valueChanged.connect(self._queue_count_changed)
        form.addRow(T.s_queue_count, self.queue_count)
        note = QLabel(T.s_restart_note)
        note.setObjectName("Faint")
        form.addRow("", note)

        self.media_keys = QCheckBox(T.s_media_keys)
        self.media_keys.setChecked(bool(settings["media_keys"]))
        self.media_keys.toggled.connect(
            lambda v: (settings.set("media_keys", v), settings.save(), self.changed.emit())
        )
        form.addRow("", self.media_keys)

        self.resume = QCheckBox(T.s_resume)
        self.resume.setChecked(bool(settings["resume_on_start"]))
        self.resume.toggled.connect(
            lambda v: (settings.set("resume_on_start", v), settings.save())
        )
        form.addRow("", self.resume)

        self.bookmark = QSpinBox()
        self.bookmark.setRange(60, 7200)
        self.bookmark.setSingleStep(60)
        self.bookmark.setSuffix(T.s_seconds)
        self.bookmark.setValue(int(settings["bookmark_threshold"]))
        self.bookmark.valueChanged.connect(
            lambda v: (settings.set("bookmark_threshold", v), settings.save())
        )
        form.addRow(T.s_bookmark, self.bookmark)

        self.auto_update = QCheckBox(T.s_auto_update)
        self.auto_update.setChecked(bool(settings["auto_update"]))
        self.auto_update.toggled.connect(
            lambda v: (settings.set("auto_update", v), settings.save())
        )
        form.addRow("", self.auto_update)
        return page

    def _about_tab(self) -> QWidget:
        from .. import __version__
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.setSpacing(10)

        head_box = QWidget()
        head_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        head = QHBoxLayout(head_box)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(14)
        logo = QLabel()
        logo.setPixmap(icons.logo_pixmap(72))
        logo.setFixedSize(72, 72)
        head.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        name = QLabel(f"<b>{T.app_title}</b>")
        titles.addWidget(name)
        version = QLabel(f"{__version__}")
        version.setObjectName("Faint")
        titles.addWidget(version)
        credit = QLabel(T.about_credit.format(author=T.author))
        credit.setObjectName("Credit")
        credit.setStyleSheet("font-size: 12pt;")
        titles.addWidget(credit)

        links = QHBoxLayout()
        links.setSpacing(8)
        site = QPushButton(T.author_url.replace("https://", "").rstrip("/"))
        site.setProperty("accent", "true")
        site.setIcon(icons.icon("open", "#101114", 16))
        site.setCursor(Qt.CursorShape.PointingHandCursor)
        site.setToolTip(T.author_tip)
        site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(T.author_url)))
        links.addWidget(site)
        links.addStretch(1)
        titles.addLayout(links)
        titles.addStretch(1)
        head.addLayout(titles, 1)
        layout.addWidget(head_box)

        text = QLabel(T.about_blurb)
        text.setWordWrap(True)
        text.setObjectName("Subtle")
        layout.addWidget(text)

        independent = QLabel(T.about_independent)
        independent.setWordWrap(True)
        independent.setObjectName("Faint")
        layout.addWidget(independent)

        layout.addWidget(QLabel(T.about_library.format(n=db.count())))
        folder = QLabel(T.about_data_folder.format(path=settings.path.parent))
        folder.setObjectName("Faint")
        folder.setWordWrap(True)
        layout.addWidget(folder)
        layout.addStretch(1)
        return page

    # -- handlers -----------------------------------------------------------
    def _add_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, T.s_add_folder)
        if not path:
            return
        folders = list(settings["folders"])
        if path not in folders:
            folders.append(path)
            settings.set("folders", folders)
            settings.save()
            self.folders.addItem(path)
            self._rescan(False)

    def _remove_folder(self) -> None:
        item = self.folders.currentItem()
        if item is None:
            return
        folders = [f for f in settings["folders"] if f != item.text()]
        settings.set("folders", folders)
        settings.save()
        self.folders.takeItem(self.folders.row(item))
        self._rescan(False)

    def _add_excluded(self) -> None:
        path = QFileDialog.getExistingDirectory(self, T.s_exclude_folder)
        if not path:
            return
        excluded = list(settings["excluded_folders"])
        if path not in excluded:
            excluded.append(path)
            settings.set("excluded_folders", excluded)
            settings.save()
            self.excluded.addItem(path)
            self._rescan(False)

    def _remove_excluded(self) -> None:
        item = self.excluded.currentItem()
        if item is None:
            return
        excluded = [f for f in settings["excluded_folders"] if f != item.text()]
        settings.set("excluded_folders", excluded)
        settings.save()
        self.excluded.takeItem(self.excluded.row(item))

    def _rescan(self, full: bool) -> None:
        self.rescanRequested.emit(full)

    def _theme_changed(self) -> None:
        settings.set("theme", self.theme_box.currentData())
        settings.set("accent", self.accent_box.currentData())
        settings.save()
        self.changed.emit()

    def _backend_changed(self) -> None:
        name = self.backend.currentData()
        settings.set("audio_backend", name)
        settings.save()
        self.controller.switch_backend(name)
        self.changed.emit()

    def _queue_count_changed(self, value: int) -> None:
        settings.set("queue_count", int(value))
        settings.save()
