"""Anima Role Ref KV canvas compatibility and single-task reference inputs."""

import base64
from copy import copy, deepcopy

from ..client import image_suffix
from .workflow import WorkflowError, is_link
from .workflow_fields import editable_fields, parse_field, validate_graph

ROLE_REF_TYPE = "AnimaRoleRefKVApply"
ROLE_REF_NODE = "518"
ROLE_REF_TASK_NODE = "astrbot_role_ref_kv"
ROLE_REF_BRANCH = "124"
ROLE_REF_FEATURE = {"id": "role_ref_kv", "kind": "role_ref_kv", "title": "Anima Role Ref KV"}
ROLE_REF_SLOTS = {"image": "角色参考图", "pose_image": "姿态参考图"}
ROLE_REF_DEFAULTS = {
    "adapter": "anima-role-ref-kv-v3.1.safetensors", "inject": "cond only",
    "ref_megapixels": 0.5625, "sigma": "auto", "strength": 1.0,
}

# The supplied canvas routes the main model through this switch; the API places KV
# directly on the effective model chain and uses standard upload nodes instead.
CANVAS_NODES = set(range(516, 525))
CANVAS_GROUPS = {124, 125, 126}
BASE_LINK = [263, 131, 0, 20, 0, "MODEL"]
ROLE_LINK = [263, 522, 0, 20, 0, "MODEL"]


def has_role_ref_canvas(canvas):
    links = canvas.get("links")
    return (isinstance(links, list) and ROLE_LINK in links and all(isinstance(link, list) and len(link) == 6 for link in links)
            and any(node["id"] == 518 and node["type"] == ROLE_REF_TYPE for node in canvas["nodes"]))


def update_model_outputs(canvas):
    for node in canvas["nodes"]:
        if node["id"] not in {48, 75, 131}:
            continue
        for slot, output in enumerate(node.get("outputs", [])):
            output["links"] = [link[0] for link in canvas["links"] if link[1:3] == [node["id"], slot]]


def base_anima_canvas(canvas):
    if not has_role_ref_canvas(canvas):
        return canvas
    canvas = deepcopy(canvas)
    canvas["nodes"] = [node for node in canvas["nodes"] if node["id"] not in CANVAS_NODES]
    canvas["groups"] = [group for group in canvas["groups"] if group["id"] not in CANVAS_GROUPS]
    canvas["links"] = [
        BASE_LINK.copy() if link == ROLE_LINK else link for link in canvas["links"]
        if link[1] not in CANVAS_NODES and link[3] not in CANVAS_NODES or link == ROLE_LINK
    ]
    update_model_outputs(canvas)
    return canvas


def extend_role_ref_canvas(canvas, source):
    """Restore just the known Role Ref branch on a matching older canvas."""
    links = canvas.get("links")
    if (not isinstance(links, list) or BASE_LINK not in links
            or not all(isinstance(link, list) and len(link) == 6 for link in links)
            or not has_role_ref_canvas(source)
            or CANVAS_NODES.intersection(node["id"] for node in canvas["nodes"])
            or CANVAS_GROUPS.intersection(group["id"] for group in canvas["groups"])):
        return canvas
    extra_links = [link for link in source["links"] if link[0] != 263
                   and (link[1] in CANVAS_NODES or link[3] in CANVAS_NODES)]
    if {link[0] for link in extra_links}.intersection(link[0] for link in canvas["links"]):
        return canvas
    canvas = deepcopy(canvas)
    canvas["nodes"].extend(deepcopy(node) for node in source["nodes"] if node["id"] in CANVAS_NODES)
    canvas["groups"].extend(deepcopy(group) for group in source["groups"] if group["id"] in CANVAS_GROUPS)
    canvas["links"] = [ROLE_LINK.copy() if link == BASE_LINK else link for link in canvas["links"]]
    canvas["links"].extend(deepcopy(extra_links))
    canvas["last_node_id"] = max(canvas.get("last_node_id", 0), max(CANVAS_NODES))
    canvas["last_link_id"] = max(canvas.get("last_link_id", 0), *(link[0] for link in extra_links))
    update_model_outputs(canvas)
    return canvas


def role_ref_node(canvas):
    values = ROLE_REF_DEFAULTS.copy()
    for node in canvas["nodes"]:
        if str(node["id"]) != ROLE_REF_NODE or node["type"] != ROLE_REF_TYPE:
            continue
        named = node.get("widgets_values_named")
        if isinstance(named, dict):
            values.update({key: named[key] for key in values.keys() & named.keys()})
        elif isinstance(node.get("widgets_values"), list):
            values.update(zip(ROLE_REF_DEFAULTS, node["widgets_values"], strict=False))
        break
    return {"class_type": ROLE_REF_TYPE, "inputs": values, "_meta": {"title": ROLE_REF_FEATURE["title"]}}


