"""Short-lived account navigation. Durable choices stay in gallery_pages JSON."""

import sqlite3
import time
from contextlib import closing

PAGE_TTL = 30 * 60
PAGE_LIMIT = 1000


def page_memory(directory, owner, key=None, page=None, *, ttl=PAGE_TTL):
    path = directory / "page_memory.sqlite3"
    if path.resolve() != path.absolute():
        raise ValueError("Invalid navigation database path")
    now = int(time.time())
    if key is None and not path.exists():
        return {}, {}
    with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS pages (owner TEXT, name TEXT, page INTEGER, saved INTEGER, "
                   "PRIMARY KEY(owner, name))")
        db.execute("CREATE INDEX IF NOT EXISTS page_saved ON pages(saved)")
        db.execute("DELETE FROM pages WHERE saved <= ?", (now - ttl,))
        if key is not None:
            db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?)", (owner, key, page, now))
            db.execute("DELETE FROM pages WHERE rowid IN (SELECT rowid FROM pages WHERE owner=? "
                       "ORDER BY saved DESC, rowid DESC LIMIT -1 OFFSET ?)", (owner, PAGE_LIMIT))
            return
        rows = db.execute("SELECT name, page, saved FROM pages WHERE owner=?", (owner,)).fetchall()
        return ({name: number for name, number, _ in rows},
                {name: saved + ttl - now for name, _, saved in rows})
