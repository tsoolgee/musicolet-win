"""SQLite-backed library index.

One connection per thread (the scanner runs off the GUI thread), created lazily.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id          INTEGER PRIMARY KEY,
    path        TEXT UNIQUE NOT NULL,
    folder      TEXT NOT NULL,
    filename    TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    artist      TEXT NOT NULL DEFAULT '',
    album       TEXT NOT NULL DEFAULT '',
    albumartist TEXT NOT NULL DEFAULT '',
    genre       TEXT NOT NULL DEFAULT '',
    composer    TEXT NOT NULL DEFAULT '',
    track       INTEGER NOT NULL DEFAULT 0,
    disc        INTEGER NOT NULL DEFAULT 0,
    year        INTEGER NOT NULL DEFAULT 0,
    duration    INTEGER NOT NULL DEFAULT 0,
    bitrate     INTEGER NOT NULL DEFAULT 0,
    samplerate  INTEGER NOT NULL DEFAULT 0,
    channels    INTEGER NOT NULL DEFAULT 0,
    size        INTEGER NOT NULL DEFAULT 0,
    mtime       REAL    NOT NULL DEFAULT 0,
    art_key     TEXT    NOT NULL DEFAULT '',
    lyrics      TEXT    NOT NULL DEFAULT '',
    play_count  INTEGER NOT NULL DEFAULT 0,
    skip_count  INTEGER NOT NULL DEFAULT 0,
    last_played REAL    NOT NULL DEFAULT 0,
    date_added  REAL    NOT NULL DEFAULT 0,
    rating      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_songs_folder      ON songs(folder);
CREATE INDEX IF NOT EXISTS idx_songs_album       ON songs(album);
CREATE INDEX IF NOT EXISTS idx_songs_artist      ON songs(artist);
CREATE INDEX IF NOT EXISTS idx_songs_albumartist ON songs(albumartist);
CREATE INDEX IF NOT EXISTS idx_songs_genre       ON songs(genre);

CREATE TABLE IF NOT EXISTS playlists (
    id      INTEGER PRIMARY KEY,
    name    TEXT UNIQUE NOT NULL,
    created REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    song_id     INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    pos         INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pl_items ON playlist_items(playlist_id, pos);

CREATE TABLE IF NOT EXISTS queue_items (
    queue   INTEGER NOT NULL,
    pos     INTEGER NOT NULL,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_queue_items ON queue_items(queue, pos);

CREATE TABLE IF NOT EXISTS queue_state (
    queue    INTEGER PRIMARY KEY,
    name     TEXT NOT NULL DEFAULT '',
    current  INTEGER NOT NULL DEFAULT -1,
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS bookmarks (
    song_id  INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    updated  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

SONG_FIELDS = [
    "id", "path", "folder", "filename", "title", "artist", "album", "albumartist",
    "genre", "composer", "track", "disc", "year", "duration", "bitrate", "samplerate",
    "channels", "size", "mtime", "art_key", "lyrics", "play_count", "skip_count",
    "last_played", "date_added", "rating",
]
SONG_COLUMNS = ", ".join(SONG_FIELDS)
SONG_COLUMNS_S = ", ".join("s." + f for f in SONG_FIELDS)


class Database:
    def __init__(self, path: Path = DB_PATH) -> None:
        self.path = path
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._init_schema()

    # -- connection handling ------------------------------------------------
    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.path), timeout=30)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    def _init_schema(self) -> None:
        with self._write_lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # -- generic helpers ----------------------------------------------------
    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        return self.conn.execute(sql, params).fetchone()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._write_lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def executemany(self, sql: str, seq: Iterable[Sequence[Any]]) -> None:
        with self._write_lock:
            self.conn.executemany(sql, seq)
            self.conn.commit()

    def get_meta(self, key: str, default: str = "") -> str:
        row = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO meta(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    # -- songs --------------------------------------------------------------
    def all_paths(self) -> dict[str, tuple[int, float]]:
        rows = self.query("SELECT id, path, mtime FROM songs")
        return {r["path"]: (r["id"], r["mtime"]) for r in rows}

    def upsert_songs(self, records: list[dict[str, Any]]) -> None:
        if not records:
            return
        cols = [
            "path", "folder", "filename", "title", "artist", "album", "albumartist",
            "genre", "composer", "track", "disc", "year", "duration", "bitrate",
            "samplerate", "channels", "size", "mtime", "art_key", "lyrics", "date_added",
        ]
        placeholders = ",".join("?" for _ in cols)
        updates = ",".join(c + "=excluded." + c for c in cols if c != "date_added")
        sql = (
            "INSERT INTO songs(" + ",".join(cols) + ") VALUES(" + placeholders + ") "
            "ON CONFLICT(path) DO UPDATE SET " + updates
        )
        self.executemany(sql, [[r.get(c, "") for c in cols] for r in records])

    def delete_paths(self, paths: Sequence[str]) -> None:
        if not paths:
            return
        with self._write_lock:
            self.conn.executemany("DELETE FROM songs WHERE path=?", [(p,) for p in paths])
            self.conn.commit()

    def song(self, song_id: int) -> sqlite3.Row | None:
        return self.one("SELECT " + SONG_COLUMNS + " FROM songs WHERE id=?", (song_id,))

    def song_by_path(self, path: str) -> sqlite3.Row | None:
        return self.one("SELECT " + SONG_COLUMNS + " FROM songs WHERE path=?", (path,))

    def songs_by_ids(self, ids: Sequence[int]) -> list[sqlite3.Row]:
        if not ids:
            return []
        out: list[sqlite3.Row] = []
        by_id: dict[int, sqlite3.Row] = {}
        chunk = 800
        unique = list(dict.fromkeys(ids))
        for i in range(0, len(unique), chunk):
            part = unique[i:i + chunk]
            marks = ",".join("?" for _ in part)
            for r in self.query(
                "SELECT " + SONG_COLUMNS + " FROM songs WHERE id IN (" + marks + ")", part
            ):
                by_id[r["id"]] = r
        for i in ids:
            if i in by_id:
                out.append(by_id[i])
        return out

    def count(self) -> int:
        row = self.one("SELECT COUNT(*) AS c FROM songs")
        return int(row["c"]) if row else 0

    def bump_play(self, song_id: int) -> None:
        self.execute(
            "UPDATE songs SET play_count = play_count + 1, last_played = ? WHERE id = ?",
            (time.time(), song_id),
        )

    def bump_skip(self, song_id: int) -> None:
        self.execute("UPDATE songs SET skip_count = skip_count + 1 WHERE id = ?", (song_id,))

    def set_rating(self, song_id: int, rating: int) -> None:
        self.execute("UPDATE songs SET rating=? WHERE id=?", (rating, song_id))

    # -- bookmarks ----------------------------------------------------------
    def set_bookmark(self, song_id: int, position: int) -> None:
        self.execute(
            "INSERT INTO bookmarks(song_id, position, updated) VALUES(?,?,?) "
            "ON CONFLICT(song_id) DO UPDATE SET position=excluded.position, "
            "updated=excluded.updated",
            (song_id, position, time.time()),
        )

    def bookmark(self, song_id: int) -> int:
        row = self.one("SELECT position FROM bookmarks WHERE song_id=?", (song_id,))
        return int(row["position"]) if row else 0

    def clear_bookmark(self, song_id: int) -> None:
        self.execute("DELETE FROM bookmarks WHERE song_id=?", (song_id,))

    def bookmarked_songs(self) -> list[sqlite3.Row]:
        return self.query(
            "SELECT " + SONG_COLUMNS_S + ", b.position AS bookmark "
            "FROM bookmarks b JOIN songs s ON s.id = b.song_id ORDER BY b.updated DESC"
        )

    # -- playlists ----------------------------------------------------------
    def playlists(self) -> list[sqlite3.Row]:
        return self.query(
            "SELECT p.id, p.name, p.created, COUNT(i.song_id) AS n, "
            "       COALESCE(SUM(s.duration), 0) AS total "
            "FROM playlists p "
            "LEFT JOIN playlist_items i ON i.playlist_id = p.id "
            "LEFT JOIN songs s ON s.id = i.song_id "
            "GROUP BY p.id ORDER BY p.name COLLATE NOCASE"
        )

    def create_playlist(self, name: str) -> int:
        cur = self.execute(
            "INSERT INTO playlists(name, created) VALUES(?,?)", (name, time.time())
        )
        return int(cur.lastrowid or 0)

    def playlist_id(self, name: str) -> int | None:
        row = self.one("SELECT id FROM playlists WHERE name=?", (name,))
        return int(row["id"]) if row else None

    def rename_playlist(self, pid: int, name: str) -> None:
        self.execute("UPDATE playlists SET name=? WHERE id=?", (name, pid))

    def delete_playlist(self, pid: int) -> None:
        self.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def playlist_songs(self, pid: int) -> list[sqlite3.Row]:
        return self.query(
            "SELECT " + SONG_COLUMNS_S + " FROM playlist_items i "
            "JOIN songs s ON s.id = i.song_id WHERE i.playlist_id = ? ORDER BY i.pos",
            (pid,),
        )

    def add_to_playlist(self, pid: int, song_ids: Sequence[int]) -> int:
        if not song_ids:
            return 0
        row = self.one(
            "SELECT COALESCE(MAX(pos), -1) AS m FROM playlist_items WHERE playlist_id=?",
            (pid,),
        )
        start = int(row["m"]) + 1 if row else 0
        self.executemany(
            "INSERT INTO playlist_items(playlist_id, song_id, pos) VALUES(?,?,?)",
            [(pid, sid, start + i) for i, sid in enumerate(song_ids)],
        )
        return len(song_ids)

    def set_playlist_songs(self, pid: int, song_ids: Sequence[int]) -> None:
        with self._write_lock:
            self.conn.execute("DELETE FROM playlist_items WHERE playlist_id=?", (pid,))
            self.conn.executemany(
                "INSERT INTO playlist_items(playlist_id, song_id, pos) VALUES(?,?,?)",
                [(pid, sid, i) for i, sid in enumerate(song_ids)],
            )
            self.conn.commit()

    # -- queues -------------------------------------------------------------
    def load_queue(self, index: int) -> tuple[list[int], int, int, str]:
        rows = self.query(
            "SELECT song_id FROM queue_items WHERE queue=? ORDER BY pos", (index,)
        )
        state = self.one(
            "SELECT name, current, position FROM queue_state WHERE queue=?", (index,)
        )
        ids = [int(r["song_id"]) for r in rows]
        if state is None:
            return ids, -1, 0, ""
        return ids, int(state["current"]), int(state["position"]), state["name"] or ""

    def save_queue(self, index: int, song_ids: Sequence[int], current: int,
                   position: int, name: str = "") -> None:
        with self._write_lock:
            self.conn.execute("DELETE FROM queue_items WHERE queue=?", (index,))
            self.conn.executemany(
                "INSERT INTO queue_items(queue, pos, song_id) VALUES(?,?,?)",
                [(index, i, sid) for i, sid in enumerate(song_ids)],
            )
            self.conn.execute(
                "INSERT INTO queue_state(queue, name, current, position) VALUES(?,?,?,?) "
                "ON CONFLICT(queue) DO UPDATE SET name=excluded.name, "
                "current=excluded.current, position=excluded.position",
                (index, name, current, position),
            )
            self.conn.commit()


db = Database()
