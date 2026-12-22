import asyncio
import hashlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from PIL import Image

from bridge.client import ComfyClient, ImageDigests
from bridge.reference_images import LEASE_SECONDS, ReferenceImages


def png(color):
    image = io.BytesIO()
    Image.new("RGB", (10, 10), color).save(image, format="PNG")
    return image.getvalue()


class ReferenceImageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "input").mkdir()
        self.assets = ReferenceImages(self.root / "input")
        self.assets.root.mkdir()

    async def test_job_reuses_digest_for_upload_and_metadata(self):
        data = png("blue")
        expected = hashlib.sha256(data).hexdigest()
        digests = ImageDigests()
        client = ComfyClient("http://localhost:8188")
        with patch("bridge.client.hashlib.sha256", wraps=hashlib.sha256) as compute, patch.object(
            client, "_upload_input", new=AsyncMock(return_value="ok")
        ):
            digest = await digests.get(data)
            await client.upload_image(data, _digest=digest)
            self.assertEqual(await digests.get(data), expected)
            compute.assert_called_once_with(data)

    async def test_verified_uploads_share_a_gallery_file(self):
        source = self.root / "gallery.png"
        raw = png("red")
        source.write_bytes(raw)
        client = ComfyClient("http://localhost:8188")
        client.reference_images = self.assets
        self.addAsyncCleanup(client.close)
        with patch.object(client, "_upload_input", new_callable=AsyncMock) as api:
            first = await client.upload_image(raw, source=source)
            second, third = await asyncio.gather(client.upload_image(raw), client.upload_image(raw))
            api.assert_not_awaited()
        self.assertEqual(first, second)
        self.assertEqual(second, third)
        stored = self.root / "input" / first
        self.assertEqual(stored.read_bytes(), raw)
        probe = self.root / "link-probe"
        try:
            probe.hardlink_to(source)
        except PermissionError:
            pass
        else:
            self.assertTrue(source.samefile(stored))
        replacement = self.root / "replacement.png"
        replacement.write_bytes(png("green"))
        replacement.replace(source)
        self.assertEqual(stored.read_bytes(), raw)

    async def test_remote_upload_uses_stable_name(self):
        client = ComfyClient("http://comfy.example:8188")
        self.addAsyncCleanup(client.close)
        raw = png("red")
        expected = f"astrbot_sha256_{hashlib.sha256(raw).hexdigest()}.png"
        with patch.object(client, "_upload_input", new=AsyncMock(return_value=f"astrbot_bridge/{expected}")) as upload:
            self.assertEqual(await client.upload_image(raw), f"astrbot_bridge/{expected}")
            upload.assert_awaited_once_with(raw, expected, "image/png")

    def test_old_names_stay_and_repeat_scan_finds_no_duplicate(self):
        raw = png("blue")
        a, b = (self.assets.root / f"astrbot_{name * 32}.png" for name in "ab")
        a.write_bytes(raw)
        b.write_bytes(raw)
        probe = self.assets.root / "link-probe"
        try:
            probe.hardlink_to(a)
        except PermissionError:
            self.skipTest("This environment denies creating hard links")
        probe.unlink()
        groups, aliases = self.assets.scan_uploads()
        self.assertFalse(a.samefile(b))
        self.assertEqual(self.assets.merge_uploads(aliases), {"merged": 1, "released": len(raw), "failed": 0})
        self.assertEqual(self.assets.index_uploads(groups)["indexed"], 1)
        stored = self.assets.path(hashlib.sha256(raw).hexdigest(), ".png")
        self.assertTrue(a.samefile(b) and a.samefile(stored))
        self.assertEqual(b.read_bytes(), raw)
        self.assertEqual(self.assets.scan_uploads()[1], [])

    def test_failed_link_leaves_legacy_paths_and_reports_no_saving(self):
        raw = png("blue")
        originals = [self.assets.root / f"astrbot_{name * 32}.png" for name in "ab"]
        for path in originals:
            path.write_bytes(raw)
        _, aliases = self.assets.scan_uploads()
        with patch.object(Path, "hardlink_to", side_effect=PermissionError("test denied")):
            self.assertEqual(self.assets.merge_uploads(aliases), {"merged": 0, "released": 0, "failed": 1})
        self.assertEqual([path.read_bytes() for path in originals], [raw, raw])

    def test_cleanup_protects_queued_gallery_and_saved_references(self):
        old = 1
        paths = {}
        for color in ("red", "green", "blue", "yellow", "purple", "orange"):
            raw = png(color)
            path = self.assets.put(raw, hashlib.sha256(raw).hexdigest(), ".png")
            paths[color] = path
            os.utime(path, (old, old))
            if color != "orange":
                os.utime(self.assets._lease_path(path), (old, old))
        data = self.root / "data"
        (data / "task_drafts").mkdir(parents=True)
        (data / "task_drafts" / "saved.json").write_text(f'["{paths["red"].name}"]', encoding="utf-8")
        gallery = self.root / "output"
        (gallery / "hd").mkdir(parents=True)
        (gallery / "hd" / "unindexed.png").write_bytes(paths["green"].read_bytes())
        values = data, self.root, gallery, ("hd",)
        blobs = (paths["blue"].name.encode(),)
        proposed = self.assets.unused(*values, blobs=blobs)
        self.assertEqual({path for path, _ in proposed}, {paths["yellow"], paths["purple"]})
        self.assets.touch_ref({"filename": paths["purple"].name, "type": "input", "subfolder": "astrbot_bridge"})
        current = self.assets.unused(*values, blobs=blobs)
        collected = self.assets.clear_unused(proposed, current)
        self.assertEqual(collected["removed"], 1)
        self.assertFalse(paths["yellow"].exists())
        self.assertEqual(len(list(self.assets.root.glob("*.png"))), 5)
        self.assertGreater(self.assets._lease_path(paths["purple"]).stat().st_mtime, LEASE_SECONDS)
