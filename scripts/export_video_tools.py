"""Export the AstrBot motion-transfer and depth canvases using local ComfyUI schemas."""

import json
import sys
from argparse import ArgumentParser
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from comfy_cli.workflow_to_api import convert_ui_to_api

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge.workflows.video_tools import (
    DEPTH_METHODS,
    MOTION_SWITCHES,
    OUTPUT_ROOTS,
    video_tool_workflow,
)
from bridge.workflows.workflow import H3_MOTION, VIDEO_DEPTH
from bridge.workflows.workflow_store import atomic_write, profile_bytes

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {H3_MOTION: "minimax动作迁移261202.json", VIDEO_DEPTH: "一键转深度视频.json"}
TITLES = {
    264: "参考图 1", 6406: "参考图 2", 6419: "参考图 3（可选）", 5402: "RGB 原视频",
    6542: "深度视频", 127: "ReShot · 源视频", 130: "Video Depth Anything · 源视频",
    6699: "一采宽度", 6700: "一采高度", 7002: "二采宽度", 7003: "二采高度",
    6548: "首段一采种子", 7011: "首段二采种子", 6555: "后续段一采种子", 7042: "后续段二采种子",
}
OUTPUTS = {
    H3_MOTION: {6303: "motion_transfer", 8084: "first_pass_preview", 6533: "second_pass_preview"},
    VIDEO_DEPTH: {126: "reshot_depth", 134: "vda_depth"},
}


def set_widget(node, field, value):
    widgets = node["widgets_values"]
    if isinstance(widgets, dict):
        widgets[field] = value
    else:
        names = [row["name"] for row in node["inputs"] if "widget" in row]
        widgets[names.index(field)] = value
    node.get("widgets_values_named", {})[field] = value


def configure_canvas(canvas, name):
    canvas.pop("id", None)
    canvas["extra"].update(astrbot={"name": name}, VHS_MetadataImage=False, VHS_KeepIntermediate=False)
    for node in canvas["nodes"]:
        key, kind = node["id"], node["type"]
        if key in TITLES:
            node["title"] = TITLES[key]
        if kind == "LoadImage":
            set_widget(node, "image", "")
            node.get("properties", {}).pop("guhaiImageValue", None)
        elif kind == "VHS_LoadVideo":
            set_widget(node, "video", "")
        elif key == 138 and name == H3_MOTION:
            set_widget(node, "value", "")
        if kind.startswith("VHS_"):
            for field in ("widgets_values", "widgets_values_named"):
                values = node.get(field)
                if isinstance(values, dict):
                    values.pop("videopreview", None)
        if key in OUTPUTS[name]:
            set_widget(node, "filename_prefix", OUTPUT_ROOTS[name] + OUTPUTS[name][key])
            if name == VIDEO_DEPTH:
                set_widget(node, "save_output", True)


def export(canvas, name, schemas):
    configure_canvas(canvas, name)
    nodes = {node["id"]: node for node in canvas["nodes"]}
    if name == H3_MOTION:
        options = {key: nodes[int(node)]["mode"] == 0 for key, (node, _, _) in MOTION_SWITCHES.items()}
    else:
        method = next(key for key, (_, _, output) in DEPTH_METHODS.items() if nodes[int(output)]["mode"] == 0)
        options = {"depth_method": method}

    executable = deepcopy(canvas)
    for node in executable["nodes"]:
        if node["type"] == "Fast Groups Bypasser (rgthree)":
            node["mode"] = 2
        elif node["mode"] == 4:
            node["mode"] = 0
    graph = convert_ui_to_api(executable, schemas)
    for key, api_node in graph.items():
        node = nodes[int(key)]
        x, y = node["pos"]
        group = next((group["title"] for group in canvas["groups"]
                      if group["bounding"][0] <= x <= group["bounding"][0] + group["bounding"][2]
                      and group["bounding"][1] <= y <= group["bounding"][1] + group["bounding"][3]), None)
        if group:
            api_node.setdefault("_meta", {})["category"] = group
        if node["type"] == "VHS_LoadVideo":
            api_node["inputs"].pop("choose video to upload", None)
        elif node["type"] == "VHS_BatchManager":
            api_node["inputs"].pop("count", None)
        if node["type"] == "VHS_VideoCombine":
            _, settings = schemas[node["type"]]["input"]["required"]["format"]
            values = node["widgets_values"]
            for field, *_ in settings["formats"].get(values["format"], []):
                if field in values:
                    api_node["inputs"][field] = values[field]
    settings = {"video_tools": options}
    active = video_tool_workflow(name, graph, settings).graph
    return {"prompt": graph, "astrbot": settings}, {
        key: {field: value for field, value in node.items() if field != "_meta"}
        | {"_meta": {"title": node["_meta"]["title"]}} for key, node in active.items()
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188")
    parser.add_argument("--canvas-output", type=Path, default=ROOT / "templates")
    parser.add_argument("--api-output", type=Path)
    args = parser.parse_args()
    for name, filename in SOURCES.items():
        canvas = json.loads((args.source / filename).read_bytes())
        kinds = {node["type"] for node in canvas["nodes"]} - {"Reroute", "Fast Groups Bypasser (rgthree)"}
        schemas = {}
        for kind in sorted(kinds):
            with urlopen(args.comfy_url + "/object_info/" + quote(kind, safe=""), timeout=15) as response:
                schema = json.load(response)
            if kind not in schema:
                raise ValueError(f"ComfyUI is missing the node {kind}")
            schemas.update(schema)
        profile, api = export(canvas, name, schemas)
        atomic_write(args.canvas_output / f"{name}.json", profile_bytes(canvas))
        atomic_write(ROOT / "workflows" / f"{name}.json", profile_bytes(profile))
        if args.api_output:
            atomic_write(args.api_output / f"{name}_API.json", profile_bytes(api))
        print(f"{name}: {len(profile['prompt'])} nodes, {len(api)} active by default")


if __name__ == "__main__":
    main()
