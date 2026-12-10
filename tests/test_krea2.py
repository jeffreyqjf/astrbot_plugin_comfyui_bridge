import io
import json
import unittest
from pathlib import Path

from PIL import Image

from bridge.workflows.krea2 import BRANCHES, krea_workflow, save_power_loras
from bridge.workflows.workflow import KREA2_WORKFLOW, MOODY_KREA2_WORKFLOW, WorkflowError
from bridge.workflows.workflow_store import WORKFLOW_ALIASES, workflow_from_profile

ROOT = Path(__file__).resolve().parents[1]


def profile(name):
    return json.loads((ROOT / "workflows" / (name + ".json")).read_bytes())


def reference(alpha):
    result = io.BytesIO()
    Image.new("RGBA", (32, 32), (180, 100, 70, alpha)).save(result, format="PNG")
    return result.getvalue()


class Krea2WorkflowTests(unittest.TestCase):
    def test_native_writer_and_reference_caption_are_selected_independently(self):
        workflow = workflow_from_profile(WORKFLOW_ALIASES["krea2"], profile(KREA2_WORKFLOW))
        self.assertEqual(workflow.outputs, ["158"])
        self.assertNotIn("44", workflow.active)
        selected = workflow.for_reference(reference(255))
        graph, seed = selected.prepare(
            "", seed=13, image_filename="astrbot_bridge/input.png",
            image_folder="unevaluate/NSFW", image_prefix="krea2_t2i__" + "a" * 32,
        )
        self.assertEqual(graph["44"]["inputs"]["image"], "astrbot_bridge/input.png")
        self.assertEqual(graph["56:55"]["inputs"]["image"], ["36", 0])
        self.assertEqual(graph["127:115"]["inputs"]["text"], ["56:55", 0])
        self.assertEqual(graph["158"]["inputs"]["filename_prefix"], "unevaluate/NSFW/krea2_t2i__" + "a" * 32)
        self.assertEqual((graph["60"]["inputs"]["seed"], seed), (13, 13))

    def test_size_switch_uses_widget_index_and_postprocessing_order(self):
        data = profile(KREA2_WORKFLOW)
        graph, settings = data["prompt"], data["astrbot"]
        graph["34:30"]["inputs"]["choice"] = "4k"
        selected = krea_workflow(KREA2_WORKFLOW, graph, settings, changes={
            "simple_size": True, "color": True, "grain": True, "sharpen": True,
            "seedvr2": True, "second_pass": False,
        })
        self.assertEqual(selected.graph["34:30"]["inputs"]["index"], 5)
        self.assertEqual(selected.graph["110:107"]["inputs"]["index"], 3)
        self.assertEqual(selected.graph["90"]["inputs"]["image"], ["127:113", 0])
        self.assertEqual(selected.graph["82"]["inputs"]["image"], ["90", 0])
        self.assertEqual(selected.graph["110:108"]["inputs"]["image"], ["91", 0])
        self.assertEqual(selected.graph["158"]["inputs"]["images"], ["110:108", 0])
        self.assertNotIn("109:100", selected.active)

    def test_manual_mask_can_start_from_selected_or_generated_image(self):
        data = profile(MOODY_KREA2_WORKFLOW)
        source = workflow_from_profile(WORKFLOW_ALIASES["krea2-moody"], data)
        self.assertIn("789", source.active)
        self.assertNotIn("734", source.active)
        with self.assertRaisesRegex(WorkflowError, "遮罩"):
            source.for_reference(reference(255))
        selected = source.for_reference(reference(0))
        self.assertNotIn("609", selected.active)
        self.assertEqual(selected.graph["734"]["inputs"]["image"], ["868", 0])
        self.assertEqual(selected.graph["astrbot_mask_size"]["inputs"]["input"], ["868", 1])
        generated = krea_workflow(MOODY_KREA2_WORKFLOW, data["prompt"], data["astrbot"],
                                  changes={"manual_base": "generated", "skin": True, "preview": True},
                                  with_reference=True)
        self.assertEqual(generated.outputs, ["732"])
        self.assertNotIn("preview", generated.options)
        self.assertNotIn("650", generated.graph)
        self.assertEqual(generated.graph["734"]["inputs"]["image"], ["789", 0])
        self.assertEqual(generated.graph["703"]["inputs"]["image"], ["734", 0])

    def test_legacy_saved_profile_drops_canvas_only_output_and_keeps_parameters(self):
        data = profile(KREA2_WORKFLOW)
        data["astrbot"]["krea2"] = {"civitai": True, "remote_hashes": True, "second_pass": False}
        data["prompt"]["138"] = {"class_type": "WidgetToString", "inputs": {"id": 21}}
        data["prompt"]["156:155"] = {"class_type": "Image Saver", "inputs": {"positive": ["138", 0]}}
        data["prompt"]["127:116"]["inputs"]["sampler_name"] = "euler"

        workflow = workflow_from_profile(KREA2_WORKFLOW, data)
        graph, _ = workflow.prepare("A rainy street", seed=13)

        self.assertEqual(workflow.outputs, ["158"])
        self.assertNotIn("civitai", workflow.options)
        self.assertNotIn("remote_hashes", workflow.options)
        self.assertNotIn("138", workflow.profile_graph)
        self.assertNotIn("156:155", graph)
        self.assertEqual(graph["158"]["inputs"]["images"], ["127:113", 0])
        self.assertEqual(graph["127:116"]["inputs"]["sampler_name"], "euler")

    def test_bundled_default_and_all_disabled_branches_have_valid_links(self):
        for name, branches in BRANCHES.items():
            data = profile(name)
            for enabled in (False, True):
                wf = krea_workflow(name, data["prompt"], data["astrbot"],
                                   changes=dict.fromkeys(branches, enabled), with_reference=True)
                for key, node in wf.graph.items():
                    self.assertIn("class_type", node, key)
        values = {"model": ["761", 0], "lora_5": {"on": False}}
        save_power_loras(values, '[{"lora":"krea2/style.safetensors","on":true,"strength":0.8}]')
        self.assertEqual(values["lora_1"]["strength"], 0.8)
        self.assertNotIn("lora_5", values)
