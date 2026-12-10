"""Assemble the AusBoss MOSS-Image canvas branches for the ComfyUI API."""

import json
from copy import deepcopy
from math import isfinite

from .krea2 import power_lora_fields
from .video_tools import sync_dynamic_combo
from .workflow import MOSS_AUSBOSS_WORKFLOW, Workflow, WorkflowError
from .workflow_fields import combo_options, editable_fields, resolve_model_choice

SEEDVR2_DIT = "seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors"
SEEDVR2_VAE = "ema_vae_fp16.safetensors"
SEEDVR2_FIELDS = {"105:110", "105:116", "106", "107"}
SPEED_LOADERS = ("moss_speed_8", "moss_speed_4")
MODE_CHOICES = {"text": "文生图", "redraw": "参考图重绘", "replace": "局部换字"}
STEP_CHOICES = {"50": "50 步 · 标准", "8": "8 步 · 加速", "4": "4 步 · 加速"}
FLAGS = {"auto_prompt": "自动扩写", "layout_boxes": "布局框", "upscale": "SeedVR2 放大", "compare": "参考图对照"}
DEFAULTS = {"mode": "text", "steps_preset": "8", **dict.fromkeys(FLAGS, False)}
BOX_KEYS = {"x", "y", "w", "h", "angle", "type", "text", "desc", "palette"}


def moss_options(settings, changes=None):
    stored = settings.get("moss", {})
    for row in (stored, changes if changes is not None else {}):
        if not isinstance(row, dict) or row.keys() - DEFAULTS.keys():
            raise WorkflowError("MOSS 工作流选项无效。")
    options = {**DEFAULTS, **stored, **(changes or {})}
    if options["mode"] not in tuple(MODE_CHOICES) or options["steps_preset"] not in tuple(STEP_CHOICES):
        raise WorkflowError("请选择有效的 MOSS 生成模式及采样档。")
    if any(type(options[key]) is not bool for key in FLAGS):
        raise WorkflowError("MOSS 开关参数无效。")
    return options


def layout_text(value):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or value.keys() != {"v", "boxes"} or type(value["v"]) is not int or value["v"] != 1:
        raise WorkflowError("布局格式应为 v1 布局框。")
    if not isinstance(value["boxes"], list) or len(value["boxes"]) > 64:
        raise WorkflowError("最多可绘制 64 个布局框。")
    for box in value["boxes"]:
        if (
            not isinstance(box, dict) or box.keys() - BOX_KEYS or box.get("type") not in ("obj", "text")
            or any(type(box.get(k)) not in (int, float) or not 0 <= box[k] <= 1 for k in ("x", "y", "w", "h"))
            or box["w"] <= 0 or box["h"] <= 0 or box["x"] + box["w"] > 1.000001 or box["y"] + box["h"] > 1.000001
            or type(box.get("angle", 0)) not in (int, float) or not -360 <= box.get("angle", 0) <= 360
            or any(not isinstance(box.get(k, ""), str) for k in ("text", "desc"))
            or not isinstance(box.get("palette", []), list) or len(box.get("palette", [])) > 5
            or any(not isinstance(color, str) or len(color) > 32 for color in box.get("palette", []))
        ):
            raise WorkflowError("布局框的位置、角度、文字或颜色无效。")
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def moss_plugin_graph(graph):
    graph = dict(graph)
    if graph["13"]["class_type"] != "SaveImage":
        graph["13"] = {**graph["13"], "class_type": "SaveImage", "inputs": {
            "images": graph["13"]["inputs"]["images"], "filename_prefix": "real/unevaluate/SFW/moss_image_ausboss",
        }}
    if graph.get("105:116", {}).get("class_type") != "SeedVR2PostProcessing":
        return graph
    encode, decode = (graph[key]["inputs"] for key in ("105:112", "105:115"))
    scale = graph["105:110"]["inputs"].get("scale_factor", 2)
    color = graph["105:116"]["inputs"].get("color_correction_method", "lab")
    obsolete = {f"105:{key}" for key in range(111, 116)}
    graph = {key: node for key, node in graph.items() if key not in obsolete}

    def upscale_node(kind, title, **inputs):
        return {"class_type": kind, "inputs": inputs, "_meta": {"title": title, "category": "SeedVR2 放大"}}

    graph.update({
        "106": upscale_node("SeedVR2LoadDiTModel", "SeedVR2 扩散模型", model=SEEDVR2_DIT,
                            device="cuda:0", blocks_to_swap=36, swap_io_components=False,
                            offload_device="cpu", cache_model=False, attention_mode="sdpa"),
        "107": upscale_node("SeedVR2LoadVAEModel", "SeedVR2 VAE", model=SEEDVR2_VAE, device="cuda:0",
                            encode_tiled=True, encode_tile_size=encode["tile_size"], encode_tile_overlap=encode["overlap"],
                            decode_tiled=True, decode_tile_size=decode["tile_size"], decode_tile_overlap=decode["overlap"],
                            tile_debug="false", offload_device="cpu", cache_model=False),
        "105:110": upscale_node("PrimitiveFloat", "放大倍率", value=scale),
        "moss_seedvr2_size": upscale_node("GetImageSize", "原图尺寸", image=["39:30", 0]),
        "moss_seedvr2_resolution": upscale_node(
            "ComfyMathExpression", "放大短边", expression="min(16384, max(16, floor(min(a, b) * c / 2) * 2))",
            **{"values.a": ["moss_seedvr2_size", 0], "values.b": ["moss_seedvr2_size", 1], "values.c": ["105:110", 0]},
        ),
        "moss_seedvr2_seed": upscale_node(
            "ComfyMathExpression", "SeedVR2 种子", expression="a % 4294967296", **{"values.a": ["4", 0]},
        ),
        "105:116": upscale_node(
            "SeedVR2VideoUpscaler", "SeedVR2 放大", image=["39:30", 0], dit=["106", 0], vae=["107", 0],
            seed=["moss_seedvr2_seed", 1], resolution=["moss_seedvr2_resolution", 1],
            max_resolution=0, batch_size=1, uniform_batch_size=False, color_correction=color, offload_device="cpu",
        ),
    })
    return graph


