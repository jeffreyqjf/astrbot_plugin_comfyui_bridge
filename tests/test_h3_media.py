import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp.test_utils import TestServer
from astrbot.api.web import PluginRequest, bind_request_context
from starlette.requests import Request

from bridge.client import ComfyClient
from bridge.studio.h3_media import H3Media, media_view
from bridge.studio.h3_toolbox import CLIPS, LVM, ToolboxStudio
from bridge.workflows.minimax_h3 import h3_with_media
from bridge.workflows.workflow import H3_SEED_FULL, WorkflowError
from bridge.workflows.workflow_store import workflow_from_profile


class ToolboxClipDeletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_toolbox_writes_use_the_configured_comfyui_origin(self):
        with TemporaryDirectory() as folder:
            files = {key: Path(folder) / key for key in ("one", "two", "locked")}
            for file in files.values():
                file.touch()
            upstream_calls = []

            async def delete(incoming):
                origin = incoming.headers.get("Origin", "")
                if urlsplit(origin).netloc != incoming.host:
                    return web.json_response({"error": "Only same-origin requests are allowed"}, status=403)
                data = await incoming.json()
                upstream_calls.append((incoming.path, origin, data))
                if incoming.path == CLIPS + "delete":
                    files[data["clip_id"]].unlink()
                    return web.json_response({"deleted": data["clip_id"]})
                ids = [key for key in data["clip_ids"] if key != "locked"]
                for key in ids:
                    files[key].unlink()
                return web.json_response({"deleted": ids, "locked": ["locked"], "missing": []})

            async def modify(incoming):
                if urlsplit(incoming.headers.get("Origin", "")).netloc != incoming.host:
                    return web.json_response({"error": "Only same-origin requests are allowed"}, status=403)
                return web.json_response({"ok": True})

            app = web.Application()
            app.router.add_post(CLIPS + "delete", delete)
            app.router.add_post(CLIPS + "delete_many", delete)
            routes = (
                CLIPS + "lock", CLIPS + "project/rename", LVM + "project",
                LVM + "ref_presets", LVM + "uploads/reorder",
                "/astrbot_h3_shared/prompts/ph3", "/astrbot_h3_shared/prompts/h3-dual",
            )
            for path in routes:
                app.router.add_post(path, modify)
            app.router.add_post(LVM + "uploads/import", modify)
            async with TestServer(app) as server:
                client = ComfyClient(str(server.make_url("/")))
                self.addAsyncCleanup(client.close)
                gateway = ToolboxStudio(SimpleNamespace(service=SimpleNamespace(client=client)))

                async def call(route, body, *, username="tester", origin="http://workbench.test",
                               site="same-origin", content_type="application/json"):
                    path = route if route.startswith("/") else CLIPS + route
                    payload = json.dumps({"method": "POST", "path": path, "body": body}).encode()

                    async def receive():
                        return {"type": "http.request", "body": payload}

                    headers = [(b"host", b"workbench.test"), (b"origin", origin.encode()),
                               (b"sec-fetch-site", site.encode()), (b"content-type", content_type.encode())]
                    incoming = Request({"type": "http", "method": "POST", "path": "/studio/h3/toolbox/rpc",
                                        "headers": headers, "query_string": b""}, receive)
                    with bind_request_context(PluginRequest(incoming, username=username)):
                        return await gateway.rpc()

                single = {"project": "test", "clip_id": "one"}
                for options, status in (
                    ({"username": None}, 401),
                    ({"origin": "http://another.test"}, 403),
                    ({"site": "cross-site"}, 403),
                    ({"content_type": "text/plain"}, 415),
                ):
                    self.assertEqual((await call("delete", single, **options)).status_code, status)
                self.assertEqual(upstream_calls, [])
                self.assertTrue(files["one"].exists())

                result = await call("delete", single)
                self.assertEqual(result.status_code, 200, result.body)
                self.assertEqual(json.loads(result.body), {"deleted": "one"})
                self.assertFalse(files["one"].exists())

                batch = {"project": "test", "clip_ids": ["two", "locked"]}
                result = await call("delete_many", batch)
                self.assertEqual(result.status_code, 200, result.body)
                self.assertEqual(json.loads(result.body), {"deleted": ["two"], "locked": ["locked"], "missing": []})
                self.assertFalse(files["two"].exists())
                self.assertTrue(files["locked"].exists())
                origin = str(server.make_url("/").origin())
                self.assertEqual(upstream_calls, [(CLIPS + "delete", origin, single),
                                                  (CLIPS + "delete_many", origin, batch)])
                for path in routes:
                    with self.subTest(path=path):
                        response = await call(path, {"entries": []})
                        self.assertEqual(response.status_code, 200, response.body)
                        self.assertEqual((await call(path, {}, site="cross-site")).status_code, 403)

                async def receive_upload():
                    return {"type": "http.request", "body": (
                        b'--fixture\r\nContent-Disposition: form-data; name="file"; filename="fixture.mp4"\r\n'
                        b'Content-Type: video/mp4\r\n\r\ndata\r\n--fixture--\r\n'
                    )}

                incoming = Request({
                    "type": "http", "method": "POST", "path": "/studio/h3/toolbox/upload",
                    "headers": [(b"host", b"workbench.test"), (b"origin", b"http://workbench.test"),
                                (b"content-type", b"multipart/form-data; boundary=fixture")],
                    "query_string": b"pool=1&project=test",
                }, receive_upload)
                try:
                    with bind_request_context(PluginRequest(incoming, username="tester")):
                        result = await gateway.upload()
                finally:
                    await incoming.close()
                self.assertEqual(result.status_code, 200, result.body)


