"""Regression coverage for Workbench ControlNet bindings and Detailer repair order."""

import base64
import io
import json
import tempfile
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from bridge.workflows.controlnet import (
    add_controlnet_previews,
    configure_controlnets,
    controlnet_capabilities,
    controlnet_switches,
    normalize_controlnet_profiles,
    without_controlnet_images,
)
from bridge.workflows.detailer import (
    ANIMA_DETAILER_TASK_BRANCHES,
    DETAILER_TASK_BRANCHES,
    LEGACY_FEET_LINKS,
    anima_detailer_loras,
    anima_detailer_options,
    detailer_options,
)
from bridge.workflows.h3_toolbox import apply_task_loras
from bridge.workflows.minimax_h3 import (
    H3_V3_DEFAULT,
    h3_v3_fields,
    h3_with_reference,
    save_h3_v3_field,
)
from bridge.workflows.regional import (
    feature_catalog,
    prepare_regional,
    regional_text,
    sampling_options,
    upscale_options,
    workbench_features,
)
from bridge.workflows.v40 import remove_detailer_eye_lora, upgrade_detailer, v40_loras, v40_workflow
from bridge.workflows.video_tools import video_tool_workflow
from bridge.workflows.workflow import (
    ADVANCED_V40_WORKFLOW,
    AIO_WORKFLOW,
    ANIMA_DETAILER_WORKFLOW,
    ANIMA_WORKFLOW,
    DETAILER_WORKFLOW,
    H3_DUAL,
    H3_MOTION,
    H3_SEED_FINAL,
    H3_SEED_FULL,
    H3_SEED_HUNTER,
    PH3_IMAGE,
    VIDEO_DEPTH,
    WAI_WORKFLOW,
    Workflow,
    WorkflowError,
    image_loras,
)
from bridge.workflows.workflow_archive import install_workflows
from bridge.workflows.workflow_store import workflow_from_profile

ROOT = Path(__file__).resolve().parents[1]


class SeedRangeTests(unittest.TestCase):
    def test_h3_dual_task_loras(self):
        profile = json.loads((ROOT / "workflows" / f"{H3_DUAL}.json").read_bytes())
        workflow = workflow_from_profile(H3_DUAL, profile)
        original = deepcopy(workflow.graph)
        paths = ["MiniMaxH3/style.safetensors", "MiniMaxH3/motion.safetensors", "other/turbo.safetensors"]
        files = {path: path.replace("/", "\\") for path in paths}
        rows = [
            {"id": paths[0], "target": "both", "strength": 0.75, "clip": 0.25},
            {"id": paths[1], "target": "first", "strength": 0.8},
            {"id": paths[1], "target": "second", "strength": -0.3},
            {"id": paths[2], "target": "accelerator", "strength": 0.9},
        ]
        graph, _ = apply_task_loras(workflow, rows, files).prepare("A shot")
        self.assertEqual(workflow.graph, original)
        self.assertEqual(graph["8"]["inputs"]["lora_name"], files[paths[2]])
        self.assertEqual(graph["8"]["inputs"]["strength_model"], 0.9)
        for key, strength in [("18", 0.8), ("17", -0.3)]:
            slots = graph[key]["inputs"]
            self.assertEqual(slots["lora_1"]["lora"], files[paths[0]])
            self.assertEqual(slots["lora_1"]["strength"], 0.75)
            self.assertEqual(slots["lora_2"]["strength"], strength)
        self.assertEqual(graph["35"]["inputs"]["clip"], graph["6090"]["inputs"]["clip"])
        self.assertEqual(graph[graph["35"]["inputs"]["clip"][0]]["inputs"]["strength_clip"], 0.25)
        for bad in [rows * 2, [rows[0], rows[0]], [{**rows[0], "id": "missing"}],
                    [{**rows[1], "strength": float("nan")}], [{**rows[0], "target": "second"}],
                    [rows[-1], rows[-1]]]:
            with self.assertRaises(WorkflowError):
                apply_task_loras(workflow, bad, files)

    def test_h3_dual_legacy_second_pass_defaults_without_overwriting_explicit_choice(self):
        profile = json.loads((ROOT / "workflows" / f"{H3_DUAL}.json").read_bytes())
        inputs = profile["prompt"]["41"]["inputs"]
        self.assertIs(inputs.pop("keep_video_refs"), True)
        graph, _ = workflow_from_profile(H3_DUAL, profile).prepare("A shot")
        self.assertIs(graph["41"]["inputs"]["keep_video_refs"], True)
        self.assertNotIn("keep_video_refs", inputs)
        inputs["keep_video_refs"] = False
        graph, _ = workflow_from_profile(H3_DUAL, profile).prepare("A shot")
        self.assertIs(graph["41"]["inputs"]["keep_video_refs"], False)

    def test_h3_dual_random_and_fixed_use_the_rgthree_limit(self):
        maximum = 1125899906842624
        profile = json.loads((ROOT / "workflows" / f"{H3_DUAL}.json").read_bytes())
        workflow = workflow_from_profile(H3_DUAL, profile)
        with patch("secrets.randbelow", side_effect=lambda bound: bound - 1) as random_seed:
            graph, actual_seed = workflow.prepare("A shot")
        random_seed.assert_called_once_with(maximum + 1)
        self.assertEqual(actual_seed, maximum)
        self.assertEqual(graph["38"]["inputs"]["seed"], actual_seed)
        self.assertEqual(workflow.graph["38"]["inputs"]["seed"], -1)
        for seed in (0, maximum):
            graph, actual_seed = workflow.prepare("A shot", seed=seed)
            self.assertEqual(graph["38"]["inputs"]["seed"], seed)
            self.assertEqual(actual_seed, seed)
        with self.assertRaisesRegex(WorkflowError, str(maximum)):
            workflow.prepare("A shot", seed=3308211826352987150)
        profile["astrbot"]["use_canvas_seed"] = True
        profile["prompt"]["38"]["inputs"]["seed"] = maximum + 1
        with self.assertRaisesRegex(WorkflowError, str(maximum)):
            workflow_from_profile(H3_DUAL, profile).prepare("A shot")

    def test_ph3_keeps_its_existing_seed_range(self):
        profile = json.loads((ROOT / "workflows" / f"{PH3_IMAGE}.json").read_bytes())
        workflow = workflow_from_profile(PH3_IMAGE, profile)
        seed = 3308211826352987150
        graph, actual_seed = workflow.prepare("An image", seed=seed)
        self.assertEqual(actual_seed, seed)
        self.assertEqual(graph["12"]["inputs"]["noise_seed"], seed)


