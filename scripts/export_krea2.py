"""Prepare the two AstrBot canvases and export their executable Krea 2 profiles."""

import json
import sys
from argparse import ArgumentParser
from copy import deepcopy
from pathlib import Path

from comfy_cli.workflow_to_api import convert_ui_to_api

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge.workflows.krea2 import krea_workflow
from bridge.workflows.workflow import KREA2_WORKFLOW, MOODY_KREA2_WORKFLOW, workflow_slug
from bridge.workflows.workflow_store import atomic_write, profile_bytes

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {KREA2_WORKFLOW: "Krea2v1.json", MOODY_KREA2_WORKFLOW: "Moody Krea2 4K HD Workflow - V2.json"}
COLOR = "LayerColor: Brightness & Contrast"
KREA_KEEP = set("""
    2 4 5 6 8 9 11 13 21 36 44 46 60 78 82 90 91 158
    34 56 109 110 127
""".split())
KREA_CIVITAI_CANVAS_NODES = {128, 130, 134, 137, 138, 140, 142, 144, 146, 148, 149, 151, 154, 156, 157, 170, 181}
MOODY_SKIP = {
    "Fast Bypasser (rgthree)", "Fast Groups Bypasser (rgthree)", "Image Comparer (rgthree)", "MaskPreview",
    "MaskPreview+", "Reroute", "SetNode", "GetNode", "Note", "MarkdownNote", "Label (rgthree)",
}


def canvases(source, name):
    canvas = deepcopy(source)
    canvas.pop("id", None)
    canvas["extra"].pop("vision_assistant", None)
    canvas["extra"]["astrbot"] = {"name": name}
    top = {node["id"]: node for node in canvas["nodes"]}
    if name == KREA2_WORKFLOW:
        remove_civitai_canvas(canvas, top[156]["type"])
        note = top[162]
        section = "\n\n---\n\n## 6. CivitAI Metadata"
        instructions = note["widgets_values"][0].split(section, 1)[0]
        instructions += "\n\n---\n\n## Saving images\n\nSave Image writes the final PNG to `output/real/unevaluate/SFW/`."
        note["widgets_values"][0] = instructions
        if "widgets_values_named" in note:
            note["widgets_values_named"]["text"] = instructions
    for group in (canvas, *canvas.get("definitions", {}).get("subgraphs", [])):
        for node in group["nodes"]:
            if node["type"] in {"Image Comparer (rgthree)", "easy showAnything", "easy imageSize"}:
                node["widgets_values"] = []
            if node["type"] == "SeedVR2LoadDiTModel":
                node["widgets_values"][6] = "sdpa"
            if node["type"] == "LayerColor: Brightness  Contrast":
                node["type"] = COLOR
                node.setdefault("properties", {})["Node name for S&R"] = COLOR
            if node["type"] == "CLIPTextEncode":
                node["widgets_values"] = [""]
    if name == KREA2_WORKFLOW:
        top[44]["widgets_values"] = ["", "image"]
        top[44]["title"] = "参考图 · 图像转提示词"
        top[46]["widgets_values"] = [""]
        top[158]["widgets_values"] = ["real/unevaluate/SFW/krea2_t2i"]
        top[158]["mode"] = 0
    else:
        top[868]["widgets_values"][0] = ""
        top[732]["widgets_values"] = ["real/unevaluate/SFW/krea2_moody_4k_hd"]
        top[739]["widgets_values"] = ["natural skin texture, preserve facial identity and lighting"]
        top[730]["widgets_values"] = ["restore fine detail inside the mask, preserve the original lighting"]
    return canvas


def remove_civitai_canvas(canvas, saver_type):
    remove = KREA_CIVITAI_CANVAS_NODES
    canvas["nodes"] = [node for node in canvas["nodes"] if node["id"] not in remove]
    canvas["groups"] = [group for group in canvas["groups"] if group["title"] != "CivitAI metadata"]
    canvas["links"] = [link for link in canvas["links"] if link[1] not in remove and link[3] not in remove]
    canvas["definitions"]["subgraphs"] = [graph for graph in canvas["definitions"]["subgraphs"] if graph["id"] != saver_type]


