"""The shared song action menu and the file operations behind it.

On Android this menu is what a long-press opens; here it opens from a long
right-press, from the Menu key, or from the ⋮ buttons.
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
from typing import Any, Callable, Sequence

from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QMenu, QMessageBox, QWidget

from .. import icons
from ..db import db
from ..strings import T
from .dialogs import PlaylistPicker, SongInfoDialog, TagEditorDialog


def reveal_in_explorer(path: str) -> None:
    if os.path.exists(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])  # noqa: S603,S607
    elif os.path.isdir(os.path.dirname(path)):
        os.startfile(os.path.dirname(path))  # noqa: S606


def add_to_playlist(parent: QWidget, song_ids: Sequence[int]) -> str:
    picker = PlaylistPicker(parent)
    if picker.exec() != PlaylistPicker.DialogCode.Accepted or picker.selected_id is None:
        return ""
    existing = {int(r["id"]) for r in db.playlist_songs(picker.selected_id)}
    fresh = [sid for sid in song_ids if sid not in existing]
    db.add_to_playlist(picker.selected_id, fresh)
    skipped = len(song_ids) - len(fresh)
    if skipped:
        return T.added_n_playlist_dup.format(n=len(fresh), m=skipped)
    return T.added_n_playlist.format(n=len(fresh))


def delete_files(parent: QWidget, rows: Sequence[sqlite3.Row]) -> bool:
    names = "\n".join(os.path.basename(r["path"]) for r in rows[:10])
    if len(rows) > 10:
        names += T.delete_more.format(n=len(rows) - 10)
    answer = QMessageBox.warning(
        parent, T.delete_title, T.delete_q.format(n=len(rows), names=names),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    failed = []
    removed = []
    for row in rows:
        try:
            os.remove(row["path"])
            removed.append(row["path"])
        except OSError as exc:
            failed.append(f"{os.path.basename(row['path'])}: {exc}")
    db.delete_paths(removed)
    if failed:
        QMessageBox.warning(parent, T.delete_title, "\n".join(failed[:10]))
    return bool(removed)


def song_context_menu(
    host: Any,
    parent: QWidget,
    rows: Sequence[sqlite3.Row],
    *,
    queue_positions: Sequence[int] | None = None,
    playlist_id: int | None = None,
    on_change: Callable[[], None] | None = None,
    on_multi_select: Callable[[], None] | None = None,
) -> QMenu | None:
    """Build the action menu shown over any list of songs."""
    if not rows:
        return None
    controller = host.controller
    theme = host.theme
    ids = [int(r["id"]) for r in rows]
    single = rows[0] if len(rows) == 1 else None
    color = theme.c("text_dim")
    menu = QMenu(parent)

    def act(label: str, icon_name: str, handler: Callable[[], None]) -> QAction:
        action = QAction(icons.icon(icon_name, color, 18), label, menu)
        action.triggered.connect(lambda: handler())
        menu.addAction(action)
        return action

    act(T.ctx_play, "play", lambda: controller.play_songs(ids))
    act(T.ctx_play_next, "queue_add", lambda: controller.play_next_of(ids))
    act(T.ctx_add_to.format(name=controller.queue.display_name), "queue",
        lambda: controller.enqueue(ids))

    if len(controller.queues) > 1:
        sub = QMenu(T.ctx_add_to_queue_menu, menu)
        sub.setIcon(icons.icon("queue", color, 18))
        for q in controller.queues:
            label = q.display_name + (f"  ({len(q)})" if len(q) else f"  ({T.empty_word})")
            action = QAction(label, sub)
            action.triggered.connect(
                lambda _=False, index=q.index: controller.enqueue(ids, index)
            )
            sub.addAction(action)
        menu.addMenu(sub)

    menu.addSeparator()
    act(T.ctx_add_playlist, "playlist_add",
        lambda: host.toast(add_to_playlist(parent, ids)))
    if on_multi_select is not None:
        act(T.ctx_multi_select, "check", on_multi_select)

    if queue_positions is not None:
        act(T.ctx_remove_queue, "close",
            lambda: controller.remove_from_queue(list(queue_positions)))
    if playlist_id is not None:
        def _remove_from_playlist() -> None:
            keep = [int(r["id"]) for r in db.playlist_songs(playlist_id)]
            drop = set(ids)
            seen: set[int] = set()
            result = []
            for sid in keep:
                if sid in drop and sid not in seen:
                    seen.add(sid)
                    continue
                result.append(sid)
            db.set_playlist_songs(playlist_id, result)
            if on_change:
                on_change()
        act(T.ctx_remove_playlist, "close", _remove_from_playlist)

    menu.addSeparator()
    if single is not None:
        if single["album"]:
            act(T.ctx_goto_album, "album",
                lambda: host.open_album(single["album"],
                                        single["albumartist"] or single["artist"]))
        if single["artist"]:
            act(T.ctx_goto_artist, "artist",
                lambda: host.open_artist(single["albumartist"] or single["artist"]))
        act(T.ctx_goto_folder, "folder", lambda: host.open_folder(single["folder"]))
        menu.addSeparator()

    def _edit() -> None:
        dialog = TagEditorDialog(rows, parent)
        dialog.saved.connect(on_change or host.refresh_views)
        dialog.exec()

    act(T.ctx_edit_tags, "edit", _edit)
    if single is not None:
        act(T.ctx_song_info, "info", lambda: SongInfoDialog(single, parent).exec())
        act(T.ctx_show_explorer, "open", lambda: reveal_in_explorer(single["path"]))
        act(T.ctx_copy_path, "save",
            lambda: QGuiApplication.clipboard().setText(single["path"]))

    menu.addSeparator()

    def _delete() -> None:
        if delete_files(parent, rows):
            host.refresh_views()
            if on_change:
                on_change()

    act(T.ctx_delete, "delete", _delete)
    return menu
