import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from bridge.image_archive import ImageReviews
from bridge.records import Records
from bridge.service import Job


class WorkbenchRecordsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.review = ImageReviews(self.root / "data", self.root / "output", None)
        self.review.initialize()
        self.owner = "studio:admin"

    def test_failed_sweep_retries_one_variant_after_restart(self):
        job = Job("a" * 32, self.owner, "demo", 23, state="failed")
        job.retry_loras = [{"id": "alice", "version": "step300"}]
        self.review.records.finish(job, b'{"workflow":"demo","count":5,"lora_sweep":true}')
        reopened = Records(self.root / "data")
        self.assertEqual(reopened.listing("history", self.owner, 1)["total"], 1)
        self.assertEqual(reopened.listing("history", "other", 1)["total"], 0)
        with self.assertRaises(ValueError):
            reopened.get("history", "other", job.id)
        _, data = reopened.get("history", self.owner, job.id)
        self.assertEqual(json.loads(data), {"workflow": "demo", "count": 1, "loras": job.retry_loras})
        reopened.forget("history", self.owner, job.id)
        self.assertEqual(reopened.listing("history", self.owner, 1)["total"], 0)

    def test_restore_conflict_and_purge(self):
        path = self.review._path("favourite/SFW/manual.png")
        Image.new("RGB", (3, 2)).save(path)
        original = path.read_bytes()
        identity = self.review.gallery("SFW", 1)["images"][0]["id"]
        self.review.delete(identity, "favourite", owner=self.owner)
        self.assertFalse(path.exists())
        entry = self.review.records.listing("trash", self.owner, 1)["items"][0]
        restart = ImageReviews(self.root / "data", self.root / "output", None)
        restart.initialize()
        with self.assertRaises(ValueError):
            restart.trash_action("other", entry["id"], True)
        path.write_bytes(b"new")
        with self.assertRaises(ValueError):
            restart.trash_action(self.owner, entry["id"], True)
        self.assertEqual(path.read_bytes(), b"new")
        path.unlink()
        restart.trash_action(self.owner, entry["id"], True)
        self.assertEqual(path.read_bytes(), original)
        restart.delete(identity, "favourite", owner=self.owner)
        entry = restart.records.listing("trash", self.owner, 1)["items"][0]
        restart.trash_action(self.owner, entry["id"], False)
        self.assertEqual(restart.records.listing("trash", self.owner, 1)["total"], 0)

    def test_indexed_restore_and_sampler(self):
        source = self.root / "source.png"
        Image.new("RGB", (3, 2)).save(source)
        job = "b" * 32
        self.review.remember(job, "owner", "demo", "SFW", [source], [None])
        self.review.metadata_dir.mkdir(exist_ok=True)
        graph = {"1": {"class_type": "KSampler", "inputs": {"steps": 8, "cfg": 2.5}}}
        (self.review.metadata_dir / f"{job}.json").write_text(json.dumps({"prompt": graph}))
        self.review.delete(job + ":1", "unevaluate", owner=self.owner)
        entry = self.review.records.listing("trash", self.owner, 1)["items"][0]
        self.review.trash_action(self.owner, entry["id"], True)
        detail = self.review.details(job + ":1", "unevaluate", compare=True)
        self.assertEqual(detail["samplers"][0]["steps"], 8)
        self.assertIn("usage", self.review.records.diagnostics(self.review))
