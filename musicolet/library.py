"""Library scanning and the queries that back every browse tab."""
from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from PySide6.QtCore import QObject, QThread, Signal

from .config import settings
from .db import SONG_COLUMNS, db
from .tags import AUDIO_EXTS, read_song

# ---------------------------------------------------------------------------
# Scanner


class ScanWorker(QObject):
    progress = Signal(int, int, str)   # done, total, current path
    finished = Signal(int, int, int)   # added, updated, removed
    failed = Signal(str)

    def __init__(self, folders: list[str], excluded: list[str], min_duration: int,
                 full: bool = False) -> None:
        super().__init__()
        self.folders = folders
        self.excluded = [os.path.normcase(os.path.abspath(e)) for e in excluded]
        self.min_duration = min_duration
        self.full = full
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def _excluded(self, path: str) -> bool:
        norm = os.path.normcase(path)
        return any(norm == e or norm.startswith(e + os.sep) for e in self.excluded)

    def run(self) -> None:
        try:
            self._run()
        except Exception as exc:  # pragma: no cover - defensive
            self.failed.emit(str(exc))

    def _run(self) -> None:
        found: list[str] = []
        for root in self.folders:
            if self._stop:
                break
            if not os.path.isdir(root):
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                if self._stop:
                    break
                dirnames[:] = [
                    d for d in dirnames
                    if not d.startswith(".")
                    and d.lower() not in ("$recycle.bin", "system volume information")
                    and not self._excluded(os.path.join(dirpath, d))
                ]
                if self._excluded(dirpath):
                    dirnames[:] = []
                    continue
                for name in filenames:
                    if os.path.splitext(name)[1].lower() in AUDIO_EXTS:
                        found.append(os.path.join(dirpath, name))

        known = db.all_paths()
        found_set = set(found)
        removed = [p for p in known if p not in found_set]

        todo: list[str] = []
        for path in found:
            if self.full or path not in known:
                todo.append(path)
                continue
            try:
                if abs(os.path.getmtime(path) - known[path][1]) > 1:
                    todo.append(path)
            except OSError:
                pass

        total = len(todo)
        added = updated = 0
        batch: list[dict[str, Any]] = []
        folder_art: dict[str, str] = {}
        self.progress.emit(0, total, "")

        for i, path in enumerate(todo, 1):
            if self._stop:
                break
            record = read_song(path, folder_art)
            if record is None:
                continue
            if record["duration"] and record["duration"] < self.min_duration:
                continue
            batch.append(record)
            if path in known:
                updated += 1
            else:
                added += 1
            if len(batch) >= 200:
                db.upsert_songs(batch)
                batch.clear()
            if i % 10 == 0 or i == total:
                self.progress.emit(i, total, path)

        if batch:
            db.upsert_songs(batch)
        if removed and not self._stop:
            db.delete_paths(removed)
        db.set_meta("last_scan", str(time.time()))
        db.close()
        self.finished.emit(added, updated, len(removed))


class LibraryScanner(QObject):
    """Owns the scanner thread and re-emits its signals on the GUI thread."""

    started = Signal()
    progress = Signal(int, int, str)
    finished = Signal(int, int, int)

    def __init__(self) -> None:
        super().__init__()
        self._thread: QThread | None = None
        self._worker: ScanWorker | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.isRunning()

    def start(self, full: bool = False) -> bool:
        if self.running:
            return False
        folders = [f for f in settings["folders"] if os.path.isdir(f)]
        if not folders:
            return False
        worker = ScanWorker(
            folders, settings["excluded_folders"], int(settings["min_duration"]), full
        )
        thread = QThread()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self.progress)
        worker.finished.connect(self._on_finished)
        worker.failed.connect(lambda msg: self._on_finished(0, 0, 0))
        self._worker, self._thread = worker, thread
        thread.start()
        self.started.emit()
        return True

    def _on_finished(self, added: int, updated: int, removed: int) -> None:
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(5000)
        self._thread = None
        self._worker = None
        self.finished.emit(added, updated, removed)

    def stop(self) -> None:
        if self._worker is not None:
            self._worker.stop()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)


