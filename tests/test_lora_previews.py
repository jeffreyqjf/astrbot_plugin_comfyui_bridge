import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bridge.lora_settings import LoraSettings
from bridge.workflows.workflow import WorkflowError


class LoraPreviewTests(unittest.TestCase):
    def test_lazy_hash_preserves_revision_and_only_reads_selected_weight(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            family = root / "models/loras/custom"
            family.mkdir(parents=True)
            header = json.dumps({"lora_test": {}}).encode()
            for name in ("first", "second"):
                (family / f"{name}.safetensors").write_bytes(len(header).to_bytes(8, "little") + header + name.encode())
            settings = LoraSettings(SimpleNamespace(config={"anima_workspace": str(root)}, data_dir=root), "custom", "custom")
            with patch.object(settings, "_lora_sha256", wraps=settings._lora_sha256) as hashes:
                listing = settings._get_lora_order(light=True)
                hashes.assert_not_called()
                selected = settings._get_lora_order(light=True, selected="custom/second")
                self.assertEqual(selected["revision"], listing["revision"])
                hashes.assert_called_once()
                updated = settings._update_lora_order({
                    "id": "custom/second", "tag": "user tag", "light": "1", "revision": selected["revision"],
                })
                self.assertEqual(updated["entries"][1]["tag"], "user tag")
                self.assertNotEqual(updated["revision"], listing["revision"])
                self.assertEqual({call.args[0].stem for call in hashes.call_args_list}, {"second"})

    def test_generation_hashes_only_selected_files_and_preserves_legacy_tags(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            family = root / "models/loras/custom"
            family.mkdir(parents=True)
            header = json.dumps({"lora_test": {}}).encode()
            for name in ("selected", "unused"):
                (family / f"{name}.safetensors").write_bytes(len(header).to_bytes(8, "little") + header)
            settings = LoraSettings(SimpleNamespace(config={"anima_workspace": str(root)}, data_dir=root), "custom", "custom")
            with patch.object(settings, "_read_lora_settings", return_value=([], {"custom/selected": "legacy tag"}, {}, {}, {})), \
                    patch.object(settings, "_lora_sha256", wraps=settings._lora_sha256) as hash_file:
                catalog = settings.generation_catalog([{"id": "custom/selected", "strength": 0.8}])
            self.assertEqual(hash_file.call_count, 1)
            self.assertEqual(hash_file.call_args.args[0].name, "selected.safetensors")
            self.assertEqual(catalog["custom/selected"]["tag"], "legacy tag")
            self.assertEqual(catalog["custom/unused"]["sha256"], "")

    def test_trigger_presets_preserve_the_base_tag_and_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / "models/loras/custom/style.safetensors"
            model.parent.mkdir(parents=True)
            header = json.dumps({"__metadata__": {"modelspec.trigger_phrase": "model tag"}, "lora_test": {}}).encode()
            model.write_bytes(len(header).to_bytes(8, "little") + header)
            service = SimpleNamespace(config={"anima_workspace": str(root)}, data_dir=root)
            settings = LoraSettings(service, "custom", "custom")
            identity = "custom/style"
            original = settings._get_lora_order(light=True, selected=identity)
            update = {"id": identity, "light": "1", "revision": original["revision"],
                      "tag": "legacy tag", "tag_presets": {"items": {"制服": "uniform", "便装": "casual"}, "active": "便装"}}
            selected = settings._update_lora_order(update)
            entry = selected["entries"][0]
            self.assertEqual((entry["tag"], entry["tag_override"]), ("casual", "legacy tag"))
            self.assertIsNone(settings._update_lora_order(update))
            with patch.object(settings, "_lora_sha256", side_effect=AssertionError("task listing must not hash")):
                self.assertEqual(set(settings.task_catalog()[identity]["tag_presets"]), {"制服", "便装"})
            alternative = {"id": identity, "tag_preset": "制服"}
            rows = settings.parse_loras([alternative], settings.generation_catalog([alternative]))
            self.assertEqual(rows[0]["tag_preset"], "制服")
            with self.assertRaises(WorkflowError):
                settings.generation_catalog([{"id": identity, "tag_preset": "不存在"}])
            backup = settings.saved_tags()
            settings.lora_order_path.unlink()
            self.assertEqual(settings.import_tags(backup)["presets"], 2)
            effective = settings.lora_catalog()[identity]
            self.assertEqual((effective["tag"], effective["tag_override"]), ("casual", "legacy tag"))
            fresh = settings._get_lora_order()
            settings._update_lora_order({"id": identity, "revision": fresh["revision"],
                                         "tag_presets": {**backup["tag_presets"][identity], "active": None}})
            self.assertEqual(settings.lora_catalog()[identity]["tag"], "legacy tag")

    def test_previews_survive_settings_and_fast_catalog_in_each_family(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = SimpleNamespace(config={"anima_workspace": str(root)}, data_dir=root)
            for family in ("anima", "illustrious", "custom"):
                with self.subTest(family=family):
                    path = root / "models/loras" / family / "style.safetensors"
                    path.parent.mkdir(parents=True)
                    header = json.dumps({"__metadata__": {"modelspec.architecture": "sdxl" if family == "illustrious" else family},
                                         "lora_test": {}}).encode()
                    path.write_bytes(len(header).to_bytes(8, "little") + header)
                    settings = LoraSettings(service, family, family)
                    snapshot = settings._get_lora_order()
                    identity = snapshot["entries"][0]["id"]
                    preview = "manual:pass:abc:12:example.png"
                    updated = settings._update_lora_order({"id": identity, "preview": preview, "revision": snapshot["revision"]})
                    self.assertEqual(updated["entries"][0]["preview"], preview)
                    self.assertNotEqual(updated["revision"], snapshot["revision"])
                    self.assertIsNone(settings._update_lora_order({"id": identity, "preview": "", "revision": snapshot["revision"]}))
                    before = settings.lora_order_path.read_bytes()
                    for invalid in ("../secret.png", "https://example.com/a.png", {"path": "file"}):
                        with self.assertRaises(WorkflowError):
                            settings._update_lora_order({"id": identity, "preview": invalid, "revision": updated["revision"]})
                        self.assertEqual(before, settings.lora_order_path.read_bytes())
                    updated = settings._update_lora_order({"order": [identity], "revision": updated["revision"]})
                    updated = settings._update_lora_order({"id": identity, "category": "O", "default_strength": 0.35,
                                                          "tag": "trigger", "revision": updated["revision"]})
                    settings = LoraSettings(service, family, family)
                    with patch.object(settings, "_lora_sha256", side_effect=AssertionError("fast list must not hash weights")):
                        entry = settings.task_catalog()[identity]
                        self.assertEqual(entry["preview"], preview)
                        self.assertEqual(entry["default_strength"], 0.35)
                    updated = settings._update_lora_order({"id": identity, "preview": None, "revision": updated["revision"]})
                    self.assertEqual(updated["entries"][0]["preview"], "")
                    self.assertEqual(updated["entries"][0]["tag"], "trigger")
