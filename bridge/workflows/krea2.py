"""Compose the original Krea 2 processing stages for one AstrBot task."""

import json
from copy import deepcopy
from io import BytesIO
from math import isfinite

from PIL import Image

from .video_tools import sync_dynamic_combo
from .workflow import KREA2_WORKFLOW, MOODY_KREA2_WORKFLOW, Workflow, WorkflowError
from .workflow_fields import editable_fields

BRANCHES = {
    KREA2_WORKFLOW: {
        "enhance_prompt": ("扩写提示词", False, "56:55"),
        "simple_size": ("预设分辨率", False, "34:33"),
        "second_pass": ("二次采样", True, "109:100"),
        "color": ("亮度、对比度与饱和度", False, "90"),
        "grain": ("胶片颗粒", False, "82"),
        "sharpen": ("锐化", False, "91"),
        "seedvr2": ("SeedVR2 放大", False, "110:108"),
        "civitai": ("CivitAI 图片保存", True, "156:155"),
        "preview": ("返回一采预览图", False, "astrbot_base_preview"),
    },
    MOODY_KREA2_WORKFLOW: {
        "sd_upscale": ("Ultimate SD 分块放大", True, "663"),
        "color_match": ("色彩匹配", True, "832"),
        "auto_detailer": ("自动人脸修复", True, "789"),
        "skin": ("皮肤质感增强", False, "703"),
        "seedvr2": ("SeedVR2 放大与混合", True, "713"),
        "preview": ("返回基础预览图", False, "650"),
    },
}
SETTINGS = {
    KREA2_WORKFLOW: {
        "sync_seeds": ("二采沿用主种子", True, ()),
        "remote_hashes": ("使用 CivitAI 哈希查询节点", False, ()),
    },
    MOODY_KREA2_WORKFLOW: {
        "manual_base": ("手动重绘底图", "reference", ("reference", "generated")),
    },
}
POSITIVE = {KREA2_WORKFLOW: ("46", "value"), MOODY_KREA2_WORKFLOW: ("627", "text")}
REF_NODE = {KREA2_WORKFLOW: "44", MOODY_KREA2_WORKFLOW: "868"}
FINAL_NODE = {KREA2_WORKFLOW: "158", MOODY_KREA2_WORKFLOW: "732"}
LAYOUT_ONLY = {
    ("156:155", "path"), ("156:155", "filename"), ("156:155", "show_preview"),
    ("158", "filename_prefix"), ("732", "filename_prefix"), ("868", "channel"),
}
FORMAT_CHOICES = ["png", "jpeg", "jpg", "webp"]
COMBO_CHOICES = {
    "34:30": ["360p", "480p", "720p", "1080p", "1440p", "4k"],
    "34:31": ["Portrait", "Landscape"],
    "110:107": ["720p", "1080p", "1440p", "4K"],
}


class KreaWorkflow(Workflow):
    def for_reference(self, image):
        if self.name == MOODY_KREA2_WORKFLOW and image is not None:
            try:
                with Image.open(BytesIO(image)) as selected:
                    alpha = selected.convert("RGBA").getchannel("A").getextrema()
            except Image.DecompressionBombError as exc:
                raise WorkflowError("参考图像素尺寸过大。") from exc
            if alpha[0] == 255:
                raise WorkflowError("请在参考图上绘制遮罩，或选择带透明遮罩的 PNG。")
        return krea_workflow(
            self.name, self.profile_graph, self.profile_settings, self.mapping,
            changes=self.options, with_reference=image is not None,
        )


def krea_options(name, settings, changes=None):
    defaults = {key: (row[1], ()) for key, row in BRANCHES[name].items()}
    defaults.update({key: row[1:] for key, row in SETTINGS[name].items()})
    saved = settings.get("krea2", {})
    if not isinstance(saved, dict) or saved.keys() - defaults.keys():
        raise WorkflowError("Krea 2 工作流设置无效。")
    if changes is not None and (not isinstance(changes, dict) or changes.keys() - defaults.keys()):
        raise WorkflowError("Krea 2 任务设置无效。")
    options = {key: (changes or {}).get(key, saved.get(key, default)) for key, (default, _) in defaults.items()}
    for key, (default, choices) in defaults.items():
        value = options[key]
        if (choices and value not in choices) or (not choices and type(value) is not type(default)):
            raise WorkflowError(f"Krea 2 参数 {key} 无效。")
    return options