def profile(name):
    return json.loads((ROOT / "workflows" / f"{name}.json").read_bytes())


def node(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def combo(field, choices, *, group="required"):
    return {"input": {group: {field: [choices]}}}


class V40OutputTests(unittest.TestCase):
    def test_legacy_metadata_savers_stay_off_and_are_removed_on_import(self):
        data = profile(ADVANCED_V40_WORKFLOW)
        graph = data["prompt"]
        config = data["astrbot"]["v40"]
        graph["127"] = node("Image Saver", images=["153", 0])
        graph["128"] = node("Image Saver", images=["154", 0])
        config["branches"]["metadata_saver"] = {"enabled": True, "nodes": ["127", "128"]}
        config["branches"]["upscale_post"]["nodes"].append("128")
        config["extra_output"]["metadata_saver"] = ["127", "128"]
        expected = profile(ADVANCED_V40_WORKFLOW)
        for upscale in (False, True):
            with self.subTest(upscale=upscale):
                branches = {"upscale_post": upscale}
                legacy = v40_workflow(ADVANCED_V40_WORKFLOW, graph, data["astrbot"], options=branches)
                current = v40_workflow(ADVANCED_V40_WORKFLOW, expected["prompt"], expected["astrbot"], options=branches)
                self.assertEqual(legacy.outputs, ["501"])
                self.assertEqual(legacy.graph, current.graph)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / f"{ADVANCED_V40_WORKFLOW}.json"
            install_workflows(path.parent, path.parent, json.dumps(data).encode(), {}, filename=path.name)
            self.assertEqual(json.loads(path.read_bytes()), expected)


class MiniMaxH3WorkflowsTest(unittest.TestCase):
    def test_v3_modes_keep_subgraph_inputs_and_share_saved_parameters(self):
        data = profile(H3_SEED_FULL)
        graph, settings = data["prompt"], data["astrbot"]
        config = settings["h3_v3"]
        workflow = workflow_from_profile(H3_SEED_FULL, data)
        fields = h3_v3_fields(graph, settings, workflow, {})
        self.assertEqual(config["mode"], H3_V3_DEFAULT)
        self.assertEqual(workflow.outputs, ["18", "134", "144"])
        save_h3_v3_field(graph, settings, fields["597.slider_2"], 10, {})
        save_h3_v3_field(graph, settings, fields["h3_v3.134"], False, {})
        save_h3_v3_field(graph, settings, fields["593.SwitchState"], "2", {})
        workflow = workflow_from_profile(H3_SEED_FULL, data)
        self.assertEqual(workflow.outputs, ["18", "144"])
        prepared, _ = workflow.prepare("Write to the secondary editor", seed=10)
        self.assertEqual(prepared["585"]["inputs"]["prompt"], "Write to the secondary editor")
        self.assertEqual(prepared["16"]["inputs"]["seed"], 10)
        self.assertFalse(prepared["18"]["inputs"]["save_output"])
        self.assertEqual(prepared["125:12"]["inputs"]["sampler"], ["22:6", 0])
        self.assertEqual(prepared["125:12"]["inputs"]["sigmas"], ["542", 0])
        for mode in config["variants"]:
            config["mode"] = mode
            workflow = workflow_from_profile(H3_SEED_FULL, data)
            prepared, _ = workflow.prepare("Generate H3", seed=10)
            state = json.loads(prepared["597"]["inputs"]["SlidersState"])
            self.assertEqual(state["sliders"][2]["value"], 10)
            if "604" in prepared:
                self.assertEqual(prepared["604"]["inputs"]["samples"], ["600", 0])
                self.assertEqual(workflow.outputs, ["34"])

    def test_v3_reference_also_reaches_first_frame_guide(self):
        data = profile(H3_SEED_FULL)
        data["astrbot"]["h3_v3"]["mode"] = "搜种 · 首帧参考"
        workflow = workflow_from_profile(H3_SEED_FULL, data)
        reference = h3_with_reference(workflow)
        graph, _ = reference.prepare("Walk forward", seed=1, image_filename="ref.png")
        self.assertEqual(graph["274"]["inputs"]["image"], ["astrbot_h3_reference", 0])
        self.assertEqual(graph["5"]["inputs"]["ref_images.ref_image_0"], ["astrbot_h3_reference", 0])

    def test_candidate_seed_offsets_and_final_preserve_first_pass(self):
        hunter = Workflow(H3_SEED_HUNTER, profile(H3_SEED_HUNTER))
        final = Workflow(H3_SEED_FINAL, profile(H3_SEED_FINAL))
        first, actual = hunter.prepare("A fox", seed=1000)
        self.assertEqual(actual, 1000)
        self.assertEqual(hunter.outputs, ["15", "35", "55"])
        self.assertEqual(first["16"]["inputs"]["value"], 1000)
        for node_id, offset, noise in (("30", 1000, "31"), ("50", 2000, "51")):
            self.assertEqual(first[node_id]["inputs"]["expression"], f"(a + {offset}) % 9223372036854775808")
            self.assertEqual(first[noise]["inputs"]["noise_seed"], [node_id, 1])
        for output in hunter.outputs:
            self.assertTrue(first[output]["inputs"]["filename_prefix"].startswith(
                "videos/minimax_h3_seed_hunter/minimax_h3_seed_hunter_candidate_"
            ))
            self.assertIn("audio", first[output]["inputs"])
        for node_id in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "11", "12", "16"):
            self.assertEqual(hunter.graph[node_id], final.graph[node_id])
        rendered, _ = final.prepare("A fox", seed=2000)
        self.assertEqual(final.outputs, ["67"])
        self.assertEqual(rendered["16"]["inputs"]["value"], 2000)
        self.assertEqual(rendered["63"]["inputs"]["noise_seed"], final.graph["63"]["inputs"]["noise_seed"])
        self.assertEqual(rendered["61"]["inputs"]["samples"], ["12", 1])

    def test_optional_reference_keeps_seed_mapping_and_does_not_change_base_graph(self):
        for name in (H3_SEED_HUNTER, H3_SEED_FINAL):
            workflow = Workflow(name, profile(name))
            referenced = h3_with_reference(workflow)
            graph, seed = referenced.prepare("Keep <Picture 1>", seed=42, image_filename="uploaded.png")
            self.assertEqual(seed, 42)
            self.assertEqual(graph["5"]["inputs"]["ref_images.ref_image_0"], ["astrbot_h3_reference", 0])
            self.assertEqual(graph["astrbot_h3_reference"]["inputs"]["image"], "uploaded.png")
            self.assertNotIn("ref_images.ref_image_0", workflow.graph["5"]["inputs"])


