import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from astrbot.api.web import PluginRequest, bind_request_context
from PIL import Image
from starlette.requests import Request

from bridge.client import ComfyClient, ComfyConnectionError, ComfyError
from bridge.image_archive import ImageArchive
from bridge.service import ComfyService
from bridge.studio.studio_settings import StudioSettings
from bridge.workflows.detailer import prepare_detailer_models
from bridge.workflows.minimax_h3 import h3_final_defaults, h3_final_inputs, h3_with_reference
from bridge.workflows.workflow import H3_SEED_FINAL, Workflow, WorkflowError

ROOT = Path(__file__).resolve().parents[1]


class FinalInputsTests(unittest.TestCase):
    def test_final_inputs_keep_both_seeds_and_do_not_change_saved_graph(self):
        workflow = Workflow(H3_SEED_FINAL, json.loads((ROOT / "workflows" / f"{H3_SEED_FINAL}.json").read_bytes()))
        original = deepcopy(workflow.graph)
        values = {**h3_final_defaults(workflow), "base_seed": "9007199254740999", "second_seed": "9007199254740997",
                  "width": 960, "height": 1632, "steps": 3, "denoise": 0.4}
        candidate = h3_final_inputs(workflow, values)
        graph, seed = h3_with_reference(candidate).prepare("final prompt", image_filename="chosen.png")
        self.assertEqual(seed, 9007199254740999)
        self.assertEqual(graph["16"]["inputs"]["value"], seed)
        self.assertEqual(graph["63"]["inputs"]["noise_seed"], 9007199254740997)
        self.assertEqual(graph["61"]["inputs"]["width"], 960)
        self.assertEqual(graph["62"]["inputs"]["denoise"], 0.4)
        self.assertEqual(graph["astrbot_h3_reference"]["inputs"]["image"], "chosen.png")
        self.assertEqual(workflow.graph, original)
        for key, invalid in (("base_seed", "-1"), ("base_seed", str(2**63)), ("width", 999), ("denoise", False), ("steps", 0)):
            with self.assertRaises(WorkflowError):
                h3_final_inputs(workflow, {**values, key: invalid})

    def test_detailer_relocated_model_must_match_uniquely(self):
        graph = {"18": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "SDXL\\canny.safetensors"}}}
        def schema(choices):
            return {"ControlNetLoader": {"input": {"required": {"control_net_name": [choices]}}}}
        prepare_detailer_models(graph, schema(["canny.safetensors"]))
        self.assertEqual(graph["18"]["inputs"]["control_net_name"], "canny.safetensors")
        for choices in (["a/canny.safetensors", "b/canny.safetensors"], ["different.safetensors"]):
            graph["18"]["inputs"]["control_net_name"] = "SDXL\\canny.safetensors"
            with self.assertRaises(WorkflowError):
                prepare_detailer_models(graph, schema(choices))


class OutputContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_save_image_reuses_original_and_resolves_after_moves(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            service = ComfyService({"anima_workspace": directory}, root / "data", ROOT / "workflows")
            self.addAsyncCleanup(service.close)
            await service.initialize()
            workflow = service.workflows["SDXL_Turbo_T2I_AstrBot"]
            output = workflow.outputs[0]
            images = workflow.graph[output]["inputs"]["images"]
            workflow = Workflow(workflow.name, {**workflow.graph,
                "extra": {"class_type": "Image Saver", "inputs": {"images": images}},
                "preview": {"class_type": "PreviewImage", "inputs": {"images": images}},
            })

            history = {}

            async def submit(graph, **kwargs):
                self.assertEqual(kwargs["outputs"], [output])
                self.assertNotIn("extra", graph)
                self.assertNotIn("preview", graph)
                prefix = graph[output]["inputs"]["filename_prefix"]
                path = root / "output" / f"{prefix}_00001_.png"
                path.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (16, 12), "green").save(path)
                ref = {"filename": path.name, "subfolder": path.parent.relative_to(root / "output").as_posix(), "type": "output"}
                history["outputs"] = {output: {"images": [ref]}}
                return "fixture"

            with (
                patch.object(service.client, "submit", new=AsyncMock(side_effect=submit)),
                patch.object(service.client, "wait", new=AsyncMock(return_value=history)),
                patch.object(service.client, "download_outputs", new_callable=AsyncMock) as download,
                patch.object(service.client, "download_image", new_callable=AsyncMock) as fallback,
            ):
                job = await service.start("owner", "test", workflow)
                await job.task
                self.assertEqual(job.state, "completed", job.error)
                self.assertFalse(job.error)
                download.assert_not_awaited()
                fallback.assert_not_awaited()
                pending = service.delivery_path(job, 0)
                self.assertEqual(job.paths, [pending])
                self.assertIn("unevaluate", pending.parts)
                self.assertEqual(list((root / "output").rglob("*.png")), [pending])
                self.assertEqual(list(service.output_dir.rglob("*.png")), [])
                service.image_reviews.rate(f"{job.id}:1", "favourite")
                favourite = service.delivery_path(job, 0)
                self.assertIn("favourite", favourite.parts)
                service.image_reviews.rate(f"{job.id}:1", "hd", source="favourite")
                self.assertIn("hd", service.delivery_path(job, 0).parts)
                backup = service.output_dir / "backup.png"
                backup.write_bytes(service.delivery_path(job, 0).read_bytes())
                fallback.return_value = backup
                with patch.object(service.image_reviews, "remember", side_effect=OSError("archive unavailable")):
                    unarchived = await service.start("owner", "test", workflow)
                    await unarchived.task
                self.assertEqual(unarchived.state, "completed", unarchived.error)
                self.assertEqual(service.delivery_path(unarchived, 0), backup)
                fallback.assert_awaited_once()

    async def test_background_wait_retries_connection_timeouts(self):
        client = ComfyClient("http://localhost:18188")
        record = {"status": {"completed": True}}
        responses = [ComfyConnectionError("request timeout")] * 4 + [{"job": record}]
        with patch.object(client, "request", new=AsyncMock(side_effect=responses)):
            self.assertEqual(await client.wait("job", poll_interval=0), record)

    async def test_background_wait_checks_history_again_after_task_leaves_queue(self):
        client = ComfyClient("http://localhost:18188")
        record = {"status": {"completed": True}}
        empty_queue = {"queue_pending": [], "queue_running": []}
        for last in ({"job": record}, {}):
            with self.subTest(last=last), patch(
                "bridge.client.monotonic", side_effect=[0, 11, 11],
            ), patch.object(client, "request", new=AsyncMock(side_effect=[{}, empty_queue, last])) as request:
                if last:
                    self.assertEqual(await client.wait("job", poll_interval=0), record)
                else:
                    with self.assertRaisesRegex(ComfyError, "队列和历史中已找不到"):
                        await client.wait("job", poll_interval=0)
                self.assertEqual([call.args[1] for call in request.await_args_list], ["/history/job", "/queue", "/history/job"])

    async def test_video_submission_suppresses_metadata_images_and_intermediates(self):
        client = ComfyClient("http://localhost:18188")
        graph = {"7": {"class_type": "VHS_VideoCombine", "inputs": {}}}
        try:
            with patch.object(client, "request", new=AsyncMock(return_value={"prompt_id": "fixture"})) as request:
                await client.submit(graph, outputs=["7"], metadata={"id": "example"})
            info = request.call_args.kwargs["payload"]["extra_data"]["extra_pnginfo"]
            self.assertEqual(info["astrbot"], {"id": "example"})
            self.assertEqual(info["workflow"]["extra"], {"VHS_MetadataImage": False, "VHS_KeepIntermediate": False})
        finally:
            await client.close()

    async def test_queue_rating_uses_checkbox_instead_of_legacy_tag_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = ComfyService({"anima_workspace": directory}, root / "data", ROOT / "workflows")
            try:
                await service.initialize()
                service.archive = ImageArchive({"default_folder": "NSFW", "rules": [
                    {"tag": "NSFW", "folder": "NSFW"}, {"tag": "scene", "folder": "landscapes"},
                ]})
                workflow = service.workflows["SDXL_Turbo_T2I_AstrBot"]
                studio = StudioSettings(service, SimpleNamespace(workspace=root))

                async def create(workflow, selected):
                    async def receive():
                        body = json.dumps({"workflow": workflow, "positive": "street [NSFW] [scene]",
                                           "count": 2, "image_nsfw": selected}).encode()
                        return {"type": "http.request", "body": body}

                    incoming = Request({"type": "http", "method": "POST", "path": "/studio/queue",
                                        "headers": [], "query_string": b""}, receive)
                    with bind_request_context(PluginRequest(incoming, username="test")):
                        return await studio.add_jobs()

                with patch.object(service, "_run", new=AsyncMock()) as run:
                    for selected, target in ((False, "SFW/landscapes"), (True, "NSFW")):
                        response = await create(workflow.name, selected)
                        self.assertEqual(response.status_code, 200, response.body)
                        for row in json.loads(response.body)["jobs"]:
                            job = service.jobs[row["id"]]
                            await job.task
                            prefix = f"animes/unevaluate/{target}/sdxl_turbo_t2i__{job.id}"
                            self.assertEqual(job.configuration["graph"]["27"]["inputs"]["filename_prefix"], prefix)
                            for node, field in job.configuration["positive"]:
                                self.assertEqual(job.configuration["graph"][node]["inputs"][field], "street [NSFW]")
                    with self.assertRaises(WorkflowError):
                        await service.start("qq", "street", workflow, image_nsfw=True, allow_nsfw=False)
                    self.assertEqual((await create(workflow.name, "true")).status_code, 400)
                    self.assertEqual((await create("WAN22_T2V_AstrBot", True)).status_code, 400)
                    self.assertEqual(run.await_count, 4)
            finally:
                await service.close()

    async def test_partial_validation_error_is_not_accepted_as_a_completed_task(self):
        client = ComfyClient("http://localhost:18188")
        errors = {"18": {"errors": [{"message": "missing model", "details": "canny.safetensors"}]}}
        with patch.object(client, "request", new=AsyncMock(return_value={"prompt_id": "fixture", "node_errors": errors})) as request, patch.object(
            client, "delete_queued", new=AsyncMock()
        ) as delete:
            with self.assertRaisesRegex(ComfyError, "18.*missing model"):
                await client.submit({}, outputs=["32"])
            self.assertEqual(request.call_args.kwargs["payload"]["partial_execution_targets"], ["32"])
            delete.assert_awaited_once_with("fixture")
        await client.close()

    async def test_both_detailers_final_images_reach_pending_review(self):
        for name, output in (("Detailer_V40_AstrBot", "32"), ("Anima_Detailer_AstrBot", "15")):
            with self.subTest(workflow=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                service = ComfyService({"comfyui_url": "http://localhost:18188", "anima_workspace": directory}, root / "data", ROOT / "workflows")
                try:
                    await service.initialize()
                    workflow = service.workflows[name]
                    schemas = {}
                    for kind, field in (("ControlNetLoader", "control_net_name"), ("ModelPatchLoader", "name")):
                        choices = [node["inputs"][field].replace("\\", "/").rsplit("/", 1)[-1]
                                   for node in workflow.graph.values() if node["class_type"] == kind]
                        schemas[kind] = {"input": {"required": {field: [choices]}}}
                    cache = root / "result.png"
                    Image.new("RGB", (16, 12), "green").save(cache)
                    original = cache.read_bytes()
                    input_path = root / "input.png"
                    Image.new("RGB", (8, 6), "red").save(input_path)
                    input_image = input_path.read_bytes()
                    history = {"outputs": {output: {"images": [{"filename": "result.png", "type": "output"}]}}}
                    with patch.object(service.client, "node_schemas", new=AsyncMock(return_value=schemas)), patch.object(
                        service.client, "upload_image", new=AsyncMock(return_value="reference.png")
                    ), patch.object(service.client, "submit", new=AsyncMock(return_value="fixture")) as submit, patch.object(
                        service.client, "wait", new=AsyncMock(return_value=history)
                    ), patch.object(service.client, "download_outputs", new=AsyncMock(return_value=([cache], 1))):
                        job = await service.start("owner", "refined", workflow, image_data=input_image)
                        await job.task
                    self.assertEqual(job.state, "completed", job.error)
                    self.assertIn(output, submit.call_args.kwargs["outputs"])
                    items = service.image_reviews.pending(10)["jobs"]
                    self.assertEqual(items[0]["images"][0]["id"], f"{job.id}:1")
                    saved = service.image_reviews.read(f"{job.id}:1", True, 1024 * 1024)[1]
                    self.assertEqual(saved, cache.read_bytes())
                    with Image.open(io.BytesIO(original)) as base, Image.open(io.BytesIO(saved)) as result:
                        self.assertEqual(result.tobytes(), base.tobytes())
                        self.assertIn("Steps: ", result.info["parameters"])
                        self.assertIn("astrbot_generation", result.info)
                    self.assertEqual(service.image_reviews.refinement_input(f"{job.id}:1", True, 1024 * 1024)[1], input_image)
                    self.assertIn("refinement", items[0]["images"][0]["generation"])
                    with patch.object(service.client, "node_schemas", new=AsyncMock(return_value=schemas)), patch.object(
                        service.client, "upload_image", new=AsyncMock(return_value="reference.png")
                    ), patch.object(service.client, "submit", new=AsyncMock(return_value="fixture")), patch.object(
                        service.client, "wait", new=AsyncMock(return_value=history)
                    ), patch.object(service.client, "download_outputs", new=AsyncMock(return_value=([cache], 1))), patch.object(
                        service.image_reviews, "remember", side_effect=OSError("disk full")
                    ):
                        failed_archive = await service.start("owner", "refined", workflow, image_data=original)
                        await failed_archive.task
                        self.assertEqual(failed_archive.state, "completed")
                        self.assertIn("待评价", failed_archive.error)
                        self.assertEqual(failed_archive.paths, [cache])
                finally:
                    await service.close()
