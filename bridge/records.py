"""Account-scoped history and durable recycle receipts."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from uuid import uuid4

from .file_index import cache_stats


def account(owner):
    return hashlib.sha256(owner.encode()).hexdigest()


class Records:
    def __init__(self, directory):
        self.path = directory / "workbench.sqlite3"

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.resolve() != self.path.absolute():
            raise ValueError("记录库路径无效")
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT, owner TEXT, id TEXT PRIMARY KEY,"
                       " created REAL, detail TEXT, retry BLOB)")
            db.execute("CREATE INDEX IF NOT EXISTS timeline ON records(kind, owner, created DESC)")
            yield db

    def save(self, kind, owner, identity, detail, retry=None):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO records VALUES(?,?,?,?,?,?)",
                       (kind, account(owner), identity, time.time(), json.dumps(detail, ensure_ascii=False), retry))

    def finish(self, job, body):
        retry = body if job.state == "failed" else None
        if retry:
            data = json.loads(retry)
            if "count" in data:
                data["count"] = 1
            if job.retry_loras is not None:
                data["loras"] = job.retry_loras
                data.pop("lora_sweep", None)
                data.pop("lora_step_sweep", None)
            retry = None if data.get("lora_sweep") or data.get("lora_step_sweep") else json.dumps(data).encode()
        detail = {"workflow": job.workflow, "state": job.state, "error": job.error,
                  "seed": str(job.seed) if job.seed is not None else "", "retryable": bool(retry),
                  "outputs": [path.name for path in job.paths]}
        self.save("history", job.owner, job.id, detail, retry)

    def listing(self, kind, owner, page):
        args = kind, account(owner)
        with self.connect() as db:
            total = db.execute("SELECT count(*) FROM records WHERE kind=? AND owner=?", args).fetchone()[0]
            page = max(1, min(page, (total + 19) // 20))
            rows = db.execute("SELECT id, created, detail FROM records WHERE kind=? AND owner=? "
                              "ORDER BY created DESC, id LIMIT 20 OFFSET ?", (*args, (page - 1) * 20))
            return {"page": page, "total": total, "items": [
                dict(json.loads(detail), id=identity, created=created) for identity, created, detail in rows]}

    def get(self, kind, owner, identity):
        if not isinstance(identity, str) or not re.fullmatch("[0-9a-f]{32}", identity):
            raise ValueError("记录 ID 无效")
        with self.connect() as db:
            row = db.execute("SELECT detail, retry FROM records WHERE kind=? AND owner=? AND id=?",
                             (kind, account(owner), identity)).fetchone()
        if not row:
            raise ValueError("记录不存在或不属于当前账号")
        return json.loads(row[0]), row[1]

    def forget(self, kind, owner, identity):
        with self.connect() as db:
            db.execute("DELETE FROM records WHERE kind=? AND owner=? AND id=?", (kind, account(owner), identity))

    def diagnostics(self, review):
        files = {}
        for name in ("gallery_index.sqlite3", "lora_index.sqlite3", "page_memory.sqlite3", self.path.name):
            path = self.path.parent / name
            files[name] = path.stat().st_size if path.is_file() else 0
        usage = {}
        for label, directory in (("缩略图", review._path(".astrbot-thumbnails")),
                                 ("回收站", review._path(".astrbot-trash")),
                                 ("任务元数据", review.metadata_dir)):
            size = count = 0
            for path in directory.rglob("*"):
                try:
                    if path.is_file() and not path.is_symlink():
                        size += path.stat().st_size
                        count += 1
                except OSError:
                    continue
            usage[label] = [count, size]
        return {"files": files, "usage": usage, "cache": cache_stats()}

    def recycle(self, review, owner, path, state, digest, place, *, image_id=None):
        identity = uuid4().hex
        target = review._path(f".astrbot-trash/{identity}")
        target.parent.mkdir(parents=True, exist_ok=True)
        detail = {"name": path.name, "relative": path.relative_to(review._path(state)).as_posix(),
                  "state": state, "size": path.stat().st_size, "digest": digest}
        if image_id:
            detail["image_id"] = image_id
        place(path, target, digest)
        try:
            self.save("trash", owner, identity, detail)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        path.unlink()
