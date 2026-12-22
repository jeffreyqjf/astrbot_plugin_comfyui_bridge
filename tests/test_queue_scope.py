import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from astrbot.api.web import PluginRequest, bind_request_context
from starlette.requests import Request

from bridge.service import ComfyService
from bridge.studio.studio_settings import StudioSettings


class QueueScopeTests(unittest.IsolatedAsyncioTestCase):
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
