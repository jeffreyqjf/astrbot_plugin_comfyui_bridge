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
            recommendation = {"workflow": "WAN22_T2V_AstrBot", "name": "Motion"}
            legacy = {"name": "Old", "positive": "forest", "recommended_config": recommendation}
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
            self.assertEqual(first["recommended_configs"], [recommendation])
            self.assertNotIn("recommended_config", first)
            recommendations = [recommendation, {"workflow": "SDXL_Turbo_T2I_AstrBot", "name": "Still"}]
            next_row = {"name": "Clip", "positive": "wind", "group": "Video", "recommended_configs": recommendations}
            outfit = {"name": "Summer", "positive": "sailor uniform", "negative": "winter coat"}
            payload = {"account": account, "revision": original["revision"], "presets": [first, next_row],
                       "groups": ["video", "fix"], "variants": [outfit]}
            for values in ({}, [None], [{**recommendation, "workflow": "../outside"}], [recommendation] * 2):
                invalid = {**next_row, "recommended_configs": values}
                self.assertEqual((await call(studio.save_presets, {**payload, "presets": [first, invalid]})).status_code, 400)
            for values in ({}, [outfit, {**outfit, "name": "summer"}], [{"name": "Empty"}]):
                self.assertEqual((await call(studio.save_presets, {**payload, "variants": values})).status_code, 400)
            response = await call(studio.save_presets, payload)
            self.assertEqual(response.status_code, 200, response.body)
            saved = json.loads(response.body)
            self.assertEqual(saved["groups"], ["video", "fix"])
            self.assertEqual(saved["presets"][1]["group"], "video")
            self.assertEqual(saved["presets"][1]["recommended_configs"], recommendations)
            self.assertEqual(saved["variants"], [outfit])
            self.assertEqual((await call(studio.save_presets, payload)).status_code, 409)
            self.assertEqual((await studio.get_preset(account, "#1"))["id"], first["id"])
            await studio.change_preset(account, "#2", positive="waves", overwrite=True)
            edited = json.loads((await call(studio.presets)).body)
            self.assertEqual(edited["groups"], saved["groups"])
            self.assertEqual(edited["variants"], saved["variants"])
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
            self.assertEqual(removed["presets"][1]["recommended_configs"], recommendations)
            response = await call(studio.save_presets, {"account": account, "revision": removed["revision"],
                                  "presets": [{**first, "recommended_configs": []}, removed["presets"][1]]})
            self.assertEqual(response.status_code, 200, response.body)
            self.assertNotIn("recommended_configs", (await studio.get_preset(account, "#1")))
            removed_mains = json.loads((await call(studio.save_presets, {
                "account": account, "revision": json.loads(response.body)["revision"], "presets": [],
            })).body)
            self.assertEqual(removed_mains["variants"], [outfit])
            self.assertEqual(removed_mains["presets"], [])
            standalone = json.loads((await call(studio.preview_preset_import, {
                "account": "qq:other", "variants": [outfit],
            })).body)
            self.assertEqual(standalone["incoming_variants"], [outfit])
            self.assertEqual(standalone["incoming"], [])

    async def test_nested_outfits_are_imported_as_independent_variants(self):
        with tempfile.TemporaryDirectory() as folder:
            studio = StudioSettings.__new__(StudioSettings)
            studio.service = SimpleNamespace(state_lock=asyncio.Lock())
            studio.preset_users_dir = Path(folder).resolve()
            path = studio._preset_path("qq:one")
            path.parent.mkdir()
            spring = {"name": "Outfit", "positive": "cardigan", "negative": ""}
            summer = {**spring, "positive": "sailor uniform"}
            path.write_text(json.dumps([
                {"name": "A", "positive": "A", "variants": [spring]},
                {"name": "B", "positive": "B", "variants": [summer]},
                {"name": "C", "positive": "C", "variants": [spring]},
            ]), encoding="utf-8")
            data = await studio._read_presets("qq:one")
            self.assertEqual(data["variants"], [spring, {**summer, "name": "Outfit · B"}])
            self.assertTrue(all("variants" not in row for row in data["presets"]))
            self.assertEqual(json.loads(path.read_bytes())["variants"], data["variants"])
