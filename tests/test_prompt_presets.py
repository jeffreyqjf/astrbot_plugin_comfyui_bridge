import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

from astrbot.api.web import PluginRequest, bind_request_context
from starlette.requests import Request

from bridge.studio.studio_settings import StudioSettings


class PromptPresetTests(unittest.IsolatedAsyncioTestCase):
    async def test_groups_and_recommendations_keep_legacy_numbers_and_qq_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            studio = StudioSettings.__new__(StudioSettings)
            studio.service = SimpleNamespace(state_lock=asyncio.Lock(), initialize=AsyncMock())
            studio.preset_users_dir = Path(folder).resolve()
            account = "qq:one"
            path = studio._preset_path(account)
            path.parent.mkdir()
            legacy = {"name": "Old", "positive": "forest"}
            path.write_text(json.dumps([legacy]), encoding="utf-8")

            async def call(handler, data=None, owner=account):
                async def receive():
                    return {"type": "http.request", "body": json.dumps(data).encode()}
                incoming = Request({"type": "http", "method": "POST" if data is not None else "GET",
                                    "path": "/presets", "headers": [],
                                    "query_string": urlencode({"account": owner}).encode()}, receive)
                with bind_request_context(PluginRequest(incoming, username="tester")):
                    return await handler()

            original = json.loads((await call(studio.presets)).body)
            self.assertEqual(original["groups"], [])
            first = original["presets"][0]
            self.assertEqual(first["positive"], legacy["positive"])
            recommendation = {"workflow": "WAN22_T2V_AstrBot", "name": "Motion"}
            next_row = {"name": "Clip", "positive": "wind", "group": "Video", "recommended_config": recommendation}
            payload = {"account": account, "revision": original["revision"], "presets": [first, next_row],
                       "groups": ["video", "fix"]}
            invalid = {**next_row, "recommended_config": {**recommendation, "workflow": "../outside"}}
            self.assertEqual((await call(studio.save_presets, {**payload, "presets": [first, invalid]})).status_code, 400)
            response = await call(studio.save_presets, payload)
            self.assertEqual(response.status_code, 200, response.body)
            saved = json.loads(response.body)
            self.assertEqual(saved["groups"], ["video", "fix"])
            self.assertEqual(saved["presets"][1]["group"], "video")
            self.assertEqual((await call(studio.save_presets, payload)).status_code, 409)
            self.assertEqual((await studio.get_preset(account, "#1"))["id"], first["id"])
            await studio.change_preset(account, "#2", positive="waves", overwrite=True)
            edited = json.loads((await call(studio.presets)).body)
            self.assertEqual(edited["groups"], saved["groups"])
            self.assertEqual(edited["presets"][1], {**saved["presets"][1], "positive": "waves"})

            preview = json.loads((await call(studio.preview_preset_import, {
                "account": "qq:other", "groups": edited["groups"], "presets": edited["presets"],
            })).body)
            self.assertEqual(preview["positions"], [None, None])
            self.assertEqual(preview["incoming_groups"], edited["groups"])
            self.assertEqual(preview["incoming"], edited["presets"])
            self.assertEqual(json.loads((await call(studio.presets, owner="qq:other")).body)["groups"], [])

            removed_group = {**edited["presets"][1], "group": None}
            response = await call(studio.save_presets, {"account": account, "revision": edited["revision"],
                                  "presets": [first, removed_group], "groups": ["fix"]})
            removed = json.loads(response.body)
            self.assertEqual(removed["groups"], ["fix"])
            self.assertNotIn("group", removed["presets"][1])
            self.assertEqual(removed["presets"][1]["recommended_config"], recommendation)
