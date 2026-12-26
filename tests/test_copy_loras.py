from copy import deepcopy
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from bridge.lora_settings import LoraSettings
from bridge.studio.image_task_copy import ImageTaskCopy
from bridge.workflows.workflow import WorkflowError


class CopyLoraTests(IsolatedAsyncioTestCase):
    def setUp(self):
        catalog = {key: {"id": key, "number": key, "filename": key, "title": key, "default_strength": 1}
                   for key in ("one", "two")}
        family = SimpleNamespace(family="anima", task_catalog=lambda: catalog)
        family.parse_loras = lambda *a, **kw: LoraSettings.parse_loras(family, *a, **kw)
        client = SimpleNamespace(node_schemas=AsyncMock(return_value={
            "LoraLoader": {"input": {"required": {"lora_name": [list(catalog)]}}}
        }))
        service = SimpleNamespace(client=client, workflows={"demo": SimpleNamespace(sweep_lora_family="anima")})
        self.editor = ImageTaskCopy(SimpleNamespace(service=service, lora_catalog_for=AsyncMock(return_value=family)))
        self.trace = {"workflow": "demo", "id": "test"}
        self.graph = {
            "copy_lora_1": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "original"}},
            **{key: {"class_type": kind, "inputs": {"model": ["copy_lora_1", 0], "positive": ["p", 0]}}
               for key, kind in (("a", "KSampler"), ("b", "KSamplerAdvanced"), ("c", "SAM3_Detect"))},
        }

    async def test_append_only_once_per_model_and_skip_detection(self):
        await self.editor.apply(self.trace, self.graph, {
            "revision": self.editor.revision(self.trace, self.graph),
            "add_loras": [{"id": "one", "strength": 0.65}, {"id": "two"}],
        })
        for key in ("a", "b"):
            self.assertEqual(self.graph[key]["inputs"]["model"], ["copy_lora_3", 0])
        self.assertEqual(self.graph["copy_lora_3"]["inputs"]["model"], ["copy_lora_2", 0])
        self.assertEqual(self.graph["copy_lora_2"]["inputs"]["strength_model"], 0.65)
        self.assertEqual(self.graph["copy_lora_2"]["inputs"]["model"], ["copy_lora_1", 0])
        self.assertEqual(self.graph["c"]["inputs"]["model"], ["copy_lora_1", 0])

    async def test_undo_and_invalid_requests_leave_original_unchanged(self):
        original = deepcopy(self.graph)
        await self.editor.append_loras(self.trace, self.graph, [])
        for bad in (None, [{"id": "missing"}], [{"id": "one", "strength": 101}],
                    [{"id": "one"}, {"id": "one"}], [{"id": "one", "version": "invalid"}]):
            with self.assertRaises(WorkflowError):
                await self.editor.append_loras(self.trace, self.graph, bad)
        self.assertEqual(self.graph, original)

