import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, PngImagePlugin

from bridge.image_archive import ImageReviews, _place_file
from bridge.image_metadata import read_image_metadata
from bridge.reference_images import ReferenceImages
from bridge.studio.studio_settings import StudioSettings
from bridge.workflows.workflow import WorkflowError


class RefinementPairsTests(unittest.TestCase):
    source_id = "a" * 32
    output_id = "b" * 32

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.review = ImageReviews(self.root / "data", self.root / "output", None)
        self.review.initialize()
        self.source = self.root / "source.png"
        Image.new("RGB", (20, 30), "red").save(self.source)
        self.result = self.root / "result.png"
        Image.new("RGB", (40, 60), "blue").save(self.result)
        self.review.remember(self.source_id, "owner", "generator", "SFW", [self.source], [None],
                             metadata={"loras": [[{"name": "anima/test.safetensors", "model": 0.8, "clip": 0.6}]]})
        self.review.rate(f"{self.source_id}:1", "favourite")

    def remember_result(self, origin=None, identity=None):
        origin = origin or self.review.verify_reference_origin(
            self.source.read_bytes(), {"id": f"{self.source_id}:1", "state": "favourite"},
        )
        identity = identity or self.output_id
        self.review.remember(identity, "owner", "Anima_Detailer_AstrBot", "SFW", [self.result], [None],
                             metadata={"loras": [[]]}, refinement=origin)
        return f"{identity}:1"

    def test_shared_detailer_snapshot_survives_gallery_deletion_and_preview_can_be_hidden(self):
        input_dir = self.root / "input"
        input_dir.mkdir()
        self.review.reference_images = ReferenceImages(input_dir)
        output = self.remember_result()
        source = f"{self.source_id}:1"
        record = self.review._record(self.output_id)
        reference = record["generation"]["refinement"]
        snapshot = self.review.reference_images.path(reference["asset_sha256"], reference["suffix"])
        self.assertEqual(snapshot.read_bytes(), self.review.delivery_path(source, 1000000).read_bytes())
        self.assertFalse(self.review._refinement_path(self.output_id, ".png").exists())
        self.assertFalse(self.review.refinement_info(output)["source_missing"])
        self.review.delete(source, "favourite")
        self.assertTrue(self.review.refinement_info(output)["source_missing"])
        self.review.set_refinement_preview(output, "unevaluate", True)
        self.assertTrue(self.review.details(output, "unevaluate")["generation"]["refinement"]["preview_hidden"])
        self.assertEqual(self.review.refinement_input(output, True, 1000000)[1], self.source.read_bytes())
        self.assertEqual(self.review.gallery("", 1, state="hd")["images"], [])
        self.review.set_refinement_preview(output, "unevaluate", False)
        self.assertNotIn("preview_hidden", self.review.details(output, "unevaluate")["generation"]["refinement"])

    def test_legacy_snapshot_migration_uses_shared_upload_and_retains_history(self):
        output = self.remember_result()
        legacy = self.review._refinement_path(self.output_id, ".png")
        input_dir = self.root / "input"
        input_dir.mkdir()
        self.review.reference_images = assets = ReferenceImages(input_dir)
        assets.root.mkdir()
        old = assets.root / ("astrbot_" + "f" * 32 + ".png")
        old.write_bytes(legacy.read_bytes())
        groups, aliases = assets.scan_uploads()
        self.assertEqual(aliases, [])
        planned = self.review.legacy_refinement_snapshots(1000000)
        self.assertEqual(len(planned), 1)
        result = self.review.migrate_refinement_snapshots(planned, groups, 1000000)
        self.assertEqual(result["snapshots"], 1)
        self.assertFalse(legacy.exists())
        record = self.review._record(self.output_id)
        relation = record["generation"]["refinement"]
        self.assertEqual(old.read_bytes(), assets.path(relation["asset_sha256"], ".png").read_bytes())
        self.assertEqual(self.review.refinement_input(output, True, 1000000)[1], old.read_bytes())
        self.assertEqual(self.review.legacy_refinement_snapshots(1000000), [])

    def save_execution(self, identity, seed, prompt):
        record, _ = self.review._lookup(identity)
        trace = {
            "id": record["id"], "workflow": record["workflow"], "kind": "text_to_image",
            "prompt_id": "fixture", "seed": seed, "seed_fields": [["2", "seed"]],
            "prompt_fields": {"positive": [["1", "text"]]},
            "prompt": {
                "1": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt}},
                "2": {"class_type": "KSampler", "inputs": {"seed": seed, "positive": ["1", 0], "steps": 28,
                                                          "sampler_name": "euler", "api_key": "server-only"}},
                "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}},
            },
        }
        self.review.metadata_dir.mkdir(exist_ok=True)
        (self.review.metadata_dir / f"{record['id']}.json").write_text(json.dumps(trace), encoding="utf-8")
        record["generation"]["seed"] = seed
        self.review._write_record(record["id"], record)
        return trace

    def test_inheritance_saves_full_chain_and_filters_after_originals_are_deleted(self):
        source = f"{self.source_id}:1"
        source_record, _ = self.review._lookup(source)
        source_record["generation"].update(workflow_config="首轮配置", preset={"name": "初稿"})
        self.review._write_record(self.source_id, source_record)
        first = self.save_execution(source, 2**63 + 11, "base prompt")
        intermediate = self.remember_result()
        second = self.save_execution(intermediate, 21, "detail prompt")
        saved = self.review.inherit_generation(intermediate, "unevaluate")
        inherited = saved["stages"]
        self.assertEqual(saved["metadata"], "written")
        self.assertEqual([row["id"] for row in inherited], [source, intermediate])
        self.assertEqual(self.review.inherit_generation(intermediate, "unevaluate"), {"stages": inherited, "metadata": "existing"})
        self.review.delete(source, "favourite")
        (self.review.metadata_dir / f"{self.source_id}.json").unlink()

        origin = self.review.verify_reference_origin(self.result.read_bytes(), {"id": intermediate, "state": "unevaluate"})
        last_id = "c" * 32
        self.review.remember(last_id, "owner", "final-pass", "SFW", [self.result], [None],
                             metadata={"loras": [[]], "reference_info": origin["source_info"]})
        result = f"{last_id}:1"
        third = self.save_execution(result, 31, "last prompt")
        stages = self.review.inherit_generation(result, "unevaluate")["stages"]
        self.assertEqual([row["id"] for row in stages], [source, intermediate, result])
        self.assertTrue(all(row["replayable"] for row in stages))
        self.review.delete(intermediate, "unevaluate")
        for job in (self.output_id, last_id):
            (self.review.metadata_dir / f"{job}.json").unlink()

        restarted = ImageReviews(self.root / "data", self.root / "output", None)
        restarted.rate(result, "pass")
        restarted.reclassify(result, "pass", "NSFW")
        self.assertEqual(restarted.details(result, "pass")["inheritance"], stages)
        for position, trace in enumerate((first, second, third), 1):
            saved, output, rating, _ = restarted.replay_source(result, "pass", stage=position)
            self.assertEqual((saved["prompt"], output, rating), (trace["prompt"], "3", "NSFW"))
            data = restarted.inherited_parameters(result, "pass", position)
            self.assertEqual(json.loads(data["parameters"])["nodes"], trace["prompt"])
            self.assertEqual(data["prompts"]["positive"], [trace["prompt"]["1"]["inputs"]["text"]])
        self.assertIn("首轮配置", restarted.filter_options("pass", "NSFW")["config"])
        filtered = restarted.gallery("NSFW", 1, state="pass", filters={
            "workflow": {"generator"}, "config": {"首轮配置"}, "preset": {"name:初稿"}, "lora": {"anima/test.safetensors"},
        })
        self.assertEqual([item["id"] for item in filtered["images"]], [result])

        fresh = ImageReviews(self.root / "fresh", self.root / "restored", None)
        fresh.initialize()
        imported = fresh.root / "animes/favourite" / "SFW" / "imported.png"
        imported.write_bytes(restarted.read(result, True, 1000000, state="pass")[1])
        entry = fresh.gallery("", 1, filters={"workflow": {"generator"}})["images"][0]
        details = fresh.details(entry["id"], "favourite")
        self.assertEqual(details["original_task"], result)
        first_stage = details["inherited_stages"][0]
        self.assertEqual(first_stage["summary"]["seed"], str(2**63 + 11))
        self.assertEqual(first_stage["summary"]["samplers"][0]["steps"], 28)
        self.assertEqual(first_stage["prompts"]["positive"], ["base prompt"])
        self.assertEqual(first_stage["parameters"]["nodes"]["2"]["inputs"]["seed"], str(2**63 + 11))
        self.assertNotIn("server-only", json.dumps(details["inherited_stages"]))
        with self.assertRaises(WorkflowError):
            fresh.replay_source(entry["id"], "favourite", stage=1)

    def test_inheritance_marks_missing_traces_and_rejects_cycles(self):
        output = self.remember_result()
        self.assertTrue(self.review.details(output, "unevaluate")["can_inherit"])
        record, _ = self.review._lookup(f"{self.source_id}:1")
        record["generation"]["reference_info"] = {"id": output}
        self.review._write_record(self.source_id, record)
        with self.assertRaisesRegex(WorkflowError, "循环"):
            self.review.inherit_generation(output, "unevaluate")
        record["generation"].pop("reference_info")
        self.review._write_record(self.source_id, record)
        self.assertFalse(self.review.inherit_generation(output, "unevaluate")["stages"][0]["replayable"])
        with self.assertRaisesRegex(WorkflowError, "没有可复现"):
            self.review.replay_source(output, "unevaluate", stage=1)

    def test_backfill_upgrades_legacy_chain_and_preserves_related_original(self):
        source = f"{self.source_id}:1"
        self.save_execution(source, 12, "old prompt")
        output = self.remember_result()
        self.save_execution(output, 34, "result")
        with patch.object(self.review, "_backfill_image", return_value="unavailable"):
            legacy = self.review.inherit_generation(output, "unevaluate")
        self.assertEqual(legacy["metadata"], "unavailable")
        skipped = self.review.root / "repair" / "SFW" / "no-record.png"
        skipped.write_bytes(self.source.read_bytes())

        def backfill():
            counts = dict.fromkeys(("written", "existing", "unavailable", "failed"), 0)
            self.review.backfill_gallery_metadata(None, 1_000_000, counts, Event())
            return counts

        self.assertEqual(backfill(), {"total": 3, "written": 2, "existing": 0, "unavailable": 1, "failed": 0})
        self.assertEqual(backfill(), {"total": 3, "written": 0, "existing": 2, "unavailable": 1, "failed": 0})
        self.assertEqual(skipped.read_bytes(), self.source.read_bytes())
        new_original = self.review.read(source, True, 1_000_000, state="favourite")[1]
        new_result = self.review.read(output, True, 1_000_000, state="unevaluate")[1]
        # The native compressed image chunks are byte-for-byte unchanged.
        for before, after in ((self.source.read_bytes(), new_original), (self.result.read_bytes(), new_result)):
            self.assertEqual(before[before.index(b"IDAT"):], after[after.index(b"IDAT"):])
        with Image.open(io.BytesIO(new_result)) as image:
            self.assertIn("Steps: 28", image.info["parameters"])
            self.assertEqual(len(read_image_metadata(image)["inherited_stages"]), 2)
        self.review.rate(output, "hd")
        self.assertEqual(self.review.gallery("", 1, state="hd", group_sources=True)["images"][0]["variants"][1]["id"], source)
        self.review.detach_refinement(output, "hd")
        self.assertEqual(self.review.read(source, True, 1_000_000, state="hd")[1], new_original)

    def test_backfill_uses_native_png_metadata_and_keeps_manual_order(self):
        trace = self.save_execution(f"{self.source_id}:1", 7, "native prompt")
        self.review.delete(f"{self.source_id}:1", "favourite")
        path = self.review.root / "repair" / "SFW" / "native.png"
        info = PngImagePlugin.PngInfo()
        info.add_text("prompt", json.dumps(trace.pop("prompt")))
        trace.pop("prompt_fields")
        info.add_text("astrbot", json.dumps(trace))
        info.add_text("parameters", "existing Civitai data")
        Image.new("RGB", (20, 30), "red").save(path, pnginfo=info)
        identity = self.review.gallery("", 1, state="repair")["images"][0]["id"]
        self.review._write_order(self.review._order_path("repair"), "custom", [identity])
        mtime = path.stat().st_mtime_ns
        counts = dict.fromkeys(("written", "existing", "unavailable", "failed"), 0)
        self.review.backfill_gallery_metadata(None, 1_000_000, counts, Event())
        self.assertEqual(counts["written"], 1)
        self.assertEqual(path.stat().st_mtime_ns, mtime)
        with Image.open(path) as image:
            self.assertEqual(image.info["parameters"], "existing Civitai data")
            self.assertIn("prompt", image.info)
            self.assertEqual(read_image_metadata(image)["prompts"]["positive"], ["native prompt"])
        new_id = self.review.gallery("", 1, state="repair")["images"][0]["id"]
        self.assertEqual(self.review._gallery_order("repair", self.review._order_path("repair"))[1], [new_id])

    def test_backfill_rolls_back_if_index_update_fails(self):
        source = f"{self.source_id}:1"
        self.save_execution(source, 12, "old prompt")
        counts = dict.fromkeys(("written", "existing", "unavailable", "failed"), 0)
        with patch.object(self.review, "_write_record", side_effect=OSError("index unavailable")):
            self.review.backfill_gallery_metadata(None, 1_000_000, counts, Event())
        self.assertEqual(counts, {"total": 1, "written": 0, "existing": 0, "unavailable": 0, "failed": 1})
        self.assertEqual(self.review.read(source, True, 1_000_000, state="favourite")[1], self.source.read_bytes())

    def test_hd_groups_original_and_result_preserves_bytes_metadata_and_zip(self):
        output = self.remember_result()
        before = self.review._record(self.source_id)
        self.assertEqual(self.review.gallery("", 1)["total"], 1)
        self.assertEqual(self.review.refinement_input(output, True, 1000000)[1], self.source.read_bytes())
        self.review.rate(output, "hd")
        self.assertEqual(self.review.gallery("", 1)["total"], 0)
        gallery = self.review.gallery("", 1, state="hd")
        self.assertEqual(gallery["total"], 1)
        self.assertEqual(gallery["images"][0]["id"], output)
        self.assertEqual(gallery["images"][0]["generation"]["refinement"], {"input_id": self.output_id, "linked": True})
        self.assertEqual(self.review.read(f"{self.source_id}:1", True, 1000000, state="hd")[1], self.source.read_bytes())
        self.assertEqual(self.review.read(output, True, 1000000, state="hd")[1], self.result.read_bytes())
        self.assertEqual(self.review._record(self.source_id), before)
        self.assertIn("generator", self.review.filter_options("hd", "")["workflow"])
        self.assertEqual(gallery["images"][0]["generation"]["inherited"][0]["workflow"], "generator")
        with ZipFile(self.root / "hd.zip", "w") as archive:
            self.review.write_gallery_zip("hd", archive)
        with ZipFile(self.root / "hd.zip") as archive:
            self.assertEqual(set(archive.namelist()), {f"SFW/anima_detailer__{self.output_id}_0001.png", f"SFW/{self.output_id}/input/original.png"})
            self.assertEqual(archive.read(f"SFW/{self.output_id}/input/original.png"), self.source.read_bytes())
        mime, thumbnail = self.review.refinement_input(output, False, 1000000)
        self.assertEqual(mime, "image/webp")
        self.assertEqual(Image.open(io.BytesIO(thumbnail)).format, "WEBP")
        restarted = ImageReviews(self.root / "data", self.root / "output", None)
        self.assertEqual(restarted.gallery("", 1, state="hd")["total"], 1)
        self.assertEqual(restarted.refinement_input(output, True, 1000000)[1], self.source.read_bytes())
        self.review.rate(output, "favourite", source="hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["images"][0]["id"], f"{self.source_id}:1")

    def test_manual_original_and_multiple_refinements_share_original(self):
        manual = self.review.root / "animes/pass" / "SFW" / "pose.png"
        manual.write_bytes(self.source.read_bytes())
        identity = self.review.gallery("", 1, state="pass")["images"][0]["id"]
        origin = self.review.verify_reference_origin(manual.read_bytes(), {"id": identity, "state": "pass"})
        first = self.remember_result(origin)
        second = self.remember_result(origin, "c" * 32)
        self.review.rate(first, "hd")
        self.review.rate(second, "hd")
        self.assertFalse(manual.exists())
        self.assertEqual(self.review.gallery("", 1, state="pass")["total"], 0)
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 2)
        for output in (first, second):
            self.assertEqual(self.review.refinement_input(output, True, 1000000)[1], self.source.read_bytes())

    def test_migrated_original_is_still_linked_by_its_stable_image_id(self):
        record = self.review._record(self.source_id)
        name = record["files"][0]
        directory = self.review.root / "animes/favourite" / "SFW" / self.source_id
        directory.mkdir()
        (directory.parent / name).rename(directory / "0001.png")
        record.pop("layout")
        record.update(directory=f"SFW/{self.source_id}", files=["0001.png"], digests={"0001.png": record["digests"][name]})
        self.review._write_record(self.source_id, record)
        output = self.remember_result()
        self.assertEqual(self.review.migrate_legacy_layout(), [])
        self.review.rate(output, "hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 1)
        self.assertEqual(self.review.refinement_input(output, True, 4096)[1], self.source.read_bytes())
        self.assertEqual(self.review.read(f"{self.source_id}:1", True, 4096, state="hd")[1], self.source.read_bytes())

    def test_auto_match_is_unique_and_owner_scoped_but_explicit_pick_disambiguates(self):
        image = self.source.read_bytes()
        self.assertEqual(self.review.capture_refinement(image, "owner")["source"]["id"], f"{self.source_id}:1")
        self.assertIsNone(self.review.capture_refinement(image, "other")["source"])
        self.review.remember("c" * 32, "owner", "duplicate", "SFW", [self.source], [None])
        self.assertIsNone(self.review.capture_refinement(image, "owner")["source"])
        output = self.remember_result()
        self.review.rate(output, "hd")
        self.assertEqual(self.review.pending(10)["jobs"][0]["images"][0]["id"], f"{'c' * 32}:1")

    def test_external_or_missing_original_still_keeps_snapshot(self):
        output = self.remember_result({"image": self.source.read_bytes(), "source": None})
        self.review.rate(output, "hd")
        self.assertEqual(self.review.gallery("", 1)["total"], 1)
        second = self.remember_result(identity="c" * 32)
        (self.review.root / "animes/favourite" / "SFW" / f"generator__{self.source_id}_0001.png").unlink()
        self.review.rate(second, "hd")
        self.assertEqual(self.review.refinement_input(second, True, 1000000)[1], self.source.read_bytes())

    def test_changed_source_or_collision_never_moves_either_file(self):
        output = self.remember_result()
        original = self.review.root / "animes/favourite" / "SFW" / f"generator__{self.source_id}_0001.png"
        # Replace rather than mutate the source hardlink shared with the fixture.
        original.unlink()
        original.write_bytes(self.result.read_bytes())
        with self.assertRaisesRegex(WorkflowError, "已变更"):
            self.review.rate(output, "hd")
        original.write_bytes(self.source.read_bytes())
        target = self.review.root / "animes/hd" / "SFW" / f"generator__{self.source_id}_0001.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.result.read_bytes())
        with self.assertRaisesRegex(WorkflowError, "同名"):
            self.review.rate(output, "hd")
        self.assertTrue(original.is_file())
        self.assertEqual(len(self.review.pending(10)["jobs"]), 1)

    def test_copy_failure_and_unlink_failure_roll_back_pair(self):
        output = self.remember_result()
        original = self.review.root / "animes/favourite" / "SFW" / f"generator__{self.source_id}_0001.png"
        def fail_second(source, target, digest):
            if self.source_id in str(target):
                raise WorkflowError("copy failed")
            return _place_file(source, target, digest)
        with patch("bridge.image_archive._place_file", side_effect=fail_second), self.assertRaises(WorkflowError):
            self.review.rate(output, "hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 0)
        unlink = Path.unlink
        def fail_unlink(path, *args, **kwargs):
            if path == original:
                raise OSError("source busy")
            return unlink(path, *args, **kwargs)
        with patch.object(Path, "unlink", fail_unlink), self.assertRaisesRegex(OSError, "source busy"):
            self.review.rate(output, "hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 0)
        self.assertTrue(original.is_file())
        self.assertEqual(self.review.read(output, True, 1000000)[1], self.result.read_bytes())

    def test_origin_verification_precedes_mask_and_rejects_forged_metadata(self):
        service = SimpleNamespace(image_reviews=self.review, client=SimpleNamespace(max_image_bytes=1000000))
        studio = StudioSettings.__new__(StudioSettings)
        studio.service = service
        mask = io.BytesIO()
        Image.new("RGB", (20, 30), "white").save(mask, "PNG")
        data = {"image": base64.b64encode(self.source.read_bytes()).decode(), "mask": base64.b64encode(mask.getvalue()).decode(),
                "reference_origin": {"id": f"{self.source_id}:1", "state": "favourite"}}
        masked = studio.read_queue_reference(data)
        self.assertNotEqual(masked, self.source.read_bytes())
        self.assertEqual(data["_reference_origin"]["image"], self.source.read_bytes())
        for invalid in ({"id": "../secret", "state": "favourite"}, {"id": f"{self.source_id}:1", "state": "pass"}):
            with self.assertRaises(ValueError):
                self.review.verify_reference_origin(self.source.read_bytes(), invalid)
        data = {"image": base64.b64encode(self.result.read_bytes()).decode(), "_reference_origin": {"source": "forged"}}
        studio.read_queue_reference(data)
        self.assertNotIn("_reference_origin", data)

    def test_gallery_reference_can_be_submitted_without_resending_image_bytes(self):
        studio = StudioSettings.__new__(StudioSettings)
        studio.service = SimpleNamespace(image_reviews=self.review, client=SimpleNamespace(max_image_bytes=1000000))
        raw = self.source.read_bytes()
        identity = f"{self.source_id}:1"
        origin = {"id": identity, "state": "favourite", "sha256": hashlib.sha256(raw).hexdigest()}
        payload = {"reference_origin": origin}
        with patch("bridge.studio.studio_settings.base64.b64decode", side_effect=AssertionError("Unexpected image upload")):
            self.assertEqual(studio.read_queue_reference(payload), raw)
        self.assertEqual(payload["_reference_origin"]["source"]["id"], identity)
        self.assertEqual(payload["_reference_origin"]["image"], raw)

        invalid = {"reference_origin": {**origin, "sha256": "0" * 64}}
        with self.assertRaisesRegex(WorkflowError, "内容已变更"):
            studio.read_queue_reference(invalid)
        with self.assertRaises(WorkflowError):
            studio.read_queue_reference({"reference_origin": {"id": identity, "state": "favourite"}})
        self.review.rate(identity, "pass", source="favourite")
        with self.assertRaisesRegex(WorkflowError, "参考图已移走"):
            studio.read_queue_reference(payload)

    def test_picker_includes_linked_low_resolution_original_and_its_filters(self):
        output = self.remember_result()
        self.review.rate(output, "hd")
        gallery = self.review.gallery("", 1, state="hd", include_sources=True)
        original = next(item for item in gallery["images"] if item["id"] == f"{self.source_id}:1")
        self.assertTrue(original["refinement_source"])
        self.assertEqual((original["width"], original["height"]), (20, 30))
        self.assertEqual(gallery["total"], 2)
        self.assertIn("generator", self.review.filter_options("hd", "", include_sources=True)["workflow"])
        filtered = self.review.gallery("", 1, state="hd", include_sources=True, filters={"workflow": {"generator"}})
        self.assertCountEqual([item["id"] for item in filtered["images"]], [output, original["id"]])
        data = self.review.read(original["id"], True, 1000000, state="hd")[1]
        self.assertEqual(data, self.source.read_bytes())
        self.assertEqual(self.review.verify_reference_origin(data, {"id": original["id"], "state": "hd"})["image"], data)

    def test_grouped_picker_keeps_pair_in_one_card_with_real_version_ids(self):
        output = self.remember_result()
        self.review.rate(output, "hd")
        gallery = self.review.gallery("", 1, state="hd", group_sources=True)
        self.assertEqual(gallery["total"], 1)
        versions = gallery["images"][0]["variants"]
        self.assertEqual([row["id"] for row in versions], [output, f"{self.source_id}:1"])
        self.assertEqual([(row["width"], row["height"]) for row in versions], [(40, 60), (20, 30)])
        self.assertEqual(self.review.read(versions[1]["id"], True, 1000000, state="hd")[1], self.source.read_bytes())
        self.review.detach_refinement(output, "hd")
        independent = self.review.gallery("", 1, state="hd", group_sources=True)
        self.assertEqual(independent["total"], 2)
        self.assertTrue(all("variants" not in row for row in independent["images"]))

    def test_hd_picker_and_detail_use_original_rating_after_reclassification(self):
        output = self.remember_result()
        source = f"{self.source_id}:1"
        self.review.reclassify(source, "favourite", "NSFW")
        self.review.rate(output, "hd")

        result = self.review.gallery("", 1, state="hd", group_sources=True)["images"][0]
        self.assertEqual([(row["id"], row["rating"]) for row in result["variants"]],
                         [(output, "SFW"), (source, "NSFW")])
        self.assertEqual(self.review.refinement_info(output)["rating"], "NSFW")

    def test_detach_hd_then_delete_result_keeps_original_and_survives_restart(self):
        output = self.remember_result()
        self.review.rate(output, "hd")
        self.review.detach_refinement(output, "hd")
        self.review.detach_refinement(output, "hd")
        gallery = self.review.gallery("", 1, state="hd")
        self.assertEqual(gallery["total"], 2)
        result = next(item for item in gallery["images"] if item["id"] == output)
        self.assertNotIn("refinement", result["generation"])
        with self.assertRaises(WorkflowError):
            self.review.refinement_input(output, True, 1000000)
        self.review.delete(output, "hd")
        restarted = ImageReviews(self.root / "data", self.root / "output", None)
        self.assertEqual(restarted.gallery("", 1, state="hd")["images"][0]["id"], f"{self.source_id}:1")
        self.assertEqual(restarted.read(f"{self.source_id}:1", True, 1000000, state="hd")[1], self.source.read_bytes())

    def test_batch_detach_is_per_result_and_preserves_other_pairs(self):
        origin = self.review.verify_reference_origin(self.source.read_bytes(), {"id": f"{self.source_id}:1", "state": "favourite"})
        self.review.remember(self.output_id, "owner", "Detailer_V40_AstrBot", "SFW", [self.result] * 2, [None] * 2,
                             metadata={"loras": [[], []]}, refinement=origin)
        for index in (1, 2):
            self.review.rate(f"{self.output_id}:{index}", "hd")
        self.review.detach_refinement(f"{self.output_id}:1", "hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 2)
        self.assertEqual(self.review.refinement_input(f"{self.output_id}:2", True, 1000000)[1], self.source.read_bytes())
        self.review.delete(f"{self.output_id}:1", "hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 1)
        self.review.detach_refinement(f"{self.output_id}:2", "hd")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 2)
        with ZipFile(self.root / "detached.zip", "w") as archive:
            self.review.write_gallery_zip("hd", archive)
        with ZipFile(self.root / "detached.zip") as archive:
            self.assertFalse(any("/input/" in name for name in archive.namelist()))
            self.assertIn(f"SFW/generator__{self.source_id}_0001.png", archive.namelist())

    def test_detach_before_hd_never_relocates_source(self):
        output = self.remember_result()
        self.review.detach_refinement(output, "unevaluate")
        self.review.rate(output, "hd")
        self.assertEqual(self.review.gallery("", 1)["total"], 1)
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 1)

    def test_detach_preserves_uploaded_or_missing_input_without_overwriting(self):
        for external in (True, False):
            with self.subTest(external=external):
                output = self.remember_result({"image": self.source.read_bytes(), "source": None} if external else None,
                                              "c" * 32 if external else self.output_id)
                if not external:
                    source = self.review.root / "animes/favourite" / "SFW" / f"generator__{self.source_id}_0001.png"
                    source.unlink()
                self.review.rate(output, "hd")
                if external:
                    inputs = [item for item in self.review.gallery("", 1, state="hd", include_sources=True)["images"]
                              if item.get("refinement_source")]
                    self.assertEqual(len(inputs), 1)
                    self.assertEqual(self.review.read(inputs[0]["id"], True, 1000000, state="hd")[1], self.source.read_bytes())
                self.review.detach_refinement(output, "hd")
                self.review.delete(output, "hd")
                originals = self.review.gallery("", 1, state="hd")["images"]
                self.assertTrue(originals)
                self.assertTrue(all(self.review.read(item["id"], True, 1000000, state="hd")[1] == self.source.read_bytes()
                                    for item in originals))

    def test_detach_failure_or_invalid_source_keeps_association(self):
        output = self.remember_result({"image": self.source.read_bytes(), "source": None})
        with self.assertRaises(WorkflowError):
            self.review.detach_refinement(output, "hd")
        with self.assertRaises(WorkflowError):
            self.review.detach_refinement(output, "invalid")
        with patch.object(self.review, "_write_record", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.review.detach_refinement(output, "unevaluate")
        self.assertEqual(self.review.gallery("", 1, state="hd")["total"], 0)
        self.assertEqual(self.review.refinement_input(output, True, 1000000)[1], self.source.read_bytes())
        target = self.review.root / "animes/hd" / "SFW" / "detailer_inputs" / f"{self.output_id}.png"
        target.write_bytes(self.result.read_bytes())
        with self.assertRaisesRegex(WorkflowError, "不同内容"):
            self.review.detach_refinement(output, "unevaluate")
        self.assertEqual(target.read_bytes(), self.result.read_bytes())

    def test_workflow_config_name_is_preserved_across_archive_and_reload(self):
        self.review.remember(self.output_id, "owner", "Detailer_V40_AstrBot", "SFW", [self.result], [None],
                             metadata={"loras": [[]], "workflow_config": "人像高清配置"})
        output = f"{self.output_id}:1"
        for state, source in (("favourite", "unevaluate"), ("hd", "favourite"), ("pass", "hd")):
            self.review.rate(output, state, source=source)
            restarted = ImageReviews(self.root / "data", self.root / "output", None)
            self.assertEqual(restarted.gallery("", 1, state=state)["images"][0]["generation"]["workflow_config"], "人像高清配置")
        self.assertNotIn("workflow_config", self.review._item(self.review._record(self.source_id), 1)["generation"])

    def test_source_metadata_is_frozen_and_lineage_tracks_fanout_and_chain(self):
        source = self.review._record(self.source_id)
        source["generation"].update(seed=123, workflow_config="原图配置", preset={"name": "原图提示词"})
        self.review._write_record(self.source_id, source)
        first = self.remember_result()
        second = self.remember_result(identity="c" * 32)
        self.review.rate(first, "hd")
        self.review.rate(second, "hd")
        origin = self.review.verify_reference_origin(self.result.read_bytes(), {"id": first, "state": "hd"})
        third = self.remember_result(origin, "d" * 32)
        self.review.rate(third, "hd")
        info = self.review.refinement_info(first)
        self.assertEqual(info["generation"]["workflow_config"], "原图配置")
        self.assertEqual(info["generation"]["seed"], "123")
        source["generation"]["workflow_config"] = "后来修改"
        self.review._write_record(self.source_id, source)
        restarted = ImageReviews(self.root / "data", self.root / "output", None)
        self.assertEqual(restarted.refinement_info(first)["generation"]["workflow_config"], "原图配置")
        graph = restarted.lineage(third)
        edges = {(edge["source"], edge["target"]) for edge in graph["edges"]}
        original = f"{self.source_id}:1"
        self.assertEqual(edges, {(original, first), (original, second), (first, third)})
        self.review.detach_refinement(first, "hd")
        graph = self.review.lineage(original)
        self.assertEqual({(edge["source"], edge["target"]) for edge in graph["edges"]}, edges)
        self.assertFalse(next(edge for edge in graph["edges"] if edge["target"] == first)["active"])
        self.assertTrue(next(edge for edge in graph["edges"] if edge["target"] == second)["active"])

    def test_legacy_source_metadata_fallback_and_manual_source_lineage(self):
        output = self.remember_result()
        record = self.review._record(self.output_id)
        record["generation"]["refinement"].pop("source_info")
        self.review._write_record(self.output_id, record)
        self.assertEqual(self.review.refinement_info(output)["generation"]["workflow"], "generator")
        manual = self.review.root / "animes/pass/SFW/import.png"
        manual.write_bytes(self.source.read_bytes())
        identity = self.review.gallery("", 1, state="pass")["images"][0]["id"]
        origin = self.review.verify_reference_origin(manual.read_bytes(), {"id": identity, "state": "pass"})
        result = self.remember_result(origin, "c" * 32)
        self.review.rate(result, "hd")
        originals = self.review.gallery("", 1, state="hd", include_sources=True)["images"]
        current = next(row for row in originals if row["id"].startswith("manual:"))
        self.assertEqual(len(self.review.lineage(current["id"])["edges"]), 1)