SCHEMAS = {
    "LoadImage": {},
    "PreviewImage": {},
    "ControlNetApplyAdvanced": {},
    "AnimaLLLiteApply": {},
    "ControlNetLoader": combo("control_net_name", [
        "IL-controlnet\\openpose_noob.safetensors",
        "control-lora-canny-rank256.safetensors",
        "control-lora-depth-rank256.safetensors",
    ]),
    "ModelPatchLoader": combo("name", ["anima\\anima-lllite-depth-1.safetensors"]),
    "OpenposePreprocessor": combo("scale_stick_for_xinsr_cn", ["disable", "enable"], group="optional"),
    "AIO_Preprocessor": combo(
        "preprocessor", ["none", "CannyEdgePreprocessor", "DepthAnythingV2Preprocessor"], group="optional",
    ),
}


class ControlNetWorkflowsTest(unittest.TestCase):
    def test_task_adjustments_apply_to_control_graph_and_inherited_image(self):
        data = profile(ADVANCED_V40_WORKFLOW)
        controls = {
            "openpose": {"type": "openpose", "mode": "direct", "image": "pose.png",
                         "adjustments": {"strength": 0.77, "start_percent": 0.16, "end_percent": 0.7}},
            "any": {"adjustments": {"strength": 1.3, "start_percent": 0.25, "end_percent": 0.8}},
        }
        workflow = v40_workflow(ADVANCED_V40_WORKFLOW, data["prompt"], data["astrbot"], controlnets=controls, schemas=SCHEMAS)
        for branch, node_id in (("openpose", "163"), ("any", "165")):
            for key, value in controls[branch]["adjustments"].items():
                self.assertEqual(workflow.graph[node_id]["inputs"][key], value)
        graph = {"131": node("AnimaLLLiteApply", strength=1, start_percent=0.15, end_percent=0.65)}
        lllite = {"lllite": {"adjustments": {"strength": -0.3, "end_percent": 0.85}}}
        controlnet_switches(ANIMA_WORKFLOW, lllite)
        configure_controlnets(ANIMA_WORKFLOW, graph, lllite, {})
        self.assertEqual(graph["131"]["inputs"], {"strength": -0.3, "start_percent": 0.15, "end_percent": 0.85})
        with self.assertRaises(WorkflowError):
            configure_controlnets(ANIMA_WORKFLOW, graph, {"lllite": {"adjustments": {"start_percent": 0.9}}}, {})

    def test_custom_type_profile_applies_installed_model_processor_and_signed_strength(self):
        for name, branch, model, loader, field, apply, processor in (
            (ADVANCED_V40_WORKFLOW, "any", "test\\tile.safetensors", "178", "control_net_name", "165", "172"),
            (ANIMA_WORKFLOW, "lllite", "anima\\custom.safetensors", "138", "name", "131", "130"),
        ):
            with self.subTest(name=name):
                schemas = deepcopy(SCHEMAS)
                schemas["ControlNetLoader"] = combo("control_net_name", [model])
                schemas["ModelPatchLoader"] = combo("name", [model])
                schemas["AIO_Preprocessor"] = combo("preprocessor", ["TilePreprocessor"])
                strength = -0.4 if branch == "lllite" else 1.25
                configs = normalize_controlnet_profiles({"version": 1, "profiles": [{
                    "id": "my-tile", "workflow": name, "branch": branch, "type": "tile", "label": "Tile",
                    "model": model, "preprocessor": "TilePreprocessor", "resolution": 1024,
                    "strength": strength, "start_percent": 0.2, "end_percent": 0.55,
                }]})
                self.assertEqual(controlnet_capabilities(name, configs)[branch]["types"], ["tile"])
                bindings = {branch: {"type": "tile", "mode": "preprocess", "image": "raw.png", "profile": configs[0]}}
                if branch == "any":
                    data = profile(name)
                    workflow = v40_workflow(name, data["prompt"], data["astrbot"], controlnets=bindings, schemas=schemas)
                    graph = workflow.graph
                    self.assertNotEqual(data["prompt"][loader]["inputs"][field], model)
                else:
                    graph = {
                        "129": node("LoadImage", image="previous.png"),
                        "130": node("AIO_Preprocessor", image=["129", 0], preprocessor="none"),
                        "131": node("AnimaLLLiteApply", image=["130", 0], model_patch=["138", 0]),
                        "138": node("ModelPatchLoader", name="previous.safetensors"),
                    }
                    configure_controlnets(name, graph, bindings, schemas)
                self.assertEqual(graph[loader]["inputs"][field], model)
                self.assertEqual(graph[processor]["inputs"]["preprocessor"], "TilePreprocessor")
                self.assertEqual(graph[processor]["inputs"]["resolution"], 1024)
                values = graph[apply]["inputs"]
                self.assertEqual((values["strength"], values["start_percent"], values["end_percent"]), (strength, 0.2, 0.55))

    def test_v40_bindings_use_independent_inputs_and_effective_outputs(self):
        name = ADVANCED_V40_WORKFLOW
        data = profile(name)
        graph, settings = data["prompt"], data["astrbot"]
        original = deepcopy(data)
        for pose_mode, any_mode, type_, second, reference in product(
            ("direct", "preprocess"), ("direct", "preprocess"), ("canny", "depth"), (False, True), (False, True)
        ):
            controlnets = {
                "openpose": {"type": "openpose", "mode": pose_mode, "image": "nested/pose.png"},
                "any": {"type": type_, "mode": any_mode, "image": "nested/any.png"},
            }
            workflow = v40_workflow(
                name, graph, settings, options={"second_sampler": second, "img2img": reference},
                controlnets=controlnets, schemas=SCHEMAS,
            )
            prompt, _ = workflow.prepare("example", image_filename="reference.png" if reference else None)
            self.assertEqual(workflow.outputs, ["501"])
            self.assertEqual([field.node for field in workflow.image_inputs], ["0"] if reference else [])
            for sample in ("114", "81") if second else ("114",):
                self.assertEqual(prompt[sample]["inputs"]["positive"], ["165", 0])
                self.assertEqual(prompt[sample]["inputs"]["negative"], ["165", 1])
            self.assertEqual(prompt["165"]["inputs"]["positive"], ["163", 0])
            self.assertEqual(prompt["165"]["inputs"]["negative"], ["163", 1])
            for branch, source, preprocessor, target, mode in (
                ("openpose", "121", "177", "163", pose_mode), ("any", "123", "172", "165", any_mode)
            ):
                expected = [source if mode == "direct" else preprocessor, 0]
                self.assertEqual(prompt[source]["inputs"]["image"], controlnets[branch]["image"])
                self.assertEqual(prompt[target]["inputs"]["image"], expected)
                if mode == "preprocess":
                    self.assertEqual(prompt[workflow.controlnet_outputs[branch]]["inputs"]["images"], expected)
                else:
                    self.assertNotIn(branch, workflow.controlnet_outputs)
                self.assertEqual(preprocessor in prompt, mode == "preprocess")
            self.assertEqual(prompt["178"]["inputs"]["control_net_name"], f"control-lora-{type_}-rank256.safetensors")
            if reference:
                self.assertEqual(prompt["0"]["inputs"]["image"], "reference.png")
        self.assertEqual(data, original)

    def test_v40_missing_model_mismatch_and_disabled_branch(self):
        name = ADVANCED_V40_WORKFLOW
        data = profile(name)
        graph, settings = data["prompt"], data["astrbot"]
        with self.assertRaises(WorkflowError):
            controlnet_switches(name, {"openpose": {"type": "depth", "mode": "preprocess", "image": "depth.png"}})
        with self.assertRaises(WorkflowError):
            v40_workflow(name, graph, settings, controlnets={
                "any": {"type": "canny", "mode": "direct", "image": "canny.png"},
            }, schemas={})
        self.assertFalse(controlnet_capabilities(AIO_WORKFLOW))
        self.assertFalse(controlnet_capabilities(WAI_WORKFLOW))
        settings["v40"]["branches"]["17"]["enabled"] = True
        settings["v40"]["branches"]["23"]["enabled"] = True
        workflow = v40_workflow(name, graph, settings, controlnets={"openpose": None})
        self.assertNotIn("163", workflow.graph)
        self.assertIn("165", workflow.graph)
        self.assertFalse(workflow.controlnet_outputs)

    def test_v40_lora_override_preserves_auxiliary_controlnet_output(self):
        name = ADVANCED_V40_WORKFLOW
        data = profile(name)
        workflow = v40_workflow(name, data["prompt"], data["astrbot"], controlnets={
            "any": {"type": "canny", "mode": "preprocess", "image": "raw.png"},
        }, schemas=SCHEMAS)
        candidate = v40_loras(
            workflow, [{"id": "one", "strength": 0.8}],
            {"one": {"filename": "lora.safetensors", "title": "LoRA", "tag": "tag"}},
            {"lora.safetensors": "lora.safetensors"},
        )
        prompt, _ = candidate.prepare("example")
        self.assertIn("astrbot_v40_lora", prompt)
        self.assertEqual(candidate.outputs, ["501"])
        self.assertEqual(candidate.controlnet_outputs, {"any": "astrbot_controlnet_any"})
        self.assertEqual(prompt["astrbot_controlnet_any"]["inputs"]["images"], ["172", 0])

    def test_anima_preserves_ordinary_reference(self):
        name = ANIMA_WORKFLOW
        mapping = {"image": [], "optional_image": ["21.image", "129.image"]}
        for mode in ("preprocess", "direct"):
            graph = {
                "21": node("LoadImage", image="reference.png"),
                "84": node("ModelSource"),
                "129": node("LoadImage", image="default.png"),
                "130": node("AIO_Preprocessor", image=["129", 0], preprocessor="none", resolution=1024),
                "131": node("AnimaLLLiteApply", image=["130", 0], model_patch=["138", 0], model=["84", 0]),
                "138": node("ModelPatchLoader", name="historical-patch.safetensors"),
                "510": node("PreviewImage", images=["sample", 0]),
                "sample": node("ImageSampling", model=["131", 0], source=["21", 0]),
            }
            bindings = {"lllite": {"type": "depth", "mode": mode, "image": "independent/control.png"}}
            self.assertEqual(controlnet_switches(name, bindings), {"120": True})
            replaced = configure_controlnets(name, graph, bindings, SCHEMAS)
            workflow = Workflow(name, graph, without_controlnet_images(mapping, replaced), require_prompt=False)
            add_controlnet_previews(workflow, bindings)
            prompt, _ = workflow.prepare("", image_filename="uploaded-reference.png")
            self.assertEqual(workflow.outputs, ["510"])
            self.assertEqual(prompt["21"]["inputs"]["image"], "uploaded-reference.png")
            self.assertEqual(prompt["129"]["inputs"]["image"], "independent/control.png")
            self.assertEqual(prompt["138"]["inputs"]["name"], "anima\\anima-lllite-depth-1.safetensors")
            expected = ["130" if mode == "preprocess" else "129", 0]
            self.assertEqual(prompt["131"]["inputs"]["image"], expected)
            if mode == "preprocess":
                self.assertEqual(prompt[workflow.controlnet_outputs["lllite"]]["inputs"]["images"], expected)
            else:
                self.assertFalse(workflow.controlnet_outputs)
            self.assertEqual("130" in prompt, mode == "preprocess")
        self.assertEqual(mapping["optional_image"], ["21.image", "129.image"])