def export(source, name, schemas):
    canvas = canvases(source, name)
    full = deepcopy(canvas)
    original = {str(node["id"]): node for node in full["nodes"]}
    for group in (full, *full.get("definitions", {}).get("subgraphs", [])):
        for node in group["nodes"]:
            if node["mode"] == 4:
                node["mode"] = 0
    graph = convert_ui_to_api(full, schemas)
    if name == KREA2_WORKFLOW:
        graph = {key: node for key, node in graph.items() if key.split(":")[0] in KREA_KEEP}
        graph["21"]["inputs"]["clip"] = ["6", 0]
        graph["56:55"]["inputs"].update(clip=["6", 0])
        graph["56:55"]["inputs"].pop("image", None)
        graph["109:99"]["inputs"]["vae"] = ["5", 0]
        graph["127:113"]["inputs"]["vae"] = ["5", 0]
        graph["127:115"]["inputs"]["clip"] = ["21", 1]
        graph["11"]["inputs"].update(width=["13", 0], height=["13", 1])
        graph["astrbot_base_preview"] = {"class_type": "PreviewImage", "inputs": {"images": ["127:113", 0]}}
        for key in ("8", "9", "56:48", "56:49", "56:50", "56:54", "127:118", "127:119"):
            graph.pop(key, None)
        graph["127:115"]["inputs"]["text"] = ["46", 0]
        graph["158"]["inputs"]["images"] = ["109:99", 0]
    else:
        graph = {key: node for key, node in graph.items() if node["class_type"] not in MOODY_SKIP}
        graph["868"] = {"class_type": "LoadImage", "inputs": {"image": ""}}
        graph["astrbot_mask_size"] = {"class_type": "ResizeImageMaskNode", "inputs": {
            "input": ["868", 1], "resize_type": "match size", "resize_type.match": ["789", 0],
            "resize_type.crop": "disabled", "scale_method": "nearest-exact",
        }}
        graph["718"]["inputs"]["mask"] = ["astrbot_mask_size", 0]
    for key, node in graph.items():
        inputs = node["inputs"]
        if node["class_type"] == "Power Lora Loader (rgthree)":
            for name_ in ("PowerLoraLoaderHeaderWidget", "➕ Add Lora"):
                inputs.pop(name_, None)
        parent = original.get(key.split(":")[0])
        category = "本次输出" if not parent else group_title(canvas, parent)
        node.setdefault("_meta", {}).setdefault("title", parent.get("title", node["class_type"]) if parent else node["class_type"])
        node["_meta"]["category"] = category
    settings = {"sweep_lora_family": "krea2", "krea2": {}}
    workflow = krea_workflow(name, graph, settings)
    return canvas, {"prompt": graph, "astrbot": settings}, workflow


def group_title(canvas, node):
    x, y = node["pos"]
    groups = [row for row in canvas["groups"] if (
        row["bounding"][0] <= x <= row["bounding"][0] + row["bounding"][2]
        and row["bounding"][1] <= y <= row["bounding"][1] + row["bounding"][3]
    )]
    if not groups:
        return "图像参数"
    return min(groups, key=lambda row: row["bounding"][2] * row["bounding"][3])["title"]


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--object-info", required=True, type=Path)
    parser.add_argument("--canvas-output", type=Path, default=ROOT / "templates")
    parser.add_argument("--api-output", type=Path, default=ROOT / "comfyui/workflows/api")
    args = parser.parse_args()
    schemas = json.loads(args.object_info.read_bytes())
    for name, filename in SOURCES.items():
        canvas, profile, workflow = export(json.loads((args.source / filename).read_bytes()), name, schemas)
        seed_field = workflow.seeds[0]
        graph, _ = workflow.prepare(
            "A rainy street reflected in the window of a quiet café.", image_folder="real/unevaluate/SFW",
            image_prefix=workflow_slug(name),
            seed=workflow.graph[seed_field.node]["inputs"][seed_field.name],
        )
        for folder, suffix, data in (
            (args.canvas_output, ".json", canvas), (ROOT / "workflows", ".json", profile),
            (args.api_output, "_API.json", graph),
        ):
            folder.mkdir(parents=True, exist_ok=True)
            atomic_write(folder / (name + suffix), profile_bytes(data))
        print(f"{name}: {len(profile['prompt'])} profile nodes, {len(graph)} default API nodes")


if __name__ == "__main__":
    main()
