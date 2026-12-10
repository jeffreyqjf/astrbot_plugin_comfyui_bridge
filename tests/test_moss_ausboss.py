import base64
import io
import json
import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import AsyncMock, patch

from astrbot.api.web import PluginRequest, bind_request_context
from PIL import Image
from starlette.requests import Request

from bridge.service import ComfyService
from bridge.studio.studio_settings import StudioSettings
from bridge.workflows.anima_settings import AnimaSettings
from bridge.workflows.illustrious import workflow_loras
from bridge.workflows.moss import (
    SEEDVR2_DIT,
    SEEDVR2_VAE,
    moss_fields,
    moss_workflow,
    resolve_moss_speed_models,
)
from bridge.workflows.workflow import MOSS_AUSBOSS_WORKFLOW, WorkflowError, image_loras, is_link
from bridge.workflows.workflow_store import workflow_from_profile

WORKFLOWS = Path(__file__).resolve().parents[1] / "workflows"
BOXES = {"v": 1, "boxes": [
    {"x": 0.1, "y": 0.2, "w": 0.4, "h": 0.2, "angle": -12, "type": "text", "text": "BOOKS", "palette": ["#edd68e"]},
]}


def profile():
    return json.loads((WORKFLOWS / f"{MOSS_AUSBOSS_WORKFLOW}.json").read_bytes())