class DetailerFeetTest(unittest.TestCase):
    def test_character_lora_uses_shared_model_and_clip_even_with_eyes_disabled(self):
        bundled = profile(DETAILER_WORKFLOW)
        for eyes in (False, True):
            workflow = v40_workflow(DETAILER_WORKFLOW, bundled["prompt"], bundled["astrbot"],
                                    options={"eyes": eyes, "face": True, "mask": True, "30": True})
            original = deepcopy(workflow.graph)
            self.assertEqual(workflow.sweep_lora_family, "illustrious")
            filename = "illustrious/character.safetensors"
            candidate = v40_loras(
                workflow, [{"id": "character", "strength": 0.7, "clip_strength": 0.5}],
                {"character": {"filename": filename, "title": "Character", "tag": "character trigger"}},
                {filename: filename},
            )
            graph, _ = candidate.prepare("scene", image_filename="reference.png")
            lora = graph["astrbot_v40_lora"]["inputs"]
            self.assertEqual(lora["model"], original["3"]["inputs"]["model"])
            self.assertEqual(lora["clip"], original["3"]["inputs"]["clip"])
            self.assertEqual((lora["strength_model"], lora["strength_clip"]), (0.7, 0.5))
            self.assertEqual(graph["3"]["inputs"]["model"], ["astrbot_v40_lora", 0])
            self.assertEqual(graph["103"]["inputs"]["clip"], ["3", 1])
            self.assertEqual(graph["113"]["inputs"]["clip"], ["3", 1])
            self.assertEqual(graph["114"]["inputs"]["clip"], ["3", 1])
            self.assertIn("character trigger", graph["1"]["inputs"]["text"])
            self.assertEqual("58" in graph, eyes)
            self.assertEqual(workflow.graph, original)

    def test_removes_only_the_known_eye_lora_branch(self):
        original = profile(DETAILER_WORKFLOW)
        older = deepcopy(original)
        graph, settings = older["prompt"], older["astrbot"]
        graph["510"] = {**node("FromDetailerPipe", detailer_pipe=["114", 0]), "_meta": {"branch": "eyes_lora"}}
        graph["511"] = {**node("LoraLoader", model=["510", 0], clip=["510", 1]), "_meta": {"branch": "eyes_lora"}}
        graph["30"]["inputs"].update(model=["511", 0], clip=["511", 1])
        settings["v40"]["branches"]["eyes_lora"] = {"nodes": ["510", "511"], "enabled": True}
        custom = deepcopy(older)
        custom["prompt"]["29"]["inputs"]["clip"] = ["511", 1]
        self.assertFalse(remove_detailer_eye_lora(custom))
        self.assertTrue(remove_detailer_eye_lora(older))
        self.assertEqual(older, original)

    def test_repair_connects_to_upscale_filter_signature_and_both_outputs(self):
        name = DETAILER_WORKFLOW
        current = profile(name)
        for feet, eyes, mask, upscale, signature, quantize, rtx in product((False, True), repeat=7):
            flags = {
                "feet": feet, "eyes": eyes, "mask": mask, "full_detailer": not mask,
                "30": upscale, "39": signature, "119": quantize, "132": rtx,
            }
            workflow = v40_workflow(name, current["prompt"], current["astrbot"], options=flags)
            graph = workflow.graph
            for key, enabled in (
                ("499", feet), ("58", eyes), ("33", upscale), ("117", signature), ("125", quantize), ("19", rtx),
            ):
                self.assertEqual(key in graph, enabled)
            if feet:
                self.assertEqual(graph["499"]["inputs"]["image"], ["58" if eyes else "57", 0])
            if upscale:
                expected = ["499" if feet else "58" if eyes else "57", 0]
                for node_id, field in (("33", "image"), ("51", "image"), ("38", "a"), ("39", "a")):
                    self.assertEqual(graph[node_id]["inputs"][field], expected)
            self.assertEqual(graph["32"]["inputs"]["images"], graph["73"]["inputs"]["image_a"])

    def test_migration_keeps_saved_profile_settings_and_declines_custom_links(self):
        bundled = profile(DETAILER_WORKFLOW)
        older = deepcopy(bundled)
        for (key, field), previous in LEGACY_FEET_LINKS.items():
            older["prompt"][key]["inputs"][field] = previous
        older["astrbot"]["v40"]["branches"]["feet"]["enabled"] = True
        older["astrbot"]["positive_prefix"] = "kept"
        older["prompt"]["32"]["inputs"]["filename_prefix"] = "MyOutput"
        older["prompt"]["499"]["inputs"]["denoise"] = 0.33
        upgraded = upgrade_detailer(older, bundled)
        self.assertEqual(upgraded["astrbot"], older["astrbot"])
        self.assertEqual(upgraded["prompt"]["32"]["inputs"], {"filename_prefix": "MyOutput", "images": ["88", 0]})
        self.assertEqual(upgraded["prompt"]["499"]["inputs"]["denoise"], 0.33)
        self.assertIsNone(upgrade_detailer(upgraded, bundled))
        older["prompt"]["499"]["inputs"]["image"] = ["57", 0]
        self.assertIsNone(upgrade_detailer(older, bundled))