class MossWorkflow(Workflow):
    def lora_model_nodes(self):
        # The SeedVR2 model has a separate sampler and must not receive MOSS LoRAs.
        return ["39:29"]

    def for_task(self, changes, layout, image):
        workflow = moss_workflow(self.profile_graph, self.profile_settings, self.mapping, changes=changes, layout=layout)
        if workflow.image_required != (image is not None):
            raise WorkflowError("请先选择一张参考图。" if workflow.image_required else "使用参考图时请选择「参考图重绘」或「局部换字」。")
        if workflow.options["mode"] == "replace" and not json.loads(workflow.graph["71"]["inputs"]["layout"])["boxes"]:
            raise WorkflowError("请先框选要换字的位置。")
        return workflow


def moss_workflow(graph, settings, mapping=None, *, changes=None, layout=None):
    options = moss_options(settings, changes)
    graph = moss_plugin_graph(graph)
    active = deepcopy(graph)
    mode, preset = options["mode"], options["steps_preset"]
    picture = mode != "text"
    if preset != "50":
        active["11"]["inputs"]["model"] = [f"moss_speed_{preset}", 0]
    model = ["moss_loras", 0]
    size = (["5", 0], ["5", 1])
    latent, prompt, denoise = ["5", 2], ["3", 0], ["39:147", 0]
    if options["auto_prompt"] or mode == "redraw":
        inputs = active["41:22"]["inputs"]
        if mode == "redraw":
            inputs.update(prompt=["41:20", 0], image=["6", 0])
        else:
            inputs["prompt"] = ["41:18", 0]
            inputs.pop("image", None)
        prompt = ["41:22", 0]
    boxes = active["71"]["inputs"]
    if layout is not None:
        boxes["layout"] = layout_text(layout)
    if picture:
        boxes["background"] = ["6", 3]
    box_size = size
    if mode == "redraw":
        latent, denoise = ["144:142", 0], ["145", 0]
        box_size = (["144:143", 0], ["144:143", 1])
    elif mode == "replace":
        latent, prompt, model = ["120:130", 0], ["120:127", 0], ["120:131", 0]
    if options["layout_boxes"] and mode != "replace":
        active["39:74"]["inputs"].update(prompt=prompt, width=box_size[0], height=box_size[1])
        prompt = ["39:74", 0]
    active["15"]["inputs"]["text"] = prompt
    active["39:76"]["inputs"]["text"] = prompt
    active["39:79"]["inputs"]["model"] = model
    sampler = active["39:29"]["inputs"]
    sampler.update(latent_image=latent, denoise=denoise, steps=[{"50": "39:97", "8": "39:98", "4": "39:99"}[preset], 0],
                   cfg=["39:102" if preset == "50" else "39:103", 0])
    image = ["121:132", 0] if mode == "replace" else ["39:30", 0]
    if options["upscale"]:
        active["moss_seedvr2_size"]["inputs"]["image"] = image
        active["105:116"]["inputs"]["image"] = image
        image = ["105:116", 0]
    active["13"]["inputs"]["images"] = image
    bindings = {"positive": [] if mode == "replace" else ["3.text"], "negative": ["39:77.text"],
                "seed": ["4.seed"], "image": ["6.image"] if picture else []}
    workflow = MossWorkflow(
        MOSS_AUSBOSS_WORKFLOW, {"prompt": active, "astrbot": {**settings, "node_mapping": bindings}},
        mapping, require_prompt=mode != "replace",
    )
    workflow.execution_outputs = [*workflow.outputs, "15"]
    if picture and options["compare"]:
        workflow.graph["54"]["inputs"]["image_b"] = image
        workflow.execution_outputs.append("54")
    for key in workflow.execution_outputs:
        workflow._visit(key, set())
    workflow.graph = {key: node for key, node in workflow.graph.items() if key in workflow.active}
    workflow.prompt_optional = picture
    workflow.profile_graph, workflow.profile_settings, workflow.options = graph, settings, options
    return workflow


