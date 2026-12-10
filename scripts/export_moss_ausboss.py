"""Export the local AusBoss canvas, execution example and configurable AstrBot profile."""

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path

from comfy_cli.workflow_to_api import convert_ui_to_api

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bridge.workflows.moss import moss_workflow  # noqa: E402
from bridge.workflows.workflow import MOSS_AUSBOSS_WORKFLOW  # noqa: E402
from bridge.workflows.workflow_store import atomic_write, profile_bytes  # noqa: E402

GROUPS = {
    "3": "提示词", "4": "种子和尺寸", "5": "种子和尺寸", "157": "种子和尺寸",
    "6": "参考图裁剪与填充", "8": "模型", "9": "模型", "10": "模型", "11": "LoRA", "71": "布局框",
    "13": "保存和预览", "15": "保存和预览", "54": "保存和预览", "145": "参考图重绘",
    "39": "MOSS 采样", "41": "自动写提示词", "105": "SeedVR2 放大", "106": "SeedVR2 放大",
    "107": "SeedVR2 放大", "120": "局部换字", "121": "局部换字", "144": "参考图重绘",
}
CONTROLS = {"2", "14", "96", "119", "39:75", "39:100", "39:101", "39:104", "39:148",
            "41:21", "41:91", "41:92", "120:128"}


def export(source, schemas):
    canvas = deepcopy(source)
    canvas.pop("id", None)
    for key in ("vision_assistant", "comfyui_mcp"):
        canvas["extra"].pop(key, None)
    canvas["extra"]["astrbot"] = {"name": MOSS_AUSBOSS_WORKFLOW, "source": "MOSS-Image Text to Image AusBoss"}
    nodes = {str(node["id"]): node for node in canvas["nodes"]}
    nodes["3"]["widgets_values"] = [""]
    nodes["3"].pop("widgets_values_named", None)
    nodes["6"]["widgets_values"]["image"] = ""
    nodes["13"]["widgets_values"].update(output_dir="real/unevaluate/SFW", filename_prefix="moss_image_ausboss")
    full = deepcopy(canvas)
    for group in (full, *full["definitions"]["subgraphs"]):
        for node in group["nodes"]:
            node["mode"] = 0
    graph = {
        key: node for key, node in convert_ui_to_api(full, schemas).items()
        if key not in CONTROLS and key.split(":", 1)[0] in GROUPS
    }
    for key, node in graph.items():
        node.setdefault("_meta", {})["category"] = GROUPS[key.split(":", 1)[0]]
    graph["11"]["inputs"]["loras"] = json.dumps([
        row for row in json.loads(graph["11"]["inputs"]["loras"])
        if row["name"] not in {"lora_latest.safetensors", "MOSS-Image-SFT-4-steps.safetensors", "8-steps-dmd2-lora.safetensors"}
    ], ensure_ascii=False, indent=2)
    graph["moss_loras"] = {
        "class_type": "Power Lora Loader (rgthree)", "inputs": {"model": ["11", 0]},
        "_meta": {"title": "工作台 LoRA", "category": "LoRA"},
    }
    for step, weight in (("8", "8-steps-dmd2-lora.safetensors"), ("4", "MOSS-Image-SFT-4-steps.safetensors")):
        graph[f"moss_speed_{step}"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": ["10", 0], "lora_name": weight, "strength_model": 1},
            "_meta": {"title": f"{step} 步加速 LoRA", "category": "LoRA"},
        }
    graph["120:131"]["inputs"]["model"] = ["moss_loras", 0]
    graph["41:22"]["inputs"].update(prompt=["41:18", 0])
    graph["71"]["inputs"].pop("background", None)
    graph["39:74"]["inputs"].update(prompt=["3", 0], element=["71", 2], width=["5", 0], height=["5", 1])
    graph["39:79"]["inputs"]["model"] = ["moss_loras", 0]
    graph["39:29"]["inputs"].update(steps=["39:98", 0], cfg=["39:103", 0], denoise=["39:147", 0], latent_image=["5", 2])
    for key in ("15", "39:76"):
        graph[key]["inputs"]["text"] = ["3", 0]
    settings = {"sweep_lora_family": "MOSS", "moss": {}}
    workflow = moss_workflow(graph, settings)
    api, _ = workflow.prepare("A bookshop on a rainy evening, warm light through the windows.", seed=20261017)
    api["13"] = {**graph["13"], "inputs": {**graph["13"]["inputs"], "images": api["13"]["inputs"]["images"]}}
    return canvas, {"prompt": workflow.profile_graph, "astrbot": settings}, api


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--object-info", required=True, type=Path)
    args = parser.parse_args()
    template, profile, api = export(json.loads(args.source.read_bytes()), json.loads(args.object_info.read_bytes()))
    for directory, suffix, data in (
        ("templates", ".json", template),
        ("workflows", ".json", profile),
        ("comfyui/workflows/api", "_API.json", api),
    ):
        path = ROOT / directory / (MOSS_AUSBOSS_WORKFLOW + suffix)
        atomic_write(path, profile_bytes(data))
        print(path.relative_to(ROOT))


if __name__ == "__main__":
    main()