class LoRATraceTest(unittest.TestCase):
    def test_literal_connected_tags_per_output(self):
        graph = {
            "1": node("PrimitiveString", value="<lora:first:1> <lora:folder\\second:0.7:0.3>"),
            "2": node("LoRA Text Loader (LoraManager)", lora_syntax=["1", 0]),
            "3": node("LoRA Text Loader (LoraManager)", lora_syntax="<lora:third:-0.4>"),
            "4": node("SaveImage", images=["2", 0]),
            "5": node("SaveImage", images=["3", 0]),
        }
        self.assertEqual(image_loras(graph, ["4", "5"]), {
            "4": [{"name": "first", "model": 1.0, "clip": 1.0}, {"name": "folder/second", "model": 0.7, "clip": 0.3}],
            "5": [{"name": "third", "model": -0.4, "clip": -0.4}],
        })
        graph["2"]["inputs"]["lora_syntax"] = ["1", 1]
        self.assertFalse(image_loras(graph, ["4"])["4"])


class RegionalPromptTests(unittest.TestCase):
    def payload(self):
        image = Image.new("RGB", (30, 12))
        for x in range(30):
            for y in range(12):
                image.putpixel((x, y), ((255, 0, 0), (0, 255, 0), (0, 0, 255))[x // 10])
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        return {"mask": base64.b64encode(buffer.getvalue()).decode(), "base_strength": 0.8,
                "regions": [{"text": text, "strength": strength} for text, strength in
                            (("red subject", 0.5), ("green subject", 1), ("blue subject", 1.5))]}

    def test_rgb_prompt_binding_and_bypass(self):
        original = profile(ADVANCED_V40_WORKFLOW)
        source = deepcopy(original)
        graph, switches, images = prepare_regional(ADVANCED_V40_WORKFLOW, original["prompt"], original["astrbot"], self.payload(), 1024 * 1024)
        workflow = v40_workflow(ADVANCED_V40_WORKFLOW, graph, original["astrbot"], options=switches)
        self.assertIn("51", workflow.active)
        self.assertEqual(set(images), {"1", "2", "3"})
        self.assertEqual(len(set(images.values())), 1)
        self.assertEqual(workflow.graph["4"]["inputs"]["populated_text"], "red subject")
        self.assertEqual(workflow.graph["6"]["inputs"]["mode"], "fixed")
        self.assertEqual(workflow.graph["7"]["inputs"]["strength"], 0.5)
        self.assertEqual(workflow.graph["27"]["inputs"]["strength"], 0.8)
        prepared, _ = workflow.prepare("Global scene", seed=123)
        self.assertEqual(prepared["4"]["inputs"]["populated_text"], "red subject")
        self.assertEqual(prepared["39"]["inputs"]["channel"], "red")
        self.assertEqual(prepared["40"]["inputs"]["channel"], "green")
        self.assertEqual(prepared["41"]["inputs"]["channel"], "blue")
        self.assertEqual(original, source)
        combined = v40_workflow(ADVANCED_V40_WORKFLOW, graph, original["astrbot"], options=switches,
                               controlnets={"openpose": {"type": "openpose", "mode": "direct", "image": "pose.png"},
                                           "any": {"type": "canny", "mode": "direct", "image": "edges.png"}}, schemas=SCHEMAS)
        self.assertTrue({"51", "163", "165"}.issubset(combined.active))
        self.assertEqual(combined.graph["4"]["inputs"]["populated_text"], "red subject")
        graph, switches, images = prepare_regional(ADVANCED_V40_WORKFLOW, original["prompt"], original["astrbot"], None, 1024)
        disabled = v40_workflow(ADVANCED_V40_WORKFLOW, graph, original["astrbot"], options=switches)
        self.assertNotIn("51", disabled.active)
        self.assertFalse(images)

    def test_anima_rgb_bindings_and_feature_upgrade(self):
        graph = {"20": node("AttentionCouplePPM"), "9": node("ConditioningSetAreaStrength", strength=1)}
        for image, prompt, strength in (("0", "3", "6"), ("1", "4", "7"), ("2", "5", "8")):
            graph[image] = node("LoadImage", image="original.png")
            graph[prompt] = node("ImpactWildcardProcessor", wildcard_text="original", populated_text="original")
            graph[strength] = node("ConditioningSetAreaStrength", strength=1)
        original = deepcopy(graph)
        prepared, switches, images = prepare_regional(ANIMA_WORKFLOW, graph, {}, self.payload(), 1024 * 1024)
        self.assertEqual(switches, {"119": True})
        self.assertEqual(set(images), {"0", "1", "2"})
        self.assertEqual(prepared["3"]["inputs"]["populated_text"], "red subject")
        self.assertEqual(prepared["8"]["inputs"]["strength"], 1.5)
        self.assertEqual(prepared["9"]["inputs"]["strength"], 0.8)
        self.assertEqual(graph, original)
        self.assertEqual(prepare_regional(ANIMA_WORKFLOW, graph, {}, None, 1024)[1:], ({"119": False}, {}))
        workflow = workflow_from_profile(ANIMA_WORKFLOW, profile(ANIMA_WORKFLOW), {"positive": ["504.text"], "negative": ["507.text"], "seed": ["50.seed"], "image": [], "optional_image": ["21.image", "129.image"]})
        workflow.task_features = [row for row in workflow.task_features if row["kind"] == "controlnet"]
        features = feature_catalog(workflow)
        self.assertEqual({row["id"] for row in features}, {
            "controlnet.lllite", "regional", "sampling.hires_pre", "sampling.hires_post", "sampling.second_sampler",
            "anima.ultimate", "role_ref_kv",
        })
        for pre, post, second in product([False, True], repeat=3):
            self.assertEqual(sampling_options(ANIMA_WORKFLOW, {
                "hires_pre": pre, "hires_post": post, "second_sampler": second,
            }), {"13": pre, "14": post, "15": second})

    def test_reject_invalid_masks_prompts_and_workflows(self):
        source = profile(ADVANCED_V40_WORKFLOW)
        for value in ({**self.payload(), "mask": "invalid"}, {**self.payload(), "regions": []},
                      {**self.payload(), "base_strength": float("nan")},
                      {**self.payload(), "regions": [{"text": "", "strength": 1}] * 3}):
            with self.assertRaises(WorkflowError):
                prepare_regional(ADVANCED_V40_WORKFLOW, source["prompt"], source["astrbot"], value, 1024 * 1024)
        with self.assertRaises(WorkflowError):
            prepare_regional(ANIMA_WORKFLOW, source["prompt"], source["astrbot"], self.payload(), 1024 * 1024)
        with self.assertRaises(WorkflowError):
            regional_text({"regions": [], "base_strength": 1})


class V40TaskUpscaleTests(unittest.TestCase):
    def test_independent_pre_post_switches(self):
        data = profile(ADVANCED_V40_WORKFLOW)
        for pre, post in product([False, True], repeat=2):
            workflow = v40_workflow(ADVANCED_V40_WORKFLOW, data["prompt"], data["astrbot"],
                                   options=upscale_options(ADVANCED_V40_WORKFLOW, {"pre": pre, "post": post}))
            self.assertEqual("125" in workflow.active, pre)
            self.assertEqual("130" in workflow.active, post)
            for key, row in workflow.graph.items():
                for value in row["inputs"].values():
                    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                        self.assertIn(value[0], workflow.graph, key)
        for invalid in ({"pre": 1, "post": False}, {"pre": True}, None):
            with self.assertRaises(WorkflowError):
                upscale_options(ADVANCED_V40_WORKFLOW, invalid)
        with self.assertRaises(WorkflowError):
            upscale_options(DETAILER_WORKFLOW, {"pre": True, "post": True})


class V40SamplingTaskTests(unittest.TestCase):
    def test_workbench_options_match_branches_available_in_saved_graph(self):
        workflow = workflow_from_profile(ADVANCED_V40_WORKFLOW, profile(ADVANCED_V40_WORKFLOW))
        features = {item["id"]: item["workflow_branch"] for item in workbench_features(workflow)}
        self.assertEqual(features, {
            "controlnet.openpose": "17", "controlnet.any": "23", "regional": "24",
            "ip_adapter.style_composition": "5", "ip_adapter.advanced": "27",
            "upscale.pre": "43", "upscale.post": "upscale_post",
            "sampling.hires_pre": "18", "sampling.hires_post": "40", "sampling.second_sampler": "second_sampler",
        })
        workflow.v40_branch_ids -= {"17", "43", "second_sampler", "5", "27"}
        self.assertEqual(
            {item["id"] for item in workbench_features(workflow)}, {"controlnet.any", "regional"},
        )

    def test_sampling_and_upscale_combinations(self):
        data = profile(ADVANCED_V40_WORKFLOW)
        for pre, post, second, ultimate_pre, ultimate_post in product([False, True], repeat=5):
            options = sampling_options(ADVANCED_V40_WORKFLOW, {"hires_pre": pre, "hires_post": post, "second_sampler": second})
            options.update(upscale_options(ADVANCED_V40_WORKFLOW, {"pre": ultimate_pre, "post": ultimate_post}))
            w = v40_workflow(ADVANCED_V40_WORKFLOW, data["prompt"], data["astrbot"], options=options)
            for key, enabled in [("109", pre), ("110", post), ("81", second), ("126", ultimate_pre), ("130", ultimate_post)]:
                self.assertEqual(key in w.active, enabled, (key, options))
            for row in w.graph.values():
                for value in row["inputs"].values():
                    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                        self.assertIn(value[0], w.graph)
        for invalid in ({}, {"hires_pre": 1, "hires_post": False, "second_sampler": True}):
            with self.assertRaises(WorkflowError):
                sampling_options(ADVANCED_V40_WORKFLOW, invalid)


class DetailerTaskFeatureTests(unittest.TestCase):
    def test_all_task_combinations_preserve_reachable_branches_and_masks(self):
        source = profile(DETAILER_WORKFLOW)
        original = deepcopy(source)
        for flags in product([False, True], repeat=5):
            choices = dict(zip(DETAILER_TASK_BRANCHES, flags, strict=True))
            workflow = v40_workflow(DETAILER_WORKFLOW, source["prompt"], source["astrbot"],
                                    options=detailer_options(choices))
            for key, enabled in zip(("7", "77", "96", "37", "33"), flags, strict=True):
                self.assertEqual(key in workflow.active, enabled, choices)
            if choices["inpaint"]:
                self.assertEqual(workflow.graph["75"]["inputs"]["mask"], ["2", 1])
            if choices["outpaint"]:
                self.assertEqual(workflow.graph["90"]["inputs"]["mask"], ["50", 1])
            if choices["mask"]:
                self.assertEqual(workflow.graph["37"]["inputs"]["mask"], ["2", 1])
            prepared, _ = workflow.prepare("Task description", seed=123, image_filename="reference.png")
            if "1" in prepared:
                self.assertEqual(prepared["1"]["inputs"]["text"], "Task description")
            for key, row in prepared.items():
                for value in row["inputs"].values():
                    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                        self.assertIn(value[0], prepared, key)
        self.assertEqual(source, original)
        workflow = workflow_from_profile(DETAILER_WORKFLOW, source)
        workflow.task_features = []
        self.assertEqual({item["id"] for item in feature_catalog(workflow)}, {f"detailer.{key}" for key in DETAILER_TASK_BRANCHES})

    def test_task_options_reject_missing_extra_and_non_boolean_values(self):
        off = dict.fromkeys(DETAILER_TASK_BRANCHES, False)
        for value in (None, {}, {**off, "other": False}, {**off, "hires": 1}, {**off, "mask": "off"}):
            with self.subTest(value=value), self.assertRaises(WorkflowError):
                detailer_options(value)


class AnimaDetailerTests(unittest.TestCase):
    def test_task_switches_and_raw_profile_remain_independent(self):
        data = profile(ANIMA_DETAILER_WORKFLOW)
        original = deepcopy(data)
        for flags in product([False, True], repeat=5):
            options = anima_detailer_options(dict(zip(ANIMA_DETAILER_TASK_BRANCHES, flags, strict=True)))
            workflow = v40_workflow(ANIMA_DETAILER_WORKFLOW, data["prompt"], data["astrbot"], options=options)
            for key, enabled in zip(("79", "80", "87", "36", "48"), flags, strict=True):
                self.assertEqual(key in workflow.active, enabled)
            graph, _ = workflow.prepare("red hair", negative="blurry", seed=123, image_filename="mask.png")
            self.assertEqual(graph["3"]["inputs"]["text"], "red hair")
            self.assertEqual(graph["41"]["inputs"]["text"], "blurry")
            self.assertEqual(graph["49"]["inputs"]["seed"], 123)
            self.assertEqual(graph["2"]["inputs"]["image"], "mask.png")
            if flags[2]:
                self.assertEqual(graph["78"]["inputs"]["mask"], ["91", 0])
                self.assertEqual(graph["91"]["inputs"]["destination"], ["95", 1])
                self.assertEqual(graph["91"]["inputs"]["source"], ["2", 1])
            for key, row in graph.items():
                for value in row["inputs"].values():
                    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                        self.assertIn(value[0], graph, key)
        self.assertEqual(original, data)
        for invalid in ({}, None, dict.fromkeys(ANIMA_DETAILER_TASK_BRANCHES, 1)):
            with self.assertRaises(WorkflowError):
                anima_detailer_options(invalid)

    def test_loras_feed_all_detailers_through_original_loader(self):
        base = workflow_from_profile(ANIMA_DETAILER_WORKFLOW, profile(ANIMA_DETAILER_WORKFLOW))
        original = deepcopy(base.graph)
        catalog = {key: {"filename": f"anima/{key}.safetensors", "title": key, "tag": key} for key in ("alpha", "beta")}
        selected = anima_detailer_loras(base, [{"id": "alpha", "strength": 0.4}, {"id": "beta", "strength": 0.7}],
                                         catalog, {row["filename"]: row["filename"] for row in catalog.values()})
        graph = selected.graph
        self.assertEqual(graph["5"]["inputs"]["model"], ["astrbot_anima_detailer_lora_2", 0])
        self.assertEqual(graph["astrbot_anima_detailer_lora_2"]["inputs"]["model"], ["astrbot_anima_detailer_lora_1", 0])
        self.assertEqual(graph["25"]["inputs"]["model"], ["42", 0])
        self.assertEqual(graph["42"]["inputs"]["model"], ["5", 0])
        self.assertEqual(graph["5"]["inputs"]["loras"], {"__value__": []})
        self.assertEqual(base.graph, original)
        self.assertTrue(selected.positive_prefix.endswith("alpha, beta"))

    def test_canvas_keeps_original_geometry_and_real_optional_branches(self):
        canvas = json.loads((ROOT / "templates/Anima_Detailer_AstrBot.json").read_bytes())
        data = profile(ANIMA_DETAILER_WORKFLOW)
        workflow = workflow_from_profile(ANIMA_DETAILER_WORKFLOW, data)
        self.assertEqual(workflow.sweep_lora_family, "anima")
        self.assertTrue(workflow.image_required)
        self.assertEqual({row["id"] for row in feature_catalog(workflow)}, {f"anima_detailer.{key}" for key in ANIMA_DETAILER_TASK_BRANCHES})
        self.assertEqual(next(n for n in canvas["nodes"] if n["id"] == 15)["type"], "SaveImage")
        self.assertEqual(data["astrbot"]["v40"]["branches"]["126"]["title"], "In/Outpaint")
        self.assertNotIn("feet", data["astrbot"]["v40"]["branches"])


class VideoToolsTest(unittest.TestCase):
    def test_motion_preserves_long_video_audio_and_four_independent_seeds(self):
        data = profile(H3_MOTION)
        raw = data["prompt"]
        media = {"rgb": "rgb.mp4", "depth": "depth.mp4", "image1": "a.png", "image2": "b.png", "image3": "c.png"}
        workflow = video_tool_workflow(H3_MOTION, raw, data["astrbot"], media=media)
        graph, seed = workflow.prepare("Use all the reference images")
        self.assertIsNone(seed)
        self.assertEqual(workflow.outputs, ["6303", "8084", "6533"])
        self.assertEqual(graph["138"]["inputs"]["value"], "Use all the reference images")
        self.assertEqual(graph["6300"]["inputs"]["audio"], ["6450", 0])
        self.assertEqual(graph["6450"]["inputs"]["audio"], ["5402", 2])
        self.assertEqual(graph["6444"]["inputs"]["flow"], ["6432", 0])
        self.assertEqual(graph["6445"]["inputs"]["on_true"], ["6444", 0])
        self.assertFalse(graph["8084"]["inputs"]["save_output"])
        self.assertFalse(graph["6533"]["inputs"]["save_output"])
        for key in ("6548", "7011", "6555", "7042"):
            self.assertEqual(graph[key]["inputs"]["noise_seed"], raw[key]["inputs"]["noise_seed"])
        for key in ("261", "6001"):
            self.assertEqual(graph[key]["inputs"]["ref_images.ref_image_2"], ["6419", 0])
        self.assertEqual(graph["6419"]["inputs"]["image"], "c.png")

    def test_motion_bypasses_optional_nodes_and_media(self):
        data = profile(H3_MOTION)
        options = {**data["astrbot"]["video_tools"], "sage_attention": False, "first_pass_preview": False}
        workflow = video_tool_workflow(
            H3_MOTION, data["prompt"], {**data["astrbot"], "video_tools": options},
            media={"rgb": "rgb.mp4", "depth": "depth.mp4", "image1": "a.png", "image2": "b.png"},
        )
        graph, _ = workflow.prepare("")
        for node in ("143", "213", "6538", "6419", "8084"):
            self.assertNotIn(node, graph)
        self.assertEqual(graph["5398"]["inputs"]["model"], ["682", 0])
        self.assertEqual(workflow.outputs, ["6303", "6533"])
        self.assertTrue(workflow_from_profile(H3_MOTION, data).graph["143"])
        self.assertNotIn("ref_images.ref_image_2", graph["261"]["inputs"])

    def test_depth_method_selects_only_its_own_graph(self):
        data = profile(VIDEO_DEPTH)
        for method, node, output, inactive in (
            ("reshot", "127", "126", "134"), ("video_depth_anything", "130", "134", "126"),
        ):
            with self.subTest(method=method):
                workflow = video_tool_workflow(
                    VIDEO_DEPTH, data["prompt"], data["astrbot"], media={"source": "source.mp4"}, depth_method=method,
                )
                graph, _ = workflow.prepare("")
                self.assertEqual(workflow.outputs, [output])
                self.assertEqual(graph[node]["inputs"]["video"], "source.mp4")
                self.assertNotIn(inactive, graph)
                self.assertTrue(graph[output]["inputs"]["save_output"])

    def test_bundled_profiles_require_task_media(self):
        for name in (H3_MOTION, VIDEO_DEPTH):
            data = profile(name)
            workflow = workflow_from_profile(name, data)
            with self.assertRaisesRegex(WorkflowError, "新建任务"):
                workflow.prepare("")
            with self.assertRaisesRegex(WorkflowError, "请选择"):
                video_tool_workflow(name, data["prompt"], data["astrbot"], media={})
