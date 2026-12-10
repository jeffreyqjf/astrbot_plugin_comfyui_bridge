import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from astrbot.api.web import PluginRequest, bind_request_context
from starlette.requests import Request

from bridge.studio.studio_settings import StudioSettings


class TaskMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_account_isolation_persistence_validation_and_merge(self):
        with tempfile.TemporaryDirectory() as folder:
            studio = StudioSettings.__new__(StudioSettings)
            studio.service = SimpleNamespace(data_dir=Path(folder), state_lock=asyncio.Lock())
            async def call(value=None, owner="user"):
                async def receive():
                    return {"type": "http.request", "body": json.dumps(value).encode()}
                incoming = Request({"type": "http", "method": "POST" if value is not None else "GET", "path": "/memory", "headers": [], "query_string": b""}, receive)
                with bind_request_context(PluginRequest(incoming, username=owner)):
                    return await studio.task_memory()
            self.assertEqual((await call(owner=None)).status_code, 401)
            data = {"key": "workflow:test", "value": {"config": "portrait", "lora:style": 0.8, "feature:hires": True, "field:queue-positive": "landscape"}}
            self.assertEqual((await call(data)).status_code, 200)
            self.assertEqual((await call({"key": "global", "value": {"workflow": "test", "mode": "simple"}})).status_code, 200)
            current = json.loads((await call()).body)
            saved = current["memory"]
            self.assertEqual(saved[data["key"]], data["value"])
            self.assertIn("global", saved)
            other = json.loads((await call(owner="other")).body)
            self.assertEqual(other["memory"], {})
            self.assertNotEqual(current["scope"], other["scope"])
            studio.service.state_lock = asyncio.Lock()
            self.assertEqual(json.loads((await call()).body)["memory"], saved)
            for invalid in ({"key": "../escape", "value": {}}, {"key": "global", "value": {"image": "encoded"}},
                            {"key": "global", "value": {"workflow": []}}, {"key": "global", "value": {"field:text": "x" * 8001}}):
                self.assertEqual((await call(invalid)).status_code, 400)

            for fields in ({"featureOverrides": {}}, {"lora-preset:style": "轮廓"},
                           {"lora-version:trained/moss/portrait": "portrait/portrait_000003000.safetensors"},
                           {"featureOverrides": {"role_ref_kv": True, "sampling.hires_pre": False}}):
                data["value"].update(fields)
                reply = await call(data)
                self.assertEqual(reply.status_code, 200, reply.body)
                self.assertEqual(json.loads((await call()).body)["memory"][data["key"]], data["value"])

            data = {"key": "workflow:MiniMax_H3_Dual_Continuation_AstrBot", "value": {
                "field:queue-positive": "场" * 32000,
                "field:queue-negative": "雾" * 8000,
                "field:queue-command-text": "景" * 16000,
            }}
            reply = await call(data)
            self.assertEqual(reply.status_code, 200, reply.body)
            restored = await call()
            self.assertEqual(restored.headers["Cache-Control"], "no-store")
            self.assertEqual(json.loads(restored.body)["memory"][data["key"]], data["value"])
            self.assertEqual((await call({"key": "workflow:test", "value": {"field:queue-positive": "x" * 8001}})).status_code, 400)
            for invalid in ({"featureOverrides": {"role_ref_kv": 1}}, {"featureOverrides": []},
                            {"lora-preset:style": True}, {"lora-version:trained/moss/portrait": 3000},
                            {"field:queue-command-text": "x" * 16001},
                            {"field:queue-positive": "x" * 32001}):
                self.assertEqual((await call({"key": data["key"], "value": invalid})).status_code, 400)
            self.assertEqual(json.loads((await call()).body)["memory"][data["key"]], data["value"])

    async def test_hosted_image_draft_restores_last_save_per_account_workflow_and_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            studio = StudioSettings.__new__(StudioSettings)
            studio.task_draft_lock = asyncio.Lock()
            studio.service = SimpleNamespace(
                data_dir=Path(folder), client=SimpleNamespace(max_image_bytes=32),
                workflows={"anima": None, "wai": None},
            )

            async def call(key="simple:anima", draft=None, owner="user", method="GET"):
                async def receive():
                    payload = json.dumps({"key": key, "draft": draft}).encode()
                    return {"type": "http.request", "body": payload}

                incoming = Request({
                    "type": "http", "method": method, "path": "/draft",
                    "headers": [], "query_string": f"key={key}".encode(),
                }, receive)
                with bind_request_context(PluginRequest(incoming, username=owner)):
                    return await studio.task_draft()

            picture = {"$taskDraftBlob": "AQID", "type": "image/png", "name": "参考图.png", "lastModified": 3}
            draft = {"reference": {"files": [{"file": picture}], "mask": None}}
            self.assertEqual((await call(owner=None)).status_code, 401)
            self.assertEqual((await call(draft=draft, owner=None, method="POST")).status_code, 401)
            self.assertEqual(json.loads((await call()).body), {"draft": None})
            self.assertEqual((await call(draft=draft, method="POST")).status_code, 200)
            restored = await call()
            self.assertEqual(json.loads(restored.body)["draft"], draft)
            self.assertEqual(restored.headers["Cache-Control"], "no-store")
            for reply in (await call(owner="other"), await call("simple:wai"), await call("command:anima")):
                self.assertIsNone(json.loads(reply.body)["draft"])
            for key in ("../anima", "simple:../anima", "simple:unknown", "invalid:anima"):
                self.assertEqual((await call(key, draft=draft, method="POST")).status_code, 400)
            for value in (None, [draft], {"data": "x" * (140 * 1024)}):
                self.assertEqual((await call(draft=value, method="POST")).status_code, 400)
            self.assertEqual(json.loads((await call()).body)["draft"], draft)
            cleared = {"reference": {"files": [], "mask": None}}
            self.assertEqual((await call(draft=cleared, method="POST")).status_code, 200)
            self.assertEqual(json.loads((await call()).body)["draft"], cleared)
            self.assertEqual(len(list((Path(folder) / "task_drafts").glob("*/*.json"))), 1)
