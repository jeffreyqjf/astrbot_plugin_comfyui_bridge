"""Bounded, disposable read cache for versioned files."""

import json
import sqlite3
from collections import Counter
from contextlib import suppress
from threading import Lock

_CACHE = Counter()
_LOCK = Lock()


def cache_stats():
    with _LOCK:
        return dict(_CACHE)


def _count(key):
    with _LOCK:
        _CACHE[key] += 1


def file_version(stat):
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


class FileIndex:
    """One connection per listing. Never hold a write transaction during a scan."""

    def __init__(self, path):
        self.path = path
        self.db = None
        self.pending = []
        self.opened = False

    def __enter__(self):
        return self

    def open(self):
        if self.opened:
            return
        self.opened = True
        try:
            self.db = sqlite3.connect(self.path, timeout=0.05)
            # Bound disk use even when files are frequently renamed outside the plugin.
            page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
            self.db.execute(f"PRAGMA max_page_count={512 * 1024**2 // page_size}")
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS gallery_v1 ("
                "path TEXT PRIMARY KEY, version TEXT NOT NULL, payload BLOB NOT NULL)"
            )
            self.db.execute("BEGIN")
        except sqlite3.Error:
            _count("errors")
            self._close()

    def _close(self):
        if self.db is not None:
            with suppress(sqlite3.Error):
                self.db.close()
            self.db = None

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._flush()
        self._close()

    def _flush(self):
        if self.db is None or not self.pending:
            return
        try:
            self.db.commit()
            with self.db:
                self.db.executemany("INSERT OR REPLACE INTO gallery_v1 VALUES (?, ?, ?)", self.pending)
            self.db.execute("BEGIN")
        except sqlite3.Error:
            _count("errors")
            self._close()
        self.pending.clear()

    def read(self, path, stat, load):
        return self.read_version(path, file_version(stat), load)

    def read_version(self, path, version, load):
        self.open()
        if self.db is None:
            return load()
        key = str(path), str(version)
        try:
            row = self.db.execute("SELECT payload FROM gallery_v1 WHERE path=? AND version=?", key).fetchone()
        except (sqlite3.Error, UnicodeError):
            self._close()
            return load()
        if row:
            with suppress(ValueError, TypeError, RecursionError):
                value = json.loads(row[0])
                if isinstance(value, dict):
                    _count("hits")
                    return value
        _count("misses")
        value = load()
        if value is not None:
            with suppress(ValueError, TypeError, RecursionError):
                raw = json.dumps(value, separators=(",", ":")).encode()
                if len(raw) <= 256 * 1024:
                    self.pending.append((*key, raw))
                    if len(self.pending) >= 128:
                        self._flush()
        return value
