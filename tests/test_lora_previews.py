import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bridge.lora_settings import LoraSettings
from bridge.workflows.illustrious import (
    configured_training_loras,
    resolve_training_loras,
    workflow_loras,
)
from bridge.workflows.krea2 import power_lora_fields, save_power_loras
from bridge.workflows.workflow import MOSS_WORKFLOW, WorkflowError, image_loras
from bridge.workflows.workflow_store import workflow_from_profile


class LoraPreviewTests(unittest.TestCase):
    def test_training_versions_share_settings_and_keep_explicit_step(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "output"
            project = output / "portrait"
            other = output / "portrait_Krea"
            project.mkdir(parents=True)
            other.mkdir()
            (project / "config.yaml").write_text(
                "config:\n  process:\n    - trigger_word: person_token\n      model:\n        arch: moss_image:base\n",
                encoding="utf-8",
            )
            for folder, name, architecture, step in (
                (project, "portrait.safetensors", "moss_image", 6000),
                (project, "portrait_000003000.safetensors", "", None),
                (other, "portrait.safetensors", "krea2", 3000),
            ):
                header = json.dumps({"__metadata__": {
                    "ss_base_model_version": architecture, "training_info": json.dumps({"step": step}),
                }, "diffusion_model.block.lora_A.weight": {}}).encode()
                (folder / name).write_bytes(len(header).to_bytes(8, "little") + header)
            settings = LoraSettings(SimpleNamespace(config={
                "anima_workspace": str(root), "ai_toolkit_output_directory": str(output),
            }, data_dir=root), "MOSS", "MOSS")
            identifier = "trained/moss/portrait"
            snapshot = settings._get_lora_order(light=True)
            entry, = snapshot["entries"]
            latest, earlier = (row["id"] for row in entry["versions"])
            self.assertEqual([row["step"] for row in entry["versions"]], [6000, 3000])
            self.assertEqual((entry["filename"], entry["tag"]), (latest, "person_token"))
            self.assertEqual(entry["id"], identifier)
            with patch.object(settings, "_lora_sha256", side_effect=AssertionError("training weights must not be hashed")):
                settings._update_lora_order({
                    "id": identifier, "recommended_version": earlier, "tag": "shared_trigger",
                    "default_strength": 0.75, "revision": snapshot["revision"], "light": "1",
                })
                chosen = {"id": identifier, "version": latest}
                catalog = settings.generation_catalog([chosen])
            self.assertEqual(settings.parse_loras([{"id": identifier}], catalog)[0]["version"], earlier)
            with self.assertRaises(WorkflowError):
                settings.parse_loras([dict(chosen, version="portrait_Krea/portrait.safetensors")], catalog)
            profile = json.loads((Path(__file__).resolve().parents[1] / "workflows" / f"{MOSS_WORKFLOW}.json").read_bytes())
            workflow = workflow_from_profile(MOSS_WORKFLOW, profile)
            field = power_lora_fields(workflow, workflow.graph)["9.lora_stack"]
            self.assertEqual(field["editor"], "trained-lora-stack")
            rows = settings.parse_loras([chosen], catalog)
            files = {name: name.replace("/", "\\") for name in (latest, earlier)}
            candidate = workflow_loras(workflow, rows, catalog, files)
            graph, seed = candidate.prepare("portrait", seed=42)
            self.assertEqual(seed, 42)
            self.assertEqual(graph["astrbot_lora_1_1"]["inputs"]["lora_name"], files[latest])
            self.assertEqual(graph["4"]["inputs"]["text"], "shared_trigger, portrait")
            save_power_loras(profile["prompt"]["9"]["inputs"], json.dumps([
                {"lora": earlier, "on": True, "strength": 0.5, "strengthTwo": 0, "training_project": identifier},
            ]))
            configured = workflow_from_profile(MOSS_WORKFLOW, profile)
            fixed = resolve_training_loras(configured, configured_training_loras(configured), catalog, files)
            self.assertEqual(fixed.positive_prefix, "shared_trigger")
            self.assertEqual(fixed.graph["9"]["inputs"]["lora_1"]["lora"], files[earlier])
            with self.assertRaisesRegex(WorkflowError, "尚未加载"):
                resolve_training_loras(configured, configured_training_loras(configured), catalog, {latest: files[latest]})
            swapped = workflow_loras(configured, rows, catalog, files)
            self.assertNotIn("astrbot_lora_1_1", swapped.graph)
            self.assertEqual(swapped.graph["9"]["inputs"]["lora_1"]["lora"], files[latest])
            self.assertEqual(swapped.graph["9"]["inputs"]["lora_1"]["strength"], 0.75)
            self.assertEqual(swapped.positive_prefix, "shared_trigger")
            self.assertEqual(image_loras(swapped.graph, swapped.outputs)["10"], [
                {"name": latest, "model": 0.75, "clip": 0},
            ])
            self.assertEqual(configured.graph["9"]["inputs"]["lora_1"]["lora"], earlier)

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
            settings.lora_order_path.write_text('{"tags":{"custom/selected":"legacy tag"}}', encoding="utf-8")
            with patch.object(settings, "_lora_sha256", wraps=settings._lora_sha256) as hash_file:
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