def moss_task_controls(workflow):
    graph, options = workflow.profile_graph, workflow.options
    return {
        "options": options, "modes": MODE_CHOICES, "steps": STEP_CHOICES, "flags": FLAGS,
        "width": graph["5"]["inputs"]["width"], "height": graph["5"]["inputs"]["height"],
        "layout": json.loads(graph["71"]["inputs"]["layout"]),
    }


def resolve_moss_speed_models(graph, schemas):
    spec = schemas.get("LoraLoaderModelOnly", {}).get("input", {}).get("required", {}).get("lora_name")
    choices = combo_options(spec)
    for key in SPEED_LOADERS:
        if key in graph:
            inputs = graph[key]["inputs"]
            inputs["lora_name"] = resolve_model_choice(inputs["lora_name"], choices)


def moss_fields(workflow, graph, schemas):
    fields = editable_fields(graph, schemas, v40=True, anima=False)
    fields.update(power_lora_fields(workflow, graph))
    # A quick preset's compatible LoRA is still editable before activating it.
    for key in SPEED_LOADERS:
        field = fields.get(f"{key}.lora_name")
        if field and field["choices"] is not None:
            field["value"] = resolve_model_choice(field["value"], field["choices"])
            if field["value"] not in field["choices"]:
                field["choices"] = [field["value"], *field["choices"]]
    for key in ("6.image", "3.text"):
        fields.pop(key, None)
    for field in fields.values():
        node = field["node"]
        field["category"] = graph[node]["_meta"]["category"]
        field["active"] = node in workflow.active or node in SEEDVR2_FIELDS
        if field["name"] in {"layout", "loras"}:
            field["multiline"] = True
    for key, label in (("106.model", "扩散模型"), ("107.model", "VAE"), ("105:110.value", "放大倍率")):
        if key in fields:
            fields[key]["label"] = label
    if "105:110.value" in fields:
        fields["105:110.value"]["min"] = 1
    for key in tuple(fields):
        if fields[key]["node"].startswith("moss_seedvr2_"):
            del fields[key]
    for key, title, choices in (
        ("mode", "生成模式", MODE_CHOICES), ("steps_preset", "采样档", STEP_CHOICES),
        *((key, title, {}) for key, title in FLAGS.items()),
    ):
        fields[f"moss.{key}"] = {
            "node": "moss", "name": key, "title": title, "label": title, "category": "流程选项",
            "kind": "select" if choices else "BOOLEAN", "choices": list(choices), "choice_labels": choices,
            "value": workflow.options[key], "active": True,
        }
    return fields


def moss_sync(graph, changes, schemas):
    graph["71"]["inputs"]["layout"] = layout_text(graph["71"]["inputs"]["layout"])
    loras = json.loads(graph["11"]["inputs"]["loras"])
    if not isinstance(loras, list) or len(loras) > 128 or any(
        not isinstance(row, dict) or not isinstance(row.get("name"), str) or type(row.get("enabled")) is not bool
        or any(type(value) not in (int, float) or not isfinite(value)
               for value in (row.get("strength", 1), row.get("strength_clip", 1)))
        for row in loras
    ):
        raise WorkflowError("AusBoss LoRA 列表格式无效。")
    for key in ("41:22", "120:126"):
        if f"{key}.sampling_mode" in changes:
            inputs = graph[key]["inputs"]
            sync_dynamic_combo(inputs, "sampling_mode", schemas["TextGenerate"]["input"]["required"]["sampling_mode"])
