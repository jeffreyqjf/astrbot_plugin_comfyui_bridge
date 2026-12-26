import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from astrbot.api.web import PluginRequest, bind_request_context
from PIL import Image
from starlette.requests import Request

from bridge.client import ComfyError
from bridge.controlnet_archive import ControlNetArchive
from bridge.service import ComfyService
from bridge.studio.job_details import describe_configuration
from bridge.studio.studio_settings import StudioSettings
from bridge.workflows.ip_adapter import ip_adapter_fields, prepare_ip_adapters
from bridge.workflows.regional import image_task_features, workbench_features
from bridge.workflows.v40 import v40_workflow
from bridge.workflows.workflow import (
    ADVANCED_V40_WORKFLOW,
    ANIMA_WORKFLOW,
    WAI_WORKFLOW,
    Workflow,
    WorkflowError,
)


def png(color):
    with io.BytesIO() as output:
        Image.new("RGB", (4, 4), color).save(output, "PNG")
        return output.getvalue()


class TestClient:
    max_image_bytes = 1024 * 1024
    prompt = None

    def __init__(self, missing_preview):
        self.upload_calls = []
        self.missing_preview = missing_preview
        self.changed_input = False
        self.missing_input = False
        self.submitted_outputs = None

    async def upload_image(self, data, *, _digest=None):
        if _digest != hashlib.sha256(data).hexdigest():
            raise AssertionError("incorrect upload digest")
        self.upload_calls.append(data)
        return f"astrbot_bridge/fixture_{len(self.upload_calls)}.png"

    async def submit(self, graph, *, metadata, outputs=None):
        self.prompt = graph
        self.submitted_outputs = outputs
        return "isolated-prompt"

    async def wait(self, prompt_id, timeout):
        return {"outputs": {
            "501": {"images": [{"filename": "generated.png", "type": "output"}]},
            "astrbot_controlnet_any": {"images": [{"filename": "canny.png", "type": "temp"}]},
        }}

    async def download_outputs(self, record, outputs, directory, limit, **kwargs):
        assert outputs == ["501"]
        # A replay must not overwrite the image referenced by subsequent copy tests.
        self.output_index = getattr(self, "output_index", 0) + 1
        path = directory / f"ordinary_{self.output_index}.png"
        path.write_bytes(png("green"))
        return [path], 1

    async def image_bytes(self, ref):
        if ref.get("subfolder") == "astrbot_bridge":
            if self.missing_input:
                raise ComfyError("original reference missing")
            if self.changed_input:
                return png("yellow")
            index = int(Path(ref["filename"]).stem.split("_")[-1])
            return self.upload_calls[index - 1]
        assert ref["filename"] == "canny.png"
        if self.missing_preview:
            raise ComfyError("test preview missing")
        return png("white")

    async def node_schemas(self, names, *, cached=False):
        inputs = {
            "KSampler": {"seed": ["INT"], "steps": ["INT", {"min": 1, "max": 100}], "cfg": ["FLOAT"]},
            "LoraLoaderModelOnly": {"lora_name": [["illustrious/old.safetensors", "illustrious/new.safetensors"]],
                                   "strength_model": ["FLOAT"]},
            "CLIPTextEncode": {"text": ["STRING", {"multiline": True}]},
            "ControlNetApplyAdvanced": {"strength": ["FLOAT"], "start_percent": ["FLOAT"], "end_percent": ["FLOAT"]},
            "AIO_Preprocessor": {"preprocessor": [["CannyEdgePreprocessor", "DepthAnythingV2Preprocessor"]],
                                 "resolution": ["INT"]},
        }
        return {name: {"input": {"required": inputs.get(name, {})}} for name in names}

    async def close(self):
        pass


class ControlSubmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_custom_workflow_after_restart_preserves_upgrade_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "data"
            directory = data / "workflows"
            directory.mkdir(parents=True)
            bundled = Path(__file__).resolve().parents[1] / "workflows"
            raw = (bundled / "SDXL_Turbo_T2I_AstrBot.json").read_bytes()
            original = directory / "Existing_Custom.json"
            original.write_bytes(raw)
            config = {"comfyui_url": "http://localhost:18188", "anima_workspace": str(root)}
            service = ComfyService(config, data, bundled)
            await service.initialize()
            await service.close()
            self.assertEqual(original.read_bytes(), raw)
            added = directory / "Offline_New.json"
            added.write_bytes(raw)
            service = ComfyService(config, data, bundled)
            try:
                await service.initialize()
                self.assertIn("Offline_New", service.workflows)
                self.assertEqual(original.read_bytes(), raw)
                self.assertIn("parameter_layout", json.loads(added.read_bytes())["astrbot"])
            finally:
                await service.close()

    async def run_fixture(self, missing_preview):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "data"
            service = ComfyService(
                {"comfyui_url": "http://localhost:18188", "anima_workspace": str(root)}, data,
                Path(__file__).resolve().parents[1] / "workflows",
            )
            await service.initialize()
            await service.client.close()
            client = TestClient(missing_preview)
            service.client = client
            (root / "input").mkdir()
            archive = ControlNetArchive(root / "input", data)
            reused = archive.record("a" * 32, "openpose", 0, png("blue"), control_type="openpose")
            graph = {
                "0": {"class_type": "LoadImage", "inputs": {"image": "ordinary.png"}},
                "33": {"class_type": "CLIPTextEncode", "inputs": {"text": "init"}},
                "34": {"class_type": "CLIPTextEncode", "inputs": {"text": "default negative"}},
                "44": {"class_type": "KSampler", "inputs": {"positive": ["165", 0], "negative": ["165", 1],
                    "seed": 0, "latent_image": ["0", 0], "mask": ["0", 1], "model": ["51", 0], "steps": 22,
                    "cfg": 5.5, "api_key": "unlisted-fixture-credential"}},
                "51": {"class_type": "LoraLoaderModelOnly", "inputs": {
                    "lora_name": "illustrious/old.safetensors", "strength_model": 0.75,
                }},
                "163": {"class_type": "ControlNetApplyAdvanced", "inputs": {
                    "positive": ["33", 0], "negative": ["34", 0], "image": ["121", 0], "control_net": ["171", 0],
                    "strength": 0, "start_percent": 0, "end_percent": 0.65,
                }},
                "165": {"class_type": "ControlNetApplyAdvanced", "inputs": {
                    "positive": ["163", 0], "negative": ["163", 1], "image": ["172", 0], "control_net": ["178", 0],
                    "strength": 0.8, "start_percent": 0.2, "end_percent": 1,
                }},
                "171": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "openpose_noob.safetensors"}},
                "178": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "control-lora-canny-rank256.safetensors"}},
                "501": {"class_type": "SaveImage", "inputs": {"images": ["44", 0]}},
                "121": {"class_type": "LoadImage", "inputs": {"image": "pose.png"}},
                "123": {"class_type": "LoadImage", "inputs": {"image": "raw.png"}},
                "172": {"class_type": "AIO_Preprocessor", "inputs": {"image": ["123", 0], "preprocessor": "CannyEdgePreprocessor", "resolution": 1024}},
            }
            workflow = Workflow(ADVANCED_V40_WORKFLOW, graph, {
                "image": ["0.image"], "positive": ["33.text"], "negative": ["34.text"],
            })
            workflow.graph["astrbot_controlnet_any"] = {"class_type": "PreviewImage", "inputs": {"images": ["172", 0]}}
            workflow.controlnet_outputs["any"] = "astrbot_controlnet_any"
            ordinary, pose, raw = png("red"), png("blue"), png("black")
            sources = {
                "openpose": {"asset_id": reused["asset_id"], "type": "openpose", "data": pose, "kind": "asset_id", "label": ""},
                "any": {"asset_id": None, "type": "canny", "data": raw, "kind": "id", "label": "raw.png", "profile": "线稿预设"},
            }
            try:
                job = await service.start(
                    "studio:fixture", "fixture, entire positive prompt", workflow, image_data=ordinary,
                    control_sources=sources, control_archive=archive,
                )
                await job.task
                self.assertEqual(client.upload_calls, [ordinary, pose, raw])
                self.assertEqual(
                    [client.prompt[k]["inputs"]["image"] for k in ("0", "121", "123")],
                    [f"astrbot_bridge/fixture_{i}.png" for i in (1, 2, 3)],
                )
                self.assertEqual((job.state, job.image_count), ("completed", 1))
                await service.thumbnail_worker
                record = service.image_reviews._record(job.id)
                self.assertTrue(service.image_reviews._thumbnail_path(record, 1).is_file())
                item = service.image_reviews.pending(5)["jobs"][0]["images"][0]
                expected_prompts = {"positive": ["fixture, entire positive prompt"], "negative": ["default negative"]}
                self.assertEqual(service.image_reviews._record(job.id)["generation"]["prompts"], expected_prompts)
                self.assertNotIn("prompts", item["generation"])
                self.assertNotIn("task_features", item["generation"])
                path = service.metadata_dir / f"{job.id}.json"
                trace = json.loads(path.read_bytes())
                path.unlink()
                detail = service.image_reviews.details(item["id"], "unevaluate")
                self.assertEqual(detail["prompts"], expected_prompts)
                openpose, canny = detail["generation"]["task_features"]
                self.assertEqual(openpose["id"], "controlnet.openpose")
                self.assertEqual(openpose["control"], {
                    "type": "openpose", "model": "openpose_noob.safetensors", "mode": "direct",
                    "strength": 0, "start_percent": 0, "end_percent": 0.65,
                })
                self.assertEqual(canny["control"], {
                    "type": "canny", "profile": "线稿预设", "model": "control-lora-canny-rank256.safetensors",
                    "mode": "preprocess", "preprocessor": "CannyEdgePreprocessor", "resolution": 1024,
                    "strength": 0.8, "start_percent": 0.2, "end_percent": 1,
                })
                # Older indexed images can recover graph values without today's configuration.
                saved = service.image_reviews._record(job.id)
                saved["generation"].pop("task_features")
                service.image_reviews._write_record(job.id, saved)
                trace.pop("image_task_features")
                path.write_text(json.dumps(trace), encoding="utf-8")
                legacy = service.image_reviews.details(item["id"], "unevaluate")["generation"]["task_features"]
                self.assertEqual(legacy[0], openpose)
                self.assertEqual(legacy[1]["control"], {k: v for k, v in canny["control"].items() if k != "profile"})
                result = item["generation"]["controlnets"]
                self.assertEqual((result[0]["asset_id"], result[0]["new"]), (reused["asset_id"], False))
                if missing_preview:
                    self.assertIn("控制图未能归档", job.error)
                    self.assertEqual(len(result), 1)
                else:
                    self.assertEqual([(row["branch"], row["new"]) for row in result], [("openpose", False), ("any", True)])
                    self.assertEqual(archive.lookup(result[1]["asset_id"])["state"], "unevaluated")
                    await self.check_image_replay(service, client, item, trace)
                    await self.check_image_copy(service, client, item, trace)
            finally:
                await service.close()

    async def check_image_replay(self, service, client, item, trace):
        async def post(data=None, owner="fixture"):
            async def receive():
                return {"type": "http.request", "body": json.dumps(data or request_data).encode()}

            incoming = Request({"type": "http", "method": "POST", "path": "/replay", "headers": [], "query_string": b""}, receive)
            studio = SimpleNamespace(service=service, _queue_row=StudioSettings._queue_row)
            with bind_request_context(PluginRequest(incoming, username=owner)):
                return await StudioSettings.replay_image(studio)

        request_data = {"id": item["id"], "state": "unevaluate"}
        self.assertEqual((await post(owner=None)).status_code, 401)
        self.assertEqual((await post({**request_data, "prompt": {}})).status_code, 400)
        self.assertEqual((await post({**request_data, "id": "manual:fixture"})).status_code, 400)
        client.missing_input = True
        self.assertEqual((await post()).status_code, 400)
        client.missing_input = False
        client.changed_input = True
        response = await post()
        self.assertEqual(response.status_code, 400)
        self.assertIn("文件内容已变更", json.loads(response.body)["message"])
        client.changed_input = False
        self.assertEqual(len(service.jobs), 1)

        service.config["positive_prefix"] = "different current settings"
        source_id = item["id"].split(":")[0]
        original = trace["prompt"]
        legacy_trace = {**trace, "prompt_fields": {"positive": trace["prompt_fields"]["positive"]}}
        path = service.metadata_dir / f"{source_id}.json"
        path.write_text(json.dumps(legacy_trace), encoding="utf-8")
        response = await post()
        self.assertEqual(response.status_code, 200)
        job_id = json.loads(response.body)["job"]["id"]
        self.assertNotEqual(job_id, source_id)
        job = service.jobs[job_id]
        self.assertEqual(job.owner, "studio:fixture")
        self.assertEqual(describe_configuration(job.configuration)["negative"], [])
        await job.task
        self.assertEqual(job.state, "completed")
        self.assertEqual(client.submitted_outputs, ["501"])
        self.assertNotIn("astrbot_controlnet_any", client.prompt)
        for node in ("0", "33", "34", "44", "121", "123", "163", "165", "171", "172", "178"):
            self.assertEqual(client.prompt[node], original[node])
        prefix = client.prompt["501"]["inputs"]["filename_prefix"]
        self.assertTrue(prefix.startswith("animes/unevaluate/SFW/"))
        self.assertIn(job_id, prefix)
        copied = service.image_reviews._record(job_id)["generation"]
        self.assertEqual(copied["seed"], trace["seed"])
        self.assertEqual(copied["output_nodes"], ["501"])
        self.assertEqual([(row["branch"], row["new"]) for row in copied["controlnets"][0]],
                         [("openpose", False), ("any", False)])
        self.assertEqual(len(client.upload_calls), 3)

        for value in (42, "-1", "1.5", "9223372036854775808"):
            self.assertEqual((await post({**request_data, "seed": value})).status_code, 400)
        self.assertEqual(len(service.jobs), 2)

        exact = "9223372036854775807"
        response = await post({**request_data, "seed": exact})
        self.assertEqual(response.status_code, 200, response.body)
        queued = json.loads(response.body)["job"]
        self.assertEqual(queued["seed"], exact)
        await service.jobs[queued["id"]].task
        self.assertEqual(client.prompt["44"]["inputs"]["seed"], int(exact))
        self.assertEqual(client.prompt["165"], original["165"])
        saved = json.loads((service.metadata_dir / f"{queued['id']}.json").read_bytes())
        self.assertEqual(saved["seed_fields"], [["44", "seed"]])
        self.assertEqual(saved["seed"], int(exact))

        with patch("bridge.service.secrets.randbelow", return_value=original["44"]["inputs"]["seed"]):
            response = await post({**request_data, "seed": "random"})
        self.assertEqual(response.status_code, 200, response.body)
        queued = json.loads(response.body)["job"]
        await service.jobs[queued["id"]].task
        self.assertNotEqual(queued["seed"], str(original["44"]["inputs"]["seed"]))
        self.assertEqual(client.prompt["44"]["inputs"]["seed"], int(queued["seed"]))
        self.assertEqual(client.prompt["163"], original["163"])

    async def check_image_copy(self, service, client, item, trace):
        query = {"id": item["id"], "state": "unevaluate"}
        source_id = item["id"].split(":")[0]
        path = service.metadata_dir / f"{source_id}.json"
        path.write_text(json.dumps(trace), encoding="utf-8")
        before = path.read_bytes()
        loras = {
            "old": {"filename": "illustrious/old.safetensors", "category": "C", "number": "C1", "title": "原人物"},
            "new": {"filename": "illustrious/new.safetensors", "category": "C", "number": "C2", "title": "新人物"},
        }
        catalog = SimpleNamespace(task_catalog=lambda: loras)
        studio = SimpleNamespace(service=service, _queue_row=StudioSettings._queue_row,
                                 lora_catalog_for=AsyncMock(return_value=catalog))

        async def request_copy(handler, payload=None, owner="fixture", **args):
            async def receive():
                return {"type": "http.request", "body": json.dumps(payload).encode()}
            scope = {"type": "http", "method": "GET" if payload is None else "POST", "path": "/copy",
                     "headers": [], "query_string": urlencode({**query, **args}).encode()}
            with bind_request_context(PluginRequest(Request(scope, receive), username=owner)):
                return await handler(studio)

        self.assertEqual((await request_copy(StudioSettings.image_task_copy, owner=None)).status_code, 401)
        response = await request_copy(StudioSettings.image_task_copy)
        self.assertEqual(response.status_code, 200, response.body)
        form = json.loads(response.body)
        fields = {field["id"]: field for field in form["fields"]}
        self.assertEqual(fields["44.seed"]["value"], str(trace["seed"]))
        self.assertEqual(fields["33.text"]["label"], "正向提示词")
        self.assertEqual(fields["33.text"]["prompt_role"], "positive")
        self.assertEqual(fields["51.lora_name"]["lora_slot"], fields["51.strength_model"]["lora_slot"])
        self.assertEqual(fields["44.steps"]["group"], "advanced")
        self.assertEqual(fields["165.strength"]["group"], "control")
        self.assertEqual(fields["51.lora_name"]["choice_labels"]["illustrious/new.safetensors"], "C2 · 新人物")
        self.assertNotIn("44.api_key", fields)
        self.assertNotIn("44.latent_image", fields)
        self.assertEqual([image["id"] for image in form["images"]], ["0", "121", "123"])
        response = await request_copy(StudioSettings.image_task_copy_input, node="0")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(json.loads(response.body)["src"].startswith("data:image/png;base64,"))

        payload = {**query, "revision": form["revision"]}
        studio.get_preset = AsyncMock(return_value={"id": "chosen", "name": "新预设"})
        studio.preset_use = StudioSettings.preset_use
        invalid = {**payload, "preset": {"account": "demo:test", "id": "deleted"}}
        self.assertEqual((await request_copy(StudioSettings.image_task_copy, invalid)).status_code, 400)
        self.assertEqual((await request_copy(StudioSettings.image_task_copy, {**payload, "revision": "stale"})).status_code, 400)
        for modifications in ({"44.api_key": "x"}, {"51.lora_name": "outside.safetensors"}, {"44.steps": "101"},
                              {"165.start_percent": 0.9, "165.end_percent": 0.2}):
            response = await request_copy(StudioSettings.image_task_copy, {**payload, "changes": modifications})
            self.assertEqual(response.status_code, 400, response.body)

        output = io.BytesIO()
        Image.new("RGBA", (4, 4), (0, 0, 0, 255)).save(output, "PNG")
        response = await request_copy(StudioSettings.image_task_copy, {
            **payload, "preset": {"account": "demo:test", "id": "chosen"},
            "changes": {"33.text": "new character", "44.steps": "30",
                                  "51.lora_name": "illustrious/new.safetensors", "165.strength": 0.35},
            "images": {"0": {"image": base64.b64encode(png("orange")).decode(),
                             "mask": base64.b64encode(output.getvalue()).decode()}},
        })
        self.assertEqual(response.status_code, 200, response.body)
        queued = json.loads(response.body)["job"]
        job = service.jobs[queued["id"]]
        await job.task
        self.assertEqual(job.state, "completed", job.error)
        self.assertEqual(queued["seed"], str(trace["seed"]))
        self.assertEqual(job.preset["name"], "新预设")
        self.assertEqual(client.prompt["33"]["inputs"]["text"], "new character")
        self.assertEqual(client.prompt["44"]["inputs"]["steps"], 30)
        self.assertEqual(client.prompt["44"]["inputs"]["cfg"], 5.5)
        self.assertEqual(client.prompt["51"]["inputs"]["lora_name"], "illustrious/new.safetensors")
        self.assertEqual(client.prompt["51"]["inputs"]["strength_model"], 0.75)
        self.assertEqual(client.prompt["165"]["inputs"]["strength"], 0.35)
        with Image.open(io.BytesIO(client.upload_calls[-1])) as applied:
            self.assertEqual(applied.getchannel("A").getextrema(), (0, 0))
        recorded = service.image_reviews.details(f"{queued['id']}:1", "unevaluate")
        control = next(row["control"] for row in recorded["generation"]["task_features"] if row["id"] == "controlnet.any")
        self.assertEqual(control["strength"], 0.35)
        self.assertEqual(path.read_bytes(), before)

    def test_replay_preserves_original_stage_seeds_and_linked_seed_inputs(self):
        graph = {
            "first": {"class_type": "KSampler", "inputs": {"seed": 15}},
            "second": {"class_type": "KSampler", "inputs": {"seed": ["109", 0]}},
            "109": {"class_type": "PrimitiveInt", "inputs": {"value": 25}},
            "rg": {"class_type": "Seed (rgthree)", "inputs": {"seed": 35}},
        }
        fields = ComfyService._replay_seed_fields(WAI_WORKFLOW, graph, None)
        self.assertEqual(set(fields), {("first", "seed"), ("109", "value"), ("rg", "seed")})
        self.assertEqual(ComfyService._apply_replay_seed(graph, fields, "original", 15), 15)
        self.assertEqual([graph[node]["inputs"][name] for node, name in fields], [25, 15, 35])
        with self.assertRaisesRegex(WorkflowError, str(2**50)):
            ComfyService._apply_replay_seed(graph, fields, str(2**50 + 1), 15)
        self.assertEqual(ComfyService._apply_replay_seed(graph, fields, "0", 15), 0)
        self.assertEqual([graph[node]["inputs"][name] for node, name in fields], [0, 0, 0])
        self.assertEqual(graph["second"]["inputs"]["seed"], ["109", 0])

        mapped = ComfyService._replay_seed_fields("custom", graph, [["109", "value"]])
        self.assertEqual(mapped, [("109", "value")])
        self.assertEqual(ComfyService._apply_replay_seed(graph, mapped, "918", 0), 918)
        self.assertEqual(graph["109"]["inputs"]["value"], 918)
        self.assertEqual(graph["first"]["inputs"]["seed"], 0)
        with self.assertRaises(WorkflowError):
            ComfyService._apply_replay_seed(graph, [], "random", None)

    def test_feature_snapshot_excludes_disabled_and_unrelated_nodes(self):
        name = ADVANCED_V40_WORKFLOW
        path = Path(__file__).resolve().parents[1] / "workflows" / f"{name}.json"
        profile = json.loads(path.read_bytes())
        workflow = v40_workflow(name, profile["prompt"], profile["astrbot"], options={"18": True, "40": False})
        graph = {**workflow.graph, "unrelated": {"class_type": "PreviewImage", "inputs": {}}}
        snapshots = image_task_features(name, graph, [*workflow.outputs, "unrelated"],
                                        features=workbench_features(workflow), branch_nodes=workflow.task_branch_nodes)
        self.assertIn({"id": "sampling.hires_pre", "title": "Hires PreDetailer"}, snapshots[workflow.outputs[0]])
        self.assertNotIn("sampling.hires_post", {row["id"] for row in snapshots[workflow.outputs[0]]})
        self.assertEqual(snapshots["unrelated"], [])

    def test_ip_adapters_render_independently_and_keep_their_reference_slots(self):
        path = Path(__file__).resolve().parents[1] / "workflows/Advanced_Gemma_V40_AstrBot.json"
        profile = json.loads(path.read_bytes())
        graph, settings = profile["prompt"], profile["astrbot"]
        schemas = {}
        for key in ("118", "175", "159", "160"):
            node = graph[key]
            fields = {name: ["FLOAT", {"min": -2, "max": 2}] if type(value) in (float, int) else [[value]]
                      for name, value in node["inputs"].items() if not isinstance(value, list)}
            schemas[node["class_type"]] = {"input": {"required": fields}}
        self.assertEqual(set(ip_adapter_fields(graph, "style_composition", schemas, task_only=True)),
                         {"118.weight_style", "118.weight_composition", "118.start_at", "118.end_at"})
        self.assertEqual(set(ip_adapter_fields(graph, "advanced", schemas, task_only=True)),
                         {"175.weight", "175.start_at", "175.end_at"})
        image = base64.b64encode(png("blue")).decode()
        style = {"images": {"116": image, "117": image},
                 "fields": {"118.weight_style": 0.6, "118.end_at": 0.9}}
        advanced = {"images": {"173": image}, "fields": {"175.weight": 0.4}}
        for selections, expected in (
            ({"style_composition": style}, {"118"}),
            ({"advanced": advanced}, {"175"}),
            ({"style_composition": style, "advanced": advanced}, {"118", "175"}),
            ({"style_composition": None, "advanced": None}, set()),
        ):
            patched, switches, uploads = prepare_ip_adapters(graph, selections, schemas, 1000)
            wf = v40_workflow(ADVANCED_V40_WORKFLOW, patched, settings, options=switches)
            self.assertEqual(wf.active & {"118", "175"}, expected)
            fields = StudioSettings._fields(wf, schemas, settings, graph)
            advanced_fields = {"175.weight_type", "175.combine_embeds", "118.embeds_scaling",
                               "174.clip_name", "183.ipadapter_file"}
            self.assertEqual(advanced_fields - fields.keys(), set())
            self.assertEqual(set(uploads), ({"116", "117"} if "118" in expected else set())
                             | ({"173"} if "175" in expected else set()))
            titles = {row["id"] for row in workbench_features(wf) if row["kind"] == "ip_adapter"}
            self.assertEqual(titles, {"ip_adapter.style_composition", "ip_adapter.advanced"})
            if "118" in expected:
                self.assertEqual(wf.graph["118"]["inputs"]["weight_style"], 0.6)
            if "175" in expected:
                self.assertEqual(wf.graph["175"]["inputs"]["weight"], 0.4)
        self.assertEqual(graph["118"]["inputs"]["weight_style"], 1)
        with self.assertRaisesRegex(WorkflowError, "风格参考图"):
            prepare_ip_adapters(graph, {"style_composition": {}}, schemas, 1000)
        with self.assertRaisesRegex(WorkflowError, "开始与结束"):
            prepare_ip_adapters(graph, {"advanced": {**advanced, "fields": {"175.start_at": 0.9, "175.end_at": 0.3}}},
                                schemas, 1000)

    def test_anima_lllite_preserves_negative_strength(self):
        graph = {
            "510": {"class_type": "SaveImage", "inputs": {"images": ["50", 0]}},
            "50": {"class_type": "KSampler", "inputs": {"model": ["131", 0]}},
            "131": {"class_type": "AnimaLLLiteApply", "inputs": {
                "model_patch": ["138", 0], "image": ["129", 0],
                "strength": -0.35, "start_percent": 0.25, "end_percent": 0.9,
            }},
            "129": {"class_type": "LoadImage", "inputs": {"image": "input.png"}},
            "138": {"class_type": "ModelPatchLoader", "inputs": {"name": "anima/anima-lllite-depth-1.safetensors"}},
        }
        control = image_task_features(ANIMA_WORKFLOW, graph, ["510"])["510"][0]["control"]
        self.assertEqual(control, {
            "mode": "direct", "type": "depth", "model": "anima/anima-lllite-depth-1.safetensors",
            "strength": -0.35, "start_percent": 0.25, "end_percent": 0.9,
        })

    async def test_ordinary_outputs_and_control_assets_stay_separate(self):
        await self.run_fixture(False)

    async def test_control_preview_failure_keeps_ordinary_results(self):
        await self.run_fixture(True)
