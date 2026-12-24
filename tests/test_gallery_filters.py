import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from astrbot.api.web import PluginRequest, bind_request_context
from starlette.requests import Request

from bridge.studio.studio_settings import StudioSettings


class GalleryFilterLabelsTests(unittest.IsolatedAsyncioTestCase):
    async def test_annotation_endpoint_resolves_linked_preset_and_requires_login(self):
        studio = StudioSettings.__new__(StudioSettings)
        save = Mock(return_value={"manual_revision": "new"})
        studio.service = SimpleNamespace(image_reviews=SimpleNamespace(edit_details=save))
        studio.get_preset = AsyncMock(return_value={"name": "Summer", "id": "abcd"})

        async def call(user):
            async def receive():
                return {"type": "http.request", "body": json.dumps({
                    "id": "test", "state": "pass", "revision": "old",
                    "manual": {"preset": {"id": "abcd", "account": "123", "name": "ignored"}},
                }).encode()}
            req = Request({"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}, receive)
            with bind_request_context(PluginRequest(req, username=user)):
                return await studio.edit_image_details()

        self.assertEqual((await call(None)).status_code, 401)
        save.assert_not_called()
        self.assertEqual((await call("tester")).status_code, 200)
        save.assert_called_once_with("test", "pass", "old", {"preset": {"id": "abcd", "account": "123", "name": "Summer"}})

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
