"""Describe and edit the supported inputs of an archived image execution graph."""

import asyncio
import base64
import hashlib
from io import BytesIO

from PIL import Image, ImageOps

from ..client import image_suffix
from ..image_archive import REVIEW_STATES
from ..workflows.controlnet import CONTROL_BRANCH_TITLES, CONTROL_BRANCHES, controlnet_adjustments
from ..workflows.illustrious import lora_loader_files
from ..workflows.workflow import Workflow, WorkflowError, is_link, seed_field_max
from ..workflows.workflow_fields import combo_options, editable_fields, parse_field, widget_specs
from ..workflows.workflow_store import profile_bytes, workflow_revision
from .mask_image import MASK_PIXELS, apply_mask

BASIC_FIELDS = {"width", "height", "batch_size"}
MODEL_FIELDS = {
    "ckpt_name", "unet_name", "vae_name", "clip_name", "clip_name1", "clip_name2", "clip_name3",
    "upscale_model", "upscale_model_name", "lora_name", "strength_model", "strength_clip",
}
CONTROL_FIELDS = {
    "control_net_name", "strength", "start_percent", "end_percent", "preprocessor", "resolution",
    "detect_body", "detect_hand", "detect_face",
}
ADVANCED_FIELDS = {
    "steps", "start_at_step", "end_at_step", "cfg", "sampler_name", "scheduler", "denoise",
    "guide_size", "max_size", "feather", "noise_mask", "force_inpaint", "cycle",
    "upscale_by", "scale_by", "rescale_factor", "tile_width", "tile_height", "tile_padding",
    "mask_blur", "seam_fix_mode", "seam_fix_denoise", "seam_fix_width", "seam_fix_mask_blur",
    "seam_fix_padding", "detect_threshold", "bbox_threshold", "bbox_dilation", "bbox_crop_factor",
}
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
MAX_INPUTS = 4


