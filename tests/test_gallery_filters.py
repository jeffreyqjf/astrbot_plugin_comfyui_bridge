import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot.api.web import PluginRequest, bind_request_context
from starlette.requests import Request

from bridge.studio.studio_settings import StudioSettings


class GalleryFilterLabelsTests(unittest.IsolatedAsyncioTestCase):
    async def test_preset_facets_expose_only_recorded_names(self):
        studio = StudioSettings.__new__(StudioSettings)
        presets = {"name:人物预设": "人物预设", "name:普通预设": "普通预设"}
        studio.service = SimpleNamespace(initialize=AsyncMock(), image_reviews=SimpleNamespace(
            filter_options=lambda state, rating, **kwargs: {"preset": dict(presets), "workflow": {}, "lora": {}},
        ))
        studio.preset_rows = AsyncMock()
        for state in ("favourite", "pass", "hd", "unevaluate"):
            incoming = Request({"type":"http", "method":"GET", "path":"/images", "headers":[],
                                "query_string":f"state={state}&facets=1".encode()})
            with bind_request_context(PluginRequest(incoming, username="test")):
                response = await studio.images()
            self.assertEqual(response.status_code, 200, response.body)
            rows = json.loads(response.body)["facets"]["preset"]
            labels = {row["id"]: row["label"] for row in rows}
            self.assertEqual({key: val for key, val in labels.items() if key}, presets)
        studio.preset_rows.assert_not_awaited()