# ---------------------------------------------------------------------------
# Query helpers

SORTS = {
    "title":   "title COLLATE NOCASE",
    "artist":  "artist COLLATE NOCASE, album COLLATE NOCASE, disc, track",
    "album":   "album COLLATE NOCASE, disc, track",
    "added":   "date_added DESC",
    "year":    "year DESC, album COLLATE NOCASE",
    "duration": "duration DESC",
    "plays":   "play_count DESC, last_played DESC",
    "path":    "path COLLATE NOCASE",
}


def songs(sort: str = "title", descending: bool = False) -> list[sqlite3.Row]:
    order = SORTS.get(sort, SORTS["title"])
    if descending:
        order = ", ".join(
            part.strip().removesuffix(" DESC") if part.strip().endswith("DESC")
            else part.strip() + " DESC"
            for part in order.split(",")
        )
    return db.query("SELECT " + SONG_COLUMNS + " FROM songs ORDER BY " + order)


def album_key(row: Any) -> str:
    artist = (row["albumartist"] or row["artist"] or "").strip()
    return (row["album"] or "").strip() + "\x00" + artist


@dataclass
class Group:
    key: str
    name: str
    subtitle: str
    count: int
    art_key: str
    year: int = 0
    duration: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


def albums() -> list[Group]:
    rows = db.query(
        "SELECT album, COALESCE(NULLIF(albumartist,''), artist) AS aa, "
        "COUNT(*) AS n, MAX(year) AS year, SUM(duration) AS total, "
        "MAX(CASE WHEN art_key <> '' THEN art_key END) AS art "
        "FROM songs GROUP BY album COLLATE NOCASE, aa COLLATE NOCASE "
        "ORDER BY album COLLATE NOCASE"
    )
    out = []
    for r in rows:
        name = r["album"] or "Unknown album"
        artist = r["aa"] or "Unknown artist"
        out.append(Group(
            key=(r["album"] or "") + "\x00" + (r["aa"] or ""),
            name=name, subtitle=artist, count=int(r["n"]),
            art_key=r["art"] or "", year=int(r["year"] or 0),
            duration=int(r["total"] or 0),
            extra={"album": r["album"] or "", "artist": r["aa"] or ""},
        ))
    return out


def album_songs(album: str, artist: str) -> list[sqlite3.Row]:
    return db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs "
        "WHERE album = ? AND COALESCE(NULLIF(albumartist,''), artist) = ? "
        "ORDER BY disc, track, title COLLATE NOCASE",
        (album, artist),
    )


def artists() -> list[Group]:
    rows = db.query(
        "SELECT COALESCE(NULLIF(albumartist,''), artist) AS aa, COUNT(*) AS n, "
        "COUNT(DISTINCT album) AS albums, SUM(duration) AS total, "
        "MAX(CASE WHEN art_key <> '' THEN art_key END) AS art "
        "FROM songs GROUP BY aa COLLATE NOCASE ORDER BY aa COLLATE NOCASE"
    )
    out = []
    for r in rows:
        name = r["aa"] or "Unknown artist"
        albums_n = int(r["albums"] or 0)
        out.append(Group(
            key=r["aa"] or "", name=name,
            subtitle=f"{albums_n} album{'s' if albums_n != 1 else ''}",
            count=int(r["n"]), art_key=r["art"] or "",
            duration=int(r["total"] or 0),
            extra={"artist": r["aa"] or ""},
        ))
    return out


def artist_songs(artist: str) -> list[sqlite3.Row]:
    return db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs "
        "WHERE COALESCE(NULLIF(albumartist,''), artist) = ? "
        "ORDER BY album COLLATE NOCASE, disc, track",
        (artist,),
    )


