import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bridge.client import ComfyClient
from bridge.workflows.anima_settings import AnimaSettings


class NodeSchemaTests(unittest.IsolatedAsyncioTestCase):
    async def test_anima_submission_uses_recent_schema_and_refetches_after_expiry(self):
        request = AsyncMock(side_effect=[{"Example": {}}, {"Example2": {}}, {"Example3": {}}])
        settings = AnimaSettings(SimpleNamespace(
            config={}, data_dir=Path("."), workflow_dir=Path("."), client=SimpleNamespace(request=request),
        ))
        with patch("bridge.workflows.anima_settings.monotonic", return_value=0) as clock:
            one, two = await asyncio.gather(settings._all_schemas(cached=True), settings._all_schemas(cached=True))
            self.assertEqual(one, two)
            request.assert_awaited_once_with("GET", "/object_info")
            clock.return_value = 61
            self.assertEqual(await settings._all_schemas(cached=True), {"Example2": {}})
            self.assertEqual(await settings._all_schemas(), {"Example3": {}})
            self.assertEqual(await settings._all_schemas(cached=True), {"Example3": {}})
        self.assertEqual(request.await_count, 3)

    async def test_shared_fetch_survives_cancellation_and_cache_is_isolated(self):
        client = ComfyClient("http://127.0.0.1:8188")
        self.addAsyncCleanup(client.close)
        started, finish = asyncio.Event(), asyncio.Event()

        async def fetch(_method, _path):
            started.set()
            await finish.wait()
            return {"Example": {"input": {}}}

        with patch.object(client, "request", new=AsyncMock(side_effect=fetch)) as request:
            first = asyncio.create_task(client.node_schemas(["Example"], cached=True))
            await started.wait()
            second = asyncio.create_task(client.node_schemas(["Example"]))
            await asyncio.sleep(0)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first

            finish.set()
            result = await second
            request.assert_awaited_once_with("GET", "/object_info/Example")
            result["Example"]["input"]["changed"] = True
            self.assertEqual(await client.node_schemas(["Example"], cached=True),
                             {"Example": {"input": {}}})

            await client.node_schemas(["Example"])
            self.assertEqual(request.await_count, 2)
