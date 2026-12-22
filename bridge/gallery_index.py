"""Incrementally synchronize gallery rows and paginate by creation time."""

import json
import os
import sqlite3

from .file_index import FileIndex


def gallery_files(root, image_types, job_id):
    """Use directory entry attributes on Windows. Delegate legacy layouts to the original scanner."""
    pending = [root]
    while pending:
        parent = pending.pop()
        if parent.resolve() != parent or job_id.fullmatch(parent.name):
            raise OSError("Linked or legacy gallery directory")
        with os.scandir(parent) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(parent / entry.name)
                elif os.path.splitext(entry.name)[1].lower() in image_types:
                    if not entry.is_file(follow_symlinks=False) or getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0):
                        raise OSError("Linked or non-regular gallery entry")
                    yield parent, entry.name


class GalleryIndex(FileIndex):
    def __init__(self, path):
        super().__init__(path)
        self.records = {}
        self.directories = {}

    def page(self, scope, candidates, describe, start, size, oldest):
        """Update changed paths only, then read one ordered window of lightweight rows."""
        self.open()
        db = self.db
        if db is None:
            return None
        try:
            db.execute("CREATE TABLE IF NOT EXISTS gallery_rows (scope TEXT, path TEXT, version TEXT, "
                       "created REAL, identity TEXT, item TEXT, PRIMARY KEY(scope, path))")
            db.execute("CREATE INDEX IF NOT EXISTS gallery_newest ON gallery_rows(scope, created DESC, identity)")
            db.execute("CREATE INDEX IF NOT EXISTS gallery_oldest ON gallery_rows(scope, created, identity)")
            db.commit()
            previous = dict(db.execute("SELECT path, version FROM gallery_rows WHERE scope=?", (scope,)))
            updates = []
            db.execute("BEGIN")
            for path, (version, source) in candidates.items():
                if previous.pop(path, None) == version:
                    continue
                item = describe(source)
                if item is None or self.db is None:
                    return None
                created = item.get("created", item.get("file_modified"))
                updates.append((scope, path, version, created, item["id"], json.dumps(item)))
            self._flush()
            if self.db is None:
                return None
            db.commit()
            with db:
                if previous:
                    db.executemany("DELETE FROM gallery_rows WHERE scope=? AND path=?",
                                   ((scope, path) for path in previous))
                if updates:
                    db.executemany("INSERT OR REPLACE INTO gallery_rows VALUES (?,?,?,?,?,?)", updates)
                order = "created, identity" if oldest else "created DESC, identity"
                rows = db.execute(f"SELECT item FROM gallery_rows WHERE scope=? ORDER BY {order} LIMIT ? OFFSET ?",
                                  (scope, size, start)).fetchall()
                items = [json.loads(row[0]) for row in rows]
                if len(items) != min(size, max(0, len(candidates) - start)):
                    return None
                for item in items:
                    if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                        return None
                    if item["id"].startswith("manual:"):
                        if "file_modified" not in item:
                            return None
                    elif not {"name", "created", "index"} <= item.keys():
                        return None
                return items
        except (sqlite3.Error, ValueError, TypeError, OverflowError):
            self._close()
            return None