def role_ref_fields(canvas, schemas):
    fields = editable_fields({ROLE_REF_NODE: role_ref_node(canvas)}, schemas)
    labels = {
        "adapter": "Role Ref KV 模型", "inject": "注入方式", "ref_megapixels": "参考图像素上限（MP）",
        "sigma": "Sigma 映射", "strength": "参考强度",
    }
    for field in fields.values():
        field["label"] = labels[field["name"]]
        field["active"] = True
        field["category"] = ROLE_REF_FEATURE["title"]
    return fields


def prepare_role_ref(workflow, canvas, settings, options, schemas, limit):
    if (not isinstance(options, dict) or options.keys() - {"images", "fields"}
            or not isinstance(options.get("images"), dict) or options["images"].keys() - ROLE_REF_SLOTS.keys()):
        raise WorkflowError("Anima Role Ref KV 参考图设置无效。")
    changes = options.get("fields", {})
    strength_key = f"{ROLE_REF_NODE}.strength"
    if not isinstance(changes, dict) or changes.keys() - {strength_key}:
        raise WorkflowError("本次任务只允许修改 Anima Role Ref KV 的参考强度。")
    if not options["images"]:
        return workflow
    if ROLE_REF_TYPE not in schemas:
        raise WorkflowError("当前 ComfyUI 未注册 Anima Role Ref KV 节点。")

    graph = deepcopy(workflow.graph)
    role = role_ref_node(canvas)
    fields = role_ref_fields(canvas, schemas)
    overrides = settings.get("overrides", {})
    for key, field in fields.items():
        saved = overrides.get(key, {})
        if saved.get("class_type") == ROLE_REF_TYPE:
            value = saved["value"]
            # A task strength override replaces the workflow value during validation.
            if key not in changes:
                role["inputs"][field["name"]] = parse_field(field, value)
    if strength_key in changes:
        if strength_key not in fields:
            raise WorkflowError("当前 Anima Role Ref KV 节点没有参考强度参数。")
        role["inputs"]["strength"] = parse_field(fields[strength_key], changes[strength_key])

    main = "20" if "20" in workflow.active and graph["20"]["class_type"] == "AttentionCouplePPM" else "27"
    prior = graph.get(main, {}).get("inputs", {}).get("model")
    if not is_link(prior) or graph.get("48", {}).get("class_type") != "VAELoader":
        raise WorkflowError("当前 Anima 图缺少主采样模型或 VAE 连线。")
    model = prior
    upstream = graph.get(str(prior[0]), {})
    if upstream.get("class_type") == "ComfySwitchNode" and str(prior[0]) == "522":
        model = upstream["inputs"].get("on_false")
    elif upstream.get("class_type") == ROLE_REF_TYPE:
        model = upstream["inputs"].get("model")
    if not is_link(model):
        raise WorkflowError("当前 Anima 图缺少 Role Ref KV 的原模型连线。")
    role["inputs"].update(model=model, vae=["48", 0])
    added, uploads = {ROLE_REF_TASK_NODE: role}, {}
    for slot, encoded in options["images"].items():
        label = ROLE_REF_SLOTS[slot]
        if not isinstance(encoded, str) or len(encoded) > 4 * ((limit + 2) // 3):
            raise WorkflowError(f"{label}格式无效或超过大小限制。")
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > limit:
            raise WorkflowError(f"{label}格式无效或超过大小限制。")
        image_suffix(raw)
        key = f"{ROLE_REF_TASK_NODE}_{slot}"
        added[key] = {"class_type": "LoadImage", "inputs": {"image": "__astrbot_role_ref_pending__.png"},
                      "_meta": {"title": label}}
        role["inputs"][slot] = [key, 0]
        uploads[key] = raw
    validate_graph(added, schemas, {(node, "image") for node in uploads})
    graph.update(added)
    for key in {main, "27", "51"} & workflow.active:
        if graph[key]["inputs"].get("model") == prior:
            graph[key]["inputs"]["model"] = [ROLE_REF_TASK_NODE, 0]
    result = copy(workflow)
    result.graph = graph
    result.active = set()
    for output in result.outputs:
        result._visit(output, set())
    result.input_images = {**workflow.input_images, **uploads}
    return result