def _krea_stages(graph, options, with_reference):
    for key, choices in COMBO_CHOICES.items():
        inputs = graph[key]["inputs"]
        if inputs.get("choice") not in choices:
            raise WorkflowError("Krea 2 分辨率或横竖屏选项无效。")
        inputs["index"] = choices.index(inputs["choice"])
    if options["simple_size"]:
        graph["11"]["inputs"].update(width=["34:33", 0], height=["34:33", 1])
    if with_reference or options["enhance_prompt"]:
        text = ["56:55", 0]
        if with_reference:
            graph["56:55"]["inputs"]["image"] = ["36", 0]
    else:
        text = ["46", 0]
    graph["127:115"]["inputs"]["text"] = text
    if options["second_pass"] and options["sync_seeds"]:
        graph["109:100"]["inputs"]["seed"] = ["60", 0]
    current = ["109:99", 0] if options["second_pass"] else ["127:113", 0]
    for flag, key, field in (
        ("color", "90", "image"), ("grain", "82", "image"), ("sharpen", "91", "images"),
    ):
        if options[flag]:
            graph[key]["inputs"][field] = current
            current = [key, 0]
    if options["seedvr2"]:
        for key in ("110:103", "110:108"):
            graph[key]["inputs"]["image"] = current
        current = ["110:108", 0]
    if options["civitai"]:
        key = "156:155"
        saver = graph[key]["inputs"]
        sampler = graph["127:116"]["inputs"]
        if saver.get("extension") not in FORMAT_CHOICES:
            raise WorkflowError("图集保存格式可选 PNG、JPEG 或 WebP。")
        saver.update(images=current, positive=["156:133", 0], sampler_name=sampler["sampler_name"],
                     scheduler_name=sampler["scheduler"], modelname=graph["2"]["inputs"]["unet_name"])
        graph["156:133"]["inputs"]["string1"] = text
        graph["156:186"]["inputs"]["image"] = current
        if options["remote_hashes"]:
            saver["additional_hashes"] = ["156:153", 0]
        graph.pop("158")
    else:
        graph["158"]["inputs"]["images"] = current
        graph.pop("156:155")
    if not options["preview"]:
        graph.pop("astrbot_base_preview")


def _moody_stages(graph, options, with_reference):
    direct = with_reference and options["manual_base"] == "reference"
    current = ["609", 0]
    if not direct:
        if options["sd_upscale"]:
            current = ["663", 0]
            if options["color_match"]:
                current = ["832", 0]
        if options["auto_detailer"]:
            for key in ("789", "790"):
                graph[key]["inputs"]["image"] = current
            current = ["789", 0]
    if with_reference:
        if direct:
            current = ["868", 0]
        graph["734"]["inputs"]["image"] = current
        graph["astrbot_mask_size"]["inputs"]["resize_type.match"] = current
        current = ["734", 0]
    if options["skin"]:
        graph["703"]["inputs"]["image"] = current
        graph["711"]["inputs"]["image1"] = current
        current = ["711", 0]
    if options["seedvr2"]:
        for key in ("713", "861"):
            graph[key]["inputs"]["image"] = current
        current = ["859", 0]
    graph["732"]["inputs"]["images"] = current
    if not options["preview"] or direct:
        graph.pop("650")


def krea_workflow(name, graph, settings, mapping=None, *, changes=None, with_reference=None):
    options = krea_options(name, settings, changes)
    active = deepcopy(graph)
    compose = _krea_stages if name == KREA2_WORKFLOW else _moody_stages
    compose(active, options, with_reference)
    node, field = POSITIVE[name]
    direct = name == MOODY_KREA2_WORKFLOW and with_reference and options["manual_base"] == "reference"
    primary_seed = "60" if name == KREA2_WORKFLOW else "729" if direct else "649"
    bindings = {
        "positive": ["730.text"] if direct else [f"{node}.{field}"], "negative": [], "seed": [f"{primary_seed}.seed"],
        "image": [f"{REF_NODE[name]}.image"] if with_reference else [],
    }
    workflow = KreaWorkflow(name, {"prompt": active, "astrbot": {**settings, "node_mapping": bindings}},
                            mapping)
    workflow.graph = {key: value for key, value in workflow.graph.items() if key in workflow.active}
    final = "156:155" if name == KREA2_WORKFLOW and options["civitai"] else FINAL_NODE[name]
    workflow.outputs.sort(key=lambda key: key != final)
    workflow.profile_graph, workflow.profile_settings = graph, settings
    workflow.options = options
    workflow.task_branch_nodes = {key: (row[2],) for key, row in BRANCHES[name].items()}
    workflow.reference_bound = with_reference is not None
    workflow.prompt_optional = bool(with_reference)
    workflow.image_required = False  # Both workflows can be submitted without a reference.
    workflow.lora_selectable = bool(workflow.lora_model_nodes())
    return workflow