def genres() -> list[Group]:
    rows = db.query(
        "SELECT genre, COUNT(*) AS n, SUM(duration) AS total, "
        "MAX(CASE WHEN art_key <> '' THEN art_key END) AS art "
        "FROM songs GROUP BY genre COLLATE NOCASE ORDER BY genre COLLATE NOCASE"
    )
    out = []
    for r in rows:
        name = r["genre"] or "Unknown genre"
        out.append(Group(
            key=r["genre"] or "", name=name, subtitle=f"{r['n']} songs",
            count=int(r["n"]), art_key=r["art"] or "", duration=int(r["total"] or 0),
            extra={"genre": r["genre"] or ""},
        ))
    return out


def genre_songs(genre: str) -> list[sqlite3.Row]:
    return db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs WHERE genre = ? "
        "ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE, disc, track",
        (genre,),
    )


def folder_prefix(folder: str) -> str:
    """The path a child folder of `folder` must start with.

    A drive root already ends in a separator; appending another one produces
    a prefix that matches nothing, which is how a whole drive full of music
    can show up as an empty folder.
    """
    folder = os.path.normpath(folder)
    return folder if folder.endswith(os.sep) else folder + os.sep


def folder_songs(folder: str, recursive: bool = False) -> list[sqlite3.Row]:
    """Songs in a folder.

    Paths are compared case-insensitively and with a normalised separator:
    what the scanner walked and what the settings hold can differ in both,
    and a mismatch would quietly show an empty folder.
    """
    folder = os.path.normpath(folder)
    if recursive:
        return db.query(
            "SELECT " + SONG_COLUMNS + " FROM songs "
            "WHERE folder = ? COLLATE NOCASE "
            "OR folder LIKE ? ESCAPE '\\' COLLATE NOCASE "
            "ORDER BY folder COLLATE NOCASE, disc, track, filename COLLATE NOCASE",
            (folder, _like_prefix(folder_prefix(folder))),
        )
    return db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs WHERE folder = ? COLLATE NOCASE "
        "ORDER BY disc, track, filename COLLATE NOCASE",
        (folder,),
    )


def _like_prefix(prefix: str) -> str:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def folder_counts() -> dict[str, int]:
    rows = db.query("SELECT folder, COUNT(*) AS n FROM songs GROUP BY folder")
    return {r["folder"]: int(r["n"]) for r in rows}


def search(text: str, limit: int = 400) -> dict[str, list[Any]]:
    text = text.strip()
    if not text:
        return {"songs": [], "albums": [], "artists": [], "folders": []}
    like = "%" + text.replace("%", "\\%").replace("_", "\\_") + "%"
    songs_hit = db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs WHERE "
        "title LIKE ? ESCAPE '\\' OR artist LIKE ? ESCAPE '\\' OR "
        "album LIKE ? ESCAPE '\\' OR filename LIKE ? ESCAPE '\\' "
        "ORDER BY CASE WHEN title LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, "
        "title COLLATE NOCASE LIMIT ?",
        (like, like, like, like, like, limit),
    )
    lowered = text.lower()
    albums_hit = [g for g in albums() if lowered in g.name.lower()][:60]
    artists_hit = [g for g in artists() if lowered in g.name.lower()][:60]
    folders_hit = [f for f in folder_counts() if lowered in os.path.basename(f).lower()][:60]
    return {
        "songs": songs_hit,
        "albums": albums_hit,
        "artists": artists_hit,
        "folders": sorted(folders_hit, key=str.lower),
    }


def recently_added(limit: int = 150) -> list[sqlite3.Row]:
    return db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs ORDER BY date_added DESC LIMIT ?", (limit,)
    )


def recently_played(limit: int = 150) -> list[sqlite3.Row]:
    return db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs WHERE last_played > 0 "
        "ORDER BY last_played DESC LIMIT ?", (limit,)
    )


def most_played(limit: int = 150) -> list[sqlite3.Row]:
    return db.query(
        "SELECT " + SONG_COLUMNS + " FROM songs WHERE play_count > 0 "
        "ORDER BY play_count DESC, last_played DESC LIMIT ?", (limit,)
    )


def ids_of(rows: Iterable[Any]) -> list[int]:
    return [int(r["id"]) for r in rows]


scanner = LibraryScanner()
