"""Task overrides for the existing Advanced V40 IP-Adapter branches."""

import base64
from copy import deepcopy

from ..client import image_suffix
from .workflow import WorkflowError
from .workflow_fields import editable_fields, parse_field, validate_graph

IP_ADAPTERS = {
    "style_composition": ("5", "118", "IPAdapterStyleComposition", ("159", "160"),
                          {"116": "风格参考图", "117": "构图参考图"},
                          "IP-Adapter Style & Composition"),
    "advanced": ("27", "175", "IPAdapterAdvanced", ("174", "183"),
                 {"173": "Advanced 参考图"}, "IP-Adapter Advanced"),
}
IP_ADAPTER_FIELDS = {
    "weight_style", "weight_composition", "expand_style", "weight", "weight_type", "combine_embeds",
    "start_at", "end_at", "embeds_scaling", "clip_name", "ipadapter_file",
}
IP_ADAPTER_TASK_FIELDS = {"weight", "weight_style", "weight_composition", "start_at", "end_at"}
IP_ADAPTER_LOADER_TYPES = {"IPAdapterModelLoader", "CLIPVisionLoader"}


def ip_adapter_fields(graph, key, schemas, *, task_only=False):
    _, apply, kind, loaders, _, _ = IP_ADAPTERS[key]
    if (graph.get(apply, {}).get("class_type") != kind or kind not in schemas
            or any(node not in graph or graph[node]["class_type"] not in schemas for node in loaders)):
        raise WorkflowError("当前工作流或 ComfyUI 缺少此 IP-Adapter 分支所需的节点。")
    fields = editable_fields({node: graph[node] for node in (apply, *loaders)}, schemas, v40=True, anima=False)
    names = IP_ADAPTER_TASK_FIELDS if task_only else IP_ADAPTER_FIELDS
    return {field: data for field, data in fields.items() if data["name"] in names}


def prepare_ip_adapters(graph, selections, schemas, limit):
    if not isinstance(selections, dict) or selections.keys() - IP_ADAPTERS.keys():
        raise WorkflowError("IP-Adapter 分支设置无效。")
    graph = deepcopy(graph)
    switches, uploads = {}, {}
    for key, row in selections.items():
        branch, apply, _, loaders, slots, _ = IP_ADAPTERS[key]
        switches[branch] = row is not None
        if row is None:
            continue
        if not isinstance(row, dict) or row.keys() - {"fields", "images"}:
            raise WorkflowError("IP-Adapter 参数格式无效。")
        changes, images = row.get("fields", {}), row.get("images", {})
        fields = ip_adapter_fields(graph, key, schemas)
        if not isinstance(changes, dict) or changes.keys() - fields.keys() or not isinstance(images, dict) or images.keys() - slots.keys():
            raise WorkflowError("IP-Adapter 参数或参考图槽无效。")
        for name, value in changes.items():
            field = fields[name]
            graph[field["node"]]["inputs"][field["name"]] = parse_field(field, value)
        inputs = graph[apply]["inputs"]
        if not 0 <= inputs["start_at"] <= inputs["end_at"] <= 1:
            raise WorkflowError("IP-Adapter 开始与结束比例须按顺序填写 0 到 1。")
        validate_graph({node: graph[node] for node in loaders}, schemas)
        for node, title in slots.items():
            if node not in images:
                if graph.get(node, {}).get("inputs", {}).get("image") in {
                    "", None, "load_style.png", "load_composition.png", "load_advanced.png",
                }:
                    raise WorkflowError(f"请选择{title}，或先在工作流设置保存参考图。")
                continue
            data = images[node]
            if not isinstance(data, str) or len(data) > 4 * ((limit + 2) // 3):
                raise WorkflowError(f"{title}格式无效或超过大小上限。")
            raw = base64.b64decode(data, validate=True)
            if not raw or len(raw) > limit or graph.get(node, {}).get("class_type") != "LoadImage":
                raise WorkflowError(f"{title}格式无效或超过大小上限。")
            image_suffix(raw)
            graph[node]["inputs"]["image"] = "__astrbot_ip_adapter_pending__.png"
            uploads[node] = raw
    return graph, switches, uploads
