"""Per-image corrections for browsing. Execution traces and image bytes stay untouched."""

import json
import sqlite3
from contextlib import contextmanager
from uuid import uuid4


def validate_annotations(data):
    def text(value, limit=256):
        if not isinstance(value, str) or len(value) > limit or "\0" in value:
            raise ValueError(f"标注必须为不超过 {limit} 字符的文本。")
        return value.strip()

    if not isinstance(data, dict) or data.keys() - {
        "workflow", "workflow_config", "preset", "loras", "model", "seed", "tags", "note",
    }:
        raise ValueError("图片标注字段无效。")
    result = {}
    for key, value in data.items():
        if key == "preset":
            if value is None:
                result[key] = None
            elif isinstance(value, dict) and set(value) in ({"name"}, {"name", "account", "id"}) and all(
                text(v) for v in value.values()
            ):
                result[key] = {k: v.strip() for k, v in value.items()}
            else:
                raise ValueError("提示词预设无效。")
        elif key == "loras":
            if not isinstance(value, list) or len(value) > 64:
                raise ValueError("最多标注 64 个 LoRA。")
            result[key] = []
            for row in value:
                if (not isinstance(row, dict) or not text(row.get("name"), 1024)
                        or any(type(row.get(k)) not in (int, float) or not -100 <= row[k] <= 100
                               for k in ("model", "clip"))):
                    raise ValueError("请填写 LoRA 名称，模型和 CLIP 强度须在 -100 到 100 之间。")
                result[key].append({"name": row["name"].strip(), "model": row["model"], "clip": row["clip"]})
        elif key == "tags":
            if not isinstance(value, list) or len(value) > 32:
                raise ValueError("最多标注 32 个标签。")
            result[key] = list(dict.fromkeys(filter(None, (text(v, 64) for v in value))))
        else:
            result[key] = text(value, 1024 if key in ("model", "note") else 256)
            if key == "seed" and result[key] and not (result[key].isascii() and result[key].isdigit()
                                                      and int(result[key]) < 2**64):
                raise ValueError("种子必须是 0 到 2⁶⁴−1 的整数。")
    return result


class ImageAnnotations:
    """Access under ImageReviews.lock. Cache only the sparse overrides, never image data."""

    def __init__(self, records):
        self.records = records
        self.rows = None

    @contextmanager
    def connect(self):
        try:
            with self.records.connect() as db:
                db.execute("CREATE TABLE IF NOT EXISTS image_annotations "
                           "(id TEXT PRIMARY KEY, revision TEXT NOT NULL, fields TEXT NOT NULL)")
                yield db
        except sqlite3.Error as exc:
            raise ValueError("图片标注库不可用，请稍后重试。") from exc

    def attach(self, item):
        if self.rows is None:
            with self.connect() as db:
                self.rows = {key: (rev, json.loads(fields)) for key, rev, fields in
                             db.execute("SELECT id, revision, fields FROM image_annotations")}
        row = self.rows.get(item["id"])
        if row:
            return {**item, "manual": row[1], "manual_revision": row[0]}
        return item

    def save(self, identity, revision, data):
        values = validate_annotations(data)
        token = uuid4().hex if values else ""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT revision FROM image_annotations WHERE id=?", (identity,)).fetchone()
            if (row[0] if row else "") != revision:
                self.rows = None
                raise ValueError("标注已在其他页面修改，请重新打开图片后再编辑。")
            if values:
                db.execute("INSERT OR REPLACE INTO image_annotations VALUES(?,?,?)",
                           (identity, token, json.dumps(values, ensure_ascii=False)))
            else:
                db.execute("DELETE FROM image_annotations WHERE id=?", (identity,))
        if self.rows is not None:
            if values:
                self.rows[identity] = token, values
            else:
                self.rows.pop(identity, None)
        return {"manual": values, "manual_revision": token}

    def move(self, identity, target=None):
        if not self.attach({"id": identity}).get("manual"):
            return
        with self.connect() as db:
            if target:
                db.execute("UPDATE image_annotations SET id=? WHERE id=?", (target, identity))
            else:
                db.execute("DELETE FROM image_annotations WHERE id=?", (identity,))
        row = self.rows.pop(identity)
        if target:
            self.rows[target] = row