def krea_features(workflow):
    return [
        {"id": f"krea2.{key}", "kind": "krea2", "branch": key, "workflow_branch": key,
         "title": title, "enabled": workflow.options[key]}
        for key, (title, _, _) in BRANCHES[workflow.name].items()
    ]


def krea_execution_features(workflow):
    rows = krea_features(workflow)
    if workflow.name == KREA2_WORKFLOW and "44" in workflow.active:
        rows.append({"id": "krea2.image_prompt", "kind": "krea2", "branch": "reference",
                     "workflow_branch": "reference", "title": "图像转提示词"})
    if workflow.name == MOODY_KREA2_WORKFLOW and "868" in workflow.active:
        rows.append({"id": "krea2.manual_detailer", "kind": "krea2", "branch": "reference",
                     "workflow_branch": "reference", "title": "手动蒙版重绘"})
    return rows, {**workflow.task_branch_nodes, "reference": (REF_NODE[workflow.name],)}


def krea_fields(workflow, graph, schemas):
    fields = editable_fields(graph, schemas, v40=True, anima=False)
    for key, node in graph.items():
        if node["class_type"] != "Power Lora Loader (rgthree)":
            continue
        rows = [value for name, value in node["inputs"].items() if name.startswith("lora_")]
        fields[f"{key}.lora_stack"] = {
            "title": node["_meta"]["title"], "name": "lora_stack", "node": key, "kind": "STRING",
            "value": json.dumps(rows, ensure_ascii=False, indent=2), "multiline": True,
        }
    for identifier, field in list(fields.items()):
        node, name = field["node"], field["name"]
        if (node, name) in LAYOUT_ONLY or (node == REF_NODE[workflow.name] and name == "image"):
            del fields[identifier]
            continue
        field.update(category=graph[node].get("_meta", {}).get("category", "图像参数"),
                     active=node in workflow.active)
        if identifier == "156:155.extension":
            field["choices"] = FORMAT_CHOICES
        elif name == "choice" and node in COMBO_CHOICES:
            field.update(kind="select", choices=COMBO_CHOICES[node])
    for key, (title, _, choices) in SETTINGS[workflow.name].items():
        fields[f"krea2.{key}"] = {
            "node": "krea2", "name": key, "title": title, "label": title, "category": "流程选项", "active": True,
            "kind": "select" if choices else "BOOLEAN", "value": workflow.options[key], "choices": choices,
            **({"choice_labels": {"reference": "选中的参考图", "generated": "本次生成图"}} if choices else {}),
        }
    return fields


def krea_sync_fields(graph, fields, schemas):
    for key, node in graph.items():
        inputs = node["inputs"]
        schema = schemas.get(node["class_type"], {}).get("input", {})
        for name, spec in (schema.get("required", {}) | schema.get("optional", {})).items():
            if f"{key}.{name}" in fields and spec[0] == "COMFY_DYNAMICCOMBO_V3":
                sync_dynamic_combo(inputs, name, spec)


def save_power_loras(inputs, text):
    rows = json.loads(text)
    if not isinstance(rows, list) or len(rows) > 128:
        raise WorkflowError("LoRA 列表必须是数组，每个加载器最多 128 项。")
    for row in rows:
        if (
            not isinstance(row, dict) or not {"lora", "on", "strength"} <= row.keys() <=
            {"lora", "on", "strength", "strengthTwo"} or type(row["on"]) is not bool
            or not isinstance(row["lora"], str) or not row["lora"]
            or any(type(value) not in (float, int) or not isfinite(value) or not -100 <= value <= 100
                   for value in (row["strength"], row.get("strengthTwo", row["strength"])) if value is not None)
            or row["strength"] is None
        ):
            raise WorkflowError("LoRA 需要 lora 文件名、on 开关和 strength 强度，CLIP 强度可选。")
    for field in list(inputs):
        if field.startswith("lora_"):
            del inputs[field]
    inputs.update({f"lora_{index}": row for index, row in enumerate(rows, 1)})
