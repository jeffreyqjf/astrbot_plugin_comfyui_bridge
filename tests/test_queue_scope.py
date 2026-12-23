import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot.api.web import PluginRequest, bind_request_context
from starlette.requests import Request

from bridge.service import ComfyService
from bridge.studio.studio_settings import StudioSettings
from bridge.workflows.anima_settings import AnimaSettings
from bridge.workflows.workflow import ANIMA_WORKFLOW


class QueueScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_deferred_anima_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = ComfyService({"max_pending": 3, "anima_workspace": tmp}, Path(tmp),
                                   Path(__file__).resolve().parents[1] / "workflows")
            studio = StudioSettings(service, AnimaSettings(service))
            await service.initialize()
            workflow = service.workflows[ANIMA_WORKFLOW]
            gate = asyncio.Event()

            async def slow(*args, **kwargs):
                await gate.wait()
                return workflow

            studio.anima.for_generation = AsyncMock(side_effect=slow)
            service._run = AsyncMock()
            service._save_history = AsyncMock()

            async def post(count):
                async def receive():
                    return {"type": "http.request", "body": json.dumps({
                        "workflow": ANIMA_WORKFLOW, "positive": "test", "defer_preparation": True, "count": count,
                    }).encode()}
                req = Request({"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}, receive)
                with bind_request_context(PluginRequest(req, username="admin")):
                    return await studio.add_jobs()

            try:
                response = await asyncio.wait_for(post(3), 3)
                self.assertEqual(response.status_code, 200, response.body)
                jobs = service.queue_jobs()
                self.assertEqual(len(jobs), 3)
                self.assertTrue(all(job.preparing and job.timeout_seconds for job in jobs))
                self.assertEqual((await post(1)).status_code, 400)
                await service.cancel_job(jobs[-1].id)
                gate.set()
                await asyncio.gather(*(job.task for job in jobs), return_exceptions=True)
                self.assertEqual(jobs[-1].state, "cancelled")
                self.assertEqual(studio.anima.for_generation.await_count, 1)
                self.assertEqual([call.args[0].id for call in service._run.await_args_list],
                                 [job.id for job in jobs[:2]], [job.error for job in jobs])
                studio.anima.for_generation.side_effect = ValueError("bad branch")
                self.assertEqual((await post(1)).status_code, 200)
                failed = service.queue_jobs()[-1]
                await failed.task
                self.assertEqual((failed.state, failed.error), ("failed", "bad branch"))
                self.assertTrue(failed.retry_body)
                service._save_history.assert_awaited_with(failed)
            finally:
                await service.close()

    async def test_cancel_only_confirmed_jobs(self):
        jobs = [SimpleNamespace(id=letter * 32, state="queued") for letter in "ab"]

        async def cancel(identity):
            next(job for job in jobs if job.id == identity).state = "cancelled"

        service = ComfyService.__new__(ComfyService)
        service.queue_jobs = lambda: jobs
        service.cancel_job = AsyncMock(side_effect=cancel)
        studio = StudioSettings.__new__(StudioSettings)
        studio.service = service

        async def post(data):
            async def receive():
                return {"type": "http.request", "body": json.dumps(data).encode()}
            req = Request({"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}, receive)
            with bind_request_context(PluginRequest(req, username="admin")):
                return await studio.cancel_all()

        for invalid in ({"ids": ["bad"]}, {"ids": None}, {"id": jobs[0].id}, []):
            self.assertEqual((await post(invalid)).status_code, 400)
        await post({"ids": []})
        service.cancel_job.assert_not_called()
        response = await post({"ids": [jobs[0].id, jobs[0].id]})
        self.assertEqual(json.loads(response.body)["cancelled"], 1)
        self.assertEqual(jobs[1].state, "queued")
        await post({})
        self.assertEqual(jobs[1].state, "cancelled")