class ImageTaskCopy:
    def __init__(self, studio):
        self.studio = studio
        self.service = studio.service

    def images(self, workflow, graph):
        controls = {branch.image: key for key, branch in CONTROL_BRANCHES.get(workflow, {}).items()
                    if branch.apply in graph}
        masks = {str(value[0]) for node in graph.values()
                 for value in node["inputs"].values() if is_link(value) and value[1] == 1}
        result = {}
        for key, node in graph.items():
            ref = self.service.replay_image_ref(node, key)
            if ref is None:
                continue
            branch = controls.get(key)
            title = CONTROL_BRANCH_TITLES[branch] if branch else (
                "遮罩图" if node["class_type"] == "LoadImageMask" else "参考图"
            )
            result[key] = {
                "id": key, "title": f"{title} · #{key}", "filename": ref["filename"],
                "mask": not branch and node["class_type"] == "LoadImage" and key in masks,
                "control": bool(branch),
            }
        return result

    @staticmethod
    def prompt_fields(trace, graph):
        saved = trace.get("prompt_fields")
        saved = saved if isinstance(saved, dict) else {}
        prompts = {}
        for role, label in (("positive", "正向提示词"), ("negative", "负向提示词")):
            rows = saved.get(role)
            if not isinstance(rows, list):
                continue
            for pair in rows:
                if (isinstance(pair, list) and len(pair) == 2 and all(isinstance(value, str) for value in pair)
                        and isinstance(graph.get(pair[0], {}).get("inputs", {}).get(pair[1]), str)):
                    prompts[tuple(pair)] = label
        if not prompts:
            for key, node in graph.items():
                if node["class_type"] in Workflow.ENCODERS:
                    for name in ("text", "text_g", "text_l"):
                        if isinstance(node["inputs"].get(name), str):
                            prompts[key, name] = "提示词"
        return prompts

    async def form(self, trace, graph):
        prompts = self.prompt_fields(trace, graph)
        seeds = set(self.service._replay_seed_fields(trace["workflow"], graph, trace.get("seed_fields")))
        dimensions = {}
        for node in graph.values():
            for name in BASIC_FIELDS:
                value = node["inputs"].get(name)
                if is_link(value) and value[1] == 0:
                    key = str(value[0])
                    source = graph.get(key, {})
                    if source.get("class_type") in {"PrimitiveInt", "easy int", "INTConstant"}:
                        dimensions[key, "value"] = {"width": "宽度", "height": "高度", "batch_size": "批量"}[name]
        controls = {node: CONTROL_BRANCH_TITLES[key]
                    for key, branch in CONTROL_BRANCHES.get(trace["workflow"], {}).items() if branch.apply in graph
                    for node in (branch.apply, branch.loader, branch.preprocessor, branch.switch)}
        filtered = {}
        for key, node in graph.items():
            inputs = {name: value for name, value in node["inputs"].items()
                      if (key, name) in dimensions or self.allowed(key, node["class_type"], name, prompts, seeds, controls)}
            if inputs:
                filtered[key] = {**node, "inputs": inputs}
        stack = self.lora_stack(graph)
        needed = {node["class_type"] for node in filtered.values()}
        if stack:
            needed.add("LoraLoader")
        schemas = await self.service.client.node_schemas(needed, cached=True)
        filtered = {key: node for key, node in filtered.items() if not schemas.get(node["class_type"], {}).get("api_node")}
        fields = editable_fields(filtered, schemas, anima=False)
        paths = {}
        for key, node in filtered.items():
            for name, value in node["inputs"].items():
                identity = f"{key}.{name}"
                if (key, name) in prompts:
                    fields[identity] = {"node": key, "name": name, "label": prompts[key, name],
                                        "kind": "STRING", "value": value, "multiline": True, "active": True,
                                        "title": node["class_type"]}
                if (key, name) in seeds:
                    field = fields.setdefault(identity, {"node": key, "name": name, "kind": "INT", "active": True,
                                                         "title": node["class_type"]})
                    maximum = seed_field_max(node, name)
                    field.update(is_seed=True, kind="INT", label="种子", value=str(value), min=0,
                                 max=min(field["max"], maximum) if field.get("max") is not None else maximum)
                if identity in fields:
                    if (key, name) in dimensions:
                        fields[identity]["label"] = dimensions[key, name]
                    paths[identity] = (key, (name,))
        loader = schemas.get("LoraLoader", {})
        choices = combo_options(widget_specs(loader, {})[0].get("lora_name")) or []
        for node, path, name, label, value in stack:
            if schemas.get(graph[node]["class_type"], {}).get("api_node"):
                continue
            identity = ".".join((node, *map(str, path)))
            kind = "select" if name == "lora_name" else "FLOAT"
            if kind == "select" and not choices:
                continue
            fields[identity] = {"node": node, "name": name, "label": label, "kind": kind,
                                "choices": choices if kind == "select" else None,
                                "value": value, "min": -100, "max": 100, "active": True,
                                "title": graph[node]["class_type"]}
            paths[identity] = (node, path)

        families = {}
        for identity, field in fields.items():
            node, path = paths[identity]
            key = (node, field["name"])
            field["id"] = identity
            if key in prompts:
                field["prompt_role"] = {"正向提示词": "positive", "负向提示词": "negative"}.get(prompts[key], "unknown")
            if field["name"] in {"lora_name", "strength_model", "strength_clip"}:
                field["lora_slot"] = ".".join((node, *map(str, path[:-1])))
            field["group"] = (
                "basic" if key in prompts or key in seeds or key in dimensions or field["name"] in BASIC_FIELDS else
                "control" if node in controls or "ControlNet" in graph[node]["class_type"] else
                "model" if field["name"] in MODEL_FIELDS else "advanced"
            )
            if node in controls:
                field["title"] = controls[node]
            if field["name"] == "lora_name" and field["kind"] == "select":
                await self.label_loras(field, families)

        return fields, paths

    @staticmethod
    def allowed(node, kind, name, prompts, seeds, controls):
        return ((node, name) in prompts or (node, name) in seeds
                or name in BASIC_FIELDS | MODEL_FIELDS | ADVANCED_FIELDS
                or (node in controls or "ControlNet" in kind) and name in CONTROL_FIELDS
                or kind == "ModelPatchLoader" and name == "name")

    @staticmethod
    def lora_stack(graph):
        for key, node in graph.items():
            inputs = node["inputs"]
            stack = inputs.get("loras")
            path = ("loras", "__value__") if isinstance(stack, dict) else ("loras",)
            if isinstance(stack, dict):
                stack = stack.get("__value__")
            if isinstance(stack, list):
                for index, row in enumerate(stack):
                    if isinstance(row, dict) and row.get("active") and isinstance(row.get("name"), str):
                        yield key, (*path, index, "name"), "lora_name", f"LoRA {index + 1}", row["name"]
                        for leaf, field, label in (("strength", "strength_model", "模型强度"),
                                                   ("clipStrength", "strength_clip", "CLIP 强度")):
                            if type(row.get(leaf)) in (float, int):
                                yield key, (*path, index, leaf), field, f"LoRA {index + 1} · {label}", row[leaf]
            if node["class_type"] == "Power Lora Loader (rgthree)":
                for name, row in inputs.items():
                    if name.startswith("lora_") and isinstance(row, dict) and row.get("on") and isinstance(row.get("lora"), str):
                        yield key, (name, "lora"), "lora_name", name, row["lora"]
                        for leaf, field, label in (("strength", "strength_model", "模型强度"),
                                                   ("strengthTwo", "strength_clip", "CLIP 强度")):
                            if type(row.get(leaf)) in (float, int):
                                yield key, (name, leaf), field, f"{name} · {label}", row[leaf]

    async def label_loras(self, field, families):
        path = field["value"].replace("\\", "/") if isinstance(field["value"], str) else ""
        family, slash, _ = path.partition("/")
        if not slash:
            return
        if family not in families:
            try:
                catalog = await self.studio.lora_catalog_for(family)
                rows = await asyncio.to_thread(catalog.task_catalog)
                families[family] = {row["filename"]: row for row in rows.values()}
            except (OSError, ValueError):
                families[family] = {}
        entries = families[family]
        if not entries:
            return
        current = entries.get(path)
        categories = {"C": "人物", "S": "风格", "O": "其他"}
        if current:
            field["label"] = f"{categories[current['category']]} LoRA" if "label" not in field else (
                f"{field['label']} · {categories[current['category']]}"
            )
        field["choices"] = [choice for choice in field["choices"] if not isinstance(choice, str)
                            or choice.replace("\\", "/").startswith(family + "/")]
        field["choice_labels"] = {
            choice: f"{row['number']} · {row['title']}" for choice in field["choices"] if isinstance(choice, str)
            and (row := entries.get(choice.replace("\\", "/")))
        }

    @staticmethod
    def revision(trace, graph):
        return workflow_revision(profile_bytes({"id": trace["id"], "graph": graph}))

    @staticmethod
    def lora_targets(graph):
        # Replay already contains only ancestors of the selected output.
        return [node["inputs"] for node in graph.values()
                if node["class_type"] in {
                    "KSampler", "KSamplerAdvanced", "SamplerCustom", "ClownsharKSampler_Beta",
                    "BasicGuider", "CFGGuider", "DualCFGGuider", "ToBasicPipe", "ToDetailerPipe",
                    "UltimateSDUpscale", "DetailerForEach", "FaceDetailer",
                } and is_link(node["inputs"].get("model"))
                and {"positive", "negative", "conditioning"} & node["inputs"].keys()]

    def lora_family(self, trace, graph):
        workflow = getattr(self.service, "workflows", {}).get(trace["workflow"])
        return getattr(workflow, "sweep_lora_family", None) if self.lora_targets(graph) else None

    async def append_loras(self, trace, graph, additions):
        if not isinstance(additions, list) or len(additions) > 32 or any(
            not isinstance(item, dict) or item.keys() - {"id", "strength", "version"}
            or not isinstance(item.get("id"), str) for item in additions
        ):
            raise WorkflowError("新增 LoRA 格式无效，最多可追加 32 项。")
        if not additions:
            return
        family = self.lora_family(trace, graph)
        if not family:
            raise WorkflowError("当前工作流没有可追加 LoRA 的模型或目录。")
        settings = await self.studio.lora_catalog_for(family)
        catalog = await asyncio.to_thread(settings.task_catalog)
        if any(item["id"] not in catalog for item in additions):
            raise WorkflowError("LoRA 目录已变更，请重新选择。")
        rows = settings.parse_loras(additions, catalog, task_only=True)
        files = await lora_loader_files(self.service.client)
        consumers = self.lora_targets(graph)
        # Preserve the archived text encoders and stack on each distinct sampling model.
        sources = dict.fromkeys(tuple(target["model"]) for target in consumers)
        nodes = {}
        index = 0
        for row in rows:
            name = row.get("version") or catalog[row["id"]]["filename"]
            if name not in files:
                raise WorkflowError(f"ComfyUI 未找到 LoRA「{name}」。")
            for source, previous in sources.items():
                index += 1
                while (key := f"copy_lora_{index}") in graph:
                    index += 1
                nodes[key] = {"class_type": "LoraLoaderModelOnly", "inputs": {
                    "model": previous or list(source), "lora_name": files[name],
                    "strength_model": row["strength"],
                }}
                sources[source] = [key, 0]
        graph.update(nodes)
        for target in consumers:
            target["model"] = sources[tuple(target["model"])]

    async def description(self, trace, graph):
        fields, _ = await self.form(trace, graph)
        preset = trace.get("preset")
        preset = preset if isinstance(preset, dict) else {}
        return {
            "preset": {key: preset[key] for key in ("account", "id", "name", "digest") if isinstance(preset.get(key), str)},
            "has_seed": bool(self.service._replay_seed_fields(trace["workflow"], graph, trace.get("seed_fields"))),
            "workflow": trace["workflow"], "revision": self.revision(trace, graph),
            "lora_family": self.lora_family(trace, graph),
            "fields": list(fields.values()), "images": list(self.images(trace["workflow"], graph).values()),
        }

    async def original_image(self, trace, graph, key):
        ref = self.service.replay_image_ref(graph[key], key) if key in graph else None
        if not ref:
            raise WorkflowError("原任务没有这个可编辑的图片输入。")
        data = await self.service.read_replay_input(ref, key)
        expected = self.service._replay_input_digests(trace).get(key)
        if expected and hashlib.sha256(data).hexdigest() != expected:
            raise WorkflowError("原图片输入已变更，请选择新的输入图。")
        return data

    async def preview(self, trace, graph, key):
        data = await self.original_image(trace, graph, key)
        result = {"src": self.data_url(data)}
        if self.images(trace["workflow"], graph)[key]["mask"]:
            try:
                mask = await asyncio.to_thread(self.original_mask, data)
            except (OSError, Image.DecompressionBombError) as exc:
                raise WorkflowError("无法读取原参考图的遮罩。") from exc
            if mask:
                result["mask"] = self.data_url(mask)
        return result

    @staticmethod
    def data_url(data):
        return f"data:{MIME[image_suffix(data)]};base64,{base64.b64encode(data).decode('ascii')}"

    @staticmethod
    def original_mask(data):
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > MASK_PIXELS:
                raise WorkflowError("遮罩编辑支持最高 2400 万像素的图片。")
            alpha = image.convert("RGBA").getchannel("A")
            if alpha.getextrema() == (255, 255):
                return None
            mask = Image.new("RGBA", image.size)
            mask.putalpha(ImageOps.invert(alpha))
            output = BytesIO()
            mask.save(output, format="PNG")
            return output.getvalue()

    async def apply(self, trace, graph, payload):
        if payload.get("revision") != self.revision(trace, graph):
            raise WorkflowError("原任务记录已更新，请重新打开复制表单。")
        changes, images = payload.get("changes", {}), payload.get("images", {})
        if not isinstance(changes, dict) or len(changes) > 256 or not isinstance(images, dict) or len(images) > MAX_INPUTS:
            raise WorkflowError("复制任务的参数或图片数量无效。")
        changed = set()
        if changes:
            fields, paths = await self.form(trace, graph)
            for identity, value in changes.items():
                field = fields.get(identity)
                if not field:
                    raise WorkflowError("有参数已不可编辑，请重新打开复制表单。")
                value = parse_field(field, value)
                node, path = paths[identity]
                target = graph[node]["inputs"]
                for name in path[:-1]:
                    target = target[name]
                target[path[-1]] = value
                changed.add((node, path[0]))
        for branch in CONTROL_BRANCHES.get(trace["workflow"], {}).values():
            if {(branch.apply, field) for field in ("strength", "start_percent", "end_percent")} & changed:
                inputs = graph[branch.apply]["inputs"]
                controlnet_adjustments(trace["workflow"], {field: inputs[field]
                    for field in ("strength", "start_percent", "end_percent") if type(inputs.get(field)) in (int, float)})
        allowed = self.images(trace["workflow"], graph) if images else {}
        replacement = {}
        for key, row in images.items():
            if key not in allowed or not isinstance(row, dict) or row.keys() - {"image", "gallery", "asset_id", "mask"}:
                raise WorkflowError("请选择有效的输入图或遮罩。")
            origins = row.keys() & {"image", "gallery", "asset_id"}
            if len(origins) > 1 or not row or "mask" in row and not allowed[key]["mask"]:
                raise WorkflowError("单个输入只能选择一张图片，且必须支持所选遮罩。")
            if origins:
                origin, = origins
                data = await asyncio.to_thread(self.replacement_image, origin, row[origin])
            else:
                data = await self.original_image(trace, graph, key)
            if "mask" in row:
                limit = self.service.client.max_image_bytes
                data = await asyncio.to_thread(apply_mask, data, self.decode_image(row["mask"]), limit)
            replacement[key] = data
        if "preset" in payload:
            selection = payload["preset"]
            if selection is None:
                trace["preset"] = None
            else:
                if (not isinstance(selection, dict) or selection.keys() not in ({"account", "id"}, {"account", "id", "digest"})
                        or not all(isinstance(value, str) and value for value in selection.values())):
                    raise WorkflowError("请选择有效的提示词预设。")
                account = selection["account"]
                row = await self.studio.get_preset(account, selection["id"])
                if row["id"] != selection["id"] or (
                    "digest" in selection and selection["digest"] != self.studio.preset_digest(row)
                ):
                    raise WorkflowError("预设已变化，请重新选择。")
                trace["preset"] = self.studio.preset_use(account, row, selector=row["name"])
        await self.append_loras(trace, graph, payload.get("add_loras", []))
        return replacement, changed

    def decode_image(self, encoded):
        limit = self.service.client.max_image_bytes
        if not isinstance(encoded, str) or not encoded or len(encoded) > 4 * ((limit + 2) // 3):
            raise WorkflowError("输入图片或遮罩无效，或超过单张图片大小上限。")
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > limit:
            raise WorkflowError("输入图片或遮罩超过单张图片大小上限。")
        return raw

    def replacement_image(self, origin, value):
        limit = self.service.client.max_image_bytes
        if origin == "gallery":
            if (not isinstance(value, dict) or value.keys() != {"id", "state"}
                    or not isinstance(value["id"], str) or value["state"] not in REVIEW_STATES):
                raise WorkflowError("请选择有效的图集图片。")
            _, data = self.service.image_reviews.read(value["id"], True, limit, state=value["state"])
        elif origin == "asset_id":
            if not isinstance(value, str):
                raise WorkflowError("请选择有效的控制图。")
            _, data = self.studio._control_archive().read(value, original=True)
        else:
            data = self.decode_image(value)
        image_suffix(data)
        return data
