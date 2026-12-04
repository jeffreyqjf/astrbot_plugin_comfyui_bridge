"""Build the motion-transfer and video-depth graphs for one workbench task."""

import re
from copy import deepcopy

from .workflow import H3_MOTION, VIDEO_DEPTH, Workflow, WorkflowError, is_link
from .workflow_fields import combo_options, editable_fields

DEPTH_METHODS = {
    "reshot": ("ReShot（推荐）", "127", "126"),
    "video_depth_anything": ("Video Depth Anything", "130", "134"),
}
MOTION_MEDIA = {
    "rgb": ("5402", "video", "RGB 原视频", True),
    "depth": ("6542", "video", "深度视频", True),
    "image1": ("264", "image", "参考图 1", True),
    "image2": ("6406", "image", "参考图 2", True),
    "image3": ("6419", "image", "参考图 3", False),
}
MOTION_SWITCHES = {
    "sage_attention": ("143", "SageAttention 补丁", True),
    "attention_backend": ("213", "自选 Attention 后端", False),
    "low_vram": ("5398", "低显存 Attention", True),
    "chunk_ffn": ("5399", "分块 FFN", True),
    "sampling_preview": ("6538", "采样过程预览", False),
    "first_pass_preview": ("8084", "首段一采视频", True),
    "second_pass_preview": ("6533", "首段二采视频", True),
}
OUTPUT_ROOTS = {H3_MOTION: "videos/minimax_h3_motion_transfer/", VIDEO_DEPTH: "videos/video_depth/"}
VIDEO_UPLOAD = re.compile(r"astrbot_bridge/astrbot_video_[0-9a-f]{64}\.(?:mp4|webm|mkv|mov|gif)")
FIELD_LABELS = {
    "force_rate": "读取帧率",
    "custom_width": "读取宽度",
    "custom_height": "读取高度",
    "frame_load_cap": "最大读取帧数",
    "skip_first_frames": "跳过开头帧数",
    "select_every_nth": "每隔 N 帧取样",
    "frames_per_batch": "每批帧数",
    "frame_rate": "输出帧率",
    "loop_count": "循环次数",
    "pix_fmt": "像素格式",
    "crf": "编码质量（CRF）",
    "save_metadata": "保存参数元数据",
    "trim_to_audio": "按音轨裁切",
    "pingpong": "往返播放",
    "save_output": "永久保存视频",
    "fit_to": "适配尺寸",
    "clip_percent": "深度裁剪比例",
    "invert": "反相",
    "gamma": "Gamma",
    "colormap": "深度色图",
    "ref_image_size": "参考图尺寸",
    "shift_video": "视频 Sigma Shift",
    "shift_audio": "音频 Sigma Shift",
}


class VideoToolWorkflow(Workflow):
    prompt_optional = True

    def prepare(self, *args, **kwargs):
        if not self.media_bound:
            raise WorkflowError("请在「新建任务 → 简易添加」选择素材后提交此工作流。")
        return super().prepare(*args, **kwargs)


def video_tool_workflow(name, graph, settings, mapping=None, *, media=None, depth_method=None):
    if not isinstance(settings, dict) or not isinstance(settings.get("video_tools", {}), dict):
        raise WorkflowError("视频工作流配置无效。")
    options = settings.get("video_tools", {})
    graph = deepcopy(graph)
    if name == VIDEO_DEPTH:
        method = depth_method if depth_method is not None else options.get("depth_method", "reshot")
        if not isinstance(method, str) or method not in DEPTH_METHODS:
            raise WorkflowError("请选择有效的深度处理方式。")
        _, loader, output = DEPTH_METHODS[method]
        graph.pop("134" if output == "126" else "126", None)
        media_fields = {"source": (loader, "video", "源视频", True)}
        positive, outputs = [], [output]
    else:
        switches = {key: options.get(key, default) for key, (_, _, default) in MOTION_SWITCHES.items()}
        if any(type(enabled) is not bool for enabled in switches.values()):
            raise WorkflowError("动作迁移分支设置无效。")
        outputs = ["6303"]
        for key, (node, _, _) in MOTION_SWITCHES.items():
            if key.endswith("pass_preview"):
                if switches[key]:
                    outputs.append(node)
                else:
                    graph.pop(node, None)
            elif not switches[key]:
                source = graph.pop(node)["inputs"]["model"]
                for target in graph.values():
                    for field, value in target["inputs"].items():
                        if value == [node, 0]:
                            target["inputs"][field] = source[:]
        if not media or "image3" not in media:
            graph.pop("6419", None)
            for node in ("261", "6001"):
                graph[node]["inputs"].pop("ref_images.ref_image_2", None)
        media_fields = MOTION_MEDIA
        positive = ["138.value"]

    if media is not None:
        if not isinstance(media, dict) or media.keys() - media_fields.keys():
            raise WorkflowError("视频任务素材格式无效。")
        for key, (node, field, title, required) in media_fields.items():
            if key in media:
                graph[node]["inputs"][field] = media[key]
            elif required:
                raise WorkflowError(f"请选择{title}。")

    for key in outputs:
        prefix = graph[key]["inputs"]["filename_prefix"]
        if (not isinstance(prefix, str) or not prefix.startswith(OUTPUT_ROOTS[name])
                or any(part in {"", ".", ".."} or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
                       for part in prefix.split("/"))):
            raise WorkflowError(f"视频输出前缀必须位于 {OUTPUT_ROOTS[name]} 下。")
    settings = {**settings, "node_mapping": {"positive": positive, "negative": [], "seed": [], "image": []}}
    workflow = VideoToolWorkflow(name, {"prompt": graph, "astrbot": settings}, mapping, require_prompt=False)
    workflow.graph = {key: node for key, node in workflow.graph.items() if key in workflow.active}
    workflow.outputs = outputs
    workflow.kind = "video_to_video"
    workflow.media_bound = media is not None
    workflow.media_fields = media_fields
    workflow.depth_method = method if name == VIDEO_DEPTH else None
    return workflow