class MossAusBossTests(unittest.IsolatedAsyncioTestCase):
    def test_original_paths_and_defaults_are_preserved_for_all_variants(self):
        data = profile()
        for mode, preset, flags in product(("text", "redraw", "replace"), ("50", "8", "4"), product((False, True), repeat=4)):
            with self.subTest(mode=mode, preset=preset, flags=flags):
                auto, layout, upscale, compare = flags
                selected = moss_workflow(data["prompt"], data["astrbot"], changes={
                    "mode": mode, "steps_preset": preset, "auto_prompt": auto, "layout_boxes": layout,
                    "upscale": upscale, "compare": compare,
                }, layout=BOXES)
                prompt = "A hand-lettered poster" if mode == "text" else ""
                graph, seed = selected.prepare(prompt, seed=33, image_filename="test.png" if mode != "text" else None)
                self.assertTrue(all(str(value[0]) in graph for node in graph.values()
                                    for value in node["inputs"].values() if is_link(value)))
                self.assertEqual(seed, 33)
                self.assertEqual(graph["4"]["inputs"]["seed"], 33)
                self.assertEqual(graph["39:29"]["inputs"]["steps"], [{"50": "39:97", "8": "39:98", "4": "39:99"}[preset], 0])
                self.assertEqual(graph["39:79"]["inputs"]["single_layers"], "22")
                self.assertEqual("41:22" in graph, (mode == "text" and auto) or mode == "redraw")
                self.assertEqual("39:74" in graph, mode != "replace" and layout)
                self.assertEqual("105:116" in graph, upscale)
                self.assertEqual("54" in selected.execution_outputs, mode != "text" and compare)
                if mode == "replace":
                    self.assertEqual(graph["39:29"]["inputs"]["latent_image"], ["120:130", 0])
                    self.assertEqual(graph["121:132"]["inputs"]["destination"], ["6", 3])
                    self.assertEqual(graph["39:76"]["inputs"]["text"], ["120:127", 0])

    def test_reference_crop_and_training_lora_do_not_patch_seedvr2(self):
        data = profile()
        workflow = workflow_from_profile(MOSS_AUSBOSS_WORKFLOW, data).for_task(
            {"mode": "redraw", "upscale": True}, None, b"fixture",
        )
        version = "portrait/portrait_000002500.safetensors"
        rows = [{"id": "portrait", "version": version, "strength": 0.8}]
        candidate = workflow_loras(workflow, rows, {"portrait": {"filename": version, "versions": [version], "tag": "token"}},
                                   {version: version})
        graph, _ = candidate.prepare("soft light", image_filename="reference.png")
        self.assertEqual(graph["105:116"]["inputs"]["dit"], ["106", 0])
        self.assertEqual(graph["105:116"]["inputs"]["vae"], ["107", 0])
        self.assertEqual(graph["39:29"]["inputs"]["model"], ["astrbot_lora_1_1", 0])
        self.assertEqual(graph["41:22"]["inputs"]["image"], ["6", 0])
        self.assertEqual(graph["3"]["inputs"]["text"], "token, soft light")
        self.assertIn(version, [row["name"] for row in image_loras(graph, candidate.outputs)["13"]])
        with self.assertRaisesRegex(WorkflowError, "框选"):
            workflow.for_task({"mode": "replace"}, None, b"fixture")

    def test_legacy_jxl_and_hold_settings_use_one_png_writer(self):
        data = profile()
        data["prompt"]["13"]["class_type"] = "AUSBOSS_NODES_SaveImage"
        data["prompt"]["13"]["inputs"].update(format="jxl lossless", exact_name="bookshop", autosave=False)
        workflow = workflow_from_profile(MOSS_AUSBOSS_WORKFLOW, data)
        self.assertEqual(workflow.outputs, ["13"])
        self.assertEqual(workflow.execution_outputs, ["13", "15"])
        graph, _ = workflow.prepare("the bookshop", image_folder="real/unevaluate/SFW", image_prefix="moss__fixture")
        self.assertEqual(graph["13"]["class_type"], "SaveImage")
        self.assertEqual(graph["13"]["inputs"], {"images": ["39:30", 0],
                                               "filename_prefix": "real/unevaluate/SFW/moss__fixture"})
        self.assertNotIn("moss_jxl_preview", graph)
        self.assertEqual(data["prompt"]["13"]["inputs"]["format"], "jxl lossless")

    def test_old_seedvr2_profile_exposes_installed_models_with_upscale_off(self):
        data = profile()
        source = data["prompt"]
        source["105:116"] = {"class_type": "SeedVR2PostProcessing", "inputs": {"color_correction_method": "none"}}
        source["105:110"] = {"class_type": "AUSBOSS_NODES_ImageResize", "inputs": {"scale_factor": 1.5}}
        source["105:112"] = {"class_type": "VAEEncodeTiled", "inputs": {"tile_size": 384, "overlap": 64}}
        source["105:115"] = {"class_type": "VAEDecodeTiled", "inputs": {"tile_size": 512, "overlap": 128}}
        source["106"] = {"class_type": "UNETLoader", "inputs": {"unet_name": "old.safetensors"}}
        source["107"] = {"class_type": "VAELoader", "inputs": {"vae_name": "old.vae"}}
        workflow = workflow_from_profile(MOSS_AUSBOSS_WORKFLOW, data)
        self.assertNotIn("106", workflow.active)
        schemas = {
            kind: {"input": {"required": {"model": ["COMBO", {"options": [name]}]}}}
            for kind, name in (("SeedVR2LoadDiTModel", SEEDVR2_DIT), ("SeedVR2LoadVAEModel", SEEDVR2_VAE))
        }
        speed_model = source["moss_speed_8"]["inputs"]["lora_name"]
        installed_speed_model = f"MOSS\\{speed_model}"
        schemas["LoraLoaderModelOnly"] = {"input": {"required": {"lora_name": [[installed_speed_model], {}]}}}
        fields = moss_fields(workflow, workflow.profile_graph, schemas)
        for identifier, expected in (("106.model", SEEDVR2_DIT), ("107.model", SEEDVR2_VAE)):
            self.assertEqual(fields[identifier]["choices"], [expected])
            self.assertTrue(fields[identifier]["active"])
        graph = workflow.for_task({"upscale": True}, None, None).graph
        resolve_moss_speed_models(graph, schemas)
        self.assertEqual(fields["moss_speed_8.lora_name"]["value"], installed_speed_model)
        self.assertEqual(graph["moss_speed_8"]["inputs"]["lora_name"], installed_speed_model)
        self.assertEqual(source["moss_speed_8"]["inputs"]["lora_name"], speed_model)
        self.assertEqual(graph["105:110"]["inputs"]["value"], 1.5)
        self.assertEqual(graph["107"]["inputs"]["encode_tile_size"], 384)
        self.assertEqual(graph["105:116"]["inputs"]["color_correction"], "none")
        self.assertEqual(graph["105:116"]["inputs"]["seed"], ["moss_seedvr2_seed", 1])
        self.assertEqual(source["106"]["class_type"], "UNETLoader")

    async def test_new_task_accepts_local_and_gallery_reference(self):
        image = io.BytesIO()
        Image.new("RGB", (16, 16)).save(image, "PNG")
        raw = image.getvalue()

        async def queue(studio, body):
            async def receive():
                return {"type": "http.request", "body": json.dumps(body).encode()}
            incoming = Request({"type": "http", "method": "POST", "path": "/studio/queue",
                                "headers": [], "query_string": b""}, receive)
            with bind_request_context(PluginRequest(incoming, username="test")):
                return await studio.add_jobs()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            service = ComfyService({"comfyui_url": "http://127.0.0.1:8188", "anima_workspace": str(root)}, root, WORKFLOWS)
            studio = StudioSettings(service, AnimaSettings(service))
            with patch.object(service, "_run", new_callable=AsyncMock), patch.object(
                studio, "_node_schemas", new_callable=AsyncMock, return_value={},
            ), patch("bridge.studio.studio_settings.validate_graph"):
                local = await queue(studio, {"workflow": MOSS_AUSBOSS_WORKFLOW, "moss": {"mode": "redraw"},
                                             "image": base64.b64encode(raw).decode()})
                self.assertEqual(local.status_code, 200, local.body)
                payload = {"workflow": MOSS_AUSBOSS_WORKFLOW, "moss": {"mode": "replace", "compare": True},
                           "moss_layout": BOXES, "reference_id": "fixture:1"}
                with patch.object(service.image_reviews, "read", return_value=("image/png", raw)), patch.object(
                    service.image_reviews, "verify_reference_origin", return_value={"image": raw},
                ):
                    gallery = await queue(studio, payload)
                self.assertEqual(gallery.status_code, 200, gallery.body)
                job = service.jobs[json.loads(gallery.body)["jobs"][0]["id"]]
                graph = job.configuration["graph"]
                self.assertEqual(graph["6"]["inputs"]["image"], "__astrbot_upload_pending__.png")
                self.assertEqual(graph["71"]["inputs"]["background"], ["6", 3])
                self.assertEqual(json.loads(graph["71"]["inputs"]["layout"]), BOXES)
            await service.client.close()
