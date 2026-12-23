import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from bridge.client import ComfyClient, ComfyConnectionError
from bridge.workflows.anima_settings import AnimaSettings


class NodeSchemaTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_prompt_submission_warns_about_possible_queue_entry(self):
        client = ComfyClient("http://127.0.0.1:8188")
        client.session = Mock(closed=False)
        client.session.request.side_effect = asyncio.TimeoutError
        for method, path in [("GET", "/object_info/KSampler"), ("POST", "/queue"), ("POST", "/prompt")]:
            with self.assertRaises(ComfyConnectionError) as error:
                await client.request(method, path)
            self.assertEqual("可能已入队" in str(error.exception), path == "/prompt")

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


class VideoBatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_waits_for_latest_owned_vhs_batch_even_when_already_in_history(self):
        client = ComfyClient("http://127.0.0.1:8188")

        def row(prompt, owner, batch):
            graph = {"128": {"class_type": "VHS_BatchManager", "inputs": {"requeue": batch}}}
            return [0, prompt, graph, {"extra_pnginfo": {"astrbot": {"id": owner}}}, ["134"]]

        unfinished = {"outputs": {"134": {"unfinished_batch": [True]}}}
        final = {"outputs": {"134": {"gifs": [{"filename": "complete.mp4"}]}}}
        seen = []
        with (
            patch.object(client, "wait", new=AsyncMock(side_effect=[unfinished, final])) as wait,
            patch.object(client, "request", new=AsyncMock(side_effect=[
                {"queue_running": [row("unrelated", "other", 9)], "queue_pending": []},
                {"start": {"prompt": row("start", "mine", 1)}, "middle": {"prompt": row("middle", "mine", 2)},
                 "complete": {"prompt": row("complete", "mine", 2)}},
            ])),
        ):
            self.assertEqual(await client.wait_batch("start", "mine", seen.append), final)
        self.assertEqual([call.args[0] for call in wait.await_args_list], ["start", "complete"])
        self.assertEqual(seen, ["complete"])
