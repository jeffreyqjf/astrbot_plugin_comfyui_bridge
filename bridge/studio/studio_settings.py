"""AstrBot workbench settings for workflows, image archives and drawing prompts."""

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import uuid
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile
from threading import Event
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile

from astrbot.api.web import error_response, json_response, request, stream_response
from starlette.responses import Response

from .. import PACKAGE_ROOT
from ..client import ComfyError, image_suffix
from ..controlnet_archive import STATES as CONTROL_ASSET_STATES
from ..controlnet_archive import ControlNetArchive
from ..image_archive import (
    CHARACTER_SHEETS,
    GALLERY_SORT_MODES,
    GALLERY_STATES,
    IMAGE_FILTERS,
    MANUAL_ID,
    PENDING_STATES,
    REVIEW_RATINGS,
    REVIEW_STATES,
)
from ..lora_settings import (
    LORA_SETTINGS_LIMIT,
    LoraSettings,
    task_lora_filename,
    task_lora_versions,
)
from ..reference_images import ASSET_NAME
from ..service import (
    ANIMA_WORKFLOW,
    GENERATION_TIMEOUT_MIN,
    IMAGE_TIMEOUT_MAX,
    VIDEO_TIMEOUT_MAX,
    Job,
    number,
)
from ..workflows.anima_aio import (
    AIO_CHOICES,
    AIO_SWITCHES,
    AIO_WORKFLOW,
    LORA_SLOTS,
    aio_options,
    aio_workflow,
)
from ..workflows.anima_role_ref import ROLE_REF_NODE, ROLE_REF_SLOTS, ROLE_REF_TYPE, role_ref_fields
from ..workflows.anima_settings import branch_groups
from ..workflows.controlnet import (
    PROFILE_FIELDS,
    controlnet_adjustments,
    controlnet_branch,
    controlnet_capabilities,
    controlnet_node_types,
    controlnet_profile_choices,
    controlnet_switches,
    normalize_controlnet_profiles,
    validate_controlnet_profile_choices,
)
from ..workflows.detailer import (
    ANIMA_DETAILER_TASK_BRANCHES,
    DETAILER_TASK_BRANCHES,
    FEET_NODES,
    anima_detailer_loras,
    anima_detailer_options,
    detailer_options,
    detailer_workflow,
    feet_switch,
)
from ..workflows.h3_toolbox import apply_panels, apply_task_loras, toolbox_panels
from ..workflows.illustrious import (
    WAI_BRANCHES,
    configured_training_loras,
    lora_loader_files,
    resolve_training_loras,
    wai_branches,
    wai_generation,
    wai_prompt_modes,
    wai_workflow,
    workflow_loras,
)
from ..workflows.ip_adapter import (
    IP_ADAPTER_LOADER_TYPES,
    IP_ADAPTERS,
    ip_adapter_fields,
    prepare_ip_adapters,
)
from ..workflows.krea2 import (
    KreaWorkflow,
    krea_features,
    krea_fields,
    krea_options,
    krea_sync_fields,
    krea_task_branches,
    krea_workflow,
    power_lora_fields,
    save_power_loras,
)
from ..workflows.lightning import (
    add_lightning_output_nodes,
    lightning_fields,
    lightning_options,
    lightning_workflow,
)
from ..workflows.minimax_h3 import (
    h3_final_defaults,
    h3_final_inputs,
    h3_v3_fields,
    h3_with_media,
    h3_with_reference,
    save_h3_v3_field,
)
from ..workflows.moss import (
    MossWorkflow,
    moss_fields,
    moss_sync,
    moss_task_controls,
    resolve_moss_speed_models,
)
from ..workflows.parameter_layout import (
    preserve_parameter_layout,
    read_parameter_layout,
    validate_parameter_layout,
)
from ..workflows.regional import (
    prepare_regional,
    sampling_options,
    upscale_options,
    workbench_features,
)
from ..workflows.svi import (
    check_video_rife,
    parse_stages,
    resolve_stage_loras,
    svi_fields,
    svi_lora_files,
    svi_options,
    svi_workflow,
    sync_svi_fields,
    validate_stage_loras,
)
from ..workflows.v40 import (
    DETAILER_WORKFLOWS,
    REPAIR_OPTIONS,
    V40_FBCNN_SCHEMA,
    V40_WORKFLOWS,
    branch_title,
    remove_detailer_eye_lora,
    remove_metadata_savers,
    v40_branches,
    v40_loras,
    v40_workflow,
)
from ..workflows.video_duration import validate_seconds, video_timing, with_video_duration
from ..workflows.video_tools import (
    DEPTH_METHODS,
    VIDEO_UPLOAD,
    sync_video_output_widgets,
    task_media_spec,
    video_tool_fields,
    video_tool_workflow,
)
from ..workflows.workflow import (
    ADVANCED_V40_WORKFLOW,
    ANIMA_DETAILER_WORKFLOW,
    DETAILER_WORKFLOW,
    H3_DUAL,
    H3_SEED_FULL,
    H3_WORKFLOWS,
    KREA2_WORKFLOW,
    KREA2_WORKFLOWS,
    LIGHTNING_WORKFLOW,
    MOODY_KREA2_WORKFLOW,
    MOSS_AUSBOSS_WORKFLOW,
    MOSS_WORKFLOW,
    REVERSE_WORKFLOW,
    SEGMENTED_VIDEO_WORKFLOWS,
    SVI_WORKFLOW,
    TOOLBOX_PROMPT_LIMIT,
    TOOLBOX_WORKFLOWS,
    VIDEO_TOOLS,
    WAI_WORKFLOW,
    WorkflowError,
    profile_parts,
)
from ..workflows.workflow_archive import (
    ARCHIVE_LIMIT,
    export_archive,
    export_profile,
    install_workflows,
    preserve_anima_layout,
    replace_workflow_files,
    validate_anima_canvas,
    validate_workflow_profile,
    workflow_file_stem,
)
from ..workflows.workflow_fields import combo_options, editable_fields, parse_field, validate_graph
from ..workflows.workflow_store import (
    WORKFLOW_ALIASES,
    WORKFLOW_LIMIT,
    atomic_write,
    profile_bytes,
    read_profile,
    workflow_from_profile,
    workflow_path,
    workflow_revision,
)
from .h3_media import H3Media, media_view
from .h3_toolbox import ToolboxStudio
from .image_task_copy import ImageTaskCopy
from .input_library import InputLibrary, InputUnavailable
from .job_details import describe_configuration
from .mask_image import apply_mask, reference_body_limit
from .page_memory import PAGE_TTL, page_memory
from .prompt_library import PromptLibrary
from .regional_presets import RegionalPresets

WAN_WORKFLOWS = {"WAN22_T2V_AstrBot", "WAN22_I2V_AstrBot"}
PERSONA_LIMIT = 16000
PERSONA_TEMPLATE = PACKAGE_ROOT / "templates" / "drawing_persona.txt"
PRESET_FILE_LIMIT = 1024 * 1024
COMMAND_IMPORT_LIMIT = 6 * 1024 * 1024
WORKFLOW_CONFIG_LIMIT = 2 * WORKFLOW_LIMIT + 64 * 1024
VIDEO_LINK_SECONDS = 6 * 60 * 60
VIDEO_LINK_LIMIT = 128
LEGACY_PRESET_ACCOUNT = "legacy"
AIO_LABELS = dict(zip(
    (*AIO_CHOICES, *AIO_SWITCHES, "threshold"),
    ("扩散模型加载器", "QQ 图片重绘方式", "文生图尺寸模式", "LLLite 控制", "放大方式",
     "TeaCache", "SageAttention", "画师混合", "生成后清理显存", "人物 LoRA",
     "画风质量 LoRA", "动漫 LoRA", "写实 LoRA", "杂项 LoRA", "WD14 标签置信度"),
    strict=True,
))



def validate_presets(presets):
    if not isinstance(presets, list):
        raise WorkflowError("提示词预设格式无效。")
    names, ids = set(), set()
    rows = []
    for row in presets:
        if not isinstance(row, dict):
            raise WorkflowError("提示词预设格式无效。")
        name = row.get("name")
        if not isinstance(name, str) or not re.fullmatch(r'[^"\x00-\x1f\x7f]{1,64}', name.strip()):
            raise WorkflowError("预设名称需为 1 到 64 个字符，不能包含英文双引号或控制字符。")
        name = name.strip()
        if name.casefold() in names:
            raise WorkflowError(f"提示词预设名称重复：{name}。")
        positive, negative = row.get("positive"), row.get("negative", "")
        if not isinstance(positive, str) or not positive.strip():
            raise WorkflowError(f"请填写「{name}」的正向提示词。")
        if any(not isinstance(value, str) or len(value) > 8000 or "\0" in value for value in (positive, negative)):
            raise WorkflowError(f"「{name}」的单项提示词最多 8000 字符，不能包含空字符。")
        names.add(name.casefold())
        normalized = {"name": name, "positive": positive, "negative": negative}
        identity = row.get("id")
        if identity is not None:
            if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}", identity) or identity in ids:
                raise WorkflowError(f"「{name}」的预设 ID 无效或重复。")
            normalized["id"] = identity
            ids.add(identity)
        preview = row.get("preview")
        if preview is not None:
            if (not isinstance(preview, str) or len(preview) > 2048 or re.search(r"[\x00-\x1f]", preview)
                    or not (re.fullmatch(r"[0-9a-f]{32}:[1-9][0-9]*", preview) or MANUAL_ID.fullmatch(preview))):
                raise WorkflowError(f"「{name}」的预览图标识无效。")
            normalized["preview"] = preview
        if row.get("group") is not None:
            normalized["group"] = preset_group_name(row["group"])
        recommendations = preset_recommendations(row, name)
        if recommendations:
            normalized["recommended_configs"] = recommendations
        rows.append(normalized)
    return rows


def validate_preset_variants(values):
    if not isinstance(values, list):
        raise WorkflowError("次预设格式无效。")
    rows, names = [], set()
    for value in values:
        if not isinstance(value, dict) or value.keys() - {"name", "positive", "negative"}:
            raise WorkflowError("次预设格式无效。")
        name = value.get("name")
        if not isinstance(name, str) or not re.fullmatch(r'[^"\x00-\x1f\x7f]{1,64}', name.strip()):
            raise WorkflowError("次预设名称需为 1 到 64 个字符，不能包含英文双引号或控制字符。")
        name = name.strip()
        if name.casefold() in names:
            raise WorkflowError(f"次预设名称重复：{name}。")
        positive, negative = value.get("positive", ""), value.get("negative", "")
        if any(not isinstance(text, str) or len(text) > 8000 or "\0" in text for text in (positive, negative)):
            raise WorkflowError(f"次预设「{name}」的单项提示词最多 8000 字符，不能包含空字符。")
        if not (positive.strip() or negative.strip()):
            raise WorkflowError(f"请填写次预设「{name}」的正向或负向提示词。")
        names.add(name.casefold())
        rows.append({"name": name, "positive": positive, "negative": negative})
    return rows


def preset_library(data):
    if isinstance(data, list):
        data = {"presets": data}
    if not isinstance(data, dict):
        raise WorkflowError("提示词预设格式无效。")
    raw_rows = data.get("presets", [])
    rows = validate_presets(raw_rows)
    groups = preset_groups(data.get("groups", []), rows)
    variants = validate_preset_variants(data.get("variants", []))
    names = {row["name"].casefold(): row for row in variants}
    for raw, row in zip(raw_rows, rows, strict=True):
        for variant in validate_preset_variants(raw.get("variants", [])):
            title = original = variant["name"]
            suffix = 1
            while (existing := names.get(title.casefold())) is not None and (
                existing["positive"], existing["negative"]
            ) != (variant["positive"], variant["negative"]):
                ending = f" · {row['name'][:24]}" if suffix == 1 else f" · {row['name'][:24]} {suffix}"
                title = original[:64 - len(ending)] + ending
                suffix += 1
            if title.casefold() not in names:
                item = {**variant, "name": title}
                names[title.casefold()] = item
                variants.append(item)
    return rows, groups, variants


def preset_recommendations(row, name):
    legacy = row.get("recommended_config")
    candidates = row.get("recommended_configs", [legacy] if legacy is not None else [])
    if not isinstance(candidates, list):
        raise WorkflowError(f"「{name}」的建议工作流配置无效。")
    recommendations, seen = [], set()
    for candidate in candidates:
        if (not isinstance(candidate, dict) or candidate.keys() != {"workflow", "name"}
                or not isinstance(candidate["workflow"], str)):
            raise WorkflowError(f"「{name}」的建议工作流配置无效。")
        workflow = workflow_file_stem(f"{candidate['workflow']}.json")
        if workflow.casefold() in seen:
            raise WorkflowError(f"「{name}」对同一工作流只能设置一个建议配置。")
        seen.add(workflow.casefold())
        recommendations.append({"workflow": workflow, "name": StudioSettings._config_name(candidate["name"])})
    return recommendations


def preset_group_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,64}", value.strip()):
        raise WorkflowError("分组名称须为 1 到 64 个字符，不能包含控制字符。")
    return value.strip()


def preset_groups(groups, rows):
    if not isinstance(groups, list):
        raise WorkflowError("提示词预设分组格式无效。")
    names = {}
    for value in groups:
        group = preset_group_name(value)
        names.setdefault(group.casefold(), group)
    for row in rows:
        if "group" in row:
            group = row["group"]
            row["group"] = names.setdefault(group.casefold(), group)
    return list(names.values())


WORKFLOW_ZIP_NAME = "astrbot-comfyui-workflows.zip"
CONTROLNET_PROFILES_LIMIT = 128 * 1024
TASK_MEMORY_BODY_LIMIT = 512 * 1024
TASK_MEMORY_FILE_LIMIT = 5 * 1024**2
TASK_COMMAND_LIMIT = 16000
WORKFLOW_ZIP_DIALOG = """
import sys
from tkinter import Tk, filedialog

root = Tk()
root.withdraw()
root.attributes("-topmost", True)
try:
    path = filedialog.asksaveasfilename(
        parent=root, title="导出工作流 ZIP", initialfile=sys.argv[1],
        defaultextension=".zip", filetypes=[("ZIP 文件", "*.zip")], confirmoverwrite=True,
    )
    print(path)
finally:
    root.destroy()
"""

INPUT_FILE_DIALOG = """
import sys
from tkinter import Tk, filedialog

root = Tk()
root.withdraw()
root.attributes("-topmost", True)
try:
    print(filedialog.askopenfilename(
        parent=root, title="选择 ComfyUI input 图片", initialdir=sys.argv[1],
        filetypes=[("图片", ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif"))],
    ))
finally:
    root.destroy()
"""