class H3MediaTests(unittest.TestCase):
    def test_media_paths_are_contained(self):
        self.assertEqual(media_view("folder/参考图.png [input]"), {
            "filename": "参考图.png", "subfolder": "folder", "type": "input",
        })
        self.assertEqual(media_view("masks/preview.webp [temp]")["type"], "temp")
        for value in ("../secrets.png", "/root.png", "C:\\secret.png", "folder//image.png",
                      "folder/file.txt", "image.png [anything]", "", None):
            with self.subTest(value=value), self.assertRaises(WorkflowError):
                media_view(value)

    def test_gateway_limits_routes_and_mask_prompts(self):
        gateway = H3Media(SimpleNamespace())
        gateway.check_route("GET", "/minimax_h3/capabilities", None)
        gateway.check_route("POST", "/minimax_h3/presets/save", {"name": "test", "items": []})
        for method, path, body in (
            ("POST", "/interrupt", {}),
            ("GET", "/history/someone-else", None),
            ("GET", "http://other-host/view", None),
            ("POST", "/prompt", {"prompt": {"1": {"class_type": "SaveImage"}}}),
        ):
            with self.subTest(path=path), self.assertRaises(WorkflowError):
                gateway.check_route(method, path, body)
        gateway.mask_jobs.add("own-mask")
        gateway.check_route("GET", "/history/own-mask", None)
        gateway.check_route("POST", "/prompt", {"prompt": {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sam.safetensors"}},
            "2": {"class_type": "MiniMaxH3FantasticObjectMask", "inputs": {
                "model": ["1", 0], "clip": ["1", 1], "video": "clip.mp4 [input]",
            }},
        }})

    def test_task_media_keeps_every_edit_and_saved_workflow(self):
        profile = json.loads((Path(__file__).resolve().parents[1] / "workflows" / f"{H3_SEED_FULL}.json").read_bytes())
        original = workflow_from_profile(H3_SEED_FULL, profile)
        old = original.graph["416"]["inputs"]["media_state"]
        items = [
            {"kind": "picture", "file": "one.png [input]", "crop": {"x": 0.1, "y": 0, "w": 0.7, "h": 1},
             "rotate": 90, "mirror": True, "resize": 1280, "name": "character"},
            {"kind": "picture", "file": "two.png [input]", "enabled": False},
            {"kind": "video", "file": "clip.mp4 [input]", "audio_mode": "standalone", "has_audio": True,
             "trim": {"start": 2, "end": 5}, "mask": "minimax_h3/mask.npz [input]", "mask_grow": 16},
            {"kind": "audio", "file": "voice.wav [input]", "trim": {"start": 1, "end": 4}},
        ]
        selected = h3_with_media(original, items)
        graph, seed = selected.prepare("A fox", seed=1000)
        self.assertEqual(json.loads(graph["416"]["inputs"]["media_state"]), items)
        self.assertEqual(original.graph["416"]["inputs"]["media_state"], old)
        self.assertEqual(seed, 1000)
        self.assertEqual(graph["5"]["inputs"]["ref_images.ref_image_0"], ["417", 0])
        self.assertEqual(selected.outputs, original.outputs)
        self.assertEqual(json.loads(h3_with_media(original, []).graph["416"]["inputs"]["media_state"]), [])
        for invalid in (None, {}, [None], [{"kind": "file", "file": "one.png"}]):
            with self.assertRaises(WorkflowError):
                h3_with_media(original, invalid)