def task_media_spec(workflow):
    return {
        "slots": [{"id": key, "kind": field, "label": title, "required": required}
                  for key, (_, field, title, required) in workflow.media_fields.items()],
        **({"method": workflow.depth_method, "methods": {key: spec[0] for key, spec in DEPTH_METHODS.items()}}
           if workflow.depth_method else {}),
    }


def vhs_format_specs(schemas, inputs):
    spec = schemas.get("VHS_VideoCombine", {}).get("input", {}).get("required", {}).get("format")
    if not spec:
        return {}
    return {name: (kind, options[0] if options else {}) for name, kind, *options in
            spec[1].get("formats", {}).get(inputs["format"], []) if kind != "hidden"}


def sync_video_output_widgets(graph, schemas, changes):
    for key, node in graph.items():
        kind = node["class_type"]
        inputs = node["inputs"]
        if kind == "VHS_VideoCombine" and f"{key}.format" in changes:
            specs = vhs_format_specs(schemas, inputs)
            for name, value in fields_with_defaults(specs).items():
                choices = combo_options(specs[name])
                if name not in inputs or (choices and inputs[name] not in choices):
                    inputs[name] = value
        elif kind == "SaveVideo":
            schema = schemas.get(kind, {}).get("input", {}).get("required", {}).get("format")
            if schema and any(field == f"{key}.format" or field.startswith(f"{key}.format.") for field in changes):
                sync_dynamic_combo(inputs, "format", schema)


def sync_dynamic_combo(inputs, name, spec):
    if spec[0] != "COMFY_DYNAMICCOMBO_V3":
        return
    options = spec[1]["options"]
    key = inputs.get(name)
    selected = next((item for item in options if item["key"] == key), options[0])
    inputs[name] = selected["key"]
    groups = selected["inputs"]
    fields = groups.get("required", {}) | groups.get("optional", {})
    for child in list(inputs):
        if child.startswith(name + ".") and child[len(name) + 1:].split(".")[0] not in fields:
            del inputs[child]
    for child, child_spec in fields.items():
        field = f"{name}.{child}"
        if child_spec[0] == "COMFY_DYNAMICCOMBO_V3":
            sync_dynamic_combo(inputs, field, child_spec)
            continue
        choices = combo_options(child_spec)
        if field not in inputs or (choices and inputs[field] not in choices):
            options = child_spec[1] if len(child_spec) > 1 else {}
            inputs[field] = options.get("default", choices[0] if choices else 0)


def fields_with_defaults(specs):
    return {name: options.get("default", kind[0] if isinstance(kind, list) else
                              {"INT": 0, "FLOAT": 0, "BOOLEAN": False, "STRING": ""}.get(kind))
            for name, (kind, options) in specs.items()}


def video_tool_fields(workflow, graph, settings, schemas):
    fields = editable_fields(graph, schemas, anima=False)
    for key, node in graph.items():
        if node["class_type"] != "VHS_VideoCombine":
            continue
        inputs = node["inputs"]
        specs = vhs_format_specs(schemas, inputs)
        if specs:
            values = {name: inputs.get(name, default) for name, default in fields_with_defaults(specs).items()}
            fields.update(editable_fields(
                {key: {**node, "inputs": values}},
                {"VHS_VideoCombine": {"input": {"optional": specs}}}, anima=False,
            ))
    for label, field in list(fields.items()):
        key, name = field["node"], field["name"]
        kind = graph[key]["class_type"]
        if (kind, name) in {("LoadImage", "image"), ("VHS_LoadVideo", "video")} or is_link(graph[key]["inputs"].get(name)):
            del fields[label]
        else:
            field["active"] = key in workflow.active
            field["category"] = graph[key].get("_meta", {}).get("category", "视频参数")
            if name in FIELD_LABELS:
                field["label"] = FIELD_LABELS[name]
    if workflow.name == VIDEO_DEPTH:
        fields["video_tools.depth_method"] = {
            "node": "video_tools", "name": "depth_method", "title": "深度处理方式", "label": "深度处理方式",
            "category": "基础设置", "choice_labels": {key: value[0] for key, value in DEPTH_METHODS.items()},
            "kind": "select", "choices": list(DEPTH_METHODS), "value": workflow.depth_method, "active": True,
        }
    else:
        options = settings.get("video_tools", {})
        for key, (_, title, default) in MOTION_SWITCHES.items():
            fields[f"video_tools.{key}"] = {
                "node": "video_tools", "name": key, "title": title, "label": title, "category": "分支设置",
                "kind": "BOOLEAN", "value": options.get(key, default), "active": True,
            }
    return fields
