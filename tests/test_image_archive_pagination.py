import hashlib
import io
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, PngImagePlugin

from bridge.image_archive import CHARACTER_SHEETS, VIDEO_RESOURCE_STATES, ImageReviews
from bridge.image_metadata import embed_image_metadata, image_metadata, read_image_metadata
from bridge.workflows.workflow import WorkflowError


class ImageReviewPaginationTests(unittest.TestCase):
    new_id = "a" * 32
    legacy_id = "b" * 32
    lora_a = {"name": "anima/A.safetensors", "model": 0.8, "clip": 0.6}
    lora_b = {"name": "anima/B.safetensors", "model": 0.4, "clip": 0.3}

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.review = ImageReviews(root / "data", root / "output", None)
        self.review.initialize()
        source = root / "original.png"
        Image.new("RGB", (1, 1)).save(source)
        manual = self.review.root / "animes/unevaluate" / "SFW" / "manual.png"
        manual.write_bytes(source.read_bytes())
        os.utime(manual, (300, 300))

        with patch("bridge.image_archive.time.time", return_value=100):
            self.review.remember(
                self.new_id, "owner", "current", "SFW", [source, source], [None, None],
                metadata={"loras": [[self.lora_a, self.lora_b], [self.lora_a]]},
            )
        with patch("bridge.image_archive.time.time", return_value=200):
            self.review.remember(self.legacy_id, "owner", "legacy", "SFW", [source, source], [None, None])
        trace = {
            "prompt": {
                "1": self.loader(self.lora_a),
                "2": self.loader(self.lora_b, model=["1", 0]),
                "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}},
                "4": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
            },
            "comfyui_history": {"outputs": {
                "3": {"images": [{"filename": "first.png"}]},
                "4": {"images": [{"filename": "second.png"}]},
            }},
        }
        self.review.metadata_dir.mkdir()
        (self.review.metadata_dir / f"{self.legacy_id}.json").write_text(json.dumps(trace), encoding="utf-8")
        self.filters = {"lora": {self.lora_a["name"], self.lora_b["name"]}}

    @staticmethod
    def loader(lora, **links):
        return {"class_type": "LoraLoader", "inputs": {
            "lora_name": lora["name"], "strength_model": lora["model"], "strength_clip": lora["clip"], **links,
        }}

    def test_per_image_annotations_persist_filter_and_reset(self):
        identity = f"{self.new_id}:1"
        state = "unevaluate"
        original = self.review.details(identity, state)
        fields = {"workflow": "editor", "workflow_config": "day", "preset": {"name": "Flower"},
                  "loras": [{"name": "portrait", "model": 0.8, "clip": 0.4}], "seed": "18446744073709551615",
                  "model": "base", "tags": ["spring", "spring"], "note": "soft Lighting"}
        saved = self.review.edit_details(identity, state, "", fields)
        with self.assertRaises(ValueError):
            self.review.edit_details(identity, state, "", {})
        result = self.review.details(identity, state)
        self.assertEqual(original["generation"], result["generation"])
        self.assertEqual(original["sha256"], result["sha256"])
        self.assertNotIn("manual", self.review.details(f"{self.new_id}:2", state))
        self.assertEqual(result["manual"]["tags"], ["spring"])
        filters = {"lora": {"portrait"}, "preset": {"name:Flower"}, "keyword": {"lighting"},
                   "config": {"day"}, "model": {"base"}, "tag": {"spring"}}
        self.assertEqual(self.review.pending(10, filters=filters)["jobs"][0]["images"][0]["id"], identity)
        self.assertEqual(self.review.review_queue([], "", 1, filters=filters)["total"], 1)
        self.assertEqual(self.review.review_queue([], "", 1, filters={"annotated": {"1"}})["total"], 1)
        self.review.rate(identity, "favourite")
        restarted = ImageReviews(self.review.index.parent, self.review.root, None)
        self.assertIn("portrait", restarted.filter_options("favourite", "")["lora"])
        self.assertEqual(restarted.gallery("", 1, filters=filters)["total"], 1)
        self.assertEqual(restarted.gallery("", 1)["images"][0]["manual"]["preset"]["name"], "Flower")
        self.assertEqual(restarted.gallery("", 1, filters=self.filters)["total"], 0)
        restarted.edit_details(identity, "favourite", saved["manual_revision"], {})
        self.assertNotIn("manual", restarted.details(identity, "favourite"))
        self.assertEqual(restarted.gallery("", 1, filters=self.filters)["total"], 1)

    def test_manual_import_annotations_follow_moves(self):
        identity = next(row["images"][0]["id"] for row in self.review.pending(10)["jobs"]
                        if row["images"][0]["id"].startswith("manual:"))
        for bad in [{"loras": [{"name": "bad", "model": float("nan"), "clip": 0}]},
                    {"seed": "-1"}, {"tags": [42]}, {"prompt": "forbidden"}]:
            with self.assertRaises(ValueError):
                self.review.edit_details(identity, "unevaluate", "", bad)
        self.review.edit_details(identity, "unevaluate", "", {"tags": ["demo"], "preset": {"name": "Photo"}})
        self.review.rate(identity, "pass")
        self.assertIn("name:Photo", self.review.filter_options("pass", "")["preset"])
        moved = self.review.gallery("", 1, state="pass", filters={"tag": {"demo"}})["images"][0]
        self.review.reclassify(moved["id"], "pass", "NSFW")
        changed = self.review.gallery("NSFW", 1, state="pass")["images"][0]
        self.assertEqual(changed["manual"]["tags"], ["demo"])

    def test_sql_pages_refresh_after_moves_and_preserve_ties(self):
        source = self.review.root.parent / "original.png"
        job = "c" * 32
        self.review.remember(job, "owner", "current", "SFW", [source] * 52, [None] * 52)
        state = "unevaluate"
        with patch.object(self.review, "_flat_page", return_value=None):
            original = [self.review.gallery("SFW", i, state=state) for i in (1, 2, 3)]
        with patch.object(self.review, "_scan_gallery", side_effect=AssertionError("full scan")):
            self.assertEqual([self.review.gallery("SFW", i, state=state) for i in (1, 2, 3)], original)
            self.review.rate(job + ":1", "favourite")
            changed = self.review.gallery("SFW", 1, state=state)
            self.assertEqual(changed["total"], original[0]["total"] - 1)
            self.assertNotIn(job + ":1", [item["id"] for item in changed["images"]])
            self.assertFalse(self.review.gallery("SFW", 200, state=state)["images"])
        with patch.object(self.review, "_flat_page", return_value=None):
            self.assertEqual(changed, self.review.gallery("SFW", 1, state=state))

    def test_gallery_reuses_disk_index_and_refreshes_changed_files(self):
        def page():
            return self.review.gallery("SFW", 1, state="unevaluate")

        original = page()
        self.assertTrue((self.review.index.parent / "gallery_index.sqlite3").is_file())
        self.review.embedded_metadata.clear()
        with patch.object(self.review, "_record", side_effect=AssertionError("reread JSON")), patch.object(
            self.review, "_embedded_summary", side_effect=AssertionError("reopened image")
        ):
            self.assertEqual(page(), original)
        record = self.review._record(self.new_id)
        record["workflow"] = "changed-workflow"
        self.review._write_record(self.new_id, record)
        self.assertIn("changed-workflow", str(page()))
        manual = self.review.root / "animes/unevaluate/SFW/manual.png"
        Image.new("RGB", (15, 17)).save(manual)
        with patch.object(self.review, "_embedded_summary", wraps=self.review._embedded_summary) as read:
            page()
            read.assert_called_once_with(manual)
        manual.unlink()
        self.assertNotIn("manual.png", str(page()))

    def test_gallery_survives_broken_database(self):
        original = self.review.gallery("SFW", 1, state="unevaluate")
        (self.review.index.parent / "gallery_index.sqlite3").write_bytes(b"broken database")
        self.review.embedded_metadata.clear()
        self.assertEqual(self.review.gallery("SFW", 1, state="unevaluate"), original)

    def test_gallery_upgrade_preserves_manual_identity_and_routes_real_images(self):
        root = self.review.root.parent / "previous-layout"
        previous = root / "favourite" / "SFW" / "old.png"
        previous.parent.mkdir(parents=True)
        Image.new("RGB", (2, 3), "red").save(previous)
        reviews = ImageReviews(root.parent / "previous-index", root, None)
        identity = reviews.gallery("", 1)["images"][0]["id"]
        self.assertEqual(reviews.initialize(), [])
        self.assertTrue((root / "animes/favourite/SFW/old.png").is_file())
        self.assertFalse(previous.exists())
        self.assertEqual(reviews.gallery("", 1)["images"][0]["id"], identity)
        reviews.rate(identity, "real/unevaluate", source="favourite")
        source = root.parent / "original.png"
        reviews.remember(self.new_id, "owner", "Krea2_T2I_AstrBot", "NSFW", [source], [None])
        reviews.remember(self.legacy_id, "owner", "Anima_T2I_AstrBot", "SFW", [source], [None])
        controls = [{"asset_id": "c" * 64, "created": 0, "state": "unevaluated"}]
        rows = reviews.review_queue(controls, "", 1)["images"]
        self.assertEqual(rows[0]["family"], "control")
        self.assertEqual({row["family"] for row in rows}, {"control", "animes", "real"})
        result = reviews.review_queue(controls, "", 1, family="real")
        self.assertEqual(result["total"], 2)
        self.assertEqual(reviews.pending_folder("NSFW", "Krea2_T2I_AstrBot"), "real/unevaluate/NSFW")
        reviews.rate(f"{self.new_id}:1", "real/favourite", source="real/unevaluate")
        self.assertEqual(reviews.delivery_path(f"{self.new_id}:1", 8192).parent, root / "real/favourite/NSFW")

    def test_png_thumbnails_preserve_transparency_and_rebuild_legacy_color_key(self):
        folder = self.review.root / "animes/pass" / "SFW"
        folder.mkdir(parents=True, exist_ok=True)
        transparent = Image.new("RGBA", (600, 200), "white")
        transparent.paste((0, 0, 0, 0), (0, 0, 300, 200))
        transparent.save(folder / "rgba.png")
        white = Image.new("RGB", (600, 200), "white")
        white.save(folder / "white.png")
        keyed = white.copy()
        keyed.paste("black", (0, 0, 300, 200))
        keyed.save(folder / "keyed.png", transparency=(0, 0, 0))
        ids = {row["name"]: row["id"] for row in self.review.gallery("", 1, state="pass")["images"]}
        legacy = self.review._manual_thumbnail(ids["keyed.png"])
        legacy.parent.mkdir(parents=True, exist_ok=True)
        white.save(legacy, "WEBP")

        self.assertEqual(self.review.generate_gallery_thumbnails("pass"), {"created": 3, "existing": 0, "failed": 0})
        self.assertEqual(self.review.generate_gallery_thumbnails("pass"), {"created": 0, "existing": 3, "failed": 0})
        for name, extrema in (("rgba.png", (0, 255)), ("keyed.png", (0, 255)), ("white.png", (255, 255))):
            mime, raw = self.review.read(ids[name], False, 1024**2, state="pass")
            self.assertEqual(mime, "image/webp")
            with Image.open(io.BytesIO(raw)) as preview:
                self.assertEqual(preview.size, (384, 128))
                self.assertEqual(preview.convert("RGBA").getchannel("A").getextrema(), extrema)
            self.assertEqual(self.review.read(ids[name], True, 1024**2, state="pass")[1], (folder / name).read_bytes())
        self.review.delete(ids["keyed.png"], "pass")
        self.assertFalse(legacy.exists())
        self.assertFalse(legacy.with_suffix(".alpha.webp").exists())

    def test_unfiltered_pending_paginates_before_loading_legacy_metadata(self):
        with patch.object(self.review, "_legacy_metadata", wraps=self.review._legacy_metadata) as read:
            first = self.review.pending(1, page=1)
            self.assertEqual(first["total"], 3)
            self.assertTrue(first["has_more"])
            self.assertEqual(first["jobs"][0]["id"], self.new_id[:8])
            self.assertEqual([call.args[0]["id"] for call in read.call_args_list], [self.new_id])

            second = self.review.pending(1, page=2)
            self.assertEqual(second["jobs"][0]["images"][0]["generation"]["loras"],
                             [self.lora_a, self.lora_b])
            self.assertEqual([call.args[0]["id"] for call in read.call_args_list],
                             [self.new_id, self.legacy_id])

    def test_shared_order_persists_across_pages_and_sort_mode_changes(self):
        def images(archive, **options):
            return archive.gallery(None, 1, state="unevaluate", sort="custom", **options)

        self.assertEqual(self.review.gallery_order("unevaluate"), {"sort": "oldest", "revision": ""})
        original = [item["id"] for item in images(self.review)["images"]]
        self.assertGreaterEqual(len(original), 4)
        first_page = images(self.review, size=2)
        boundary = first_page["order_neighbors"]["next"]
        self.assertEqual(boundary, original[2])
        self.review.reorder("unevaluate", original[0], boundary, "after")

        reopened = ImageReviews(self.review.index.parent, self.review.root, None)
        expected = [*original[1:3], original[0], *original[3:]]
        self.assertEqual([item["id"] for item in images(reopened)["images"]], expected)
        second = reopened.gallery(None, 2, 2, state="unevaluate", sort="custom")
        self.assertEqual(second["order_neighbors"]["previous"], original[2])
        self.assertEqual(second["images"][0]["id"], original[0])
        previous = reopened.gallery_order("unevaluate")
        self.assertEqual(previous["sort"], "custom")
        reopened.set_gallery_sort("unevaluate", "oldest")
        self.assertNotEqual(self.review.gallery_order("unevaluate")["revision"], previous["revision"])
        self.assertEqual(self.review.gallery_order("unevaluate")["sort"], "oldest")
        second_record = reopened.pending(24, sort="oldest")["jobs"][0]
        self.assertEqual(second_record["images"][0]["id"], original[0])
        reopened.set_gallery_sort("unevaluate", "custom")
        self.assertEqual([item["id"] for item in images(self.review)["images"]], expected)
        self.assertEqual(reopened.gallery_order("favourite"), {"sort": "newest", "revision": ""})
        with self.assertRaises(WorkflowError):
            reopened.reorder("unevaluate", original[0], "missing", "before")
        with self.assertRaises(WorkflowError):
            reopened.reorder("../elsewhere", original[0], original[1], "before")

    def test_shared_order_imports_the_latest_valid_legacy_order(self):
        state = "unevaluate"
        original = [item["id"] for item in self.review.gallery(None, 1, state=state, sort="custom")["images"]]
        paths = []
        for account, ids, mtime in (("admin", original, 100), ("remote", original[::-1], 200), ("other", None, 300)):
            path = self.review.order_dir / hashlib.sha256(account.encode()).hexdigest() / "unevaluate.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(ids), encoding="utf-8")
            os.utime(path, (mtime, mtime))
            paths.append(path)
        shared = self.review.order_dir / "unevaluate.json"
        self.assertEqual(self.review.gallery_order(state)["sort"], "custom")
        self.assertEqual([item["id"] for item in self.review.gallery(None, 1, state=state, sort="custom")["images"]],
                         original[::-1])
        self.assertFalse(shared.exists())
        self.review.reorder(state, original[0], original[-1], "before")
        self.assertEqual(json.loads(shared.read_bytes()), {"sort": "custom", "ids": [original[0], *original[:0:-1]]})
        self.assertEqual(json.loads(paths[1].read_bytes()), original[::-1])

    def test_character_sheets_are_reusable_gallery_images(self):
        data = io.BytesIO()
        Image.new("RGBA", (9, 3), (0, 0, 0, 0)).save(data, format="PNG")
        first = self.review.save_character_sheet(data.getvalue(), "NSFW")
        second = self.review.save_character_sheet(data.getvalue(), "NSFW")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.review.gallery("SFW", 1, state=CHARACTER_SHEETS)["total"], 0)
        images = self.review.gallery("NSFW", 1, state=CHARACTER_SHEETS, group_sources=True)["images"]
        self.assertEqual({row["id"] for row in images}, {first["id"], second["id"]})
        self.assertEqual(self.review.read(first["id"], True, 2048, state=CHARACTER_SHEETS),
                         ("image/png", data.getvalue()))
        detail = self.review.details(first["id"], CHARACTER_SHEETS)
        self.assertEqual((detail["width"], detail["height"]), (9, 3))
        self.review.rate(first["id"], "favourite", source=CHARACTER_SHEETS)
        self.assertEqual(self.review.gallery("NSFW", 1, state=CHARACTER_SHEETS)["total"], 1)
        with self.assertRaises(WorkflowError):
            self.review.save_character_sheet(b"invalid", "SFW")

    def test_video_resources_move_indexed_and_manual_images(self):
        characters, environments, other, _ = VIDEO_RESOURCE_STATES
        identity = f"{self.new_id}:1"
        record = self.review._record(self.new_id)
        relative = f"SFW/{record['files'][0]}"
        self.review.rate(identity, characters)
        self.assertFalse((self.review.root / "animes/unevaluate" / relative).exists())
        self.assertTrue((self.review.root / characters / relative).is_file())
        result = self.review.gallery("SFW", 1, state=characters)["images"]
        self.assertEqual([row["id"] for row in result], [identity])
        self.review.rate(identity, environments, source=characters)
        self.assertFalse((self.review.root / characters / relative).exists())
        self.assertEqual(self.review.gallery("SFW", 1, state=environments)["images"][0]["id"], identity)
        self.review.rate(identity, "favourite", source=environments)
        self.assertTrue((self.review.root / "animes/favourite" / relative).is_file())
        manual = next(job["images"][0] for job in self.review.pending(10)["jobs"] if job["workflow"] == "手动添加")
        self.review.rate(manual["id"], other)
        item = self.review.gallery("SFW", 1, state=other)["images"][0]
        actual = self.review.read(item["id"], True, 1024 * 1024, state=other)[1]
        self.assertEqual(actual, (self.review.root / other / "SFW" / "manual.png").read_bytes())

    def test_repair_gallery_preserves_rating_and_generation_when_moving(self):
        identity = f"{self.new_id}:1"
        self.review.reclassify(identity, "unevaluate", "NSFW")
        before = self.review.details(identity, "unevaluate")
        self.review.rate(identity, "repair")
        self.assertFalse(any(item["id"] == identity for job in self.review.pending(10)["jobs"] for item in job["images"]))
        self.assertEqual([row["id"] for row in self.review.gallery("NSFW", 1, state="repair")["images"]], [identity])
        self.assertEqual(self.review.details(identity, "repair")["generation"], before["generation"])
        self.review.rate(identity, "favourite", source="repair")
        self.assertEqual(self.review.gallery("", 1, state="repair")["total"], 0)
        self.assertEqual(self.review.details(identity, "favourite")["rating"], "NSFW")

    def test_saved_images_restore_gallery_details_from_the_file_alone(self):
        original = self.review.root / "animes/unevaluate" / "NSFW" / "original.png"
        cache = self.review.root / "cache.png"
        width, height = 12, 14
        info = PngImagePlugin.PngInfo()
        info.add_text("prompt", '{"native": true}')
        info.add_text("workflow", '{"nodes": []}')
        Image.new("RGBA", (width, height), (11, 22, 33, 44)).save(original, pnginfo=info)
        cache.write_bytes(original.read_bytes())
        models = self.review.root / "models"
        for category, file in (("checkpoints", "demo.safetensors"), ("loras", "服装.safetensors")):
            path = models / category / file
            path.parent.mkdir(parents=True)
            path.write_bytes(category.encode())
        graph = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "demo.safetensors"}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "女孩在花园", "clip": ["1", 1]}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "blur", "clip": ["1", 1]}},
            "4": {"class_type": "Input Parameters (Image Saver)", "inputs": {
                "seed": 2**54 + 1, "steps": 22, "cfg": 4.5, "sampler": "euler_ancestral", "scheduler": "normal", "denoise": .8,
            }},
            "5": {"class_type": "easy showAnything", "inputs": {"anything": ["4", 3]}},
            "6": {"class_type": "KSampler", "inputs": {
                "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "seed": ["4", 0], "steps": ["4", 1],
                "cfg": ["4", 2], "sampler_name": ["5", 0], "scheduler": ["4", 4], "denoise": ["4", 5],
            }},
            "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "api_token": "never-copy"}},
            "8": {"class_type": "CLIPTextEncode", "inputs": {"text": "other output"}},
        }
        seed = 2**54 + 1
        loras = [{"name": "服装.safetensors", "model": .6, "clip": .7}]
        portable = image_metadata(
            graph, "7", workflow="demo", seed=seed, prompt_fields={"positive": [("2", "text"), ("8", "text")],
            "negative": [("3", "text")]}, loras=loras, preset={"name": "人物", "account": "private"},
            config="portrait", features=[{"title": "ControlNet", "control": {"strength": .5, "asset_id": "private"}}],
            created=100, workspace=self.review.root,
        )
        self.assertEqual(portable["prompts"], {"positive": ["女孩在花园"], "negative": ["blur"]})
        self.assertNotIn("private", json.dumps(portable))
        self.assertNotIn("never-copy", json.dumps(portable))
        identity = "c" * 32
        self.assertEqual(self.review.remember(identity, "owner", "demo", "NSFW", [cache], [original],
                                             metadata={"seed": seed, "loras": [loras]}, portable=[portable]), [])
        self.assertFalse(original.exists())
        path, = list((self.review.root / "animes/unevaluate" / "NSFW").glob("demo__*"))
        self.assertEqual(path.read_bytes(), cache.read_bytes())
        with Image.open(path) as image:
            self.assertEqual(image.getpixel((0, 0)), (11, 22, 33, 44))
            self.assertEqual(image.info["workflow"], '{"nodes": []}')
            self.assertIn("Steps: 22, Sampler: Euler a", image.info["parameters"])
            self.assertIn("Seed: " + str(seed), image.info["parameters"])
            self.assertIn(hashlib.sha256(b"loras").hexdigest()[:10], image.info["parameters"])
        fresh = ImageReviews(self.review.index.parent / "fresh", self.review.root, None)
        restored = fresh.gallery("NSFW", 1, state="unevaluate", filters={"workflow": {"demo"}})["images"]
        self.assertEqual(len(restored), 1)
        self.assertTrue(restored[0]["id"].startswith("manual:"))
        self.assertEqual(restored[0]["created"], 100)
        restored_detail = fresh.details(restored[0]["id"], "unevaluate")
        self.assertEqual(restored_detail["generation"]["seed"], str(seed))
        self.assertEqual(restored_detail["generation"]["samplers"][0]["denoise"], .8)
        self.assertEqual(restored_detail["generation"]["loras"][0]["clip"], .7)
        self.assertEqual(restored_detail["generation"]["task_features"][0]["control"]["strength"], .5)
        self.assertEqual(restored_detail["prompts"], portable["prompts"])
        self.assertEqual(restored_detail["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_jpeg_and_webp_keep_their_pixels_and_restore_generation(self):
        generation = {"workflow": "demo", "models": [], "loras": [],
                      "samplers": [{"steps": 8, "sampler": "euler", "seed": "19"}]}
        portable = {"version": 1, "created": None, "generation": generation,
                    "prompts": {"positive": ["海边"], "negative": ["blur"]}}
        for kind, mode in (("JPEG", "RGB"), ("WEBP", "RGBA")):
            with self.subTest(kind=kind):
                buffer = io.BytesIO()
                Image.new(mode, (11, 13), (17, 23, 88) if mode == "RGB" else (17, 23, 88, 32)).save(buffer, format=kind)
                data = buffer.getvalue()
                embedded = embed_image_metadata(data, portable)
                with Image.open(io.BytesIO(data)) as original, Image.open(io.BytesIO(embedded)) as image:
                    self.assertEqual(image.tobytes(), original.tobytes())
                    self.assertEqual(read_image_metadata(image)["prompts"], portable["prompts"])
                    self.assertEqual(image.format, kind)

    def test_reclassify_one_image_preserves_index_and_other_batch_images(self):
        one, two = f"{self.new_id}:1", f"{self.new_id}:2"
        before = self.review.details(one, "unevaluate")
        self.review.reclassify(one, "unevaluate", "NSFW")
        self.assertEqual(self.review.details(one, "unevaluate"), {**before, "rating": "NSFW"})
        self.assertEqual(self.review.details(two, "unevaluate")["rating"], "SFW")
        with self.assertRaisesRegex(WorkflowError, "管理员私聊"):
            self.review.favorite_qq(self.new_id[:8], 1, "owner", False, False)
        self.review.rate(one, "favourite")
        self.review.rate(two, "favourite")
        self.assertEqual([row["id"] for row in self.review.gallery("NSFW", 1)["images"]], [one])
        self.assertEqual([row["id"] for row in self.review.gallery("SFW", 1)["images"]], [two])
        self.review.reclassify(one, "favourite", "SFW")
        self.assertEqual(self.review.details(one, "favourite"), before)
        manual = next(job["images"][0] for job in self.review.pending(10)["jobs"] if job["workflow"] == "手动添加")
        self.review.reclassify(manual["id"], "unevaluate", "NSFW")
        self.assertTrue((self.review.root / "animes/unevaluate/NSFW/manual.png").is_file())

    def test_replay_legacy_output_resolves_image_slot_and_rejects_ambiguous_history(self):
        graph = {key: {"class_type": "SaveImage", "inputs": {}} for key in ("a", "b")}
        trace = {"prompt": graph, "image_loras": {"a": [], "b": []}}
        self.assertIsNone(self.review._replay_legacy_output(trace, {}, 2, "result_b.png"))
        trace["comfyui_history"] = {"outputs": {
            "a": {"images": [{"filename": "first.png"}, {"filename": "second.png"}]},
            "b": {"images": [{"filename": "result_b.png"}]},
        }}
        self.assertEqual(self.review._replay_legacy_output(trace, {}, 2, "archived.png"), "a")
        self.assertEqual(self.review._replay_legacy_output(trace, {}, 3, "archived.png"), "b")
        self.assertEqual(self.review._replay_legacy_output(trace, {"recovered_save": True}, 1, "result_b.png"), "b")

    def test_pending_recovers_local_save_after_timeout_with_metadata(self):
        identity = "e" * 32
        workflow = "Advanced_Gemma_V40_AstrBot"
        prefix = self.review.filename_prefix(workflow, identity)
        folder = self.review.root / "animes/unevaluate/SFW"
        source = folder / f"{prefix}_00001_.png"
        content = (folder / "manual.png").read_bytes()
        source.write_bytes(content)
        os.utime(source, (800, 800))
        unfinished = folder / f"{prefix}_00002_.png"
        unfinished.write_bytes(content[:30])
        other_folder = self.review.root / "animes/unevaluate/NSFW" / source.name
        other_folder.write_bytes(content)
        trace = self.review.metadata_dir / f"{identity}.json"
        data = {
            "id": identity, "prompt_id": "submitted", "state": "running", "workflow": workflow,
            "workflow_config": "IL横图", "seed": 2**61, "preset": {"name": "Historical preset"},
            "prompt": {
                "5": {"class_type": "SaveImage", "inputs": {"filename_prefix": f"unevaluate/SFW/{prefix}"}},
                "8": {"inputs": {"text": "full original prompt"}},
            },
            "prompt_fields": {"positive": [["8", "text"]]}, "image_loras": {"5": [self.lora_a]},
            "image_task_features": {"5": [{"id": "regional", "title": "区域提示词 · RGB"}]},
        }
        trace.write_text(json.dumps(data), encoding="utf-8")
        self.review.pending(10)
        self.assertIsNone(self.review._record(identity))

        trace.write_text(json.dumps({**data, "state": "failed", "finished_at_unix": 700}), encoding="utf-8")
        info = self.review.pending(10, filters={"config": {"IL横图"}})["jobs"][0]["images"]
        self.assertEqual([image["id"] for image in info], [f"{identity}:1"])
        item = self.review.details(f"{identity}:1", "unevaluate")
        self.assertEqual(item["sha256"], hashlib.sha256(content).hexdigest())
        self.assertEqual(item["created"], 800)
        self.assertEqual(item["generation"]["seed"], str(2**61))
        self.assertEqual(item["generation"]["loras"], [self.lora_a])
        self.assertEqual(item["generation"]["preset"]["name"], "Historical preset")
        self.assertEqual(item["prompts"]["positive"], ["full original prompt"])
        self.assertEqual(item["generation"]["task_features"], data["image_task_features"]["5"])
        self.assertEqual(source.read_bytes(), content)

        self.review.rate(f"{identity}:1", "favourite")
        unfinished.write_bytes(content)
        info = self.review.pending(10, filters={"config": {"IL横图"}})["jobs"][0]["images"]
        self.assertEqual([image["id"] for image in info], [f"{identity}:2"])
        second = self.review.details(f"{identity}:2", "unevaluate")
        self.assertEqual(second["generation"]["task_features"], item["generation"]["task_features"])
        self.assertEqual(self.review.gallery("SFW", 1)["images"][0]["id"], f"{identity}:1")
        self.assertTrue(other_folder.is_file())

    def test_image_details_sort_and_inherited_filters_keep_separate_generation(self):
        source = self.review.root / "animes/unevaluate/SFW/manual.png"
        identity = "d" * 32
        ref = self.review._source_info({"id": f"{self.new_id}:1"})
        ref["generation"]["preset"] = {"name": "Base preset"}
        ref["generation"]["workflow_config"] = "Base config"
        with patch("bridge.image_archive.time.time", return_value=400):
            self.review.remember(identity, "owner", "redraw", "SFW", [source], [None], metadata={
                "seed": 2**60, "preset": {"name": "New preset"}, "loras": [[]], "reference_info": ref,
            })
        (self.review.metadata_dir / f"{identity}.json").write_text(json.dumps({
            "prompt_fields": {"positive": [["1", "text"]]},
            "prompt": {"1": {"inputs": {"text": "new prompt"}}},
        }), encoding="utf-8")
        image_id = f"{identity}:1"
        newest = self.review.pending(1, sort="newest")["jobs"][0]["images"][0]
        self.assertEqual(newest["id"], image_id)
        self.assertEqual(self.review.pending(1, sort="oldest")["jobs"][0]["images"][0]["id"], f"{self.new_id}:1")
        detail = self.review.details(image_id, "unevaluate")
        self.assertEqual((detail["width"], detail["height"], detail["created"]), (1, 1, 400))
        self.assertEqual(detail["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(detail["prompts"], {"positive": ["new prompt"]})
        self.assertEqual(detail["generation"]["seed"], str(2**60))
        self.assertEqual(detail["generation"]["preset"]["name"], "New preset")
        self.assertEqual(detail["generation"]["inherited"][0]["preset"]["name"], "Base preset")
        self.review.rate(image_id, "favourite")
        self.assertEqual(self.review.filter_options("favourite", "")["preset"]["name:Base preset"], "Base preset")
        self.assertIn("Base config", self.review.filter_options("favourite", "")["config"])
        self.assertEqual([row["id"] for row in self.review.gallery("", 1, filters={"preset": {"name:Base preset"}})["images"]], [image_id])
        self.review.delete(image_id, "favourite")
        self.assertTrue(source.is_file())
        self.assertEqual(self.review.gallery("", 1)["total"], 0)

    def test_preset_filter_matches_same_name_across_ids_and_history(self):
        source = self.review.root / "animes/unevaluate/SFW/manual.png"
        shared = "Shared preset"
        for key, preset in (("d", {"name": shared, "account": "one", "id": "123"}),
                            ("e", {"name": shared, "account": "two", "id": "456"}),
                            ("f", {"name": shared})):
            self.review.remember(key * 32, "owner", "current", "SFW", [source], [None],
                                 metadata={"preset": preset, "loras": [[]]})
        self.assertEqual(self.review.filter_options("unevaluate", "")["preset"], {f"name:{shared}": shared})
        for key, expected in ((f"name:{shared}", 3), ("id:one:123", 1)):
            result = self.review.pending(10, filters={"preset": {key}}, page=1)
            self.assertEqual(result["total"], expected)

    def test_old_task_folders_migrate_across_states_without_changing_image_ids(self):
        job = "c" * 32
        old_dir = f"NSFW/scene/{job}"
        pixels = (self.review.root / "animes/unevaluate" / "SFW" / "manual.png").read_bytes()
        digest = hashlib.sha256(pixels).hexdigest()
        for state, name in (("favourite", "0001.png"), ("unevaluate", "0002.png")):
            folder = self.review._path(state) / old_dir
            folder.mkdir(parents=True)
            (folder / name).write_bytes(pixels)
        self.review._write_record(job, {
            "id": job, "directory": old_dir, "files": ["0001.png", "0002.png"],
            "digests": {"0001.png": digest, "0002.png": digest},
            "owner": "owner", "workflow": "Anima_T2I_AstrBot", "created": 20,
            "generation": {"seed": 42, "loras": [[self.lora_a], []]},
        })
        orphan = self.review.root / "animes/pass" / "SFW" / ("d" * 32) / "incomplete.png"
        orphan.parent.mkdir()
        orphan.write_bytes(pixels)
        self.assertEqual(self.review.migrate_legacy_layout(), [])
        self.assertEqual(self.review.migrate_legacy_layout(), [])
        self.assertFalse(orphan.exists())
        self.assertEqual([p.read_bytes() for p in orphan.parent.parent.glob("legacy_*.png")], [pixels])
        for state, index in (("favourite", 1), ("unevaluate", 2)):
            self.assertFalse((self.review._path(state) / old_dir).exists())
            path = self.review._path(state) / "NSFW" / "scene" / f"anima_t2i__{job}_{index:04}.png"
            self.assertEqual(path.read_bytes(), pixels)
            self.assertEqual(self.review.read(f"{job}:{index}", True, 4096, state=state)[1], pixels)
        row = self.review.gallery("NSFW", 1)["images"][0]
        self.assertEqual(row["id"], f"{job}:1")
        self.assertEqual(row["generation"]["seed"], "42")
        with self.assertRaisesRegex(WorkflowError, "管理员私聊"):
            self.review.favorite_qq(job[:8], 2, "owner", False, False)
        self.review.rate(f"{job}:2", "pass")
        self.assertTrue((self.review.root / "animes/pass" / "NSFW" / "scene" / f"anima_t2i__{job}_0002.png").is_file())

    def test_migration_conflict_keeps_entire_legacy_task_and_retries(self):
        job = "e" * 32
        root = self.review.root / "animes/favourite" / "SFW"
        original = root / job
        original.mkdir()
        pixels = (self.review.root / "animes/unevaluate" / "SFW" / "manual.png").read_bytes()
        digest = hashlib.sha256(pixels).hexdigest()
        names = ["0001.png", "0002.png"]
        for name in names:
            (original / name).write_bytes(pixels)
        self.review._write_record(job, {
            "id": job, "directory": f"SFW/{job}", "files": names, "digests": dict.fromkeys(names, digest),
            "owner": "owner", "workflow": "legacy", "created": 20,
        })
        conflict = root / f"legacy__{job}_0002.png"
        conflict.write_bytes(b"conflict")
        self.assertEqual(len(self.review.migrate_legacy_layout()), 1)
        self.assertEqual(conflict.read_bytes(), b"conflict")
        self.assertTrue(all((original / name).is_file() for name in names))
        self.assertFalse((root / f"legacy__{job}_0001.png").exists())
        self.assertEqual(self.review._record(job)["directory"], f"SFW/{job}")
        conflict.unlink()
        self.assertEqual(self.review.migrate_legacy_layout(), [])
        self.assertEqual(conflict.read_bytes(), pixels)
        self.assertFalse(original.exists())

    def test_pending_pages_count_tasks_and_match_loras_per_image(self):
        old_result = self.review.pending(1, filters=self.filters)
        self.assertEqual(set(old_result), {"jobs", "limit"})
        self.assertEqual([image["index"] for image in old_result["jobs"][0]["images"]], [1, 2])

        new_page = self.review.pending(1, page=1, filters=self.filters, lora_match="all")
        legacy_page = self.review.pending(1, page=2, filters=self.filters, lora_match="all")
        for job_id, page, result in ((self.new_id, 1, new_page), (self.legacy_id, 2, legacy_page)):
            self.assertEqual((result["total"], result["page"], result["page_size"], result["has_more"]),
                             (2, page, 1, page == 1))
            images = result["jobs"][0]["images"]
            self.assertEqual([image["id"] for image in images], [f"{job_id}:1"])
            self.assertEqual(images[0]["generation"]["loras"], [self.lora_a, self.lora_b])
        self.assertEqual(self.review.pending(1, page=3, filters=self.filters, lora_match="all")["jobs"], [])
        manual = self.review.pending(1, page=3)
        self.assertEqual(manual["total"], 3)
        self.assertEqual(manual["jobs"][0]["images"][0]["name"], "manual.png")

    def test_gallery_pages_count_filtered_images_and_preserve_manual_matches(self):
        pending = self.review.pending(10)
        for job in pending["jobs"]:
            for image in job["images"]:
                self.review.rate(image["id"], "favourite")

        state = "favourite"
        result = self.review.gallery("", 1, 1, state=state, filters=self.filters)
        self.assertEqual((result["total"], result["page"], result["page_size"], result["has_more"]), (4, 1, 1, True))
        result = self.review.gallery("", 2, 1, state=state, filters=self.filters, lora_match="all")
        self.assertEqual((result["total"], result["page"], result["has_more"]), (2, 2, False))
        self.assertEqual([image["id"] for image in result["images"]], [f"{self.new_id}:1"])
        filters = {**self.filters, "workflow": {"legacy", "unrelated"}}
        result = self.review.gallery("SFW", 1, 1, state=state, filters=filters, lora_match="all")
        self.assertEqual((result["total"], result["has_more"]), (1, False))
        self.assertEqual([image["id"] for image in result["images"]], [f"{self.legacy_id}:1"])
        result = self.review.gallery("SFW", 1, state=state, filters={"lora": {""}}, lora_match="all")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["images"][0]["name"], "manual.png")

    def test_hd_manual_curation_preserves_original_and_generation_metadata(self):
        identity = f"{self.new_id}:1"
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 0)
        _, original = self.review.read(identity, True, 1024 * 1024)
        self.review.rate(identity, "favourite")
        self.review.rate(identity, "hd", source="favourite")
        result = self.review.gallery("", 1, state="hd", filters=self.filters, lora_match="all")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["images"][0]["id"], identity)
        self.assertEqual(result["images"][0]["generation"]["loras"], [self.lora_a, self.lora_b])
        self.assertEqual(self.review.read(identity, True, 1024 * 1024, state="hd")[1], original)
        self.assertEqual(self.review.filter_options("hd", "")["lora"][self.lora_a["name"]], self.lora_a["name"])
        self.review.rate(identity, "pass", source="hd")
        self.review.rate(identity, "hd", source="pass")
        self.review.rate(identity, "favourite", source="hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 0)
        self.assertEqual(self.review.read(identity, True, 1024 * 1024, state="favourite")[1], original)

    def test_hd_unindexed_files_export_and_collision_protection(self):
        manual = next(image for job in self.review.pending(10)["jobs"] for image in job["images"]
                      if image["id"].startswith("manual:"))
        self.assertTrue(manual["id"].startswith("manual:"))
        self.review.rate(manual["id"], "hd")
        result = self.review.gallery("", 1, state="hd")
        identity = result["images"][0]["id"]
        self.assertTrue(identity.startswith("manual:hd:"))
        _, original = self.review.read(identity, True, 1024 * 1024, state="hd")
        bundle = io.BytesIO()
        with ZipFile(bundle, "w", strict_timestamps=False) as archive:
            self.review.write_gallery_zip("hd", archive)
        with ZipFile(io.BytesIO(bundle.getvalue())) as archive:
            self.assertEqual(archive.read("SFW/manual.png"), original)
        self.review.rate(identity, "favourite", source="hd")
        record, index = self.review._lookup(f"{self.new_id}:1")
        target = self.review._path(f"hd/{record['directory']}/{record['files'][index - 1]}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"different original")
        with self.assertRaisesRegex(WorkflowError, "未覆盖"):
            self.review.rate(f"{self.new_id}:1", "hd")
        self.assertEqual(target.read_bytes(), b"different original")
        self.assertTrue(self.review.read(f"{self.new_id}:1", True, 1024 * 1024, state="unevaluate")[1])