def character_sheet_body_limit(image_limit):
    return 4 * ((image_limit + 2) // 3) + 4096


class StudioSettings:
    async def task_memory(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            owner = hashlib.sha256(str(request.username).encode()).hexdigest()
            path = self.service.data_dir / "task_memory" / f"{owner}.json"
            if path.resolve() != path.absolute():
                raise WorkflowError("任务记忆目录不能使用链接。")

            def read():
                try:
                    with path.open("rb") as stored:
                        raw = stored.read(TASK_MEMORY_FILE_LIMIT + 1)
                except FileNotFoundError:
                    return {}
                if len(raw) > TASK_MEMORY_FILE_LIMIT:
                    raise WorkflowError("任务记忆数据过大。")
                saved = json.loads(raw)
                if not isinstance(saved, dict):
                    raise WorkflowError("任务记忆格式无效。")
                return saved

            if request.method == "GET":
                async with self.service.state_lock:
                    saved = await asyncio.to_thread(read)
                return json_response({"scope": owner, "memory": saved}, headers={"Cache-Control": "no-store"})
            body = await request.body()
            if len(body) > TASK_MEMORY_BODY_LIMIT:
                raise WorkflowError("任务记忆请求过大。")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise WorkflowError("任务记忆格式无效。")
            key, value = data.get("key"), data.get("value")
            if not isinstance(key, str) or len(key) > 256 or not (key == "global" or key.startswith("workflow:")) or not isinstance(value, dict) or len(value) > 400:
                raise WorkflowError("任务记忆格式无效。")
            text_limits = {"field:queue-command-text": TASK_COMMAND_LIMIT}
            if key.removeprefix("workflow:") in TOOLBOX_WORKFLOWS:
                text_limits["field:queue-positive"] = TOOLBOX_PROMPT_LIMIT
            for field, item in value.items():
                if field == "featureOverrides":
                    if (key == "global" or not isinstance(item, dict) or len(item) > 400
                            or any(not 1 <= len(name) <= 512 or type(enabled) is not bool
                                   for name, enabled in item.items())):
                        raise WorkflowError("任务记忆的可选功能开关无效。")
                elif (len(field) > 512
                      or (field not in {"workflow", "mode", "config"} and not field.startswith(
                          ("field:", "lora:", "lora-preset:", "lora-version:", "feature:", "control:", "open:")))
                      or type(item) not in (str, int, float, bool)
                      or (field.startswith(("lora-preset:", "lora-version:")) and not isinstance(item, str))
                      or (isinstance(item, str) and len(item) > text_limits.get(field, 8000))
                      or (isinstance(item, float) and not (-1e9 < item < 1e9))):
                    raise WorkflowError("任务记忆字段无效。")
            async with self.service.state_lock:
                saved = await asyncio.to_thread(read)
                saved.pop(key, None)
                saved[key] = value
                saved = dict(list(saved.items())[-200:])
                raw = profile_bytes(saved)
                if len(raw) > TASK_MEMORY_FILE_LIMIT:
                    raise WorkflowError("任务记忆数据过大。")
                path.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(atomic_write, path, raw)
            return json_response({})
        except (OSError, ValueError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def task_draft(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        limit = reference_body_limit(self.service.client.max_image_bytes, controls=3)
        try:
            if request.method == "GET":
                key = request.query.get("key", "")
            else:
                raw = await request.body()
                if len(raw) > limit:
                    raise WorkflowError("图片草稿过大。")
                data = json.loads(raw)
                key = data.get("key")
            mode, _, workflow = key.partition(":") if isinstance(key, str) else ("", "", "")
            if mode not in {"simple", "command"} or workflow not in self.service.workflows:
                raise WorkflowError("图片草稿的工作流或添加方式无效。")
            owner = hashlib.sha256(str(request.username).encode()).hexdigest()
            name = hashlib.sha256(key.encode()).hexdigest()
            path = self.service.data_dir / "task_drafts" / owner / f"{name}.json"
            if path.resolve() != path.absolute():
                raise WorkflowError("图片草稿目录不能使用链接。")

            def read():
                try:
                    with path.open("rb") as stored:
                        payload = stored.read(limit + 1)
                except FileNotFoundError:
                    return b'{"draft":null}'
                if len(payload) > limit:
                    raise WorkflowError("图片草稿过大。")
                return payload

            if request.method == "GET":
                payload = await asyncio.to_thread(read)
                return Response(payload, media_type="application/json", headers={"Cache-Control": "no-store"})
            if not isinstance(data.get("draft"), dict):
                raise WorkflowError("图片草稿格式无效。")

            def write():
                path.parent.mkdir(parents=True, exist_ok=True)
                occupied = sum(file.stat().st_size for file in path.parent.glob("*.json") if file != path)
                if occupied + len(raw) > 4 * limit:
                    raise WorkflowError("图片草稿存储已满，请清除其他工作流草稿中的图片后重试。")
                atomic_write(path, raw)

            async with self.task_draft_lock:
                await asyncio.to_thread(write)
            return json_response({})
        except (OSError, ValueError, AttributeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def gallery_pages(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            ttl = 60 * number(getattr(self.service, "config", {}), "page_memory_minutes", PAGE_TTL // 60, 1, 1440)
            owner = hashlib.sha256(str(request.username).encode()).hexdigest()
            path = self.service.data_dir / "gallery_pages" / f"{owner}.json"
            if path.resolve() != path.absolute():
                raise WorkflowError("图集记忆目录不能使用链接。")
            def read():
                if not path.exists():
                    return {}
                if path.stat().st_size > 5 * 1024**2:
                    raise WorkflowError("图集记忆数据过大。")
                data = json.loads(path.read_bytes())
                if not isinstance(data, dict):
                    raise WorkflowError("图集记忆格式无效。")
                return {key: value for key, value in data.items() if key.startswith("comfy-gallery-selection:")}

            if request.method == "GET":
                saved = await asyncio.to_thread(read)
                try:
                    pages, remaining = await asyncio.to_thread(page_memory, self.service.data_dir, owner, ttl=ttl)
                except (sqlite3.Error, OSError, ValueError):
                    pages, remaining = {}, {}
                return json_response({
                    "pages": pages, "selections": saved, "remaining": remaining, "ttl": ttl,
                })
            body = await request.body()
            if len(body) > 8192:
                raise WorkflowError("图集记忆请求过大。")
            data = json.loads(body)
            key = data.get("key")
            if not isinstance(key, str) or len(key) > 4096:
                raise WorkflowError("图集记忆参数无效。")
            if key.startswith("comfy-gallery-selection:"):
                value = data.get("selection")
                scope = key.removeprefix("comfy-gallery-selection:")
                controls = ("favourite", "pass", "unevaluated")
                images = tuple(f"images/{state}" for state in REVIEW_STATES)
                if scope == "control-library":
                    choices = controls
                elif scope in ("h3-media", "reference", "regional", "controlnet-direct"):
                    choices = (*images, *(f"controls/{state}" for state in controls))
                elif scope in ("lora-preview", "preset-preview", "controlnet-source", "collage"):
                    choices = images
                elif scope.startswith("image-sort/") and scope.removeprefix("image-sort/") in REVIEW_STATES:
                    choices = ("oldest", "newest", "custom")
                elif scope.startswith(("preset-group/manage/", "preset-group/task/")):
                    choices = ("", "ungrouped", value) if isinstance(value, str) and value.startswith("group:") and 6 < len(value) <= 70 else ("", "ungrouped")
                else:
                    choices = ()
                if value not in choices or "page" in data:
                    raise WorkflowError("图集选择无效。")
            else:
                value = data.get("page")
                if not key.startswith("comfy-gallery-page:") or type(value) is not int or not 1 <= value <= 1000000:
                    raise WorkflowError("页码记忆参数无效。")
                await asyncio.to_thread(page_memory, self.service.data_dir, owner, key, value, ttl=ttl)
                return json_response({})
            async with self.service.state_lock:
                saved = await asyncio.to_thread(read)
                saved[key] = value
                raw = profile_bytes(saved)
                if len(raw) > 5 * 1024**2:
                    raise WorkflowError("图集记忆数据过大。")
                path.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(atomic_write, path, raw)
            return json_response({})
        except (OSError, ValueError, AttributeError, sqlite3.Error) as exc:
            return error_response(str(exc), status_code=400)

    async def model_catalog(self):
        from .model_catalog import catalog_api
        try:
            return await catalog_api(self.service, self.anima)
        except (OSError, ValueError, KeyError) as exc:
            return error_response(str(exc), status_code=400)

    def __init__(self, service, anima):
        from .model_downloads import ModelDownloads
        self.model_downloads = ModelDownloads(self)
        self.service = service
        self.anima = anima
        self.metadata_backfill = None
        self.metadata_backfill_task = None
        self.image_storage_task = None
        self.image_storage_report = {}
        self.image_storage_plan = None
        self.metadata_backfill_stop = Event()
        from .model_links import ModelLinks
        self.model_links = ModelLinks(service, anima)
        self.input_library = InputLibrary(service, anima.workspace)
        self.h3_media = H3Media(service)
        self.h3_toolbox = ToolboxStudio(self)
        self.regional_presets = RegionalPresets(service)
        self.task_draft_lock = asyncio.Lock()
        self.lora_families = {
            "anima": anima,
            "illustrious": LoraSettings(service, "illustrious", "Illustrious"),
        }
        self.extra_lora_catalogs = {}
        self.persona_path = service.data_dir / PERSONA_TEMPLATE.name
        self.persona_default = PERSONA_TEMPLATE.read_text(encoding="utf-8")
        self.presets_path = service.data_dir.resolve() / "prompt_presets" / "presets.json"
        self.preset_users_dir = self.presets_path.parent / "users"
        self.navigation_order_path = service.data_dir.resolve() / "navigation_order.json"
        self.controlnet_profiles_path = service.data_dir.resolve() / "controlnet_profiles.json"
        self.prompt_library = PromptLibrary(
            service.data_dir, service.config.get("prompt_library_directory", ""),
        )
        self.file_dialog_lock = asyncio.Lock()
        self.video_links = {}

    async def lora_catalog_for(self, family):
        await asyncio.to_thread(self.anima.validate_sweep_directory, family, None)
        if family in self.lora_families:
            return self.lora_families[family]
        if family not in self.extra_lora_catalogs:
            self.extra_lora_catalogs[family] = LoraSettings(self.service, family, family)
        return self.extra_lora_catalogs[family]

    async def lora_order(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            catalog = await self.lora_catalog_for(request.query.get("family"))
            return await catalog.get_lora_order()
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_lora_order(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > LORA_SETTINGS_LIMIT:
                raise WorkflowError("LoRA 设置文件过大。")
            payload = json.loads(body)
            family = payload.get("family") if isinstance(payload, dict) else None
            if not isinstance(family, str):
                raise WorkflowError("请选择 LoRA 文件夹。")
            catalog = await self.lora_catalog_for(family)
            return await catalog.save_lora_order(payload)
        except (OSError, ValueError, TypeError) as exc:
            return error_response(str(exc), status_code=400)

    async def lora_tags(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            catalog = await self.lora_catalog_for(request.query.get("family"))
            return json_response(await asyncio.to_thread(catalog.saved_tags))
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def import_lora_tags(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > LORA_SETTINGS_LIMIT:
                raise WorkflowError("LoRA 附带词文件过大。")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise WorkflowError("LoRA 附带词格式无效。")
            catalog = await self.lora_catalog_for(data.get("family"))
            await self.service.initialize()
            result = await asyncio.to_thread(catalog.import_tags, data.get("tags"))
            return json_response(result)
        except (OSError, ValueError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def initialize_presets(self):
        async with self.service.state_lock:
            self.presets_path.parent.mkdir(exist_ok=True)
            legacy_path = self.service.data_dir / "prompt_presets.json"
            if legacy_path.is_file() and not self.presets_path.exists():
                legacy_path.rename(self.presets_path)

    def _preset_path(self, account):
        if account == LEGACY_PRESET_ACCOUNT:
            return self.presets_path
        if not isinstance(account, str):
            raise WorkflowError("请先选择提示词预设的所属用户。")
        platform, _, user = account.partition(":")
        if (
            not platform or platform != platform.strip() or len(platform.encode("utf-8")) > 80
            or not user or user != user.strip()
            or len(user.encode("utf-8")) > 100
            or re.search(r"[\x00-\x1f\x7f]", account)
        ):
            raise WorkflowError("请填写有效的平台和用户 ID。")
        path = self.preset_users_dir / platform.encode().hex() / (user.encode().hex() + ".json")
        if path.resolve() != path:
            raise WorkflowError("用户预设文件必须位于插件预设目录。")
        return path

    @staticmethod
    def _preset_revision(path, raw):
        return hashlib.sha256(str(path).encode() + b"\0" + raw).hexdigest()

    def _preset_snapshot(self, path):
        try:
            with path.open("rb") as file:
                raw = file.read(PRESET_FILE_LIMIT + 1)
        except FileNotFoundError:
            return {"presets": [], "groups": [], "variants": [], "revision": self._preset_revision(path, b"")}
        if len(raw) > PRESET_FILE_LIMIT:
            raise WorkflowError("提示词预设文件过大。")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise WorkflowError(f"提示词预设文件的 JSON 格式有误（第 {exc.lineno} 行）。") from exc
        rows, groups, variants = preset_library(data)
        revision = self._preset_revision(path, raw)
        if any("id" not in row for row in rows):
            for row in rows:
                if "id" not in row:
                    row["id"] = uuid.uuid4().hex
            revision = self._write_presets(path, rows, groups, variants)
        return {"presets": rows, "groups": groups, "variants": variants, "revision": revision}

    async def preset_rows(self, account):
        return (await self._read_presets(account))["presets"]

    async def preset_names(self, account):
        return [row["name"] for row in await self.preset_rows(account)]

    @staticmethod
    def _find_preset(rows, name):
        if not isinstance(name, str) or not name.strip():
            raise WorkflowError("请填写提示词预设名称或编号。")
        name_key = name.strip().casefold()
        for row in rows:
            if row["name"].casefold() == name_key or row.get("id") == name_key:
                return row
        if re.fullmatch(r"#?[0-9]{1,7}", name_key):
            index = int(name_key.lstrip("#"))
            if 1 <= index <= len(rows):
                return rows[index - 1]
        raise WorkflowError(f"找不到提示词预设「{name}」。可用 /comfy prompt preset 查看编号和名称。")

    async def get_preset(self, account, name):
        snapshot = await self._read_presets(account)
        return self._find_preset(snapshot["presets"], name)

    async def lora_sweep_presets(self, account, selector):
        rows = await self.preset_rows(account)
        if not re.fullmatch(r"[0-9]+(?:\s*,\s*[0-9]+)+", selector.strip()):
            row = self._find_preset(rows, selector)
            return [(row, self.preset_use(account, row, selector=selector))]

        try:
            indices = dict.fromkeys(int(value) for value in selector.split(","))
        except ValueError as exc:
            raise WorkflowError("人物 LoRA 扫图的预设编号无效。") from exc
        selected = []
        for index in indices:
            if not 1 <= index <= len(rows):
                raise WorkflowError(f"找不到提示词预设编号 {index}。可用 /comfy prompt preset 查看编号。")
            row = rows[index - 1]
            selected.append((row, self.preset_use(account, row, selector=str(index), index=index)))
        return selected

    async def resolve_preset(self, account, name):
        row = await self.get_preset(account, name)
        return row["positive"], row["negative"] if row["negative"].strip() else None

    @staticmethod
    def preset_digest(row):
        text = json.dumps([row["positive"], row.get("negative", "")], ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()

    @staticmethod
    def preset_use(account, row, **selection):
        return {**selection, "digest": StudioSettings.preset_digest(row), "id": row["id"], "account": account, "name": row["name"]}

    async def _read_presets(self, account):
        async with self.service.state_lock:
            path = self._preset_path(account)
            return {**self._preset_snapshot(path), "path": str(path), "account": account}

    def _write_presets(self, path, rows, groups, variants):
        data = {"presets": rows, "groups": groups} if groups or variants else rows
        if variants:
            data["variants"] = variants
        raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        if len(raw) > PRESET_FILE_LIMIT:
            raise WorkflowError("提示词预设数据过大。")
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, raw)
        return self._preset_revision(path, raw)

    async def change_preset(self, account, name, *, positive=None, negative="", overwrite=False):
        async with self.service.state_lock:
            path = self._preset_path(account)
            snapshot = self._preset_snapshot(path)
            rows = snapshot["presets"]
            if overwrite:
                row = self._find_preset(rows, name)
                row.update(positive=positive, negative=negative)
                rows = validate_presets(rows)
            elif positive is not None:
                rows = validate_presets([*rows, {
                    "id": uuid.uuid4().hex, "name": name, "positive": positive, "negative": negative,
                }])
                row = rows[-1]
            else:
                row = self._find_preset(rows, name)
                rows.remove(row)
            self._write_presets(path, rows, snapshot["groups"], snapshot["variants"])
            return row["name"]

    async def preset_accounts(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            accounts = []
            async with self.service.state_lock:
                for path in self.preset_users_dir.glob("*/*.json"):
                    try:
                        platform = bytes.fromhex(path.parent.name).decode("utf-8")
                        user = bytes.fromhex(path.stem).decode("utf-8")
                        account = f"{platform}:{user}"
                        if self._preset_path(account) == path and path.is_file():
                            accounts.append(account)
                    except ValueError:
                        continue
            return json_response({"accounts": sorted(accounts), "legacy": self.presets_path.is_file()})
        except OSError as exc:
            return error_response(str(exc), status_code=400)

    async def presets(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            snapshot = await self._read_presets(request.query.get("account"))
            if request.query.get("copy") == "1":
                snapshot = {**snapshot, "presets": [
                    {**row, "digest": self.preset_digest(row)} for row in snapshot["presets"]
                ]}
            return json_response(snapshot)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def prompt_tags(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            data = await asyncio.to_thread(
                self.prompt_library.search, request.query.get("q", "")[:120],
                request.query.get("group", ""), max(0, int(request.query.get("offset", "0"))),
                request.query.get("reload") == "1",
            )
            return json_response(data)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def prompt_preview(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            src = await asyncio.to_thread(self.prompt_library.preview, request.query.get("id"))
            return json_response({"src": src})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def preview_preset_import(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > PRESET_FILE_LIMIT:
                raise WorkflowError("提示词预设数据过大。")
            data = json.loads(body)
            incoming, incoming_groups, incoming_variants = preset_library(data)
            if not incoming and not incoming_groups and not incoming_variants:
                raise WorkflowError("导入文件没有提示词预设。")
            snapshot = await self._read_presets(data.get("account"))
            positions = {row["name"].casefold(): index for index, row in enumerate(snapshot["presets"])}
            identities = {row["id"]: index for index, row in enumerate(snapshot["presets"])}
            return json_response({
                **snapshot,
                "incoming": incoming,
                "incoming_groups": incoming_groups,
                "incoming_variants": incoming_variants,
                "positions": [positions.get(row["name"].casefold(), identities.get(row.get("id"))) for row in incoming],
            })
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_presets(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > PRESET_FILE_LIMIT:
                raise WorkflowError("提示词预设数据过大。")
            data = json.loads(body)
            rows = validate_presets(data.get("presets") if isinstance(data, dict) else None)
            await self.service.initialize()
            async with self.service.state_lock:
                account = data.get("account")
                path = self._preset_path(account)
                current = self._preset_snapshot(path)
                if data.get("revision") != current["revision"]:
                    return error_response("提示词预设已有更新。请保留草稿，重新打开工作台后再编辑。", status_code=409)
                existing = {row["name"].casefold(): row["id"] for row in current["presets"]}
                for row in rows:
                    if "id" not in row:
                        row["id"] = existing.get(row["name"].casefold()) or uuid.uuid4().hex
                rows = validate_presets(rows)
                groups = preset_groups(data.get("groups", current["groups"]), rows)
                variants = validate_preset_variants(data.get("variants", current["variants"]))
                revision = self._write_presets(path, rows, groups, variants)
            return json_response({
                "presets": rows, "groups": groups, "variants": variants, "revision": revision,
                "path": str(path), "account": account,
            })
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def initialize_persona(self):
        async with self.service.state_lock:
            try:
                with self.persona_path.open("x", encoding="utf-8", newline="\n") as file:
                    file.write(self.persona_default)
            except FileExistsError:
                pass

    def _persona_snapshot(self):
        try:
            with self.persona_path.open("rb") as file:
                raw = file.read(4 * PERSONA_LIMIT + 4)
        except FileNotFoundError:
            return self.persona_default, "default", ""
        revision = hashlib.sha256(raw).hexdigest()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return self.persona_default, revision, "外置文件需要使用 UTF-8 编码，当前使用默认提示词。"
        if not text.strip() or len(text) > PERSONA_LIMIT or "\0" in text:
            return self.persona_default, revision, "外置文件为空、超长或含无效字符，当前使用默认提示词。"
        return text.replace("\r\n", "\n").replace("\r", "\n"), revision, ""

    def persona_prompt(self):
        try:
            return self._persona_snapshot()[0].strip()
        except OSError:
            return self.persona_default.strip()

    def _describe_persona(self):
        text, revision, warning = self._persona_snapshot()
        return {
            "text": text,
            "revision": revision,
            "warning": warning,
            "default_text": self.persona_default,
            "path": str(self.persona_path),
        }

    async def persona(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            return json_response(await asyncio.to_thread(self._describe_persona))
        except OSError as exc:
            return error_response(str(exc), status_code=400)

    async def save_persona(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 256 * 1024:
                raise WorkflowError("提示词数据过大。")
            data = json.loads(body)
            text = data.get("text") if isinstance(data, dict) else None
            if not isinstance(text, str) or not text.strip() or len(text) > PERSONA_LIMIT or "\0" in text:
                raise WorkflowError(f"提示词需要包含内容，且最多 {PERSONA_LIMIT} 字。")
            await self.service.initialize()
            async with self.service.state_lock:
                if data.get("revision") != self._persona_snapshot()[1]:
                    return error_response("提示词文件已有更新。请保留你的草稿，重新读取后再保存。", status_code=409)
                atomic_write(self.persona_path, text.encode("utf-8"))
                return json_response(self._describe_persona())
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    def task_inputs(self, workflow, *, profile=None):
        full_h3 = workflow.name == H3_SEED_FULL
        reference = bool(workflow.image_inputs) or workflow.name == AIO_WORKFLOW or (
            workflow.name in H3_WORKFLOWS and "5" in workflow.active
        )
        simple = (
            len(workflow.image_inputs) <= 1 or workflow.shared_reference
        )
        image_workflow = workflow
        if workflow.name in DETAILER_WORKFLOWS | {AIO_WORKFLOW}:
            if profile is None:
                _, _, graph, settings, _, mapping = self._read(workflow.name)
            else:
                graph, settings = profile
                mapping = workflow.mapping
            if workflow.name == AIO_WORKFLOW:
                image_workflow = aio_workflow(graph, settings, True, mapping=mapping)
            elif "v40" in settings:
                branches = ANIMA_DETAILER_TASK_BRANCHES if workflow.name == ANIMA_DETAILER_WORKFLOW else DETAILER_TASK_BRANCHES
                image_workflow = v40_workflow(workflow.name, graph, settings, mapping, {branch: True for branch in branches.values()})
        mask = any(
            value == [field.node, 1]
            for key in image_workflow.active for value in image_workflow.graph[key]["inputs"].values()
            for field in image_workflow.image_inputs
        )
        prompt_workflow = image_workflow if workflow.name in DETAILER_WORKFLOWS else workflow
        positive = bool(prompt_workflow.positive) and workflow.kind != "image_to_text"
        timing = video_timing(workflow) if simple and workflow.name not in VIDEO_TOOLS else None
        return {
            "simple": simple, "positive": positive,
            "negative": bool(prompt_workflow.negative) and workflow.kind != "image_to_text",
            "presets": positive and not full_h3 and workflow.name not in TOOLBOX_WORKFLOWS,
            "reference": reference and not full_h3, "mask": reference and mask and not full_h3,
            "h3_prompt": full_h3 and bool(workflow.positive),
            "h3_media": full_h3 and "416" in workflow.active,
            "h3_final": h3_final_defaults(workflow),
            "video_duration": timing.describe() if timing else None,
            "h3_toolbox": toolbox_panels(workflow) if workflow.name in TOOLBOX_WORKFLOWS else None,
            **({"video_tool": task_media_spec(workflow)} if workflow.name in VIDEO_TOOLS else {}),
            "features": workbench_features(workflow),
            **({
                "reference": True, "mask": workflow.name == MOODY_KREA2_WORKFLOW,
                "reference_label": "参考图 · 图像转提示词" if workflow.name == KREA2_WORKFLOW else "手动重绘参考图与遮罩",
                "reference_note": "选图后先生成图像描述，再按 Krea 2 流程出图。" if workflow.name == KREA2_WORKFLOW else
                "选图后可编辑遮罩，也可以使用带透明遮罩的 PNG。空着时执行常规生成。",
                "features": krea_features(workflow), "prompt_from_reference": True,
            } if isinstance(workflow, KreaWorkflow) else {}),
            **({
                "simple": True, "reference": True, "mask": False, "positive": True, "negative": True,
                "presets": True, "prompt_from_reference": True, "reference_label": "MOSS 参考图",
                "moss": moss_task_controls(workflow),
            } if isinstance(workflow, MossWorkflow) else {}),
        }

    def _workflow_summary(self, workflow, *, profile=None):
        return {
            **workflow.describe(),
            "output_location": workflow.output_location(self.service.image_reviews.pending_folder(self.service.archive.default_folder, workflow.name)),
            "task_inputs": self.task_inputs(workflow, profile=profile),
            **({"supports_reference": "5" in workflow.active} if workflow.name in H3_WORKFLOWS else {}),
            "sweep_lora_family": workflow.sweep_lora_family,
            **({"kind": "auto_image", "requires_image": False} if workflow.name == AIO_WORKFLOW else {}),
        }

    async def get(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            try:
                async with self.service.state_lock:
                    navigation_order = await asyncio.to_thread(self._read_navigation_order)
            except OSError:
                navigation_order = {}
            try:
                await asyncio.to_thread(self.input_library.root)
                input_available = True
            except InputUnavailable:
                input_available = False
            try:
                control_profiles, _ = await asyncio.to_thread(self._read_controlnet_profiles)
                control_error = ""
            except (OSError, WorkflowError) as exc:
                control_profiles, control_error = [], str(exc)
            return json_response(
                {
                    "workflows": [
                        {
                            **self._workflow_summary(workflow),
                            "controlnets": controlnet_capabilities(workflow.name, control_profiles),
                        }
                        for workflow in self.service.workflows.values()
                    ],
                    "default": self.service._match_workflow_name(str(self.service.config.get("default_workflow", ANIMA_WORKFLOW))),
                    "anima": ANIMA_WORKFLOW,
                    "anima_image": AIO_WORKFLOW,
                    "workflow_aliases": self.service.workflow_aliases,
                    "command_workflow_aliases": WORKFLOW_ALIASES,
                    "lora_families": {key: catalog.title for key, catalog in self.lora_families.items()},
                    "lora_directories": await asyncio.to_thread(self.anima.directory_names),
                    "archive": self.service.archive.describe(),
                    "local_workflow_files": self._local_workflow_files(),
                    "navigation_order": navigation_order,
                    "input_available": input_available,
                    "input_file_dialog": input_available and sys.platform == "win32",
                    "controlnet_profile_error": control_error,
                }
            )
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    def _read_navigation_order(self):
        path = self.navigation_order_path
        try:
            if path.is_symlink():
                return {}
            order = json.loads(path.read_bytes())
        except (FileNotFoundError, ValueError):
            return {}
        return order if isinstance(order, dict) else {}

    async def save_navigation_order(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 512 * 1024:
                raise WorkflowError("导航排序数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise WorkflowError("导航排序格式无效。")
            section, order = data.get("section"), data.get("order")
            if (
                section not in ("workflows", "management") or not isinstance(order, list)
                or any(not isinstance(item, str) or not item for item in order)
                or len(set(order)) != len(order)
            ):
                raise WorkflowError("导航排序格式无效。")
            path = self.navigation_order_path
            async with self.service.state_lock:
                if path.resolve() != path:
                    raise WorkflowError("导航排序文件必须位于插件数据目录。")
                saved = await asyncio.to_thread(self._read_navigation_order)
                saved[section] = order
                await asyncio.to_thread(atomic_write, path, profile_bytes(saved))
            return json_response({})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    @staticmethod
    def _local_workflow_files():
        if sys.platform != "win32" or not request.username:
            return False
        if request.client_host not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}:
            return False
        headers = request.headers
        host = headers.get("host", "")
        return "forwarded" not in headers and "x-forwarded-for" not in headers and bool(
            re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?", host, re.I)
        )

    async def _workflow_zip(self):
        await self.service.initialize()
        async with self.service.workflow_lock:
            return await asyncio.to_thread(
                export_archive, self.service.workflow_dir, self.service.workflows, self.anima.canvas_source()
            )

    async def save_workflows(self):
        if not self._local_workflow_files():
            return error_response("请在运行 AstrBot 的 Windows 电脑上通过本机地址打开面板。", status_code=403)
        if self.file_dialog_lock.locked():
            return error_response("请先完成已打开的 Windows 文件窗口。", status_code=409)
        async with self.file_dialog_lock:
            try:
                data = await self._workflow_zip()
                result = await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, "-I", "-X", "utf8", "-c", WORKFLOW_ZIP_DIALOG, WORKFLOW_ZIP_NAME],
                    capture_output=True, encoding="utf-8", check=True, timeout=180,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                selected = result.stdout.rstrip("\r\n")
                if not selected:
                    return json_response({"cancelled": True})
                path = Path(selected)
                if not path.is_absolute() or path.suffix.casefold() != ".zip":
                    raise WorkflowError("请为工作流 ZIP 选择以 .zip 结尾的文件名。")
                await asyncio.to_thread(atomic_write, path, data)
                return json_response({"path": str(path)})
            except subprocess.TimeoutExpired:
                return error_response("另存为窗口等待超时，请重新导出。", status_code=408)
            except subprocess.CalledProcessError:
                return error_response("无法打开另存为窗口，请确认 AstrBot 在 Windows 桌面会话中运行。", status_code=500)
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                return error_response(str(exc), status_code=400)

    async def open_workflow_directory(self):
        if not self._local_workflow_files():
            return error_response("请在运行 AstrBot 的 Windows 电脑上通过本机地址打开面板。", status_code=403)
        try:
            await self.service.initialize()
            await asyncio.to_thread(os.startfile, self.service.workflow_dir.resolve())
            return json_response({})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def export_workflows(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            data = await self._workflow_zip()
            return stream_response(
                [data], content_type="application/zip",
                headers={"Content-Disposition": f'attachment; filename="{WORKFLOW_ZIP_NAME}"'},
            )
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def export_workflow(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            async with self.service.workflow_lock:
                workflow = self.service.workflows.get(request.query.get("name"))
                if workflow is None:
                    raise WorkflowError("请选择可用的工作流。")
                data = await asyncio.to_thread(export_profile, self.service.workflow_dir, workflow)
            return json_response(json.loads(data))
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def import_workflows(self, *, replace=False):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            upload = (await request.files()).get("file")
            if upload is None:
                raise WorkflowError("请选择要导入的工作流 JSON 或 ZIP。")
            data = await upload.read(ARCHIVE_LIMIT + 1)
            await self.service.initialize()
            async with self.service.workflow_lock:
                imported, skipped = await asyncio.to_thread(
                    install_workflows, self.service.workflow_dir, self.service.data_dir / "templates",
                    data, self.service.workflow_mappings(), filename=upload.filename or "", replace=replace,
                    canvas_path=self.anima.canvas_source(),
                )
                self.service.workflows = dict(sorted((self.service.workflows | imported).items()))
                for name in imported:
                    self.service.errors.pop(name, None)
            return json_response({"imported": list(imported), "skipped": skipped})
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def replace_workflows(self):
        return await self.import_workflows(replace=True)

    def _config_directory(self, name):
        if not isinstance(name, str) or name not in self.service.workflows:
            raise WorkflowError("请选择可用的工作流。")
        workflow_file_stem(f"{name}.json")
        directory = self.service.data_dir.resolve() / "workflow_configs" / name
        if directory.resolve() != directory:
            raise WorkflowError("工作流配置目录无效。")
        return directory

    @staticmethod
    def _config_name(name):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or "\x7f" in name:
            raise WorkflowError("配置名称须为 1 到 64 个字符。")
        return workflow_file_stem(f"{name.strip()}.json")

    @staticmethod
    def _config_names(directory):
        return sorted(
            (path.stem for path in directory.glob("*.json") if not path.is_symlink() and path.is_file()),
            key=str.casefold,
        )

    def _config_path(self, directory, title):
        title = self._config_name(title)
        title = next((name for name in self._config_names(directory) if name.casefold() == title.casefold()), title)
        return workflow_path(directory, title)

    @staticmethod
    def _read_config_bytes(path):
        if not path.is_file():
            raise WorkflowError("找不到此工作流配置，请刷新列表。")
        with path.open("rb") as stream:
            content = stream.read(WORKFLOW_CONFIG_LIMIT + 1)
        if len(content) > WORKFLOW_CONFIG_LIMIT:
            raise WorkflowError("工作流配置文件超过大小上限。")
        return content

    def _validate_config(self, data):
        if (
            not isinstance(data, dict) or data.get("format") != "astrbot-comfyui-workflow-config"
            or type(data.get("version")) is not int or data["version"] != 1
            or not {"workflow", "name", "profile", "qq_timeout_seconds"} <= data.keys()
        ):
            raise WorkflowError("请选择工作台导出的工作流配置 JSON。")
        name = data["workflow"]
        self._config_directory(name)
        self._config_name(data["name"])
        profile = data["profile"]
        if name == ADVANCED_V40_WORKFLOW:
            remove_metadata_savers(profile)
        elif name == DETAILER_WORKFLOW:
            remove_detailer_eye_lora(profile)
        raw = profile_bytes(profile)
        if len(raw) > WORKFLOW_LIMIT:
            raise WorkflowError("配置中的工作流超过 4 MB。")
        candidate = validate_workflow_profile(name, profile, self.service.workflow_mappings().get(name))
        canvas_raw = None
        if name == ANIMA_WORKFLOW:
            canvas = data.get("canvas")
            validate_anima_canvas(canvas)
            canvas_raw = profile_bytes(canvas)
            if len(canvas_raw) > WORKFLOW_LIMIT:
                raise WorkflowError("配置中的 Anima 画布超过 4 MB。")
        seconds = data["qq_timeout_seconds"]
        if candidate.kind == "image_to_text" and seconds is not None:
            raise WorkflowError("反推工作流配置没有 QQ 生成超时。")
        self.service.validate_qq_timeout(candidate, seconds)
        return raw, canvas_raw, candidate

    async def save_workflow_alias(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 4096:
                raise WorkflowError("工作流简称请求过大。")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise WorkflowError("工作流简称格式无效。")
            await self.service.initialize()
            name = data.get("workflow")
            alias = await self.service.save_workflow_alias(name, data.get("alias"))
            return json_response({"alias": alias, "short_name": self.service.workflow_short_name(name)})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def workflow_configs(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            async with self.service.workflow_lock:
                name = request.query.get("workflow")
                directory = self._config_directory(name)
                result = {"names": self._config_names(directory)}
                if request.query.get("task") == "1":
                    current = read_profile(workflow_path(self.service.workflow_dir, name))
                    canvas = read_profile(self.anima.canvas_source()) if name == ANIMA_WORKFLOW else None
                    result["revision"] = workflow_revision(current, canvas)
                return json_response(result)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def export_workflow_config(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            async with self.service.workflow_lock:
                directory = self._config_directory(request.query.get("workflow"))
                path = self._config_path(directory, request.query.get("name"))
                raw = self._read_config_bytes(path)
            return stream_response([raw], content_type="application/json")
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def edit_workflow_config(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 4096:
                raise WorkflowError("工作流配置请求过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or data.get("action") not in ("save", "update", "rename", "apply", "delete"):
                raise WorkflowError("请选择工作流配置操作。")
            await self.service.initialize()
            name, action = data.get("workflow"), data["action"]
            task_only = data.get("task") is True
            async with self.service.workflow_lock:
                directory = self._config_directory(name)
                path = self._config_path(directory, data.get("name"))
                if action == "delete":
                    path.unlink()
                    return json_response({"names": self._config_names(directory)})
                if action == "rename":
                    title = self._config_name(data.get("new_name"))
                    conflict = self._config_path(directory, title)
                    if conflict != path and conflict.exists():
                        return error_response("已有同名配置，请使用其他名称。", status_code=409)
                    saved = json.loads(self._read_config_bytes(path))
                    if not isinstance(saved, dict) or saved.get("workflow") != name:
                        raise WorkflowError("配置和所选工作流不匹配。")
                    target = workflow_path(directory, title)
                    if target.name != path.name:
                        path.rename(target)
                        try:
                            self._write_config(target, {**saved, "name": title})
                        except (OSError, ValueError, RecursionError):
                            target.rename(path)
                            raise
                    return json_response({"names": self._config_names(directory), "name": title})
                live = workflow_path(self.service.workflow_dir, name)
                current = read_profile(live)
                canvas = read_profile(self.anima.canvas_source()) if name == ANIMA_WORKFLOW else None
                if data.get("revision") != workflow_revision(current, canvas):
                    return error_response("工作流已更新，请刷新参数页后重试。", status_code=409)
                if action in ("save", "update"):
                    async with self.service.state_lock:
                        if action == "update" and not path.is_file():
                            raise WorkflowError("找不到此工作流配置，请刷新列表。")
                        if action == "save" and path.exists() and data.get("replace") is not True:
                            return error_response("已有同名配置，请确认覆盖。", status_code=409)
                        workflow = self.service.workflows[name]
                        saved = self._snapshot_config(path.stem, workflow, current, canvas)
                        self._write_config(path, saved)
                        return json_response({"names": self._config_names(directory), "name": path.stem})
                saved = json.loads(self._read_config_bytes(path))
                if not isinstance(saved, dict) or saved.get("workflow") != name:
                    raise WorkflowError("配置和所选工作流不匹配。")
                raw, canvas_raw, candidate = self._validate_config(saved)
                profile = preserve_parameter_layout(saved["profile"], json.loads(current))
                if "prompt" not in profile:
                    profile = {"prompt": profile, "astrbot": {}}
                profile.setdefault("astrbot", {})["workflow_config"] = path.stem
                candidate.workflow_config = path.stem
                graph, settings = profile_parts(profile)
                raw = profile_bytes(profile)
                files = {live: raw}
                if canvas_raw is not None:
                    incoming = preserve_anima_layout(saved["canvas"], json.loads(canvas))
                    if json.loads(canvas) == incoming:
                        canvas_raw = canvas
                    else:
                        canvas_raw = profile_bytes(incoming)
                        canvas_dir = self.service.data_dir.resolve() / "templates"
                        if canvas_dir.resolve() != canvas_dir:
                            raise WorkflowError("Anima 画布目录无效。")
                        canvas_dir.mkdir(exist_ok=True)
                        files[workflow_path(canvas_dir, name)] = canvas_raw
                    revision = workflow_revision(raw, canvas_raw)
                    if task_only:
                        described = {"revision": revision, "branches": self.anima.describe_branches(settings, branch_groups(incoming))}
                    else:
                        described = await self.anima.describe_profile(revision, graph, settings, incoming)
                else:
                    if name == LIGHTNING_WORKFLOW:
                        add_lightning_output_nodes(graph)
                        candidate = workflow_from_profile(name, profile, candidate.mapping)
                    revision = workflow_revision(raw)
                    if task_only:
                        described = {"revision": revision, "branches": self._workflow_branches(settings, candidate, graph)}
                    else:
                        schemas = await self._node_schemas(
                            candidate, graph if name in SEGMENTED_VIDEO_WORKFLOWS | V40_WORKFLOWS | {MOSS_AUSBOSS_WORKFLOW} else None,
                            cached=True,
                        )
                        described = self._describe(revision, settings, candidate, schemas, graph)
                summary = self._workflow_summary(candidate, profile=(graph, settings))
                async with self.service.state_lock:
                    timeouts = self.service.updated_qq_timeouts(candidate, saved["qq_timeout_seconds"])
                    if timeouts != self.service.qq_timeouts:
                        timeout_path = self.service.data_dir.resolve() / self.service.qq_timeout_path.name
                        if timeout_path.resolve() != timeout_path:
                            raise WorkflowError("QQ 超时设置文件必须位于插件数据目录。")
                        files[timeout_path] = profile_bytes(timeouts)
                    if read_profile(live) != current or (
                        canvas is not None and read_profile(self.anima.canvas_source()) != canvas
                    ):
                        return error_response("工作流已更新，请刷新参数页后重试。", status_code=409)
                    response = json_response({"settings": described, "workflow": summary, "name": path.stem})
                    replace_workflow_files({path: data for path, data in files.items() if path != live or data != current})
                    self.service.workflows[name] = candidate
                    self.service.errors.pop(name, None)
                    self.service.qq_timeouts = timeouts
                    return response
        except (OSError, ValueError, KeyError, TypeError, RecursionError, ComfyError) as exc:
            return error_response(str(exc), status_code=400)

    def _snapshot_config(self, title, workflow, raw, canvas):
        profile = json.loads(raw)
        if workflow.mapping:
            graph, settings = profile_parts(profile)
            profile = {"prompt": graph, "astrbot": {**settings, "node_mapping": workflow.mapping}}
        saved = {
            "format": "astrbot-comfyui-workflow-config", "version": 1,
            "workflow": workflow.name, "name": title, "profile": profile,
            "qq_timeout_seconds": self.service.qq_timeout_for(workflow) if workflow.kind != "image_to_text" else None,
        }
        if canvas is not None:
            saved["canvas"] = json.loads(canvas)
        self._validate_config(saved)
        return saved

    async def _update_config_with_settings(self, title, workflow, path, before, raw, canvas=None):
        config_path = self._config_path(self._config_directory(workflow.name), title)
        if not config_path.is_file():
            raise WorkflowError("找不到此工作流配置，请刷新列表。")
        async with self.service.state_lock:
            saved = self._snapshot_config(config_path.stem, workflow, raw, canvas)
            atomic_write(path, raw)
            try:
                self._write_config(config_path, saved)
            except (OSError, ValueError, RecursionError):
                atomic_write(path, before)
                raise

    async def save_anima(self):
        return await self.anima.save(update_config=self._update_config_with_settings)

    @staticmethod
    def _write_config(path, data):
        raw = profile_bytes(data)
        if len(raw) > WORKFLOW_CONFIG_LIMIT:
            raise WorkflowError("工作流配置文件超过大小上限。")
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, raw)

    async def import_workflow_config(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            upload = (await request.files()).get("file")
            raw = await upload.read(WORKFLOW_CONFIG_LIMIT + 1) if upload else b""
            if not raw or len(raw) > WORKFLOW_CONFIG_LIMIT:
                raise WorkflowError("请选择有效大小的工作流配置 JSON。")
            saved = json.loads(raw)
            await self.service.initialize()
            async with self.service.workflow_lock:
                self._validate_config(saved)
                directory = self._config_directory(saved["workflow"])
                title = self._config_name(saved["name"])
                names = {name.casefold() for name in self._config_names(directory)}
                available = title
                suffix = 2
                while available.casefold() in names:
                    ending = f" ({suffix})"
                    available = title[:64 - len(ending)].rstrip() + ending
                    suffix += 1
                path = workflow_path(directory, available)
                self._write_config(path, {**saved, "name": path.stem})
                return json_response({"workflow": saved["workflow"], "name": path.stem})
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    @staticmethod
    def _queue_row(job):
        return {
            "id": job.id,
            "workflow": job.workflow,
            "state": job.state,
            "seed": str(job.seed) if job.seed is not None else "",
            "timeout_seconds": job.timeout_seconds,
            "timeout_scope": "caption" if job.kind == "image_to_text" else "qq" if job.delivery_task else None,
            "error": job.error,
            "outputs": [str(path) for path in job.paths],
            **({"video_previews": job.video_previews} if getattr(job, "video_previews", None) else {}),
            **({"preparing": True} if job.state == "queued" and getattr(job, "preparing", False) else {}),
            "can_cancel": job.state == "queued" or (job.state == "running" and bool(job.prompt_id)),
        }

    async def queue(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        jobs = self.service.queue_jobs()
        return json_response({
            "jobs": [self._queue_row(job) for job in jobs],
            "active": sum(not job.task.done() for job in jobs),
            "limit": self.service.queue_limit,
            "qq_timeouts": {
                workflow.name: seconds for workflow in self.service.workflows.values()
                if workflow.kind != "image_to_text"
                and (seconds := self.service.qq_timeout_for(workflow)) is not None
            },
            "timeouts": {
                "min": GENERATION_TIMEOUT_MIN,
                "image": {"default": self.service.generation_timeout(), "max": IMAGE_TIMEOUT_MAX},
                "video": {"default": self.service.generation_timeout(video=True), "max": VIDEO_TIMEOUT_MAX},
            },
        })

    async def queue_details(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        identity = request.query.get("id", "")
        if not re.fullmatch(r"[0-9a-fA-F]{8,32}", identity):
            return error_response("任务 ID 无效。", status_code=400)
        try:
            job = self.service.get_job(None, identity)
        except ComfyError as exc:
            return error_response(str(exc), status_code=404)
        return json_response({
            "job": self._queue_row(job),
            "preset": {key: value for key, value in (job.preset or {}).items() if key != "account"},
            "configuration": describe_configuration(job.configuration),
            "caption": job.caption,
            "caption_title": "实际送入 MOSS 的提示词" if job.workflow == MOSS_AUSBOSS_WORKFLOW else "反推结果",
            "image_comparison": list(job.image_comparison),
            "elapsed": round(job.finished - job.submitted_at, 1)
            if job.workflow == MOSS_AUSBOSS_WORKFLOW and job.finished is not None and job.submitted_at is not None else None,
        })

    async def queue_comparison(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            identity = request.query.get("id", "")
            if not re.fullmatch(r"[0-9a-fA-F]{8,32}", identity):
                raise WorkflowError("任务 ID 无效。")
            job = self.service.get_job(None, identity)
            ref = job.image_comparison.get(request.query.get("side"))
            if ref is None:
                raise WorkflowError("对照预览不可用。")
            data = await self.service.client.image_bytes(ref)
            suffix = image_suffix(data)
            mime = "jpeg" if suffix == ".jpg" else suffix[1:]
            return json_response({"src": f"data:image/{mime};base64,{base64.b64encode(data).decode('ascii')}"})
        except (OSError, ValueError, ComfyError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_qq_timeout(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 1024:
                raise WorkflowError("QQ 超时设置数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or "timeout_seconds" not in data:
                raise WorkflowError("请填写 QQ 等待超时，或留空恢复默认。")
            name, seconds = data.get("workflow"), data["timeout_seconds"]
            await self.service.save_qq_timeout(name, seconds)
            return json_response({"workflow": name, "qq_timeout_seconds": seconds})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    def read_queue_reference(self, data):
        data.pop("_reference_origin", None)
        encoded, reference, mask = (data.get(key, "") for key in ("image", "reference_id", "mask"))
        if not all(isinstance(value, str) for value in (encoded, reference, mask)):
            raise WorkflowError("参考图或遮罩格式无效。")
        if encoded and reference:
            raise WorkflowError("请选择一张参考图。")
        limit = self.service.client.max_image_bytes
        if any(len(value) > 4 * ((limit + 2) // 3) for value in (encoded, mask)):
            raise WorkflowError("参考图或遮罩超过插件配置的大小上限。")
        if reference:
            _, image = self.service.image_reviews.read(reference, True, limit, state="favourite")
        else:
            image = base64.b64decode(encoded, validate=True) if encoded else None
        if data.get("reference_origin") is not None:
            origin = self.service.image_reviews.verify_reference_origin(image, data["reference_origin"], limit=limit)
            data["_reference_origin"] = origin
            image = origin["image"]
        elif reference:
            data["_reference_origin"] = self.service.image_reviews.verify_reference_origin(image, {"id": reference, "state": "favourite"})
        if mask:
            if image is None:
                raise WorkflowError("请先选择参考图，再编辑遮罩。")
            mask_data = base64.b64decode(mask, validate=True)
            if len(mask_data) > limit:
                raise WorkflowError("遮罩超过插件配置的大小上限。")
            image = apply_mask(image, mask_data, limit)
        if image is not None:
            if len(image) > limit:
                raise WorkflowError("参考图超过插件配置的大小上限。")
            image_suffix(image)
        return image

    async def upload_video_source(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            upload = (await request.files()).get("file")
            if upload is None or not upload.filename:
                raise WorkflowError("请选择本地视频。")
            raw = await upload.read(self.service.client.max_video_bytes + 1)
            return json_response({"video": await self.service.client.upload_video(raw, upload.filename)})
        except (OSError, ValueError, ComfyError) as exc:
            return error_response(str(exc), status_code=400)

    def _read_gallery_video(self, selection):
        path = self.service.video_library.file(*selection)
        with path.open("rb") as stream:
            data = stream.read(self.service.client.max_video_bytes + 1)
        self.service.video_library.file(*selection)
        return data, path.name

    async def _video_tool_task(self, workflow, media, method, count):
        fields = workflow.media_fields
        if not isinstance(media, dict) or media.keys() - fields.keys():
            raise WorkflowError("视频任务素材格式无效。")
        if method is not None and (not workflow.depth_method or not isinstance(method, str) or method not in DEPTH_METHODS):
            raise WorkflowError("请选择有效的深度处理方式。")
        for key, (_, kind, label, required) in fields.items():
            if key not in media:
                if required:
                    raise WorkflowError(f"请选择{label}。")
                continue
            item = media[key]
            if kind == "image":
                if not isinstance(item, dict) or set(item) not in ({"image"}, {"id", "state"}):
                    raise WorkflowError(f"{label}格式无效。")
                if "id" in item and (not isinstance(item["id"], str) or not isinstance(item["state"], str)):
                    raise WorkflowError(f"{label}图集来源无效。")
            elif not (
                isinstance(item, str) and VIDEO_UPLOAD.fullmatch(item)
                or isinstance(item, dict) and set(item) == {"source", "name", "version"}
                and all(isinstance(value, str) and 0 < len(value) <= 2048 for value in item.values())
            ):
                raise WorkflowError(f"{label}格式无效。")
        self.service.check_queue_capacity(workflow.name, count)
        _, _, graph, settings, _, mapping = await asyncio.to_thread(self._read, workflow.name)
        selected = {}
        for key, item in media.items():
            _, kind, label, _ = fields[key]
            if kind == "image":
                if "id" in item:
                    _, image = await asyncio.to_thread(
                        self.service.image_reviews.read, item["id"], True, self.service.client.max_image_bytes,
                        state=item["state"],
                    )
                else:
                    image = await asyncio.to_thread(self.read_queue_reference, dict(item))
                if image is None:
                    raise WorkflowError(f"请选择{label}。")
                selected[key] = await self.service.client.upload_image(image)
            elif isinstance(item, dict):
                video, filename = await asyncio.to_thread(
                    self._read_gallery_video, (item["source"], item["name"], item["version"]),
                )
                selected[key] = await self.service.client.upload_video(video, filename)
            else:
                selected[key] = item
        return video_tool_workflow(workflow.name, graph, settings, mapping, media=selected, depth_method=method)

    def _control_archive(self):
        return ControlNetArchive(self.input_library.root(), self.service.data_dir, self.service.client.max_image_bytes,
                                 output_root=self.service.image_reviews.root)

    def _read_controlnet_profiles(self):
        path = self.controlnet_profiles_path
        if path.is_symlink() or path.resolve() != path:
            raise WorkflowError("controlnet_profiles.json 必须位于插件数据目录内。")
        try:
            with path.open("rb") as stream:
                raw = stream.read(CONTROLNET_PROFILES_LIMIT + 1)
        except FileNotFoundError:
            return [], workflow_revision(b"")
        if len(raw) > CONTROLNET_PROFILES_LIMIT:
            raise WorkflowError("controlnet_profiles.json 超过 128 KB。")
        try:
            return normalize_controlnet_profiles(json.loads(raw)), workflow_revision(raw)
        except (ValueError, RecursionError) as exc:
            raise WorkflowError(f"controlnet_profiles.json 无法读取：{exc}") from exc

    def _controlnet_profile_snapshot(self, name, branch, rows, revision):
        return {
            "revision": revision, "path": str(self.controlnet_profiles_path),
            "profiles": [row for row in rows if row["workflow"] == name and row["branch"] == branch],
            "capabilities": controlnet_capabilities(name, rows),
        }

    def _controlnet_profile_defaults(self, name, branch):
        nodes = controlnet_branch(name, branch)
        graph = self.anima._read()[1] if name == ANIMA_WORKFLOW else self._read(name)[2]
        apply = graph.get(nodes.apply, {}).get("inputs", {})
        processor = graph.get(nodes.preprocessor, {}).get("inputs", {})
        return {field: apply.get(field, default) for field, default in (
            ("strength", 1), ("start_percent", 0), ("end_percent", 1),
        )} | {"resolution": processor.get("resolution", 512)}

    async def controlnet_profiles(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        name, branch = request.query.get("workflow"), request.query.get("branch")
        try:
            await self.service.initialize()
            controlnet_branch(name, branch)
            rows, revision = await asyncio.to_thread(self._read_controlnet_profiles)
            defaults = await asyncio.to_thread(self._controlnet_profile_defaults, name, branch)
            result = self._controlnet_profile_snapshot(name, branch, rows, revision)
            try:
                schemas = await self.service.client.node_schemas(controlnet_node_types(name))
                choices = controlnet_profile_choices(name, branch, schemas)
                result["catalog_error"] = "" if choices["models"] else "ComfyUI 暂无此分支可选的模型。"
            except ComfyError:
                choices = controlnet_profile_choices(name, branch, {})
                result["catalog_error"] = "无法读取 ComfyUI 模型列表。启动 ComfyUI 后可刷新列表。"
            return json_response({**result, **choices, "defaults": defaults})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_controlnet_profiles(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            raw = await request.body()
            if len(raw) > CONTROLNET_PROFILES_LIMIT:
                raise WorkflowError("ControlNet 预设数据过大。")
            data = json.loads(raw)
            if not isinstance(data, dict) or "profile" not in data:
                raise WorkflowError("请选择要保存的 ControlNet 预设。")
            await self.service.initialize()
            name, branch, identity = (data.get(key) for key in ("workflow", "branch", "id"))
            controlnet_branch(name, branch)
            if identity is not None and not isinstance(identity, str):
                raise WorkflowError("ControlNet 预设 ID 无效。")
            profile = data["profile"]
            if profile is not None:
                if not isinstance(profile, dict) or profile.keys() != PROFILE_FIELDS - {"id", "workflow", "branch"}:
                    raise WorkflowError("请填写完整的 ControlNet 预设。")
                profile = normalize_controlnet_profiles({"version": 1, "profiles": [
                    {**profile, "id": identity or uuid.uuid4().hex, "workflow": name, "branch": branch}
                ]})[0]
                schemas = await self.service.client.node_schemas(controlnet_node_types(name))
                validate_controlnet_profile_choices(profile, controlnet_profile_choices(name, branch, schemas))
            elif identity is None:
                raise WorkflowError("请选择要删除的 ControlNet 预设。")
            async with self.service.state_lock:
                rows, revision = await asyncio.to_thread(self._read_controlnet_profiles)
                if data.get("revision") != revision:
                    return error_response("ControlNet 配置已有更新，请刷新后重试。", status_code=409)
                if identity is None:
                    rows.append(profile)
                else:
                    index = next((i for i, row in enumerate(rows) if
                                  (row["id"], row["workflow"], row["branch"]) == (identity, name, branch)), None)
                    if index is None:
                        raise WorkflowError("所选 ControlNet 预设已不存在。")
                    rows[index:index + 1] = [profile] if profile is not None else []
                saved = {"version": 1, "profiles": rows}
                normalize_controlnet_profiles(saved)
                raw = profile_bytes(saved)
                if len(raw) > CONTROLNET_PROFILES_LIMIT:
                    raise WorkflowError("ControlNet 配置超过 128 KB。")
                await asyncio.to_thread(atomic_write, self.controlnet_profiles_path, raw)
            return json_response({
                **self._controlnet_profile_snapshot(name, branch, rows, workflow_revision(raw)),
                "id": profile["id"] if profile is not None else None,
            })
        except (OSError, ValueError, ComfyError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    def prepare_controls(self, name, parameters):
        if parameters is None or parameters == {}:
            return None, {}, None
        capabilities = controlnet_capabilities(name)
        if not isinstance(parameters, dict) or parameters.keys() - capabilities.keys():
            raise WorkflowError("此工作流不支持所选 ControlNet 分支。")
        profiles = self._read_controlnet_profiles()[0] if any(row is not None for row in parameters.values()) else []
        bindings = {}
        sources = {}
        archive = None
        limit = self.service.client.max_image_bytes
        for branch, row in parameters.items():
            if row is None:
                bindings[branch] = None
                continue
            if not isinstance(row, dict) or set(row) - {
                "type", "mode", "asset_id", "id", "image", "gallery", "profile", "adjustments",
            }:
                raise WorkflowError("ControlNet 参数格式无效。")
            adjustments = controlnet_adjustments(name, row.get("adjustments", {}))
            if set(row) == {"adjustments"}:
                controlnet_switches(name, {branch: row})
                bindings[branch] = row
                continue
            selected = set(row) & {"asset_id", "id", "image", "gallery"}
            if len(selected) != 1:
                raise WorkflowError("每个 ControlNet 分支只能选择一张图片。")
            kind, = selected
            value = row[kind]
            if kind != "gallery" and (not isinstance(value, str) or not value):
                raise WorkflowError("请选择 ControlNet 图片。")
            label = ""
            binding = {"type": row.get("type"), "mode": row.get("mode"), "image": "__astrbot_control_pending__.png"}
            if adjustments:
                binding["adjustments"] = adjustments
            choices = [profile for profile in profiles if profile["workflow"] == name and profile["branch"] == branch]
            if choices or "profile" in row:
                profile = next((
                    option for option in choices if option["type"] == binding["type"]
                    and ("profile" not in row or option["id"] == row["profile"])
                ), None)
                if profile is None:
                    raise WorkflowError("ControlNet 类型或预设已更改，请重新选择。")
                binding["profile"] = profile
            controlnet_switches(name, {branch: binding})
            bindings[branch] = binding
            if archive is None and (kind == "asset_id" or binding["mode"] == "preprocess"):
                archive = self._control_archive()
            if kind == "asset_id":
                asset = archive.lookup(value)
                if binding["mode"] != "direct" or asset["type"] != binding["type"]:
                    raise WorkflowError("已处理的控制图只能直用，且类型须与分支一致。")
                _, data = archive.read(value, original=True)
            elif kind == "id":
                data = self.input_library.read_image(value)
                label = value.rsplit("/", 1)[-1]
            elif kind == "gallery":
                if (not isinstance(value, dict) or value.keys() != {"id", "state"}
                        or not isinstance(value["id"], str) or not value["id"] or value["state"] not in REVIEW_STATES):
                    raise WorkflowError("请选择有效的图集图片。")
                identity = value["id"]
                _, data = self.service.image_reviews.read(identity, True, limit, state=value["state"])
                label = identity.split(":", 4)[-1].rsplit("/", 1)[-1] if identity.startswith("manual:") else f"图 {identity}"
            else:
                if len(value) > 4 * ((limit + 2) // 3):
                    raise WorkflowError("ControlNet 图片超过单张图片大小上限。")
                data = base64.b64decode(value, validate=True)
            if not 0 < len(data) <= limit:
                raise WorkflowError("ControlNet 图片超过单张图片大小上限或内容为空。")
            with self.input_library._image(data) as image:
                if getattr(image, "n_frames", 1) != 1:
                    raise WorkflowError("ControlNet 请选择单帧图片。")
            image_suffix(data)
            sources[branch] = {
                "data": data, "type": binding["type"], "kind": kind,
                "label": label,
                "asset_id": value if kind == "asset_id" else None,
                **({"profile": binding["profile"]["label"]} if "profile" in binding else {}),
            }
        return bindings, sources, archive

    async def role_ref_options(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            _, _, settings, canvas = await asyncio.to_thread(self.anima._read)
            schemas = await self.service.client.node_schemas({ROLE_REF_TYPE}, cached=True)
            key = f"{ROLE_REF_NODE}.strength"
            field = role_ref_fields(canvas, schemas).get(key)
            if field is None:
                raise WorkflowError("当前 ComfyUI 缺少带参考强度的 Anima Role Ref KV 节点。")
            saved = settings.get("overrides", {}).get(key, {})
            if saved.get("class_type") == ROLE_REF_TYPE:
                field["value"] = saved["value"]
            return json_response({"fields": [field], "slots": ROLE_REF_SLOTS})
        except (OSError, ValueError, ComfyError) as exc:
            return error_response(str(exc), status_code=400)

    async def ip_adapter_options(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            key = request.query.get("branch")
            if key not in IP_ADAPTERS:
                raise WorkflowError("请选择有效的 IP-Adapter 分支。")
            _, _, kind, _, slots, _ = IP_ADAPTERS[key]
            _, _, graph, _, _, _ = await asyncio.to_thread(self._read, ADVANCED_V40_WORKFLOW)
            schemas = await self.service.client.node_schemas({kind, *IP_ADAPTER_LOADER_TYPES}, cached=True)
            fields = ip_adapter_fields(graph, key, schemas, task_only=True)
            return json_response({"fields": list(fields.values()), "slots": slots})
        except (OSError, ValueError, ComfyError) as exc:
            return error_response(str(exc), status_code=400)

    async def queue_loras(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            workflow = self.service.workflows.get(request.query.get("workflow"))
            if workflow and workflow.name == H3_DUAL:
                files = await lora_loader_files(self.service.client, cached=request.query.get("refresh") != "1")
                return json_response({"files": sorted(files, key=str.casefold),
                                      "accelerator": workflow.graph["8"]["inputs"]["lora_name"]})
            if workflow is None or workflow.sweep_lora_family is None:
                raise WorkflowError("此工作流未配置 LoRA 目录。")
            family = await self.lora_catalog_for(workflow.sweep_lora_family)
            catalog = await asyncio.to_thread(family.task_catalog)
            for_configuration = request.query.get("scope") == "configuration"
            files = None
            if any(entry.get("versions") for entry in catalog.values()):
                try:
                    files = await lora_loader_files(self.service.client)
                except ComfyError:
                    pass
            entries = []
            for entry in catalog.values():
                versions = entry.get("versions", ()) if for_configuration else task_lora_versions(entry)
                if entry.get("versions") and not versions:
                    continue
                row = {key: entry[key] for key in ("id", "number", "title", "category", "default_strength")}
                row.update(preview=entry.get("preview", ""), tag_presets=list(entry.get("tag_presets", ())),
                           tag_preset=entry.get("tag_preset"))
                if versions:
                    row.update(
                        versions=[dict(version, registered=files is None or version["id"] in files) for version in versions],
                        default_version=entry["filename"] if for_configuration else task_lora_filename(entry),
                        recommended_version=entry["recommended_version"],
                    )
                entries.append(row)
            return json_response({"entries": entries})
        except (ComfyError, OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def _queue_lora_variants(self, workflow, loras, sweep, count, controls, *, step_sweep=None,
                                   has_reference=False, regional=None, selections=None, snapshot=None):
        if workflow.sweep_lora_family is None:
            raise WorkflowError("此工作流未配置 LoRA 目录。")
        family = await self.lora_catalog_for(workflow.sweep_lora_family)
        catalog = await asyncio.to_thread(family.generation_catalog, loras, sweep, task_only=True)
        rows = family.parse_loras(loras, catalog, task_only=True)
        catalog = dict(catalog)
        for row in rows:
            if (preset := row.get("tag_preset")) is not None:
                entry = catalog[row["id"]]
                catalog[row["id"]] = {**entry, "tag": entry["tag_presets"][preset]}
        if step_sweep is not None:
            project, versions = step_sweep["id"], step_sweep["versions"]
            selected = next((row for row in rows if row["id"] == project and "version" in row), None)
            if selected is None:
                raise WorkflowError("请先添加要遍历步数的训练项目。")
            available = {version["id"] for version in task_lora_versions(catalog[project])}
            if not set(versions) <= available:
                raise WorkflowError("有步数已放入垃圾堆或移走，请刷新后重新选择。")
            variants = [[dict(row, version=version) if row is selected else row for row in rows] for version in versions]
        elif sweep:
            characters = [row for row in rows if catalog[row["id"]]["category"] == "C"]
            fixed = [row for row in rows if catalog[row["id"]]["category"] != "C"]
            if not characters:
                characters = family.parse_loras([
                    {"id": key} for key, entry in catalog.items() if entry["category"] == "C" and task_lora_filename(entry)
                ], catalog, task_only=True)
            if not characters:
                raise WorkflowError("此目录没有可遍历的人物 LoRA。可在「LoRA 配置」调整分类或恢复步数。")
            variants = [fixed + [character] for character in characters]
        else:
            variants = [rows]
        if snapshot is None:  # deferred Anima tasks already hold their queue slots
            self.service.check_queue_capacity(workflow.name, count * len(variants))
        if selections is not None:
            selections.extend(variants)
        if workflow.name == ANIMA_WORKFLOW:
            base = await self.anima.for_generation(
                workflow, {"loras": [], **(regional or {})}, has_reference, {}, controlnets=controls,
                **({"snapshot": snapshot} if snapshot is not None else {}),
            )
            return await self.anima.apply_lora_variants(base, variants, catalog)
        files = await lora_loader_files(self.service.client)
        if workflow.name == WAI_WORKFLOW:
            _, _, _, settings, base, mapping = await asyncio.to_thread(self._read, WAI_WORKFLOW)
            return [
                await wai_generation(base, settings, mapping, family, {"loras": rows}, catalog=catalog, files=files)
                for rows in variants
            ]
        if workflow.name == ADVANCED_V40_WORKFLOW:
            base = await self.v40_generation(workflow.name, regional or {}, controlnets=controls)
            return [v40_loras(base, rows, catalog, files) for rows in variants]
        if workflow.name in DETAILER_WORKFLOWS:
            workflow = await self.v40_generation(workflow.name, regional or {})
        if workflow.name == ANIMA_DETAILER_WORKFLOW:
            return [anima_detailer_loras(workflow, rows, catalog, files) for rows in variants]
        if workflow.name == DETAILER_WORKFLOW:
            return [v40_loras(workflow, rows, catalog, files) for rows in variants]
        return [workflow_loras(workflow, rows, catalog, files) for rows in variants]

    async def with_configured_training_loras(self, workflow):
        configured = configured_training_loras(workflow)
        if not configured:
            return workflow
        family = "MOSS" if workflow.name in {MOSS_WORKFLOW, MOSS_AUSBOSS_WORKFLOW} else "krea2"
        settings = await self.lora_catalog_for(family)
        catalog, files = await asyncio.gather(
            asyncio.to_thread(settings.task_catalog), lora_loader_files(self.service.client),
        )
        return resolve_training_loras(workflow, configured, catalog, files)

    @staticmethod
    def with_h3_media(workflow, items):
        selected = h3_with_media(workflow, items)
        for row in items:
            media_view(row["file"])
        return selected

    async def records(self):
        if not request.username:
            return error_response("请先登录", status_code=401)
        owner = f"studio:{request.username}"
        reviews = self.service.image_reviews
        records = reviews.records
        try:
            if request.method == "GET":
                kind = request.query.get("kind")
                if kind == "diagnostics":
                    return json_response(await asyncio.to_thread(records.diagnostics, reviews),
                                         headers={"Cache-Control": "no-store"})
                if kind not in ("history", "trash"):
                    raise ValueError("记录类型无效")
                page = int(request.query.get("page", "1"))
                return json_response(await asyncio.to_thread(records.listing, kind, owner, page),
                                     headers={"Cache-Control": "no-store"})
            data = json.loads(await request.body())
            identity, action = data.get("id"), data.get("action")
            if action in ("restore", "purge"):
                await asyncio.to_thread(reviews.trash_action, owner, identity, action == "restore")
            elif action == "retry":
                _, body = await asyncio.to_thread(records.get, "history", owner, identity)
                if not body:
                    raise ValueError("该记录不支持直接重试")
                return await self.add_jobs(retry_body=body)
            elif action == "forget":
                await asyncio.to_thread(records.get, "history", owner, identity)
                await asyncio.to_thread(records.forget, "history", owner, identity)
            else:
                raise ValueError("操作无效")
            return json_response({})
        except (ValueError, OSError, KeyError, AttributeError, sqlite3.Error) as exc:
            return error_response(str(exc), status_code=400)

    async def add_jobs(self, *, retry_body=None):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            if not self.service.config.get("enabled", True):
                raise ComfyError("ComfyUI 插件已在面板禁用。")
            body = retry_body if retry_body is not None else await request.body()
            if len(body) > reference_body_limit(self.service.client.max_image_bytes, controls=6):
                raise WorkflowError("任务数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise WorkflowError("任务格式无效。")

            selections = []

            def accepted(jobs, **extra):
                for index, job in enumerate(jobs):
                    if isinstance(job, Job):
                        job.retry_body = body
                        if selections:
                            job.retry_loras = selections[index % len(selections)]
                return json_response({"jobs": [self._queue_row(job) for job in jobs], **extra})

            name = data.get("workflow")
            prompt, negative, preset = (data.get(key, "") for key in ("positive", "negative", "preset"))
            if not all(isinstance(value, str) for value in (name, prompt, negative, preset)):
                raise WorkflowError("工作流和提示词必须是文本。")
            prompt_limit = TOOLBOX_PROMPT_LIMIT if name in TOOLBOX_WORKFLOWS else 8000
            if len(prompt) > prompt_limit or len(negative) > 8000 or len(preset) > 64:
                raise WorkflowError("提示词或预设名称超长。")
            await self.service.initialize()
            workflow = self.service.workflows.get(name)
            if workflow is None:
                raise WorkflowError("请选择可直接生成的工作流。需要参考图时可用命令表单上传。")
            image_nsfw = data.get("image_nsfw", False)
            if type(image_nsfw) is not bool or (image_nsfw and (workflow.is_video or workflow.kind == "image_to_text")):
                raise WorkflowError("NSFW 归档开关仅适用于图片任务。")
            inputs = self.task_inputs(workflow)
            if preset and not inputs.get("presets"):
                raise WorkflowError("当前工作流不支持通用生图提示词预设。")
            if "h3_loras" in data:
                if workflow.name != H3_DUAL or data.get("h3_toolbox_action"):
                    raise WorkflowError("H3 LoRA 仅适用于双采接续生成任务。")
                workflow = apply_task_loras(workflow, data["h3_loras"], await lora_loader_files(self.service.client))
            if "h3_toolbox" in data or "h3_toolbox_action" in data:
                if not inputs["h3_toolbox"]:
                    raise WorkflowError("当前工作流不支持 H3 工具箱任务。")
                action = data.get("h3_toolbox_action")
                if action is not None and not isinstance(action, str):
                    raise WorkflowError("H3 工具箱任务类型无效。")
                workflow = await asyncio.to_thread(
                    apply_panels, workflow, data.get("h3_toolbox", {}), action,
                    workspace=self.anima.workspace.resolve(),
                )
                if action:
                    job = await self.service.start(
                        f"studio:{request.username}", "", workflow,
                        timeout_seconds=self.service.qq_timeout_for(workflow),
                    )
                    return accepted([job])
            if "video_duration" in data:
                limits = inputs.get("video_duration")
                if limits is None:
                    raise WorkflowError("当前工作流不支持在新建任务中设置视频时长。")
                validate_seconds(data["video_duration"], limits)
                if workflow.name in SEGMENTED_VIDEO_WORKFLOWS:
                    workflow = await self.segmented_video_generation(workflow.name, {}, duration=data["video_duration"])
                else:
                    workflow = with_video_duration(workflow, video_timing(workflow), data["video_duration"])
            if workflow.kind == "image_to_text":
                if type(data.get("count", 1)) is not int or data.get("count", 1) != 1:
                    raise WorkflowError("反推每张图片仅执行一次。")
                if not workflow.image_inputs or not workflow.outputs:
                    raise WorkflowError("反推工作流缺少图片输入或文字输出。")
                image = await asyncio.to_thread(self.read_queue_reference, data)
                if image is None:
                    raise WorkflowError("请先选择反推图片。")
                image_node = workflow.image_inputs[0].node
                async def validate(graph):
                    schemas = await self._node_schemas(workflow, cached=True)
                    validate_graph(graph, schemas, {(image_node, "image")})
                job = self.service.start_caption_job(f"studio:{request.username}", workflow, image, validate)
                return accepted([job], queued=True)
            final_seed = None
            if "h3_final" in data:
                workflow = h3_final_inputs(workflow, data["h3_final"])
                final_seed = workflow.default_seed
            regional = {"regional": data["regional"]} if "regional" in data else {}
            if "role_ref_kv" in data:
                if workflow.name != ANIMA_WORKFLOW or not isinstance(data["role_ref_kv"], dict):
                    raise WorkflowError("Anima Role Ref KV 仅支持 Anima T2I。")
                regional["role_ref_kv"] = data["role_ref_kv"]
            if "ip_adapters" in data:
                if workflow.name != ADVANCED_V40_WORKFLOW or not isinstance(data["ip_adapters"], dict):
                    raise WorkflowError("IP-Adapter 可选功能仅支持 Advanced Gemma V40。")
                regional["ip_adapters"] = data["ip_adapters"]
            if "upscale" in data:
                regional["upscale"] = data["upscale"]
            if "sampling" in data:
                regional["sampling"] = data["sampling"]
            if "anima_upscale" in data:
                regional["anima_upscale"] = data["anima_upscale"]
            if "detailer" in data:
                regional["detailer"] = data["detailer"]
            if "anima_detailer" in data:
                regional["anima_detailer"] = data["anima_detailer"]
            if regional and workflow.name not in {ADVANCED_V40_WORKFLOW, ANIMA_WORKFLOW, *DETAILER_WORKFLOWS}:
                raise WorkflowError("此工作流不支持所选任务功能。")
            if "anima_detailer" in regional and workflow.name != ANIMA_DETAILER_WORKFLOW:
                raise WorkflowError("此工作流不支持 Anima Detailer 任务功能。")
            if workflow.name == ANIMA_DETAILER_WORKFLOW and regional.keys() - {"anima_detailer"}:
                raise WorkflowError("Anima Detailer 不支持所选任务功能。")
            if "detailer" in regional and workflow.name != DETAILER_WORKFLOW:
                raise WorkflowError("此工作流不支持 Detailer 任务功能。")
            if workflow.name == DETAILER_WORKFLOW and regional.keys() - {"detailer"}:
                raise WorkflowError("Detailer V40 不支持所选任务功能。")
            if "upscale" in regional and workflow.name != ADVANCED_V40_WORKFLOW:
                raise WorkflowError("此工作流不支持前后两段放大。")
            if "anima_upscale" in regional and workflow.name != ANIMA_WORKFLOW:
                raise WorkflowError("此工作流不支持 Anima Ultimate SD Upscaler。")
            if not inputs["simple"]:
                raise WorkflowError("当前工作流不能用生成任务表单执行。")
            if (prompt.strip() and not inputs["positive"]) or (negative.strip() and not inputs["negative"]):
                raise WorkflowError("当前工作流没有对应的提示词输入。")
            if any(data.get(key) for key in ("image", "reference_id", "reference_origin", "mask")) and not inputs["reference"]:
                raise WorkflowError("当前工作流没有对应的单张参考图输入。")
            if data.get("mask") and not inputs["mask"]:
                raise WorkflowError("当前工作流没有对应的遮罩输入。")
            if "h3_media" in data:
                if not inputs["h3_media"]:
                    raise WorkflowError("当前工作流未启用 H3 媒体加载器。")
                workflow = self.with_h3_media(workflow, data["h3_media"])
            controls, sources, control_archive = await asyncio.to_thread(
                self.prepare_controls, workflow.name, data.get("controlnets"),
            )
            image = None
            if inputs["reference"]:
                image = await asyncio.to_thread(self.read_queue_reference, data)
                if image is None and workflow.image_required and not isinstance(workflow, MossWorkflow):
                    raise WorkflowError("当前工作流需要一张参考图。")
            if not prompt.strip() and not preset and workflow.name in V40_WORKFLOWS and workflow.positive:
                field = workflow.positive[0]
                prompt = workflow.graph[field.node]["inputs"][field.name]
            negative = negative if negative.strip() else None
            preset_details = None
            if preset:
                account = data.get("preset_account")
                row = await self.get_preset(account, preset)
                base = row["positive"]
                preset_details = self.preset_use(account, row, selector=preset)
                prompt = f"{base}, {prompt}" if prompt.strip() else base
                if negative is None:
                    negative = row["negative"] or None
            if not inputs["negative"]:
                negative = None
            if isinstance(workflow, KreaWorkflow):
                changes = data.get("krea2")
                if changes is not None and (not isinstance(changes, dict) or changes.keys() - krea_task_branches(workflow)):
                    raise WorkflowError("Krea 2 本次任务分支无效。")
                if changes:
                    workflow = krea_workflow(
                        workflow.name, workflow.profile_graph, workflow.profile_settings, workflow.mapping, changes=changes,
                    )
                workflow = await asyncio.to_thread(workflow.for_reference, image)
            elif "krea2" in data:
                raise WorkflowError("当前工作流没有 Krea 2 任务分支。")
            if isinstance(workflow, MossWorkflow):
                workflow = workflow.for_task(data.get("moss"), data.get("moss_layout"), image)
                if not workflow.positive:
                    prompt, preset_details = "", None
                schemas = await self._node_schemas(workflow, cached=True)
                resolve_moss_speed_models(workflow.graph, schemas)
                validate_graph(workflow.graph, schemas, {(field.node, field.name) for field in workflow.image_inputs})
            elif "moss" in data or "moss_layout" in data:
                raise WorkflowError("当前工作流没有 MOSS AusBoss 任务选项。")
            owner = f"studio:{request.username}"
            loras, sweep, count = data.get("loras", []), data.get("lora_sweep", False), data.get("count", 1)
            if not isinstance(loras, list) or len(loras) > 128 or type(sweep) is not bool:
                raise WorkflowError("LoRA 任务参数无效。")
            step_sweep = data.get("lora_step_sweep")
            if "lora_step_sweep" in data:
                if (sweep or not isinstance(step_sweep, dict) or set(step_sweep) != {"id", "versions"}
                        or not isinstance(step_sweep["id"], str) or not isinstance(step_sweep["versions"], list)):
                    raise WorkflowError("LoRA 步数遍历格式无效。")
                versions = step_sweep["versions"]
                if (not 2 <= len(versions) <= 128 or any(not isinstance(item, str) for item in versions)
                        or len(set(versions)) != len(versions)):
                    raise WorkflowError("请选择至少两个不同的训练步数。")
            if type(count) is not int or not 1 <= count <= self.service.queue_limit:
                raise WorkflowError(f"生成批次须为 1 到 {self.service.queue_limit} 的整数。")
            if workflow.name in VIDEO_TOOLS:
                workflow = await self._video_tool_task(workflow, data.get("video_sources", {}), data.get("depth_method"), count)
                if not prompt.strip() and not preset and workflow.positive:
                    field = workflow.positive[0]
                    prompt = workflow.graph[field.node]["inputs"][field.name]
            elif "video_sources" in data or "depth_method" in data:
                raise WorkflowError("当前工作流没有对应的视频素材输入。")
            if (workflow.name == ANIMA_WORKFLOW and data.get("defer_preparation") is True
                    and not sweep and step_sweep is None and (loras or owner not in self.anima.pending_loras)):
                snapshot = await self.anima.generation_snapshot(workflow)
                workflow = snapshot[0]

                async def prepare():
                    if loras:
                        variants = await self._queue_lora_variants(
                            workflow, loras, False, count, controls, has_reference=image is not None,
                            regional=regional, snapshot=snapshot,
                        )
                        return variants[0]
                    return await self.anima.for_generation(
                        workflow, regional, image is not None, {}, controlnets=controls, snapshot=snapshot,
                    )

                jobs = self.service.queue_preparation(
                    owner, workflow, prepare, prompt, negative, count, preset=preset_details, image_data=image,
                    timeout_seconds=self.service.qq_timeout_for(workflow), image_nsfw=image_nsfw,
                    reference_origin=data.get("_reference_origin"), control_sources=sources, control_archive=control_archive,
                )
                return accepted(jobs)
            if loras or sweep or step_sweep is not None:
                variants = await self._queue_lora_variants(
                    workflow, loras, sweep, count, controls, step_sweep=step_sweep,
                    has_reference=image is not None, regional=regional, selections=selections,
                )
                settings = {
                    "timeout_seconds": self.service.qq_timeout_for(workflow), "image_data": image,
                    "control_sources": sources, "control_archive": control_archive,
                    "reference_origin": data.get("_reference_origin"),
                    "image_nsfw": image_nsfw,
                }
                if sweep or step_sweep is not None:
                    seed_limit = min((candidate._seed_max(field) for candidate in variants for field in candidate.seeds),
                                     default=2**63 - 1)
                    seed, *repeat_seeds = [secrets.randbelow(seed_limit + 1) for _ in range(count)]
                    jobs = await self.service.start_lora_sweep(
                        owner, variants, [(prompt, negative, preset_details)], seed,
                        image_folder=None, allow_nsfw=True, repeat_seeds=repeat_seeds, **settings,
                    )
                else:
                    jobs = await self.service.start_batch(
                        owner, prompt, variants[0], negative, count, preset=preset_details, **settings,
                    )
                return accepted(jobs)
            catalog = self.anima if workflow.name == ANIMA_WORKFLOW else (
                self.lora_families["illustrious"] if workflow.name == WAI_WORKFLOW else None
            )
            if workflow.name in DETAILER_WORKFLOWS:
                family = workflow.sweep_lora_family
                catalog = self.lora_families.get(family) or self.extra_lora_catalogs.get(family)
            reservation = (owner, workflow.name) if workflow.name in DETAILER_WORKFLOWS else owner
            lock = catalog.submission_locks.setdefault(reservation, asyncio.Lock()) if catalog else nullcontext()
            async with lock:
                pending = catalog.pending_loras.get(reservation) if catalog else None
                options = {"loras": pending} if pending is not None else {}
                if workflow.name == ANIMA_WORKFLOW:
                    workflow = await self.anima.for_generation(workflow, {**options, **regional}, image is not None, {}, controlnets=controls)
                elif workflow.name in DETAILER_WORKFLOWS and pending is not None:
                    workflow = (await self._queue_lora_variants(workflow, pending, False, count, controls, regional=regional))[0]
                elif workflow.name == ANIMA_DETAILER_WORKFLOW:
                    workflow = await self.v40_generation(workflow.name, regional)
                elif workflow.name == AIO_WORKFLOW:
                    workflow = await asyncio.to_thread(self.aio_generation, image is not None)
                elif workflow.name == WAI_WORKFLOW:
                    workflow = await self.illustrious_generation(options)
                elif workflow.name in H3_WORKFLOWS and image is not None:
                    workflow = h3_with_reference(workflow)
                elif controls or regional:
                    workflow = await self.v40_generation(workflow.name, regional, controlnets=controls)
                workflow = await self.with_configured_training_loras(workflow)
                jobs = await self.service.start_batch(
                    owner, prompt, workflow, negative, count,
                    timeout_seconds=self.service.qq_timeout_for(workflow), preset=preset_details, image_data=image,
                    seed=final_seed,
                    image_nsfw=image_nsfw,
                    reference_origin=data.get("_reference_origin"),
                    control_sources=sources, control_archive=control_archive,
                )
                if pending is not None and catalog.pending_loras.get(reservation) is pending:
                    catalog.pending_loras.pop(reservation)
            return accepted(jobs)
        except (ComfyError, OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    def _command_template_file(self):
        root = self.service.data_dir.resolve()
        path = root / "command_templates.json"
        if path.resolve() != path:
            raise WorkflowError("常用命令文件必须位于插件数据目录。")
        return path

    @staticmethod
    def _read_command_templates(path):
        if not path.is_file():
            return {}
        rows = json.loads(path.read_bytes())
        if not isinstance(rows, dict) or any(not isinstance(command, str) for command in rows.values()):
            raise WorkflowError("常用命令文件格式无效。")
        return rows

    async def command_templates(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            rows = await asyncio.to_thread(self._read_command_templates, self._command_template_file())
            return json_response({"templates": rows})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    @staticmethod
    def _command_template_name(name):
        if not isinstance(name, str) or not re.fullmatch(r"[^\x00-\x1f]{1,64}", name.strip()):
            raise WorkflowError("常用命令名称须为 1 到 64 个字符。")
        return name.strip()

    @staticmethod
    def _command_template_text(command):
        if not isinstance(command, str) or not 1 <= len(command.strip()) <= TASK_COMMAND_LIMIT:
            raise WorkflowError("请填写不超过 16000 字符的任务命令。")
        return command.strip()

    async def save_command_template(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 128 * 1024:
                raise WorkflowError("常用命令数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or "command" not in data:
                raise WorkflowError("请指定要保存或删除的常用命令。")
            name = self._command_template_name(data.get("name"))
            command = None if data["command"] is None else self._command_template_text(data["command"])
            path = self._command_template_file()
            async with self.service.state_lock:
                rows = await asyncio.to_thread(self._read_command_templates, path)
                if command is None:
                    rows.pop(name, None)
                else:
                    if name not in rows and len(rows) >= 50:
                        raise WorkflowError("最多保存 50 条常用命令。")
                    rows[name] = command
                path.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(atomic_write, path, profile_bytes(rows))
            return json_response({"templates": rows})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def import_command_templates(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > COMMAND_IMPORT_LIMIT:
                raise WorkflowError("常用命令文件过大。")
            data = json.loads(body)
            templates = data.get("templates") if isinstance(data, dict) else None
            if not isinstance(templates, dict) or len(templates) > 50 or type(data.get("replace")) is not bool:
                raise WorkflowError("请选择包含最多 50 条常用命令的 JSON。")
            incoming = {}
            for title, text in templates.items():
                name = self._command_template_name(title)
                if name in incoming:
                    raise WorkflowError(f"常用命令文件包含重复名称：{name}")
                incoming[name] = self._command_template_text(text)
            path = self._command_template_file()
            async with self.service.state_lock:
                rows = await asyncio.to_thread(self._read_command_templates, path)
                imported = incoming if data["replace"] else {name: text for name, text in incoming.items() if name not in rows}
                rows.update(imported)
                if len(rows) > 50:
                    raise WorkflowError("合并后超过 50 条常用命令，请删除部分命令后再导入。")
                if imported:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    await asyncio.to_thread(atomic_write, path, profile_bytes(rows))
            return json_response({"templates": rows, "imported": len(imported), "skipped": len(incoming) - len(imported)})
        except (OSError, ValueError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def cancel_job(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 1024:
                raise WorkflowError("取消任务的请求过大。")
            data = json.loads(body)
            job_id = data.get("id") if isinstance(data, dict) else None
            if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id):
                raise WorkflowError("任务 ID 无效。")
            return json_response(self._queue_row(await self.service.cancel_job(job_id)))
        except (ComfyError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def cancel_all(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            data = json.loads(body or b"{}")
            if data == {}:
                return json_response(await self.service.cancel_all())
            if not isinstance(data, dict) or set(data) != {"ids"} or not isinstance(data["ids"], list):
                raise ValueError("取消任务列表无效。")
            ids = data["ids"]
            if any(not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) for key in ids):
                raise ValueError("取消任务 ID 无效。")
            return json_response(await self.service.cancel_all(set(ids)))
        except (ValueError, RecursionError):
            return error_response("取消任务列表无效，请刷新后重试。", status_code=400)

    async def input_entries(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            directory = request.query.get("directory", "")
            page = request.query.get("page", "1")
            if not re.fullmatch(r"[1-9][0-9]{0,6}", page):
                raise WorkflowError("input 页码须为从 1 开始的整数。")
            data = await asyncio.to_thread(self.input_library.list, directory, int(page))
            return json_response(data, headers={"Cache-Control": "no-store"})
        except InputUnavailable as exc:
            return error_response(str(exc), status_code=503)
        except WorkflowError as exc:
            return error_response(str(exc), status_code=400)

    async def pick_input_file(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        if sys.platform != "win32":
            return error_response("Windows 文件选择仅在 Windows 主机可用。", status_code=503)
        if self.file_dialog_lock.locked():
            return error_response("请先完成已打开的 Windows 文件窗口。", status_code=409)
        async with self.file_dialog_lock:
            try:
                root = await asyncio.to_thread(self.input_library.root)
                result = await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, "-I", "-X", "utf8", "-c", INPUT_FILE_DIALOG, str(root)],
                    capture_output=True, encoding="utf-8", check=True, timeout=120,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                selected = result.stdout.rstrip("\r\n")
                if not selected:
                    return json_response({"cancelled": True})
                path = Path(selected)
                if not path.is_relative_to(root):
                    raise WorkflowError("请在 ComfyUI input 目录内选择图片。")
                identity = path.relative_to(root).as_posix()
                await asyncio.to_thread(self.input_library.read_image, identity)
                return json_response({"id": identity})
            except subprocess.TimeoutExpired:
                return error_response("Windows 文件选择超时，请重新打开。", status_code=408)
            except (InputUnavailable, OSError, subprocess.CalledProcessError):
                return error_response("Windows 文件窗口不可用，请使用网页预览选图。", status_code=503)
            except WorkflowError as exc:
                return error_response(str(exc), status_code=400)

    async def input_preview(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            src = await asyncio.to_thread(self.input_library.preview, request.query.get("id"))
            return json_response({"src": src}, headers={"Cache-Control": "no-store"})
        except InputUnavailable as exc:
            return error_response(str(exc), status_code=503)
        except WorkflowError as exc:
            return error_response(str(exc), status_code=400)

    async def control_assets(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            state, page = request.query.get("state", "unevaluated"), request.query.get("page", "1")
            control_type = request.query.get("type")
            if not re.fullmatch(r"[1-9][0-9]{0,6}", page):
                raise WorkflowError("控制图页码无效。")
            def listing():
                return self._control_archive().list(state, int(page), control_type=control_type)
            return json_response(await asyncio.to_thread(listing))
        except InputUnavailable as exc:
            return error_response(str(exc), status_code=503)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def control_asset_preview(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            asset_id = request.query.get("id")
            original = request.query.get("original") == "1"
            def preview():
                archive = self._control_archive()
                mime, data = archive.read(asset_id, original=original)
                asset = archive.lookup(asset_id)
                return {"src": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}", "asset": asset}
            return json_response(await asyncio.to_thread(preview))
        except InputUnavailable as exc:
            return error_response(str(exc), status_code=503)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def rate_control_asset(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 4096:
                raise WorkflowError("控制图请求过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or data.keys() not in ({"id", "state"}, {"id", "name"}, {"id", "delete"}):
                raise WorkflowError("控制图评价无效。")
            def rate():
                archive = self._control_archive()
                if "name" in data:
                    return archive.rename(data["id"], data["name"])
                if "delete" in data:
                    if data["delete"] is not True:
                        raise WorkflowError("删除标记无效。")
                    archive.delete(data["id"])
                    return None
                return archive.rate(data["id"], data["state"])
            return json_response({"asset": await asyncio.to_thread(rate)})
        except InputUnavailable as exc:
            return error_response(str(exc), status_code=503)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def images(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            review = self.service.image_reviews
            state = request.query.get("state", "unevaluate")
            raw = request.query.get("filters", "")
            filters = {}
            if raw:
                if len(raw) > 8192:
                    raise WorkflowError("筛选条件过多。")
                selected = json.loads(raw)
                if not isinstance(selected, dict) or any(
                    key not in (*IMAGE_FILTERS, "keyword", "annotated") or not isinstance(values, list) or len(values) > 50
                    or any(not isinstance(value, str) or len(value) > 1024 for value in values)
                    for key, values in selected.items()
                ):
                    raise WorkflowError("图片筛选条件无效。")
                filters = {key: set(values) for key, values in selected.items() if values}
            rating = request.query.get("rating", "")
            lora_match = request.query.get("lora_match", "any")
            include_sources = request.query.get("include_sources") == "1"
            group_sources = request.query.get("group_sources") == "1"
            sort = request.query.get("sort")
            family = request.query.get("family", "")
            if (state not in (*REVIEW_STATES, "review") or rating not in ("", *REVIEW_RATINGS)
                    or family not in ("", "animes", "real", "control")
                    or lora_match not in ("any", "all") or sort not in (None, *GALLERY_SORT_MODES)):
                raise WorkflowError("图片列表参数无效。")
            if request.query.get("facets") == "1":
                if state == "review":
                    facets = {key: {} for key in IMAGE_FILTERS}
                    for source, label in zip(PENDING_STATES, ("animes", "real"), strict=True):
                        if not family or family == label:
                            options = await asyncio.to_thread(review.filter_options, source, rating)
                            for key in facets:
                                facets[key].update(options[key])
                else:
                    facets = await asyncio.to_thread(review.filter_options, state, rating, include_sources=include_sources and not group_sources)
                missing = {"preset": "未使用预设 / 无记录", "workflow": "未记录工作流",
                           "config": "未使用工作流配置 / 无记录", "lora": "未使用 LoRA / 无记录",
                           "model": "未标注模型", "tag": "无标签"}
                return json_response({"facets": {
                    key: [{"id": "", "label": missing[key]}, *(
                        {"id": value, "label": label}
                        for value, label in sorted(options.items(), key=lambda row: (row[1].casefold(), row[0]))
                    )]
                    for key, options in facets.items()
                }})
            page = request.query.get("page")
            if page is not None and not re.fullmatch(r"[1-9][0-9]{0,6}", page):
                raise WorkflowError("图片列表参数无效。")
            page = int(page) if page is not None else None
            if state == "review":
                def combined():
                    controls = []
                    if not filters and not rating and family in ("", "control"):
                        try:
                            controls = self._control_archive().pending_assets()
                        except InputUnavailable:
                            pass
                    return review.review_queue(controls, rating, page or 1, family=family, filters=filters,
                                               lora_match=lora_match, sort=sort)

                result = await asyncio.to_thread(combined)
            elif state == "unevaluate" and sort != "custom" and request.query.get("flat") != "1":
                limit = number(self.service.config, "review_task_limit", 5, 1, 50)
                result = await asyncio.to_thread(review.pending, limit, filters=filters, page=page, lora_match=lora_match, sort=sort)
            else:
                result = await asyncio.to_thread(
                    review.gallery, rating, page or 1, state=state, filters=filters, lora_match=lora_match,
                    include_sources=include_sources,
                    group_sources=group_sources, sort=sort,
                )
            items = result.get("images")
            if items is None:
                items = [item for job in result["jobs"] for item in job["images"]]
            presets = {review.preset_identity(preset) for item in items if (preset := item.get("generation", {}).get("preset"))}
            current_presets = await self._current_gallery_presets(presets)
            for item in items:
                preset = item.get("generation", {}).get("preset")
                if preset:
                    identity = review.preset_identity(preset)
                    account = preset.get("account")
                    item["generation"]["preset"] = {
                        "name": preset["name"],
                        **({"id": preset["id"]} if "id" in preset else {}),
                        **({"account": account} if isinstance(account, str) and identity in current_presets else {}),
                    }
            return json_response(result, headers={"Cache-Control": "no-store"} if sort == "custom" else None)
        except (OSError, ValueError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def image_order(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            state = request.query.get("state", "unevaluate")
            order = await asyncio.to_thread(self.service.image_reviews.gallery_order, state)
            return json_response(order, headers={"Cache-Control": "no-store"})
        except (OSError, ValueError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_image_order(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 8192:
                raise WorkflowError("图集排序请求过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or any(not isinstance(value, str) or not value for value in data.values()):
                raise WorkflowError("图集排序参数无效。")
            await self.service.initialize()
            review = self.service.image_reviews
            if data.keys() == {"state", "sort"}:
                await asyncio.to_thread(review.set_gallery_sort, **data)
            elif data.keys() == {"state", "id", "anchor", "placement"}:
                await asyncio.to_thread(review.reorder, data["state"], data["id"], data["anchor"], data["placement"])
            else:
                raise WorkflowError("图集排序参数无效。")
            return json_response({})
        except (OSError, ValueError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def _current_gallery_presets(self, identities):
        libraries = {}
        current = set()
        for key in identities:
            if not key.startswith("id:"):
                continue
            account, _, identity = key[3:].rpartition(":")
            if not account:
                continue
            if account not in libraries:
                try:
                    libraries[account] = {row["id"] for row in await self.preset_rows(account)}
                except (OSError, ValueError):
                    libraries[account] = set()
            if identity in libraries[account]:
                current.add(key)
        return current

    async def rate_image(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 8 * 1024:
                raise WorkflowError("图片评价数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or not all(isinstance(data.get(key), str) for key in ("id", "state")):
                raise WorkflowError("图片评价格式无效。")
            source = data.get("source", "unevaluate")
            if not isinstance(source, str):
                raise WorkflowError("图片来源格式无效。")
            if "rating" in data:
                if source != data["state"] or not isinstance(data["rating"], str):
                    raise WorkflowError("请在当前图集中修改图片分级。")
                await asyncio.to_thread(self.service.image_reviews.reclassify, data["id"], source, data["rating"])
            else:
                await asyncio.to_thread(self.service.image_reviews.rate, data["id"], data["state"], source=source)
            return json_response({})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def delete_image(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 8 * 1024:
                raise WorkflowError("图片删除数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or not all(isinstance(data.get(key), str) for key in ("id", "state")):
                raise WorkflowError("图片删除格式无效。")
            await asyncio.to_thread(self.service.image_reviews.delete, data["id"], data["state"], owner=f"studio:{request.username}")
            return json_response({})
        except (OSError, ValueError, sqlite3.Error) as exc:
            return error_response(str(exc), status_code=400)

    async def batch_images(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 256 * 1024:
                raise WorkflowError("批量图片请求过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or data.get("action") not in ("move", "delete"):
                raise WorkflowError("请选择批量移动或删除。")
            ids, kind, source = data.get("ids"), data.get("kind"), data.get("source")
            if (not isinstance(ids, list) or not 1 <= len(ids) <= 100
                    or any(not isinstance(item, str) or not 1 <= len(item) <= 2048 for item in ids)
                    or len(ids) != len(set(ids))):
                raise WorkflowError("请选取 1 到 100 张不同的图片。")
            if kind not in ("images", "controls"):
                raise WorkflowError("图集类型无效。")
            control = kind == "controls"
            sources = CONTROL_ASSET_STATES if control else REVIEW_STATES
            if not isinstance(source, str) or source not in sources:
                raise WorkflowError("来源图集无效。")
            destination = data.get("destination")
            deleting = data["action"] == "delete"
            rating = None
            if not deleting:
                if not isinstance(destination, str):
                    raise WorkflowError("目标图集无效。")
                if not control and destination.startswith("rating:"):
                    rating = destination.removeprefix("rating:")
                    if rating not in REVIEW_RATINGS:
                        raise WorkflowError("目标图片分级无效。")
                elif destination == source or destination not in (CONTROL_ASSET_STATES if control else GALLERY_STATES):
                    raise WorkflowError("目标图集无效。")

            owner = f"studio:{request.username}"

            def apply():
                archive = self._control_archive() if control else self.service.image_reviews
                completed, failed = [], []
                for identity in ids:
                    try:
                        if deleting:
                            if control:
                                archive.delete(identity, source=source)
                            else:
                                archive.delete(identity, source, owner=owner)
                        elif rating is not None:
                            archive.reclassify(identity, source, rating)
                        else:
                            archive.rate(identity, destination, source=source)
                    except (OSError, ValueError, sqlite3.Error) as exc:
                        failed.append({"id": identity, "message": str(exc)})
                    else:
                        completed.append(identity)
                return {"completed": completed, "failed": failed}

            return json_response(await asyncio.to_thread(apply))
        except InputUnavailable as exc:
            return error_response(str(exc), status_code=503)
        except (OSError, ValueError, sqlite3.Error) as exc:
            return error_response(str(exc), status_code=400)

    async def generate_thumbnails(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            body = await request.body()
            if len(body) > 1024:
                raise WorkflowError("缩略图请求数据过大。")
            data = json.loads(body) if body else {}
            state = data.get("state", "favourite") if isinstance(data, dict) else None
            if state not in GALLERY_STATES:
                raise WorkflowError("请选择有效的图片图集。")
            result = await asyncio.to_thread(self.service.image_reviews.generate_gallery_thumbnails, state)
            return json_response(result)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def backfill_image_metadata(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        if request.method == "POST":
            try:
                await self.service.initialize()
            except (OSError, ValueError) as exc:
                return error_response(str(exc), status_code=400)
            if self.metadata_backfill_task is None or self.metadata_backfill_task.done():
                self.metadata_backfill_stop.clear()
                progress = dict.fromkeys(("total", "written", "existing", "unavailable", "failed"), 0)
                self.metadata_backfill = progress
                self.metadata_backfill_task = asyncio.create_task(self._run_metadata_backfill(progress))
        task = self.metadata_backfill_task
        return json_response({"running": task is not None and not task.done(), **(self.metadata_backfill or {})},
                             headers={"Cache-Control": "no-store"})

    async def _run_metadata_backfill(self, progress):
        try:
            await asyncio.to_thread(
                self.service.image_reviews.backfill_gallery_metadata, self.service.local_workspace,
                self.service.client.max_image_bytes, progress, self.metadata_backfill_stop,
            )
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            progress["error"] = "扫描图集中断，已写入的图片可保留。"

    async def close_metadata_backfill(self):
        self.metadata_backfill_stop.set()
        if self.metadata_backfill_task is not None:
            await self.metadata_backfill_task
        if self.image_storage_task is not None:
            await self.image_storage_task

    async def image_storage(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        if not self.service.reference_images:
            return error_response("请连接使用本地输入目录的 ComfyUI。", status_code=400)
        try:
            if request.method == "POST":
                body = await request.body()
                if len(body) > 1024:
                    raise WorkflowError("图片存储请求过大。")
                data = json.loads(body)
                action = data.get("action") if isinstance(data, dict) else None
                if action not in ("scan", "merge", "cleanup"):
                    raise WorkflowError("请选择有效的图片存储操作。")
                await self.service.initialize()
                if self.image_storage_task and not self.image_storage_task.done():
                    raise WorkflowError("图片存储维护正在进行。")
                if action != "scan" and (
                    not self.image_storage_plan or data.get("scan_id") != self.image_storage_report.get("scan_id")
                ):
                    raise WorkflowError("请先扫描并确认当前预览。")
                self.image_storage_task = asyncio.create_task(self._run_image_storage(action))
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)
        running = self.image_storage_task is not None and not self.image_storage_task.done()
        return json_response({**self.image_storage_report, "running": running}, headers={"Cache-Control": "no-store"})

    async def _unused_reference_images(self):
        queue = await self.service.client.request("GET", "/queue")
        if not isinstance(queue, dict) or not all(isinstance(queue.get(key), list) for key in ("queue_running", "queue_pending")):
            raise WorkflowError("暂时无法核对 ComfyUI 队列，未清理素材。")
        accepted = [(job.configuration or {}).get("graph", {}) for job in self.service.jobs.values()
                    if job.task and not job.task.done()]
        return await asyncio.to_thread(
            self.service.reference_images.unused, self.service.data_dir, self.service.local_workspace,
            self.service.image_reviews.root, self.service.image_reviews.physical_states(),
            blobs=(json.dumps(queue).encode(), json.dumps(accepted).encode()),
        )

    async def _run_image_storage(self, action):
        assets = self.service.reference_images
        reviews = self.service.image_reviews
        limit = self.service.client.max_image_bytes
        plan = self.image_storage_plan
        self.image_storage_report = {"action": action}
        self.image_storage_plan = None
        try:
            if action == "scan":
                groups, aliases = await asyncio.to_thread(assets.scan_uploads, reviews.root, reviews.physical_states())
                snapshots = await asyncio.to_thread(reviews.legacy_refinement_snapshots, limit)
                try:
                    unused = await self._unused_reference_images()
                except (OSError, ValueError, ComfyError) as exc:
                    unused = []
                    self.image_storage_report["cleanup_error"] = str(exc)
                self.image_storage_plan = groups, aliases, snapshots, unused
                self.image_storage_report.update({
                    "scan_id": uuid.uuid4().hex,
                    "duplicates": sum(len(paths) for _, _, paths in aliases),
                    "duplicate_bytes": sum(paths[0][1].st_size for _, _, paths in aliases),
                    "unindexed": sum(not any(ASSET_NAME.fullmatch(path.name) for path, _ in group) for group in groups.values()),
                    "snapshots": len(snapshots), "snapshot_bytes": sum(row[2] for row in snapshots),
                    "unused": len(unused), "unused_bytes": sum(info.st_size for _, info in unused),
                })
            elif action == "merge":
                groups, aliases, snapshots, _ = plan
                self.image_storage_report.update(await asyncio.to_thread(assets.merge_uploads, aliases))
                self.image_storage_report.update(await asyncio.to_thread(assets.index_uploads, groups))
                self.image_storage_report.update(await asyncio.to_thread(
                    reviews.migrate_refinement_snapshots, snapshots, groups, limit,
                ))
            else:
                current = await self._unused_reference_images()
                self.image_storage_report.update(await asyncio.to_thread(assets.clear_unused, plan[3], current))
        except (OSError, ValueError, ComfyError, KeyError) as exc:
            self.image_storage_report["error"] = str(exc)

    def _gallery_zip(self, kind, state):
        source = self.service.image_reviews if kind == "images" else self._control_archive()
        output = TemporaryFile()
        try:
            with ZipFile(output, "w", strict_timestamps=False) as archive:
                source.write_gallery_zip(state, archive)
                if not archive.filelist:
                    raise WorkflowError("所选图集暂无图片。")
            size = output.tell()
            output.seek(0)
            return output, size
        except BaseException:
            output.close()
            raise

    async def export_gallery(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        kind, state = request.query.get("kind"), request.query.get("state")
        if kind not in {"images", "controls"}:
            return error_response("请选择要导出的图集。", status_code=400)
        try:
            output, size = await asyncio.to_thread(self._gallery_zip, kind, state)
        except InputUnavailable as exc:
            return error_response(str(exc), status_code=503)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

        def chunks():
            with output:
                yield from iter(lambda: output.read(1024 * 1024), b"")

        return stream_response(chunks(), content_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="astrbot-{kind}-{state}.zip"',
            "Content-Length": str(size),
            "Cache-Control": "no-store",
        })

    async def detach_refinement(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            body = await request.body()
            if len(body) > 8192:
                raise WorkflowError("解除关联数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or not all(isinstance(data.get(key), str) for key in ("id", "state")):
                raise WorkflowError("解除关联格式无效。")
            if "preview_hidden" in data:
                await asyncio.to_thread(
                    self.service.image_reviews.set_refinement_preview, data["id"], data["state"], data["preview_hidden"],
                )
            else:
                await asyncio.to_thread(self.service.image_reviews.detach_refinement, data["id"], data["state"])
            return json_response({})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def refinement_image(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            mime, data = await asyncio.to_thread(
                self.service.image_reviews.refinement_input, request.query.get("id"),
                request.query.get("original") == "1", self.service.client.max_image_bytes,
            )
            info = await asyncio.to_thread(self.service.image_reviews.refinement_info, request.query.get("id"))
            return json_response({"src": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}", "image": info})
        except (OSError, ValueError, KeyError) as exc:
            return error_response(str(exc), status_code=400)

    async def image_lineage(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            result = await asyncio.to_thread(self.service.image_reviews.lineage, request.query.get("id"))
            return json_response(result)
        except (OSError, ValueError, KeyError) as exc:
            return error_response(str(exc), status_code=400)

    async def edit_image_details(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            raw = await request.body()
            if len(raw) > 512 * 1024:
                raise WorkflowError("图片标注过大。")
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("manual"), dict):
                raise WorkflowError("请提交图片标注。")
            fields = data["manual"]
            preset = fields.get("preset")
            if isinstance(preset, dict) and "id" in preset:
                account = preset.get("account")
                if not isinstance(account, str) or not isinstance(preset["id"], str):
                    raise WorkflowError("预设账号或编号无效。")
                row = await self.get_preset(account, preset["id"])
                if row["id"] != preset["id"]:
                    raise WorkflowError("预设已变更，请重新选择。")
                fields["preset"] = self.preset_use(account, row)
            return json_response(await asyncio.to_thread(
                self.service.image_reviews.edit_details, data.get("id"), data.get("state"),
                data.get("revision", ""), fields,
            ))
        except (OSError, ValueError, KeyError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def image_details(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            if request.query.get("choices") == "loras":
                files = await lora_loader_files(self.service.client)
                return json_response({"files": sorted(files, key=str.casefold)})
            return json_response(await asyncio.to_thread(
                self.service.image_reviews.details, request.query.get("id"), request.query.get("state"),
                compare=request.query.get("compare") == "1",
            ))
        except (ComfyError, OSError, ValueError, KeyError) as exc:
            return error_response(str(exc), status_code=400)

    async def inherit_image(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            review = self.service.image_reviews
            if request.method == "GET":
                stage = request.query.get("stage", "")
                if not re.fullmatch(r"[1-9][0-9]?", stage):
                    raise WorkflowError("生成轮次无效。")
                result = await asyncio.to_thread(
                    review.inherited_parameters, request.query.get("id"), request.query.get("state"), int(stage),
                )
            else:
                body = await request.body()
                if len(body) > 4096:
                    raise WorkflowError("继承图片请求过大。")
                data = json.loads(body)
                if (not isinstance(data, dict) or data.keys() != {"id", "state"}
                        or not isinstance(data["id"], str) or data["state"] not in REVIEW_STATES):
                    raise WorkflowError("请选择一张图集图片继承。")
                result = await asyncio.to_thread(
                    review.inherit_generation, data["id"], data["state"], workspace=self.service.local_workspace,
                    limit=self.service.client.max_image_bytes,
                )
            return json_response(result, headers={"Cache-Control": "no-store"})
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def replay_image(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            if not self.service.config.get("enabled", True):
                raise ComfyError("ComfyUI 插件已在面板禁用。")
            body = await request.body()
            if len(body) > 4096:
                raise WorkflowError("图片复现请求过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or data.keys() - {"id", "state", "seed", "stage"} or not isinstance(data.get("id"), str):
                raise WorkflowError("请选择一张图集图片复现。")
            seed = data.get("seed", "original")
            if not isinstance(seed, str):
                raise WorkflowError("请使用原种子、随机种子或填写十进制种子。")
            stage = data.get("stage")
            if "stage" in data and type(stage) is not int:
                raise WorkflowError("生成轮次无效。")
            job = await self.service.start_image_replay(f"studio:{request.username}", data["id"], data.get("state"), seed, stage=stage)
            return json_response({"job": self._queue_row(job)})
        except (ComfyError, OSError, ValueError, KeyError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def image_task_copy(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            editor = ImageTaskCopy(self)
            if request.method == "GET":
                trace, _, _, _, graph = await self.service.load_image_replay(
                    request.query.get("id"), request.query.get("state"),
                )
                return json_response(await editor.description(trace, graph))
            if not self.service.config.get("enabled", True):
                raise ComfyError("ComfyUI 插件已在面板禁用。")
            body = await request.body()
            if len(body) > reference_body_limit(self.service.client.max_image_bytes, controls=3):
                raise WorkflowError("复制任务的参数或图片数据过大。")
            data = json.loads(body)
            if not isinstance(data, dict) or data.keys() - {
                "id", "state", "revision", "changes", "images", "preset", "copy_mode", "add_loras",
            }:
                raise WorkflowError("复制任务格式无效。")

            mode = data.get("copy_mode", "strong")
            if mode not in ("strong", "weak"):
                raise WorkflowError("复制模式无效。")

            async def edit(trace, graph):
                return await editor.apply(trace, graph, data)

            job = await self.service.start_image_replay(
                f"studio:{request.username}", data.get("id"), data.get("state"),
                seed_choice="random" if mode == "weak" else "original", edit=edit,
            )
            return json_response({"job": self._queue_row(job)})
        except (ComfyError, OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def image_task_copy_input(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            trace, _, _, _, graph = await self.service.load_image_replay(
                request.query.get("id"), request.query.get("state"),
            )
            return json_response(await ImageTaskCopy(self).preview(trace, graph, request.query.get("node")),
                                 headers={"Cache-Control": "no-store"})
        except (ComfyError, OSError, ValueError, KeyError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_character_sheet(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            limit = self.service.client.max_image_bytes
            raw = await request.body()
            if len(raw) > character_sheet_body_limit(limit):
                raise WorkflowError("拼图超过单张图片大小上限。")
            document = json.loads(raw)
            if not isinstance(document, dict) or document.keys() != {"data", "rating"}:
                raise WorkflowError("请选择要保存的拼图及图片分级。")
            encoded = document["data"]
            if not isinstance(encoded, str) or len(encoded) > 4 * ((limit + 2) // 3):
                raise WorkflowError("拼图数据无效或超过单张图片大小上限。")
            data = base64.b64decode(encoded, validate=True)
            if not data or len(data) > limit:
                raise WorkflowError("拼图为空或超过单张图片大小上限。")
            await self.service.initialize()
            item = await asyncio.to_thread(self.service.image_reviews.save_character_sheet, data, document["rating"])
            return json_response({"image": item, "state": CHARACTER_SHEETS})
        except (OSError, ValueError, RecursionError) as exc:
            return error_response(str(exc), status_code=400)

    async def image_file(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            state = request.query.get("state")
            if state is not None and state not in (*GALLERY_STATES, "unevaluate"):
                raise WorkflowError("请选择有效的图集。")
            identity = request.query.get("id")
            original = request.query.get("original") == "1"
            digest = original and request.query.get("digest") == "1"
            def read():
                mime, data = self.service.image_reviews.read(
                    identity, original, self.service.client.max_image_bytes, state=state,
                )
                result = {"src": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"}
                if digest:
                    result["sha256"] = hashlib.sha256(data).hexdigest()
                return result

            return json_response(await asyncio.to_thread(read))
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def videos(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            page = max(1, int(request.query.get("page", "1")))
            scope = request.query.get("scope", "generated")
            return json_response(await asyncio.to_thread(self.service.video_library.list, page, scope))
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def _video_selection(self):
        body = await request.body()
        if len(body) > 4096:
            raise WorkflowError("视频请求过大。")
        data = json.loads(body)
        if not isinstance(data, dict) or not all(isinstance(data.get(key), str) for key in ("source", "name", "version")):
            raise WorkflowError("请先选择视频。")
        return data["source"], data["name"], data["version"]

    async def video_play(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            selection = await self._video_selection()
            path = await asyncio.to_thread(self.service.video_library.file, *selection)
            if request.plugin_name:
                from astrbot.core import file_token_service

                token = await file_token_service.register_file(str(path), VIDEO_LINK_SECONDS, single_use=False)
                return json_response({"src": f"/api/v1/files/tokens/{token}"})
            now = monotonic()
            self.video_links = {key: link for key, link in self.video_links.items() if link[0] > now}
            if len(self.video_links) >= VIDEO_LINK_LIMIT:
                self.video_links.pop(next(iter(self.video_links)))
            token = secrets.token_urlsafe(32)
            self.video_links[token] = (now + VIDEO_LINK_SECONDS, selection, request.headers.get("authorization", ""))
            return json_response({"src": f"/video/{token}"})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def delete_video(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            selection = await self._video_selection()
            await asyncio.to_thread(self.service.video_library.delete, *selection)
            self.video_links = {key: link for key, link in self.video_links.items() if link[1] != selection}
            return json_response({})
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def archive(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            body = await request.body()
            if len(body) > 64 * 1024:
                raise WorkflowError("归档规则数据过大。")
            return json_response(await self.service.save_archive(json.loads(body)))
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    def _read(self, name):
        if (
            not isinstance(name, str)
            or name not in self.service.workflows
            or name == ANIMA_WORKFLOW
        ):
            raise WorkflowError("请选择可用的工作流。")
        path = workflow_path(self.service.workflow_dir, name)
        raw = read_profile(path)
        data = json.loads(raw)
        graph, settings = profile_parts(data)
        if name == LIGHTNING_WORKFLOW:
            add_lightning_output_nodes(graph)
        workflow = workflow_from_profile(name, data, self.service.workflow_mappings().get(name))
        if isinstance(workflow, (KreaWorkflow, MossWorkflow)):
            graph = workflow.profile_graph
        return path, workflow_revision(raw), graph, settings, workflow, workflow.mapping

    def aio_caption_threshold(self):
        if AIO_WORKFLOW not in self.service.workflows:
            return 0.35
        return aio_options(self._read(AIO_WORKFLOW)[3])["threshold"]

    async def _node_schemas(self, workflow, graph=None, *, cached=False):
        if graph is not None and isinstance(workflow, MossWorkflow):
            graph = workflow.profile_graph
        types = {node["class_type"] for node in (workflow.graph if graph is None else graph).values()}
        if workflow.name == WAI_WORKFLOW:
            types.add("Canny")
        if workflow.name == H3_SEED_FULL:
            types.add("LoraLoaderModelOnly")
        schemas = await self.service.client.node_schemas(types, cached=cached)
        if workflow.kind == "image_to_text":
            self._local_caption_models(schemas)
        return schemas

    async def detailer_generation(self, options):
        return await self.v40_generation(DETAILER_WORKFLOW, options)

    async def v40_generation(self, name, options, *, allow_nsfw=True, controlnets=None):
        _, _, graph, settings, workflow, mapping = await asyncio.to_thread(self._read, name)
        if "v40" not in settings:
            if "ip_adapters" in options:
                raise WorkflowError("请更新 Advanced Gemma V40 工作流以使用 IP-Adapter。")
            if controlnets:
                raise WorkflowError("请更新 V40 工作流以使用独立 ControlNet。")
            return detailer_workflow(graph, settings, mapping, options) if name == DETAILER_WORKFLOW else workflow
        allowed = REPAIR_OPTIONS | ({"img2img", "regional", "upscale", "sampling", "ip_adapters"} if name == ADVANCED_V40_WORKFLOW else {"anima_detailer"} if name == ANIMA_DETAILER_WORKFLOW else {"detailer"})
        if options.keys() - allowed:
            raise WorkflowError("V40 支持单次切换局部修复。Advanced V40 也支持 --img2img on/off。")
        if not allow_nsfw:
            options = {**options, "nsfw_repair": False}
        schemas = await self.service.client.node_schemas(controlnet_node_types(name), cached=True) if any((controlnets or {}).values()) else None
        images = {}
        detailer_task = "detailer" in options
        if detailer_task:
            branches = detailer_options(options["detailer"])
            options = {**{key: value for key, value in options.items() if key != "detailer"}, **branches}
        if "anima_detailer" in options:
            branches = anima_detailer_options(options["anima_detailer"])
            options = {**{key: value for key, value in options.items() if key != "anima_detailer"}, **branches}
        if "sampling" in options:
            branches = sampling_options(name, options["sampling"])
            options = {**{key: value for key, value in options.items() if key != "sampling"}, **branches}
        if "upscale" in options:
            branches = upscale_options(name, options["upscale"])
            options = {**{key: value for key, value in options.items() if key != "upscale"}, **branches}
        if "regional" in options:
            graph, branches, images = await asyncio.to_thread(
                prepare_regional, name, graph, settings, options["regional"], self.service.client.max_image_bytes,
            )
            options = {**{key: value for key, value in options.items() if key != "regional"}, **branches}
        adapter_switches = {}
        if "ip_adapters" in options:
            adapters = options["ip_adapters"]
            if not isinstance(adapters, dict) or any(IP_ADAPTERS[key][0] not in settings["v40"]["branches"]
                                                    for key in adapters.keys() & IP_ADAPTERS.keys()):
                raise WorkflowError("请更新 Advanced Gemma V40 工作流以使用 IP-Adapter。")
            node_types = {IP_ADAPTERS[key][2] for key in adapters.keys() & IP_ADAPTERS.keys()
                          if adapters[key] is not None}
            adapter_schemas = await self.service.client.node_schemas(
                node_types | IP_ADAPTER_LOADER_TYPES,
                cached=True,
            ) if node_types else {}
            graph, adapter_switches, uploads = await asyncio.to_thread(
                prepare_ip_adapters, graph, adapters, adapter_schemas, self.service.client.max_image_bytes,
            )
            options = {**{key: value for key, value in options.items() if key != "ip_adapters"}, **adapter_switches}
            images.update(uploads)
        result = v40_workflow(name, graph, settings, mapping, options, controlnets=controlnets, schemas=schemas)
        for branch, apply, _, _, _, title in IP_ADAPTERS.values():
            if adapter_switches.get(branch) and apply not in result.active:
                raise WorkflowError(f"{title} 未连接到最终输出。")
        if name == ANIMA_DETAILER_WORKFLOW and "103" in result.active:
            validate_graph({"103": result.graph["103"]}, await self.service.client.node_schemas({"ModelPatchLoader"}, cached=True))
        if detailer_task:
            loaders = {key: result.graph[key] for key in ("35", "36") if key in result.active}
            if loaders:
                validate_graph(loaders, await self.service.client.node_schemas({"ControlNetLoader"}, cached=True))
        result.input_images = images
        return result

    def _local_caption_models(self, schemas):
        pixai = self.anima.workspace / "models/pixai_tagger/pixai-tagger-v1.0"
        installed = all((pixai / name).is_file() for name in ("model.safetensors", "config.json"))
        spec = schemas.get("PixAITaggerPlus", {}).get("input", {}).get("required", {}).get("model")
        choices = combo_options(spec)
        if choices is not None:
            choices[:] = [name for name in choices if not name.startswith(("⬇", "（"))
                          and (name != "pixai-tagger-v1.0" or installed)]
        spec = schemas.get("TIPO", {}).get("input", {}).get("required", {}).get("tipo_model")
        choices = combo_options(spec)
        if choices is not None:
            root = self.anima.workspace / "models/kgen"
            installed = {path.name for path in root.glob("*.gguf") if path.is_file()}
            choices[:] = [name for name in choices if name in installed or (
                " | " in name and name.rsplit("/", 1)[-1].replace(" | ", "_", 1) in installed
            )]

    async def reverse_caption(self, image_data):
        if urlsplit(self.service.client.url).hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise WorkflowError("Anima 反推要求 ComfyUI 地址指向本机，以便核对本地模型。")
        _, _, _, _, workflow, _ = self._read(REVERSE_WORKFLOW)
        graph = workflow.prepare_caption()
        image_node = workflow.image_inputs[0].node
        schemas = await self._node_schemas(workflow)
        validate_graph(graph, schemas, {(image_node, "image")})
        return await self.service.run_caption(graph, image_data, image_node, workflow.outputs[0])

    def _check_aio_weights(self, workflow):
        workspace = self.anima.workspace
        if "1370" in workflow.active:
            ckpts = workspace / "custom_nodes/comfyui_controlnet_aux/ckpts"
            if not any(ckpts.rglob("depth_anything_v2_vitl.pth")):
                raise WorkflowError("Depth Anything V2 缺少本地 depth_anything_v2_vitl.pth。请选择其他 LLLite 模式。")
        if "1825" in workflow.active:
            root = (workspace / "models/vosr2").resolve()
            bundle = (root / workflow.graph["1825"]["inputs"]["model"]).resolve()
            if bundle.parent != root:
                raise WorkflowError("VOSR2 模型路径无效。")
            if not all((bundle / name).is_file() for name in (
                "Qwen-Image-vae-2d/config.json", "Qwen-Image-vae-2d/diffusion_pytorch_model.safetensors",
                "dinov2_vitl14.safetensors",
            )) or not any((bundle / name).is_file() for name in (
                "checkpoints/ema_model.safetensors", "clean_weights/ema_model.safetensors", "ema_model.safetensors",
            )):
                raise WorkflowError("VOSR2 缺少本地模型包。请选择其他放大模式。")

    def aio_generation(self, has_image, *, denoise=None):
        _, _, graph, settings, _, mapping = self._read(AIO_WORKFLOW)
        workflow = aio_workflow(graph, settings, has_image, denoise=denoise, mapping=mapping)
        self._check_aio_weights(workflow)
        filenames = []
        for slot in LORA_SLOTS:
            if slot not in workflow.active:
                continue
            inputs = workflow.graph[slot]["inputs"]
            if (inputs.get("strength_model") or inputs.get("strength_clip")) and isinstance(inputs.get("lora_name"), str):
                filenames.append(inputs["lora_name"])
        return self.anima.with_lora_tags(workflow, filenames)

    async def illustrious_generation(self, options):
        _, _, _, settings, workflow, mapping = await asyncio.to_thread(self._read, WAI_WORKFLOW)
        family = self.lora_families.get(workflow.sweep_lora_family)
        if family is None and options.get("loras"):
            family = await self.lora_catalog_for(workflow.sweep_lora_family)
        return await wai_generation(workflow, settings, mapping, family or self.lora_families["illustrious"], options)

    async def illustrious_sweep(self, family, catalog, characters):
        _, _, _, settings, workflow, mapping = await asyncio.to_thread(self._read, WAI_WORKFLOW)
        files = await lora_loader_files(self.service.client)
        return [
            await wai_generation(
                workflow, settings, mapping, family, {"loras": [{"id": entry["id"]}]},
                catalog=catalog, files=files,
            )
            for entry in characters
        ]

    async def svi_lora_catalog(self):
        return svi_lora_files(await self.service.client.node_schemas({"LoraLoaderModelOnly"}))

    async def segmented_video_generation(self, name, options, *, duration=None):
        _, _, graph, settings, current, mapping = await asyncio.to_thread(self._read, name)
        if duration is not None:
            timing = video_timing(current)
            if timing is None:
                raise WorkflowError("当前分段配置不支持按秒设置视频时长。")
            options = {**options, "frames": timing.frames(duration)}
        parse, build = (lightning_options, lightning_workflow) if name == LIGHTNING_WORKFLOW else (
            svi_options, svi_workflow
        )
        plan = parse(settings, options)
        lora_files = (
            await self.svi_lora_catalog()
            if any(plan["stage_loras"].get(str(stage)) for stage in plan["stages"]) else None
        )
        workflow = build(graph, settings, mapping, options, lora_files=lora_files)
        check_video_rife(workflow, self.anima.workspace, urlsplit(self.service.client.url).hostname)
        return workflow

    @staticmethod
    def _fields(workflow, schemas, settings=None, raw_graph=None):
        if isinstance(workflow, KreaWorkflow):
            return krea_fields(workflow, raw_graph if raw_graph is not None else workflow.profile_graph, schemas)
        if isinstance(workflow, MossWorkflow):
            return moss_fields(workflow, workflow.profile_graph, schemas)
        if workflow.name == H3_SEED_FULL:
            return h3_v3_fields(raw_graph, settings, workflow, schemas)
        if workflow.name in V40_WORKFLOWS and settings and "v40" in settings:
            config = settings["v40"]
            schemas = {"JPEG artifacts removal FBCNN": V40_FBCNN_SCHEMA, **schemas}
            fields = editable_fields(raw_graph, schemas, v40=True)
            for identifier, field in list(fields.items()):
                key = field["node"]
                branch = raw_graph[key].get("_meta", {}).get("branch")
                if branch == "metadata_saver":
                    del fields[identifier]
                    continue
                if branch:
                    row = config["branches"][branch]
                    field["category"] = row["category"] if row["category"] == "局部修复" else row["title"]
                    field["repair_group"] = branch
                field["active"] = key in workflow.active or (
                    raw_graph[key]["class_type"] in {"easy anythingIndexSwitch", "easy imageSwitch"}
                    and (not branch or config["branches"][branch]["enabled"])
                )
            for switch in config["switches"]:
                fields.pop(f"{switch}.switch", None)
            return fields
        if workflow.name == SVI_WORKFLOW:
            return svi_fields(raw_graph, schemas, settings)
        if workflow.name == LIGHTNING_WORKFLOW:
            return lightning_fields(raw_graph, schemas, settings)
        if workflow.name in VIDEO_TOOLS:
            return video_tool_fields(workflow, raw_graph, settings, schemas)
        aio = workflow.name == AIO_WORKFLOW
        reverse = workflow.kind == "image_to_text"
        graph = workflow.graph if aio or reverse or workflow.name == WAI_WORKFLOW else {
            key: node for key, node in workflow.graph.items() if key in workflow.active
        }
        if workflow.name == DETAILER_WORKFLOW and feet_switch(raw_graph):
            graph = {**graph, **{key: raw_graph[key] for key in FEET_NODES if key in raw_graph}}
        fields = editable_fields(graph, schemas, anima=False)
        if workflow.name == MOSS_WORKFLOW:
            fields.update(power_lora_fields(workflow, graph))
        if workflow.name == DETAILER_WORKFLOW:
            for field in fields.values():
                if field["node"] in FEET_NODES:
                    field.update(
                        category="局部修复", repair_group="feet", active=field["node"] in workflow.active,
                    )
        if reverse:
            categories = {"416": "PixAI 图像反推", "400": "TIPO 提示词扩写", "444": "TIPO 提示词扩写"}
            fields = {key: field for key, field in fields.items() if field["node"] in categories}
            for field in fields.values():
                field["category"] = categories[field["node"]]
                if field["name"] == "delimiter":
                    field["multiline"] = True
            if "400" in graph:
                fields["caption.expand_caption"] = {
                    "node": "caption", "name": "expand_caption", "title": "启用 TIPO 扩写",
                    "category": "TIPO 提示词扩写", "kind": "BOOLEAN", "active": True,
                    "value": workflow.expand_caption,
                }
        if aio:
            options = aio_options(settings or {})
            for name, value in options.items():
                choices = AIO_CHOICES.get(name)
                category = (
                    "参考与构图" if name in {"latent", "control", "size", "threshold"}
                    else "采样与放大" if name == "upscale" else "基础设置"
                )
                fields[f"aio.{name}"] = {
                    "node": "aio", "name": name, "title": AIO_LABELS[name], "category": category,
                    "kind": "select" if choices else "BOOLEAN" if type(value) is bool else "FLOAT",
                    "choices": choices, "value": value, "min": 0, "max": 1, "active": True,
                }
            for field in fields.values():
                key = field["node"]
                if key == "aio":
                    continue
                field["category"] = (
                    "采样与放大" if key in {"118", "279", "1665", "1818", "1824", "1825"}
                    else "参考与构图" if key in {"1424", "1425", "1427", "1038", "1039", "1370"}
                    else "基础设置"
                )
            fields.pop("1370.preprocessor", None)
            fields.pop("1608.image", None)
            for key in ("1665", "1824"):
                fields.pop(f"{key}.seed", None)
        for field in (*workflow.positive, *workflow.image_inputs):
            fields.pop(field.label(), None)
        if workflow.name != WAI_WORKFLOW:
            for field in workflow.seeds[1:]:
                fields.pop(field.label(), None)
        else:
            active = wai_workflow(graph, settings, workflow.mapping).active
            categories = {
                "基础采样": {"87", "88", "91", "105", "107", "118", "126", "218", "245", "244", "247", "258"},
                "放大与重采样": {"13", "22", "24", "120", "128", "129", "138", "146", "185",
                                  "227", "228", "229", "230", "231", "237", "238", "255"},
                "人脸修复": {"172", "173", "180", "206", "211", "213", "219"},
                "眼部修复": {"125", "174", "195", "198", "202", "204", "205"},
            }
            for field in fields.values():
                key = field["node"]
                field["active"] = key in active
                field["category"] = next(
                    (category for category, keys in categories.items() if key in keys), "提示词与输出"
                )
                if field["name"] in {"seed", "noise_seed"} or key == "109":
                    field["min"] = 0
                    field["max"] = 2**63 - 1
        if workflow.name in WAN_WORKFLOWS:
            for field in fields.values():
                if field["node"] == "10":
                    field["title"] = "高噪声阶段"
                elif field["node"] == "11":
                    field["title"] = "低噪声阶段"
            high = graph.get("10", {}).get("inputs", {})
            low = graph.get("11", {}).get("inputs", {})
            if "10.steps" in fields and high.get("steps") == low.get("steps"):
                fields.pop("11.steps", None)
            if "10.end_at_step" in fields and high.get("end_at_step") == low.get("start_at_step"):
                fields.pop("11.start_at_step", None)
        return fields

    @staticmethod
    def _sync_wan(name, graph, original, changes):
        if name not in WAN_WORKFLOWS or not all(
            graph.get(key, {}).get("class_type") == "KSamplerAdvanced" for key in ("10", "11")
        ):
            return
        high, low = graph["10"]["inputs"], graph["11"]["inputs"]
        old_high, old_low = original["10"]["inputs"], original["11"]["inputs"]
        if "10.steps" in changes and old_high.get("steps") == old_low.get("steps"):
            low["steps"] = high["steps"]
            if (
                old_low.get("end_at_step") == old_low.get("steps")
                and "11.end_at_step" not in changes
            ):
                low["end_at_step"] = high["steps"]
        if "10.end_at_step" in changes and old_high.get("end_at_step") == old_low.get(
            "start_at_step"
        ):
            low["start_at_step"] = high["end_at_step"]

    @staticmethod
    def _workflow_branches(settings, workflow, raw_graph):
        if isinstance(workflow, KreaWorkflow):
            return [{"id": row["branch"], "title": row["title"], "category": "生成与后处理", "enabled": row["enabled"]}
                    for row in krea_features(workflow)]
        if workflow.name in V40_WORKFLOWS and "v40" in settings:
            return [
                {"id": key, "title": branch_title(workflow.name, key, row["title"]),
                 "category": row["category"], "enabled": row["enabled"]}
                for key, row in settings["v40"]["branches"].items()
                if key != "metadata_saver"
            ]
        if workflow.name == WAI_WORKFLOW:
            branches = wai_branches(settings)
            return [
                {"id": key, "title": title, "category": "Illustrious 生成阶段", "enabled": branches[key]}
                for key, (title, _) in WAI_BRANCHES.items()
            ]
        if workflow.name == DETAILER_WORKFLOW and (switch := feet_switch(raw_graph)):
            return [{"id": "feet", "title": "Feet ADetailer", "category": "局部修复", "enabled": switch["switch"]}]
        return []

    def _describe(self, revision, settings, workflow, schemas, raw_graph=None):
        data = {
            "revision": revision,
            "parameter_layout": read_parameter_layout(settings),
            "workflow": workflow.name,
            "output_location": workflow.output_location(self.service.image_reviews.pending_folder(self.service.archive.default_folder, workflow.name)),
            "short_name": self.service.workflow_short_name(workflow.name),
            "kind": "auto_image" if workflow.name == AIO_WORKFLOW else workflow.kind,
            "branches": self._workflow_branches(settings, workflow, raw_graph),
            "task_features": krea_features(workflow) if isinstance(workflow, KreaWorkflow) else workbench_features(workflow),
            "fields": list(self._fields(workflow, schemas, settings, raw_graph).values()),
            "positive_prefix": settings.get("positive_prefix", ""),
            "use_canvas_seed": settings.get("use_canvas_seed", False),
            "requires_image": workflow.image_required and workflow.name != AIO_WORKFLOW,
        }
        if workflow.sweep_lora_family is not None or workflow.lora_selectable:
            data["sweep_lora_family"] = workflow.sweep_lora_family or ""
            data["sweep_lora_optional"] = workflow.name not in {ANIMA_WORKFLOW, WAI_WORKFLOW, ADVANCED_V40_WORKFLOW}
            data["sweep_lora_directories"] = self.anima.directory_names()

        if workflow.name in V40_WORKFLOWS and "v40" in settings:
            data["image_inputs"] = [field.label() for field in workflow.image_inputs]
        elif workflow.name in SEGMENTED_VIDEO_WORKFLOWS:
            data["svi_lora_files"] = svi_lora_files(schemas)
        return data

    async def workflow(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            _, revision, graph, settings, workflow, _ = await asyncio.to_thread(self._read, request.query.get("name"))
            schemas = await self._node_schemas(
                workflow, graph if workflow.name in SEGMENTED_VIDEO_WORKFLOWS | V40_WORKFLOWS | VIDEO_TOOLS | KREA2_WORKFLOWS | {MOSS_AUSBOSS_WORKFLOW} else None, cached=True,
            )
            return json_response(self._describe(revision, settings, workflow, schemas, graph))
        except (OSError, ValueError, KeyError, ComfyError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_parameter_layout(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            body = await request.body()
            if len(body) > 512 * 1024:
                raise WorkflowError("参数布局过大。")
            payload = json.loads(body)
            if not isinstance(payload, dict) or set(payload) != {"workflow", "revision", "parameter_layout"}:
                raise WorkflowError("参数布局格式无效。")
            layout = validate_parameter_layout(payload["parameter_layout"])
            await self.service.initialize()
            async with self.service.workflow_lock:
                name = payload["workflow"]
                if not isinstance(name, str) or name not in self.service.workflows:
                    raise WorkflowError("请选择可用的工作流。")
                path = workflow_path(self.service.workflow_dir, name)
                previous = read_profile(path)
                canvas = read_profile(self.anima.canvas_source()) if name == ANIMA_WORKFLOW else None
                if workflow_revision(previous, canvas) != payload["revision"]:
                    return error_response("工作流已更新，请刷新后重新调整布局。", status_code=409)
                profile = json.loads(previous)
                graph, settings = profile_parts(profile)
                envelope = {} if graph is profile else profile
                saved = profile_bytes({**envelope, "prompt": graph, "astrbot": {**settings, "parameter_layout": layout}})
                if len(saved) > WORKFLOW_LIMIT:
                    raise WorkflowError("保存布局后工作流超过大小上限。")
                atomic_write(path, saved)
                return json_response({"revision": workflow_revision(saved, canvas), "parameter_layout": layout})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_workflow(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            await self.service.initialize()
            body = await request.body()
            if len(body) > 512 * 1024:
                raise WorkflowError("参数数据过大。")
            payload = json.loads(body)
            if not isinstance(payload, dict) or not isinstance(payload.get("changes"), dict):
                raise WorkflowError("参数格式无效。")
            name = payload.get("workflow")
            async with self.service.workflow_lock:
                path, revision, graph, settings, workflow, mapping = self._read(name)
                if payload.get("revision") != revision:
                    return error_response("工作流已更新，请刷新后重试。", status_code=409)
                schemas = await self._node_schemas(
                    workflow, graph if name in SEGMENTED_VIDEO_WORKFLOWS | V40_WORKFLOWS | VIDEO_TOOLS | KREA2_WORKFLOWS | {MOSS_AUSBOSS_WORKFLOW} else None, cached=True,
                )
                fields = self._fields(workflow, schemas, settings, graph)
                changes = payload["changes"]
                for key, value in changes.items():
                    if key not in fields:
                        raise WorkflowError(f"字段 {key} 不可编辑。")
                    field = fields[key]
                    value = parse_field(field, value)
                    if name == H3_SEED_FULL:
                        save_h3_v3_field(graph, settings, field, value, schemas)
                    elif field["node"] == "aio":
                        settings.setdefault("aio", {})[field["name"]] = value
                    elif field["node"] in ("svi", "lightning"):
                        config = settings.setdefault(field["node"], {})
                        field_name = field["name"]
                        if field_name.startswith("stage_loras_"):
                            stage = field_name.removeprefix("stage_loras_")
                            rows = value["__value__"]
                            validate_stage_loras({stage: rows})
                            config.setdefault("stage_loras", {})[stage] = resolve_stage_loras(
                                rows, svi_lora_files(schemas)
                            )
                        else:
                            config[field_name] = parse_stages(value) if field_name == "stages" else value
                    elif field["node"] == "caption":
                        settings[field["name"]] = value
                    elif field["node"] == "video_tools":
                        settings.setdefault("video_tools", {})[field["name"]] = value
                    elif field["node"] == "krea2":
                        settings.setdefault("krea2", {})[field["name"]] = value
                    elif field["node"] == "moss":
                        settings.setdefault("moss", {})[field["name"]] = value
                    elif field.get("editor") == "trained-lora-stack":
                        save_power_loras(graph[field["node"]]["inputs"], value)
                    else:
                        graph[field["node"]]["inputs"][field["name"]] = value
                if name in VIDEO_TOOLS:
                    sync_video_output_widgets(graph, schemas, changes)
                if name in KREA2_WORKFLOWS:
                    branches = payload.get("branches", {})
                    if not isinstance(branches, dict) or branches.keys() - krea_task_branches(workflow):
                        raise WorkflowError("Krea 2 工作流分支无效。")
                    settings["krea2"] = krea_options(name, settings, branches)
                    krea_sync_fields(graph, changes, schemas)
                if name == MOSS_AUSBOSS_WORKFLOW:
                    moss_sync(graph, changes, schemas)
                self._sync_wan(name, graph, workflow.graph, changes)
                if name == SVI_WORKFLOW:
                    sync_svi_fields(graph, changes)
                prefix, fixed = payload.get("positive_prefix"), payload.get("use_canvas_seed")
                if not isinstance(prefix, str) or len(prefix) > 4000 or type(fixed) is not bool:
                    raise WorkflowError("提示词前缀或种子模式无效。")
                settings.update(positive_prefix=prefix.strip(), use_canvas_seed=fixed)
                if (workflow.sweep_lora_family is not None or workflow.lora_selectable) and "sweep_lora_family" in payload:
                    family = payload["sweep_lora_family"]
                    if family == "" and workflow.name not in {ANIMA_WORKFLOW, WAI_WORKFLOW, ADVANCED_V40_WORKFLOW}:
                        settings.pop("sweep_lora_family", None)
                    else:
                        self.anima.validate_sweep_directory(family, workflow.sweep_lora_family)
                        settings["sweep_lora_family"] = family
                if name == WAI_WORKFLOW:
                    settings["branches"] = wai_branches(settings, payload.get("branches"))
                    wai_prompt_modes(graph, schemas)
                elif name in V40_WORKFLOWS and "v40" in settings:
                    config = settings["v40"]
                    for key, enabled in v40_branches(config, payload.get("branches")).items():
                        config["branches"][key]["enabled"] = enabled
                    for switch, branch in config["switches"].items():
                        graph[switch]["inputs"]["switch"] = config["branches"][branch]["enabled"]
                    for node in graph.values():
                        inputs = node["inputs"]
                        for field, choices in config.get("dynamic_inputs", {}).get(node["class_type"], {}).items():
                            for child, default in choices[inputs[field]].items():
                                inputs.setdefault(child, default)
                elif name == DETAILER_WORKFLOW:
                    branches = payload.get("branches", {})
                    if branches:
                        switch = feet_switch(graph)
                        if not switch or not isinstance(branches, dict) or set(branches) != {"feet"}:
                            raise WorkflowError("Detailer V40 的分支设置无效。")
                        switch["switch"] = branches["feet"]
                data = {"prompt": graph, "astrbot": settings}
                candidate = workflow_from_profile(name, data, mapping)
                if name == AIO_WORKFLOW:
                    for has_image in (False, True):
                        selected = aio_workflow(graph, settings, has_image, mapping=mapping)
                        validate_graph(selected.graph, schemas, {("1608", "image")})
                        self._check_aio_weights(selected)
                elif name == WAI_WORKFLOW:
                    selected = wai_workflow(graph, settings, mapping)
                    validate_graph(selected.graph, schemas)
                elif name in SEGMENTED_VIDEO_WORKFLOWS | V40_WORKFLOWS:
                    if name in SEGMENTED_VIDEO_WORKFLOWS:
                        check_video_rife(candidate, self.anima.workspace, urlsplit(self.service.client.url).hostname)
                    validate_graph(candidate.graph, schemas, {
                        (field.node, field.name) for field in candidate.image_inputs
                        if name not in V40_WORKFLOWS or candidate.image_required
                    })
                elif name in VIDEO_TOOLS:
                    validate_graph(candidate.graph, schemas, {
                        (node, field) for node, field, *_ in candidate.media_fields.values()
                    })
                elif name in KREA2_WORKFLOWS:
                    validate_graph(candidate.graph, schemas)
                elif isinstance(candidate, MossWorkflow):
                    resolve_moss_speed_models(candidate.graph, schemas)
                    validate_graph(candidate.graph, schemas, {(field.node, field.name) for field in candidate.image_inputs})
                elif name != H3_SEED_FULL:
                    validate_graph(
                        {key: graph[key] for key in candidate.active},
                        schemas,
                        {(field.node, field.name) for field in candidate.image_inputs}
                        if candidate.image_required
                        else (),
                    )
                if name == H3_SEED_FULL and "h3_v3.mode" in changes:
                    schemas = await self._node_schemas(candidate, cached=True)
                before = read_profile(path)
                if workflow_revision(before) != revision:
                    return error_response("工作流已更新，请刷新后重试。", status_code=409)
                saved = profile_bytes(data)
                if len(saved) > WORKFLOW_LIMIT:
                    raise WorkflowError("保存参数后工作流超过大小上限。")
                response = json_response(
                    self._describe(
                        workflow_revision(saved),
                        settings,
                        candidate,
                        schemas,
                        graph,
                    )
                )
                if "update_config" in payload:
                    await self._update_config_with_settings(payload["update_config"], candidate, path, before, saved)
                else:
                    atomic_write(path, saved)
                self.service.workflows[name] = candidate
                self.service.errors.pop(name, None)
                return response
        except (OSError, ValueError, KeyError, TypeError, ComfyError) as exc:
            return error_response(str(exc), status_code=400)
