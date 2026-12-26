"""Bounded jobs, per-user workflow selection and persistent plugin data."""

import asyncio
import hashlib
import json
import re
import secrets
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from astrbot.api import logger
from PIL import Image

from .client import VIDEO_MIME, ComfyCancelled, ComfyClient, ComfyError, ImageDigests, output_refs
from .image_archive import (
    DEFAULT_ARCHIVE,
    ImageArchive,
    ImageFavorites,
    ImageReviews,
    folder_name,
)
from .image_metadata import generation_prompts, image_metadata
from .reference_images import ReferenceImages
from .studio.reverse_history import ReverseHistory
from .video_library import VideoLibrary, h3_clip_video_ref
from .workflows.anima_aio import AIO_MAPPING, AIO_WORKFLOW
from .workflows.controlnet import CONTROL_BRANCHES
from .workflows.detailer import prepare_detailer_models
from .workflows.h3_toolbox import TOOLBOX_CUT, TOOLBOX_OUTPUTS
from .workflows.krea2 import KreaWorkflow, krea_execution_features
from .workflows.moss import SPEED_LOADERS, resolve_moss_speed_models
from .workflows.regional import image_task_features, workbench_features
from .workflows.v40 import V40_WORKFLOWS
from .workflows.workflow import (
    ANIMA_DETAILER_WORKFLOW,
    ANIMA_WORKFLOW,
    DETAILER_WORKFLOW,
    H3_DUAL,
    H3_MOTION,
    IMAGE_OUTPUT_NODES,
    MOSS_AUSBOSS_WORKFLOW,
    SDXL_WORKFLOW,
    VIDEO_DEPTH,
    WAI_MAPPING,
    WAI_WORKFLOW,
    Workflow,
    WorkflowError,
    detect_seed_fields,
    image_loras,
    is_link,
    seed_field_max,
    set_image_output,
)
from .workflows.workflow_store import (
    WORKFLOW_ALIASES,
    WORKFLOW_SHORT_NAMES,
    atomic_write,
    initialize_workflows,
    load_workflows,
    profile_bytes,
    read_profile,
    renamed_keys,
    workflow_path,
)

PLUGIN_NAME = "astrbot_plugin_comfyui_bridge"
JOB_RETENTION_SECONDS = 3600
JOB_ID_PREFIX_LENGTH = 8
GENERATION_TIMEOUT_MIN = 5
IMAGE_TIMEOUT_DEFAULT = 500
VIDEO_TIMEOUT_DEFAULT = 1500
IMAGE_TIMEOUT_MAX = 3600
VIDEO_TIMEOUT_MAX = 7200
QUEUE_LIMIT_MAX = 128
ANIMA_MAPPING = {
    "positive": ["504.text"], "negative": ["507.text"], "seed": ["50.seed"],
    "image": [], "optional_image": ["21.image", "129.image"],
}
CACHE_FILE = re.compile(r"comfy_[0-9a-f]{32}\.[a-z0-9]+", re.I)


def number(config, key, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(config.get(key, default))))
    except (TypeError, ValueError):
        return default


@dataclass
class Job:
    id: str
    owner: str
    workflow: str
    seed: int | None
    kind: str = "text_to_image"
    task: asyncio.Task | None = None
    prompt_id: str = ""
    submitted_at: float | None = None
    submission_done: asyncio.Event = field(default_factory=asyncio.Event)
    state: str = "queued"
    error: str = ""
    paths: list[Path] = field(default_factory=list)
    image_count: int = 0
    preparing: bool = False
    retry_body: bytes | None = field(default=None, repr=False)
    retry_loras: list | None = field(default=None, repr=False)
    sent_count: int = 0
    delivery_state: str = "waiting"
    delivery_error: str = ""
    delivery_task: asyncio.Task | None = None
    finished: float | None = None
    delivery_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    qq_parameters: tuple[str, ...] = ()
    timeout_seconds: int = IMAGE_TIMEOUT_DEFAULT
    preset: dict | None = None
    configuration: dict | None = field(default=None, repr=False)
    caption: str = ""
    toolbox_result: dict | None = field(default=None, repr=False)
    video_previews: list[dict] = field(default_factory=list)
    image_comparison: dict = field(default_factory=dict, repr=False)

    @property
    def short_id(self):
        return self.id[:JOB_ID_PREFIX_LENGTH]

    @property
    def delivered(self):
        return self.delivery_state == "sent"


class ComfyService:
    def __init__(self, config, data_dir, bundled_dir):
        self.config = config
        self.data_dir = Path(data_dir)
        self.bundled_dir = Path(bundled_dir)
        self.workflow_dir = self.data_dir / "workflows"
        self.output_dir = self.data_dir / "outputs"
        self.metadata_dir = self.data_dir / "generation_metadata"
        self.archive_path = self.data_dir / "image_archive.json"
        self.qq_timeout_path = self.data_dir / "qq_generation_timeout.json"
        self.qq_timeouts = {}
        self.workflow_aliases = {}
        self.archive = ImageArchive(DEFAULT_ARCHIVE)
        self.init_lock = asyncio.Lock()
        self.workflow_lock = asyncio.Lock()
        self.state_lock = asyncio.Lock()
        self.slots = asyncio.Semaphore(number(config, "max_concurrent", 1, 1, 4))
        self.client = ComfyClient(
            str(config.get("comfyui_url", "http://127.0.0.1:8188")),
            str(config.get("api_token", "")),
            number(config, "request_timeout", 20, 2, 120),
            number(config, "max_image_mb", 20, 1, 100),
            number(config, "max_video_mb", 100, 1, 1024),
        )
        self.local_workspace = None
        local_output = None
        if urlsplit(self.client.url).hostname in {"127.0.0.1", "::1", "localhost"}:
            workspace = Path(config.get("anima_workspace", r"G:\ComfyUI"))
            self.local_workspace = workspace if workspace.is_absolute() else None
            local_output = workspace / "output"
        self.reference_images = (ReferenceImages(self.local_workspace / "input")
                                 if self.local_workspace and (self.local_workspace / "input").is_dir() else None)
        self.client.reference_images = self.reference_images
        self.favorites = ImageFavorites(
            self.data_dir, self.output_dir, local_output, str(config.get("favorites_directory") or ""),
        )
        self.image_reviews = ImageReviews(self.data_dir, self.output_dir, local_output, self.reference_images)
        self.reverse_history = ReverseHistory(self.data_dir)
        self.video_library = VideoLibrary(self.output_dir, local_output)
        self.workflows, self.errors, self.selections, self.jobs = {}, {}, {}, {}
        self.ready = False
        self.closed = False
        self.thumbnail_queue = deque(maxlen=64)
        self.thumbnail_worker = None
        self.caption_pending = 0
        self.last_cleanup = 0

    async def initialize(self):
        async with self.init_lock:
            if not self.ready:
                await asyncio.to_thread(self._initialize_files)
                await self.reload()
                await asyncio.to_thread(self._load_qq_timeouts)
                self.ready = True

    def _initialize_files(self):
        initialize_workflows(self.workflow_dir, self.bundled_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for identity, error in [*self.image_reviews.initialize(), *self.image_reviews.migrate_legacy_layout()]:
            logger.warning("Image archive migration kept the old files for %s: %s", identity, error)
        if self.archive_path.is_file():
            self.archive = ImageArchive(json.loads(self.archive_path.read_bytes()))
        aliases_path = self.data_dir / "workflow_aliases.json"
        if aliases_path.is_file() and not aliases_path.is_symlink():
            try:
                aliases = json.loads(aliases_path.read_bytes())
                if isinstance(aliases, dict):
                    self.workflow_aliases = {
                        name: alias for name, alias in aliases.items()
                        if isinstance(alias, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", alias)
                    }
            except (OSError, ValueError):
                pass
        state = self.data_dir / "selections.json"
        try:
            saved = json.loads(state.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                selections = {k: v for k, v in saved.items() if isinstance(v, str)}
                self.selections = {key: WORKFLOW_ALIASES.get(value.casefold(), value) for key, value in selections.items()}
                if self.selections != selections:
                    self._save_selections(json.dumps(self.selections, ensure_ascii=False, indent=2))
        except (OSError, ValueError):
            self.selections = {}
        self._cleanup()

    def _cleanup(self):
        cutoff = time.time() - number(self.config, "output_retention_hours", 24, 1, 720) * 3600
        root = self.output_dir.resolve()
        for directory in (root, *root.iterdir()):
            # Include retired folders, but only remove files this plugin named.
            try:
                if not directory.is_dir() or directory.resolve() != directory:
                    continue
            except (OSError, RuntimeError):
                continue
            for path in directory.glob("comfy_*"):
                if directory in self.video_library.cache_roots and path.suffix.lower() in VIDEO_MIME:
                    continue
                try:
                    if (
                        CACHE_FILE.fullmatch(path.name) and path.is_file()
                        and not path.is_symlink() and path.stat().st_mtime < cutoff
                    ):
                        path.unlink()
                except OSError:
                    pass
        self.last_cleanup = time.monotonic()

    async def save_archive(self, data):
        archive = ImageArchive(data)
        async with self.state_lock:
            atomic_write(self.archive_path, profile_bytes(archive.describe()))
            self.archive = archive
        return archive.describe()

    def _load_qq_timeouts(self):
        try:
            saved = json.loads(self.qq_timeout_path.read_bytes())
        except (OSError, ValueError):
            return
        if type(saved) is int and GENERATION_TIMEOUT_MIN <= saved <= IMAGE_TIMEOUT_MAX:
            timeouts = {
                name: saved for name, workflow in self.workflows.items()
                if workflow.kind != "image_to_text"
            }
            self._write_qq_timeouts(timeouts)
            self.qq_timeouts = timeouts
        elif isinstance(saved, dict):
            timeouts = {
                name: seconds for name, seconds in renamed_keys(saved).items()
                if type(seconds) is int and GENERATION_TIMEOUT_MIN <= seconds <= VIDEO_TIMEOUT_MAX
            }
            if timeouts != saved:
                self._write_qq_timeouts(timeouts)
            self.qq_timeouts = timeouts

    def _write_qq_timeouts(self, timeouts):
        atomic_write(self.qq_timeout_path, profile_bytes(timeouts))

    def qq_timeout_for(self, workflow):
        seconds = self.qq_timeouts.get(workflow.name)
        if seconds is not None and (workflow.is_video or seconds <= IMAGE_TIMEOUT_MAX):
            return seconds
        return None

    async def save_qq_timeout(self, name, seconds):
        await self.initialize()
        async with self.state_lock:
            workflow = self.workflows.get(name) if isinstance(name, str) else None
            if workflow is None or workflow.kind == "image_to_text":
                raise WorkflowError("请选择可用的图片或视频生成工作流。")
            timeouts = self.updated_qq_timeouts(workflow, seconds)
            self._write_qq_timeouts(timeouts)
            self.qq_timeouts = timeouts

    @staticmethod
    def validate_qq_timeout(workflow, seconds):
        maximum = VIDEO_TIMEOUT_MAX if workflow.is_video else IMAGE_TIMEOUT_MAX
        if seconds is not None and (
            type(seconds) is not int or not GENERATION_TIMEOUT_MIN <= seconds <= maximum
        ):
            raise WorkflowError(f"QQ 等待超时须为 {GENERATION_TIMEOUT_MIN} 到 {maximum} 秒的整数。")

    def updated_qq_timeouts(self, workflow, seconds):
        self.validate_qq_timeout(workflow, seconds)
        timeouts = dict(self.qq_timeouts)
        if seconds is None:
            timeouts.pop(workflow.name, None)
        else:
            timeouts[workflow.name] = seconds
        return timeouts

    async def reload(self):
        async with self.workflow_lock:
            self.workflows, self.errors = await asyncio.to_thread(self._reload_workflows)

    def _reload_workflows(self):
        registry = workflow_path(self.data_dir, "workflow_layout_admissions")
        try:
            saved = json.loads(read_profile(registry))
            if not isinstance(saved, list) or not all(isinstance(name, str) for name in saved):
                raise ValueError("无效的工作流布局记录")
            known = set(saved)
        except (FileNotFoundError, ValueError):
            # Establish the pre-upgrade baseline without reordering existing custom files.
            known = {path.stem for path in self.workflow_dir.glob("*.json")}
            saved = None
        workflows, errors = load_workflows(
            self.workflow_dir, self.workflow_mappings(), admit_custom=True,
            known_workflows=known | self.workflows.keys(),
        )
        names = sorted(known | workflows.keys())
        if names != saved:
            atomic_write(registry, profile_bytes(names))
        return workflows, errors

    def workflow_mappings(self):
        raw = self.config.get("node_mappings", "{}") or "{}"
        try:
            mappings = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError as exc:
            raise WorkflowError("node_mappings 不是有效 JSON。") from exc
        if not isinstance(mappings, dict):
            raise WorkflowError("node_mappings 必须是 JSON 对象。")
        mappings = renamed_keys(mappings)
        anima = mappings.get(ANIMA_WORKFLOW, {})
        if not isinstance(anima, dict):
            raise WorkflowError("Anima 节点映射必须是 JSON 对象。")
        return {
            AIO_WORKFLOW: AIO_MAPPING,
            WAI_WORKFLOW: WAI_MAPPING,
            **mappings,
            ANIMA_WORKFLOW: {**ANIMA_MAPPING, **anima},
        }

    @staticmethod
    def owner(event):
        raw = json.dumps([event.unified_msg_origin, str(event.get_sender_id())], ensure_ascii=False)
        return hashlib.sha256(raw.encode()).hexdigest()

    def _match_workflow_name(self, name):
        if name in self.workflows:
            return name
        folded = name.casefold()
        alias = WORKFLOW_ALIASES.get(folded)
        if alias in self.workflows:
            return alias
        matches = [key for key in self.workflows if key.casefold() == folded]
        if matches:
            return matches[0] if len(matches) == 1 else None
        matches = [key for key, value in self.workflow_aliases.items() if value == folded and key in self.workflows]
        return matches[0] if len(matches) == 1 else None

    def workflow_short_name(self, name):
        return self.workflow_aliases.get(name, WORKFLOW_SHORT_NAMES.get(name, name))

    def custom_workflow_for_command(self, alias):
        name = self._match_workflow_name(alias)
        return name if alias not in WORKFLOW_ALIASES and self.workflow_aliases.get(name) == alias else None

    async def save_workflow_alias(self, workflow, alias):
        if not isinstance(alias, str):
            raise WorkflowError("请输入工作流简称。")
        alias = alias.strip().lower()
        if alias and not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", alias):
            raise WorkflowError("简称须以英文字母开头，最多 32 个字母、数字、连字符或下划线。")
        async with self.workflow_lock:
            if not isinstance(workflow, str) or workflow not in self.workflows:
                raise WorkflowError("请选择可用的工作流。")
            reserved = WORKFLOW_ALIASES.get(alias)
            other = self._match_workflow_name(alias)
            if alias and (
                reserved not in (None, workflow) or other not in (None, workflow)
                or any(value == alias and name != workflow for name, value in self.workflow_aliases.items())
                or alias in {
                    "video", "anima", "list", "use", "off", "clear", "check", "reload", "sweep", "sweep-loras",
                    "t2v", "gen", "help", "commands", "lora", "wf", "set", "state", "prompt", "caption",
                    "preset", "presets", "archive", "queue", "job", "result", "redraw", "comfy",
                }
            ):
                raise WorkflowError("此简称已被其他工作流或命令使用。")
            aliases = dict(self.workflow_aliases)
            if alias:
                aliases[workflow] = alias
            else:
                aliases.pop(workflow, None)
            path = self.data_dir.resolve() / "workflow_aliases.json"
            if path.is_symlink() or path.resolve() != path:
                raise WorkflowError("工作流简称文件必须位于插件数据目录。")
            atomic_write(path, profile_bytes(aliases))
            self.workflow_aliases = aliases
            return alias

    def resolve(self, owner, name=""):
        name = name.strip()
        if name:
            key = self._match_workflow_name(name)
            if key is None and name.isdecimal():
                index = int(name) - 1
                names = list(self.workflows)
                if 0 <= index < len(names):
                    key = names[index]
        else:
            saved = self.selections.get(owner, "").strip()
            key = self._match_workflow_name(saved)
            if key is None:
                name = str(self.config.get("default_workflow", SDXL_WORKFLOW)).strip()
                key = self._match_workflow_name(name)
        if key is None:
            raise WorkflowError(
                f"工作流 {name or '（未设置）'} 不可用，请先执行 /comfy wf 查看列表。"
            )
        return self.workflows[key]

    async def select(self, owner, name):
        workflow = self.resolve(owner, name)
        if workflow.kind == "image_to_text":
            raise WorkflowError("反推工作流使用 /comfy prompt 调用。")
        async with self.state_lock:
            self.selections[owner] = workflow.name
            # Bound long-running public-bot state; insertion order retains recent selections.
            self.selections[owner] = self.selections.pop(owner)
            while len(self.selections) > 4096:
                self.selections.pop(next(iter(self.selections)))
            snapshot = json.dumps(self.selections, ensure_ascii=False, indent=2)
            await asyncio.to_thread(self._save_selections, snapshot)
        return workflow.name

    def resolve_for(self, owner, name="", kind=None):
        if name or not kind:
            wf = self.resolve(owner, name)
        else:
            try:
                wf = self.resolve(owner)
            except WorkflowError:
                wf = None
            if wf is None or wf.kind != kind:
                defaults = {
                    "text_to_video": ("default_t2v_workflow", "WAN22_T2V_AstrBot"),
                    "image_to_video": ("default_i2v_workflow", "WAN22_I2V_AstrBot"),
                }
                key, fallback = defaults[kind]
                wf = self.resolve(owner, str(self.config.get(key, fallback)))
        if kind and wf.kind != kind:
            raise WorkflowError(f"工作流 {wf.name} 的类型是 {wf.kind}，不适合此指令。")
        return wf

    def _save_selections(self, snapshot):
        atomic_write(self.data_dir / "selections.json", snapshot.encode())

    def listing(self, owner):
        try:
            selected = self.resolve(owner).name
        except WorkflowError:
            selected = ""
        return {
            "selected": selected,
            "workflows": [
                dict(index=i, **wf.describe()) for i, wf in enumerate(self.workflows.values(), 1)
            ],
            "invalid_workflows": self.errors,
        }

    async def start(
        self,
        owner,
        prompt,
        workflow="",
        negative=None,
        seed=None,
        image_data=None,
        *,
        image_folder=None,
        timeout_seconds=None,
        preset=None,
        allow_nsfw=True,
        image_nsfw=False,
        control_sources=None,
        control_archive=None,
        reference_origin=None,
    ):
        await self.initialize()
        wf = workflow if isinstance(workflow, Workflow) else self.resolve(owner, workflow)
        jobs = self._enqueue(
            owner, [(wf, prompt, negative, seed, image_folder, preset)], image_data,
            timeout_seconds=timeout_seconds, allow_nsfw=allow_nsfw, image_nsfw=image_nsfw,
            control_sources=control_sources, control_archive=control_archive,
            reference_origin=reference_origin,
        )
        return jobs[0]

    async def caption(self, image_data, threshold=0.35):
        if urlsplit(self.client.url).hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise WorkflowError("本地反推要求 ComfyUI 地址指向本机。")
        graph_path = self.bundled_dir.parent / "templates/Anima_WD14_Caption_AstrBot.json"
        graph = json.loads(graph_path.read_text(encoding="utf-8"))
        graph["2"]["inputs"]["threshold"] = threshold
        return await self.run_caption(graph, image_data, "1", "3", source="WD14")

    def start_caption_job(self, owner, workflow, image, validate):
        self.check_queue_capacity(workflow.name, 1)
        graph = workflow.prepare_caption()
        job = Job(uuid.uuid4().hex, owner, workflow.name, None, kind="image_to_text",
                  timeout_seconds=self.generation_timeout(), configuration={
                      "graph": graph, "outputs": list(workflow.outputs), "positive": [], "negative": [],
                  })
        async def run():
            try:
                await validate(graph)
                job.caption = await self.run_caption(graph, image, workflow.image_inputs[0].node,
                                                      workflow.outputs[0], source=workflow.name, job=job)
                job.state = "completed"
            except asyncio.CancelledError:
                job.state, job.error = "cancelled", "任务已取消。"
                raise
            except Exception as exc:
                job.state, job.error = "failed", str(exc)
                logger.warning("Caption job %s failed: %s", job.short_id, exc)
            finally:
                job.submission_done.set()
                job.finished = time.monotonic()
                await self._save_history(job)
        job.task = asyncio.create_task(run())
        self.jobs[job.id] = job
        return job

    async def run_caption(self, graph, image_data, image_node, output_node, *, source="PixAI / TIPO", job=None):
        if self.closed or self.caption_pending >= self.queue_limit:
            raise ComfyError("暂时无法接收更多反推任务，请稍后重试。")
        self.caption_pending += 1
        try:
            try:
                await asyncio.wait_for(
                    self.slots.acquire(), number(self.config, "queue_timeout", 120, 5, 3600)
                )
            except TimeoutError as exc:
                raise WorkflowError("等待反推超时，请稍后重试。") from exc
            try:
                if job:
                    job.state = "running"
                graph[image_node]["inputs"]["image"] = await self.client.upload_image(image_data)
                prompt_id = await self.client.submit(graph, outputs=[output_node])
                if job:
                    job.prompt_id = prompt_id
                    job.submission_done.set()
                try:
                    result = await self.client.wait(
                        prompt_id, self.generation_timeout()
                    )
                except (ComfyError, asyncio.CancelledError):
                    await self.client.delete_queued(prompt_id)
                    raise
            finally:
                self.slots.release()
        finally:
            self.caption_pending -= 1
        texts = result.get("outputs", {}).get(output_node, {}).get("text", [])
        if not isinstance(texts, list) or not texts or not isinstance(texts[0], str) or not texts[0].strip():
            raise WorkflowError("没有识别到达到置信度阈值的标签，请尝试另一张图片。")
        prompt = texts[0].strip()
        try:
            await asyncio.to_thread(self.reverse_history.save, prompt, image_data, source)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            logger.warning("Could not save reverse prompt history: %s", exc)
        return prompt

    async def start_batch(
        self, owner, prompt, workflow, negative, count, *, timeout_seconds=None, preset=None,
        image_data=None, control_sources=None, control_archive=None, seed=None, reference_origin=None, image_nsfw=False,
    ):
        await self.initialize()
        if type(count) is not int or not 1 <= count <= self.queue_limit:
            raise WorkflowError(f"生成批次须为 1 到 {self.queue_limit} 的整数。")
        wf = workflow if isinstance(workflow, Workflow) else self.resolve(owner, workflow)
        request = (wf, prompt, negative, seed if seed is not None else -1 if count > 1 else None, None, preset)
        return self._enqueue(
            owner, [request] * count, image_data, timeout_seconds=timeout_seconds,
            control_sources=control_sources, control_archive=control_archive,
            reference_origin=reference_origin, image_nsfw=image_nsfw,
        )

    async def start_preset_sweep(
        self, owner, workflow, presets, seed, *, timeout_seconds=None, allow_nsfw=True, account="",
        control_sources=None, control_archive=None, image_nsfw=False,
    ):
        await self.initialize()
        if not presets:
            raise WorkflowError("当前账号没有可运行的提示词预设。")
        wf = workflow if isinstance(workflow, Workflow) else self.resolve(owner, workflow)
        requests = [
            (
                wf, row["positive"], row["negative"] or None, seed, None,
                {"index": index, "name": row["name"], **({"id": row["id"], "account": account} if "id" in row else {})},
            )
            for index, row in enumerate(presets, 1)
        ]
        return self._enqueue(
            owner, requests, None, timeout_seconds=timeout_seconds, allow_nsfw=allow_nsfw, image_nsfw=image_nsfw,
            control_sources=control_sources, control_archive=control_archive,
        )

    async def start_lora_sweep(
        self, owner, workflows, prompts, seed, *, image_folder, timeout_seconds, allow_nsfw, image_data=None,
        repeat_seeds=(), control_sources=None, control_archive=None, reference_origin=None, image_nsfw=False,
    ):
        await self.initialize()
        requests = [
            (wf, prompt, negative, batch_seed, image_folder, preset)
            for batch_seed in (seed, *repeat_seeds)
            for prompt, negative, preset in prompts
            for wf in workflows
        ]
        return self._enqueue(
            owner, requests, image_data, timeout_seconds=timeout_seconds, allow_nsfw=allow_nsfw, image_nsfw=image_nsfw,
            control_sources=control_sources, control_archive=control_archive,
            reference_origin=reference_origin,
        )

    @property
    def queue_limit(self):
        return number(self.config, "max_pending", 16, 1, QUEUE_LIMIT_MAX)

    def queue_limit_for(self, name):
        raw = self.config.get("workflow_queue_limits", "{}")
        try:
            limits = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(limits, dict) or any(
                not isinstance(key, str) or type(limit) is not int or not 1 <= limit <= QUEUE_LIMIT_MAX
                for key, limit in limits.items()
            ):
                raise ValueError
        except ValueError as exc:
            raise WorkflowError("按工作流设置的队列上限须为 JSON 对象，数值范围 1–128。") from exc
        configured = {(self._match_workflow_name(key) or key).casefold(): value for key, value in limits.items()}
        return min(configured.get(name.casefold(), self.queue_limit), self.queue_limit)

    def generation_timeout(self, *, video=False):
        if video:
            return number(self.config, "video_generation_timeout", VIDEO_TIMEOUT_DEFAULT, GENERATION_TIMEOUT_MIN, VIDEO_TIMEOUT_MAX)
        return number(self.config, "generation_timeout", IMAGE_TIMEOUT_DEFAULT, GENERATION_TIMEOUT_MIN, IMAGE_TIMEOUT_MAX)

    def check_queue_capacity(self, workflow_name, count):
        if self.closed:
            raise ComfyError("插件正在卸载，请稍后重试。")
        self._prune_jobs()
        active = [job for job in self.jobs.values() if not job.task.done()]
        available = max(0, min(
            self.queue_limit - len(active),
            self.queue_limit_for(workflow_name) - sum(job.workflow == workflow_name for job in active),
        ))
        if count > available:
            raise ComfyError(f"队列剩余 {available} 个位置，本次需要 {count} 个。请等待或调整队列上限。")
        if len(self.jobs) + count > 256:
            raise ComfyError("近期任务较多，请稍后重试。")

    def queue_preparation(self, owner, workflow, prepare, prompt, negative, count, *, preset, image_data, **settings):
        """Reserve real queue slots before resolving one shared workflow for a batch."""
        self.check_queue_capacity(workflow.name, count)
        if workflow.positive and not workflow.prompt_optional and not prompt.strip():
            raise WorkflowError("正向提示词不能为空。")
        if settings["timeout_seconds"] is None:
            settings["timeout_seconds"] = self.generation_timeout(video=workflow.is_video)
        lock = asyncio.Lock()
        resolved = failure = None

        async def start(job):
            nonlocal resolved, failure
            try:
                async with lock:
                    if resolved is None and failure is None:
                        try:
                            resolved = await prepare()
                        except Exception as exc:
                            failure = exc
                    if failure is not None:
                        raise failure
                if job.state != "queued" or self.closed:
                    raise asyncio.CancelledError
                item = (resolved, prompt, negative, -1 if count > 1 else None, None, preset)
                run = self._enqueue(owner, [item], image_data, reserved=job, **settings)
            except asyncio.CancelledError:
                job.state = "cancelled"
                raise
            except Exception as exc:
                job.state = "failed"
                job.error = str(exc) or type(exc).__name__
                if not isinstance(exc, (ComfyError, ValueError, OSError)):
                    logger.exception("Workflow preparation failed for %s", job.short_id)
            finally:
                job.preparing = False
                if job.state in {"cancelled", "failed"}:
                    job.submission_done.set()
                    job.finished = time.monotonic()
                    await self._save_history(job)
            if job.state == "queued":
                await run

        jobs = []
        for _ in range(count):
            job = Job(uuid.uuid4().hex, owner, workflow.name, None, kind=workflow.kind, preparing=True,
                      preset=preset, timeout_seconds=settings["timeout_seconds"],
                      configuration={"workflow_config": getattr(workflow, "workflow_config", None)})
            job.task = asyncio.create_task(start(job))
            self.jobs[job.id] = job
            jobs.append(job)
        return jobs

    def _enqueue(
        self, owner, requests, image_data, *, timeout_seconds=None, allow_nsfw=True, image_nsfw=False,
        control_sources=None, control_archive=None, reference_origin=None, reserved=None,
    ):
        # Each batch consists of variants of the same workflow.
        wf = requests[0][0]
        if reserved is None:
            self.check_queue_capacity(wf.name, len(requests))
            config_name = getattr(self.workflows.get(wf.name), "workflow_config", None)
        else:
            assert len(requests) == 1 and reserved.workflow == wf.name and reserved.owner == owner
            config_name = reserved.configuration["workflow_config"]
        if type(image_nsfw) is not bool or (image_nsfw and (not allow_nsfw or wf.is_video)):
            raise WorkflowError("NSFW 归档开关仅适用于已授权的图片任务。")
        if wf.kind == "image_to_text":
            raise WorkflowError("请附图或回复图片并发送 /comfy prompt 进行反推。")
        if timeout_seconds is None:
            timeout_seconds = self.generation_timeout(video=wf.is_video)
        else:
            maximum = VIDEO_TIMEOUT_MAX if wf.is_video else IMAGE_TIMEOUT_MAX
            if type(timeout_seconds) is not int or not GENERATION_TIMEOUT_MIN <= timeout_seconds <= maximum:
                raise WorkflowError(f"超时时间须为 {GENERATION_TIMEOUT_MIN} 到 {maximum} 秒的整数。")
        if image_data is not None and (
            not isinstance(image_data, bytes) or len(image_data) > self.client.max_image_bytes
        ):
            raise WorkflowError("参考图片无效或超过大小上限。")
        prefix = str(self.config.get("positive_prefix", "")).strip()
        refinement = reference_origin if wf.name in {DETAILER_WORKFLOW, ANIMA_DETAILER_WORKFLOW} else None
        prepared = []
        for wf, prompt, negative, seed, image_folder, preset in requests:
            if isinstance(wf, KreaWorkflow):
                if not wf.reference_bound:
                    wf = wf.for_reference(image_data)
                if wf.positive and isinstance(prompt, str) and not prompt.strip():
                    field = wf.positive[0]
                    prompt = wf.graph[field.node]["inputs"][field.name]
            if not isinstance(prompt, str) or (wf.positive and not wf.prompt_optional and not prompt.strip()):
                raise WorkflowError("正向提示词不能为空。")
            if wf.is_video:
                image_folder = None
            else:
                prompt, detected_folder = self.archive.split(prompt)
                if wf.positive and not prompt.strip() and not wf.prompt_optional:
                    raise WorkflowError("请填写画面描述，归档标签只用来指定保存目录。")
                image_folder = "NSFW" if image_nsfw else folder_name(
                    image_folder or detected_folder or self.archive.default_folder,
                )
                if not image_nsfw and image_folder.casefold() == "nsfw":
                    image_folder = "SFW"
            job_id = reserved.id if reserved else uuid.uuid4().hex
            actual_prompt = ", ".join(part for part in (prefix, prompt) if part) if wf.positive else prompt
            graph, actual_seed = wf.prepare(
                actual_prompt, negative, seed,
                "__astrbot_upload_pending__.png" if image_data else None,
                image_folder=self.image_reviews.pending_folder(image_folder, wf.name) if image_folder else None,
                image_prefix=self.image_reviews.filename_prefix(wf.name, job_id) if image_folder else None,
            )
            features = image_task_features(
                wf.name, graph, wf.outputs, features=workbench_features(wf),
                branch_nodes=getattr(wf, "task_branch_nodes", None), control_sources=control_sources,
            ) if not wf.is_video and wf.name in {ANIMA_WORKFLOW, *V40_WORKFLOWS} else {}
            if isinstance(wf, KreaWorkflow):
                rows, branches = krea_execution_features(wf)
                features = image_task_features(wf.name, graph, wf.outputs, features=rows, branch_nodes=branches)
            prepared.append((job_id, wf, graph, actual_seed, image_folder, preset, features))
        jobs = []
        for job_id, wf, graph, actual_seed, image_folder, preset, features in prepared:
            job = reserved or Job(job_id, owner, wf.name, actual_seed, kind=wf.kind,
                                  timeout_seconds=timeout_seconds, preset=preset)
            job.seed = actual_seed
            job.configuration = {
                "workflow_config": config_name,
                **({"image_task_features": features} if features else {}),
                "graph": graph, "outputs": list(wf.outputs), "active": list(wf.active),
                "positive": [(item.node, item.name) for item in wf.positive],
                "negative": [(item.node, item.name) for item in wf.negative],
                "seed_fields": [(item.node, item.name) for item in wf.seeds],
            }
            run = self._run(
                job, graph, wf.outputs, image_data, wf.image_inputs,
                image_folder=image_folder, control_sources=control_sources,
                control_outputs=wf.controlnet_outputs, control_archive=control_archive,
                input_images=wf.input_images,
                refinement=refinement,
                **({"reference_origin": reference_origin["source"]} if reference_origin and reference_origin.get("source") else {}),
                reference_info=reference_origin.get("source_info") if reference_origin and not wf.is_video else None,
                **({"execution_outputs": wf.execution_outputs} if wf.execution_outputs else {}),
            )
            if reserved:
                return run
            job.task = asyncio.create_task(run)
            self.jobs[job.id] = job
            jobs.append(job)
        return jobs

    async def load_image_replay(self, image_id, state, *, stage=None):
        if not isinstance(image_id, str):
            raise WorkflowError("请选择一张图集图片。")
        trace, output, rating, links = await asyncio.to_thread(self.image_reviews.replay_source, image_id, state, stage=stage)
        if trace.get("kind") not in {"text_to_image", "image_to_image", "auto_image"}:
            raise WorkflowError("原任务不是可复现的图片生成任务。")
        return trace, output, rating, links, self._replay_graph(trace["prompt"], output)

    async def start_image_replay(self, owner, image_id, state, seed_choice="original", *, edit=None, stage=None):
        trace, output, rating, links, graph = await self.load_image_replay(image_id, state, stage=stage)
        workflow, kind = trace["workflow"], trace["kind"]
        self.check_queue_capacity(workflow, 1)
        if edit:
            trace = dict(trace)  # Keep copy-specific preset changes local to this job.
        input_images, changed_fields = await edit(trace, graph) if edit else ({}, set())
        seed_fields = self._replay_seed_fields(workflow, graph, trace.get("seed_fields"))
        old_seed = trace.get("seed")
        if edit and any(pair in changed_fields for pair in seed_fields):
            primary = next((pair for pair in seed_fields if pair in changed_fields), None)
            if primary:
                node, field_name = primary
                old_seed = graph[node]["inputs"][field_name]
        seed = self._apply_replay_seed(graph, seed_fields, seed_choice, old_seed)
        branches = CONTROL_BRANCHES.get(workflow, {})
        stale_control = {key for key, branch in branches.items() if branch.image in input_images
                         or any(node in {branch.preprocessor, branch.switch} for node, _ in changed_fields)}
        control_links = [{**link, "new": False} for link in links if link["branch"] not in stale_control
                         and (branch := branches.get(link["branch"])) and branch.apply in graph]
        digests = await self._check_replay_inputs(graph, trace, skip=input_images)
        reference_sha = trace.get("reference_sha256")
        if input_images:
            original_digests = self._replay_input_digests(trace)
            reference_sha = next((hashlib.sha256(raw).hexdigest() for key, raw in input_images.items()
                                  if reference_sha and original_digests.get(key) == reference_sha), reference_sha)
        self.check_queue_capacity(workflow, 1)
        job_id = uuid.uuid4().hex
        if graph[output]["class_type"] in IMAGE_OUTPUT_NODES:
            folder = self.image_reviews.pending_folder(rating, workflow)
            set_image_output(graph[output], folder, self.image_reviews.filename_prefix(workflow, job_id))
        prompts = trace.get("prompt_fields")
        prompts = {key: pairs for key, pairs in prompts.items() if isinstance(pairs, list)} if isinstance(prompts, dict) else {}
        saved_features = trace.get("image_task_features")
        saved_features = saved_features.get(output) if isinstance(saved_features, dict) else None
        if not edit and isinstance(saved_features, list):
            features = {output: saved_features}
        else:
            sources = {row["branch"]: row for row in links}
            for key, branch in branches.items():
                if any(node in {branch.loader, branch.preprocessor} for node, _ in changed_fields):
                    sources.pop(key, None)
            features = image_task_features(workflow, graph, [output], control_sources=sources)
            if isinstance(saved_features, list):
                rows = features.setdefault(output, [])
                rows.extend(row for row in saved_features if "control" not in row)
        job = Job(
            job_id, owner, workflow, seed, kind=kind,
            preset=trace.get("preset"), timeout_seconds=self.generation_timeout(),
            configuration={
                "workflow_config": trace.get("workflow_config"), "graph": graph, "outputs": [output],
                "image_task_features": features, "image_input_digests": digests,
                "reference_sha256": reference_sha, "replayed_from": image_id,
                "replay_control_links": control_links, "seed_fields": seed_fields,
                **{
                    role: [pair for pair in prompts.get(role, []) if isinstance(pair, list) and len(pair) == 2
                           and all(isinstance(value, str) for value in pair) and pair[0] in graph
                           and pair[1] in graph[pair[0]]["inputs"]]
                    for role in ("positive", "negative")
                },
            },
        )
        job.task = asyncio.create_task(self._run(
            job, graph, [output], None, (), image_folder=rating, input_images=input_images,
        ))
        self.jobs[job.id] = job
        return job

    @staticmethod
    def _replay_graph(source, output):
        target = source.get(output)
        if not isinstance(target, dict) or target.get("class_type") not in IMAGE_OUTPUT_NODES:
            raise WorkflowError("原任务的图片输出节点不可复现。")
        graph = {}
        pending = [output]
        while pending:
            key = pending.pop()
            if key in graph:
                continue
            node = source.get(key)
            if (not isinstance(node, dict) or not isinstance(node.get("class_type"), str)
                    or not isinstance(node.get("inputs"), dict)):
                raise WorkflowError("原任务的执行图不完整，无法复现。")
            graph[key] = node
            pending.extend(str(value[0]) for value in node["inputs"].values() if is_link(value))
        return {key: node for key, node in source.items() if key in graph}

    @staticmethod
    def _replay_seed_fields(workflow, graph, saved_fields):
        if not isinstance(saved_fields, list):
            saved_fields = [(field.node, field.name) for field in sorted(
                detect_seed_fields(workflow, graph, graph), key=lambda field: (field.node, field.name),
            )]
        fields = []
        for pair in saved_fields:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not all(isinstance(value, str) for value in pair):
                continue
            node, input_name = pair
            if node in graph and type(graph[node]["inputs"].get(input_name)) is int:
                fields.append((node, input_name))
        return fields

    @staticmethod
    def _apply_replay_seed(graph, fields, choice, original_seed):
        if choice == "original":
            return original_seed
        if not fields:
            raise WorkflowError("原任务的输出没有可更改的种子，请使用原种子复现。")
        maximum = min(seed_field_max(graph[node], field) for node, field in fields)
        if choice == "random":
            originals = {graph[node]["inputs"][field] for node, field in fields}
            if type(original_seed) is int:
                originals.add(original_seed)
            excluded = sorted(seed for seed in originals if 0 <= seed <= maximum)
            seed = secrets.randbelow(maximum + 1 - len(excluded))
            for previous in excluded:
                if seed >= previous:
                    seed += 1
        elif isinstance(choice, str) and re.fullmatch(r"[0-9]{1,19}", choice) and int(choice) <= maximum:
            seed = int(choice)
        else:
            raise WorkflowError(f"种子须为 0 到 {maximum} 的十进制整数。")
        for node, input_name in fields:
            graph[node]["inputs"][input_name] = seed
        return seed

    @staticmethod
    def _replay_input_digests(trace):
        expected = trace.get("image_input_digests")
        expected = expected if isinstance(expected, dict) else {}
        if not expected and isinstance(trace.get("reference_sha256"), str):
            uploads = [key for key, node in trace.get("prompt", {}).items()
                       if isinstance(node, dict) and node.get("class_type") == "LoadImage"
                       and isinstance(node.get("inputs"), dict)
                       and str(node["inputs"].get("image", "")).startswith("astrbot_bridge/")]
            if len(uploads) == 1:
                expected = {uploads[0]: trace["reference_sha256"]}
        return expected

    @staticmethod
    def replay_image_ref(node, key):
        if node["class_type"] not in {"LoadImage", "LoadImageMask", "LoadImageOutput"}:
            return None
        image = node["inputs"].get("image")
        if is_link(image):
            return None
        if not isinstance(image, str) or not image:
            raise WorkflowError(f"原任务的图片输入节点 #{key} 缺少文件名。")
        match = re.fullmatch(r"(.*?)(?: \[(input|output|temp)\])?", image)
        path = match[1].replace("\\", "/") if match else ""
        if any(part in {"", ".", ".."} for part in path.split("/")) or ":" in path or "\0" in path:
            raise WorkflowError(f"原任务的图片输入节点 #{key} 路径无效。")
        folder, _, name = path.rpartition("/")
        return {"filename": name, "subfolder": folder, "type": match[2] or "input"}

    async def read_replay_input(self, ref, key):
        try:
            if self.reference_images:
                await asyncio.to_thread(self.reference_images.touch_ref, ref)
            data = await self.client.image_bytes(ref)
            if not data:
                raise ComfyError("图片文件为空。")
        except (ComfyError, OSError, ValueError) as exc:
            raise WorkflowError(f"原任务的图片输入节点 #{key} 找不到原文件或文件不可读取。") from exc
        return data

    async def _check_replay_inputs(self, graph, trace, *, skip=()):
        checked = {}
        digests = {}
        expected = self._replay_input_digests(trace)
        for key, node in graph.items():
            if key in skip or not (ref := self.replay_image_ref(node, key)):
                continue
            identity = (ref["subfolder"], ref["filename"], ref["type"])
            if identity not in checked:
                checked[identity] = hashlib.sha256(await self.read_replay_input(ref, key)).hexdigest()
            if key in expected and expected[key] != checked[identity]:
                raise WorkflowError(f"原任务的图片输入节点 #{key} 文件内容已变更。")
            digests[key] = checked[identity]
        return digests

    async def _run(
        self, job, graph, outputs, image_data, image_fields, *, image_folder,
        control_sources=None, control_outputs=None, control_archive=None,
        input_images=None, refinement=None, execution_outputs=None, reference_info=None, reference_origin=None,
    ):
        acquired = False
        record = None
        portable_task = None
        trace = {
            "id": job.id, "workflow": job.workflow, "kind": job.kind, "seed": job.seed,
            "preset": job.preset, "timeout_seconds": job.timeout_seconds, "started_at_unix": time.time(),
            "workflow_config": (job.configuration or {}).get("workflow_config"),
            "reference_sha256": (job.configuration or {}).get("reference_sha256"),
        }
        input_digests = dict((job.configuration or {}).get("image_input_digests", {}))
        if replayed_from := (job.configuration or {}).get("replayed_from"):
            trace["replayed_from"] = replayed_from
        metadata_path = self.metadata_dir / f"{job.id}.json"
        try:
            await self.slots.acquire()
            acquired = True
            job.state = "running"
            video = job.kind.endswith("video")
            if job.workflow == MOSS_AUSBOSS_WORKFLOW and any(key in graph for key in SPEED_LOADERS):
                schemas = await self.client.node_schemas({"LoraLoaderModelOnly"}, cached=True)
                resolve_moss_speed_models(graph, schemas)
            directory = await asyncio.to_thread(self.video_library.cache) if video else self.output_dir
            if image_folder:
                directory = directory.resolve() / folder_name(image_folder)
                if directory.resolve() != directory:
                    raise WorkflowError("归档目录必须位于插件输出目录内。")
                await asyncio.to_thread(directory.mkdir, exist_ok=True)
            if job.workflow in {DETAILER_WORKFLOW, ANIMA_DETAILER_WORKFLOW} and refinement is None:
                original = image_data or (input_images or {}).get("2")
                if original is None:
                    image_name = graph.get("2", {}).get("inputs", {}).get("image")
                    if not isinstance(image_name, str):
                        raise WorkflowError("Detailer 没有可记录的输入原图。")
                    match = re.fullmatch(r"(.*?)(?: \[(input|output|temp)\])?", image_name)
                    name = match[1].replace("\\", "/")
                    folder, _, filename = name.rpartition("/")
                    original = await self.client.image_bytes({"filename": filename, "subfolder": folder, "type": match[2] or "input"})
                refinement = await asyncio.to_thread(self.image_reviews.capture_refinement, original, job.owner)
            digests = ImageDigests()
            if image_data:
                trace["reference_sha256"] = await digests.get(image_data)
                origin = reference_origin or (refinement or {}).get("source")
                source = await asyncio.to_thread(self.image_reviews.reference_file, origin) if origin and self.reference_images else None
                filename = await self.client.upload_image(
                    image_data, _digest=trace["reference_sha256"], **({"source": source} if source else {}),
                )
                for target in image_fields:
                    graph[target.node]["inputs"][target.name] = filename
                    input_digests[target.node] = trace["reference_sha256"]
            for branch, source in (control_sources or {}).items():
                image_node = CONTROL_BRANCHES[job.workflow][branch].image
                digest = await digests.get(source["data"])
                graph[image_node]["inputs"]["image"] = await self.client.upload_image(source["data"], _digest=digest)
                input_digests[image_node] = digest
            uploaded = {}
            for node, data in (input_images or {}).items():
                digest = await digests.get(data)
                if digest not in uploaded:
                    uploaded[digest] = await self.client.upload_image(data, _digest=digest)
                graph[node]["inputs"]["image"] = uploaded[digest]
                input_digests[node] = digest
            if not video:
                if input_digests:
                    trace["image_input_digests"] = input_digests
                trace["image_loras"] = image_loras(graph, outputs)
                if "seed_fields" in (job.configuration or {}):
                    trace["seed_fields"] = job.configuration["seed_fields"]
                if features := (job.configuration or {}).get("image_task_features"):
                    trace["image_task_features"] = features
                trace["prompt_fields"] = {role: (job.configuration or {}).get(role, []) for role in ("positive", "negative")}
            await asyncio.to_thread(self.metadata_dir.mkdir, exist_ok=True)
            await asyncio.to_thread(atomic_write, metadata_path, profile_bytes({
                **trace, "state": job.state, "prompt": graph,
            }))
            embedded = trace
            if job.preset:
                embedded = {**trace, "preset": {key: value for key, value in job.preset.items() if key != "account"}}
            if job.workflow in {DETAILER_WORKFLOW, ANIMA_DETAILER_WORKFLOW}:
                types = {node["class_type"] for node in graph.values()} & {"ControlNetLoader", "ModelPatchLoader"}
                if types:
                    prepare_detailer_models(graph, await self.client.node_schemas(types, cached=True))
            if replayed_from and input_digests:
                await self._check_replay_inputs(graph, trace)
            targets = execution_outputs or outputs
            job.prompt_id = await self.client.submit(graph, metadata=embedded,
                                                     outputs=list(dict.fromkeys([*targets, *(control_outputs or {}).values()])))
            job.submitted_at = time.monotonic()
            job.submission_done.set()
            if not video:
                portable_task = asyncio.create_task(asyncio.to_thread(
                    self._portable_outputs, job, graph, outputs, trace["image_loras"],
                    reference_info or (refinement or {}).get("source_info"), trace["prompt_fields"],
                ))
            if job.workflow == VIDEO_DEPTH and any(node["class_type"] == "VHS_BatchManager" for node in graph.values()):
                record = await self.client.wait_batch(job.prompt_id, job.id, lambda prompt_id: setattr(job, "prompt_id", prompt_id))
            else:
                record = await self.client.wait(job.prompt_id, None)
            if job.workflow == MOSS_AUSBOSS_WORKFLOW:
                results = record.get("outputs", {})
                prompt_text = results.get("15", {}).get("text", [])
                if prompt_text and isinstance(prompt_text[0], str):
                    job.caption = prompt_text[0][:64000]
                for side in ("a", "b"):
                    refs = results.get("54", {}).get(f"{side}_images", [])
                    if refs and isinstance(refs[0], dict) and isinstance(refs[0].get("filename"), str):
                        job.image_comparison[side] = refs[0]
            cut = any(graph[key]["class_type"] == TOOLBOX_CUT for key in outputs)
            if job.workflow == H3_DUAL:
                job.toolbox_result = {
                    key: {field: record["outputs"][key][field]}
                    for key, field in TOOLBOX_OUTPUTS.items()
                    if field in record.get("outputs", {}).get(key, {})
                }
            if cut:
                if not job.toolbox_result:
                    raise ComfyError("裁切任务未返回片段库结果。")
                job.state = "completed"
                return
            delivery_record = record
            if job.workflow == H3_DUAL and "50" in targets:
                previews = output_refs(record, outputs, video=True)
                suffix = Path(previews[0]["filename"]).suffix.lower() if previews else ".mp4"
                ref = h3_clip_video_ref(job.toolbox_result.get("50", {}).get("h3_clip_v2"), outputs[0], suffix)
                delivery_record = {"outputs": {outputs[0]: {"videos": [ref]}}}
            refs = output_refs(delivery_record, outputs, video=video, include_node=not video)
            limit = number(self.config, "max_videos", 1, 1, 4) if video else number(self.config, "max_images", 4, 1, 16)
            local = []
            if not video and image_folder and self.image_reviews.local_output is not None:
                try:
                    local = await asyncio.to_thread(self.image_reviews.originals, image_folder, job.id, refs[:limit], job.workflow)
                except (OSError, WorkflowError):
                    pass
            if any(local):
                job.image_count = len(refs)
                for ref, original in zip(refs[:limit], local, strict=True):
                    if original is None:
                        original = await self.client.download_image(ref, directory)
                    elif original.stat().st_size > self.client.max_image_bytes:
                        raise ComfyError("图片超过回传大小限制，原图已保存。")
                    job.paths.append(original)
            else:
                job.paths, job.image_count = await self.client.download_outputs(
                    delivery_record, outputs, directory, limit, video=video,
                    existing_video=self.video_library.original if video else None,
                )
            try:
                if video:
                    if job.workflow in {H3_MOTION, VIDEO_DEPTH}:
                        labels = {"6303": "播放成片", "8084": "首段一采", "6533": "首段二采",
                                  "126": "播放深度视频", "134": "播放深度视频"}
                        for ref in output_refs(delivery_record, outputs, video=True, include_node=True):
                            folder = ref.get("subfolder", "").replace("\\", "/").strip("/")
                            filename = ref["filename"]
                            kind = ref.get("type", "output")
                            file = f"{folder + '/' if folder else ''}{filename} [{kind}]"
                            job.video_previews.append({"label": labels[ref["output_node"]], "file": file, "name": filename})
                    for ref in refs[len(job.paths):]:
                        if job.workflow == H3_MOTION and ref.get("type") == "temp":
                            continue
                        try:
                            if await asyncio.to_thread(self.video_library.original, ref) is None:
                                await self.client.download_video(ref, directory)
                        except (OSError, ComfyError) as exc:
                            logger.warning("Could not archive additional video for %s: %s", job.short_id, exc)
                    await asyncio.to_thread(
                        self.favorites.remember, job.id, job.owner, job.paths, refs[:len(job.paths)], video=True,
                    )
                else:
                    links = await self._control_links(
                        job, graph, record, control_sources or {}, control_outputs or {}, control_archive, digests,
                    )
                    if replayed_from:
                        links = [*(job.configuration or {}).get("replay_control_links", ()), *links]
                    if links:
                        trace["controlnets"] = links
                    await self._archive_images(job, graph, refs, image_folder, directory, trace["image_loras"], links,
                                               refinement, reference_info=reference_info, prompt_fields=trace["prompt_fields"],
                                               portable=await portable_task)
            except (OSError, ValueError, ComfyError) as exc:
                logger.warning("Could not archive media for %s: %s", job.short_id, exc)
                if not video:
                    job.error = "已生成图片，但未能写入待评价图集。可从任务结果取回图片，请检查 AstrBot 日志。"
            if any(local):
                for position, original in enumerate(local):
                    if original is None:
                        continue
                    index = position + 1
                    try:
                        job.paths[position] = await asyncio.to_thread(
                            self.image_reviews.delivery_path, f"{job.id}:{index}", self.client.max_image_bytes,
                        )
                    except (OSError, WorkflowError):
                        try:
                            job.paths[position] = await self.client.download_image(refs[position], directory)
                        except (OSError, ComfyError) as exc:
                            logger.warning("Could not cache unarchived image %d of %s: %s", index, job.short_id, exc)
            job.state = "completed"
        except asyncio.CancelledError:
            job.state = "cancelled"
            job.error = job.error or "插件重载或卸载，任务等待已取消。"
            raise
        except ComfyCancelled as exc:
            job.state, job.error = "cancelled", str(exc)
        except (ComfyError, WorkflowError) as exc:
            job.state, job.error = "failed", str(exc)
        except Exception as exc:
            job.state, job.error = (
                "failed",
                f"处理生图任务时出现异常（{type(exc).__name__}）。",
            )
        finally:
            if portable_task and not portable_task.done():
                portable_task.cancel()
            job.submission_done.set()
            job.finished = time.monotonic()
            try:
                await asyncio.to_thread(self.metadata_dir.mkdir, exist_ok=True)
                await asyncio.to_thread(atomic_write, metadata_path, profile_bytes({
                    **trace, "state": job.state, "error": job.error, "prompt": graph,
                    "prompt_id": job.prompt_id, "finished_at_unix": time.time(),
                    "comfyui_history": {key: record[key] for key in ("outputs", "status", "meta") if key in record}
                    if record is not None else None,
                    "cached_outputs": [
                        path.resolve().relative_to(self.output_dir.resolve()).as_posix()
                        for path in job.paths if path.resolve().is_relative_to(self.output_dir.resolve())
                    ],
                }))
            except (OSError, ValueError) as exc:
                logger.error("Could not save generation metadata for %s: %s", job.short_id, exc)
                if job.state == "completed":
                    job.error = "已生成媒体，但无法保存完整的追溯元数据。"
            if job.state != "completed" and job.prompt_id:
                await self.client.delete_queued(job.prompt_id)
            if acquired:
                self.slots.release()
            await self._save_history(job)
            if time.monotonic() - self.last_cleanup > 3600:
                await asyncio.to_thread(self._cleanup)

    async def _control_links(self, job, graph, record, sources, outputs, archive, digests):
        links = []
        for branch, source in sources.items():
            details = {"branch": branch, "type": source["type"]}
            if source["asset_id"]:
                links.append({**details, "asset_id": source["asset_id"], "new": False})
            if branch not in outputs:
                continue
            try:
                refs = output_refs(record, [outputs[branch]])
                if not refs or any(ref.get("type") != "temp" for ref in refs):
                    raise WorkflowError("ComfyUI 未返回预处理图。")
                processor_id = CONTROL_BRANCHES[job.workflow][branch].preprocessor
                processor = graph[processor_id]
                metadata = {
                    "name": processor["inputs"].get("preprocessor", processor["class_type"]),
                    **{key: value for key, value in processor["inputs"].items() if key != "image"},
                }
                for slot, ref in enumerate(refs):
                    data = await self.client.image_bytes(ref)
                    asset = await asyncio.to_thread(
                        archive.record, job.id, branch, slot, data, control_type=source["type"],
                        source_kind=source["kind"], source_label=source["label"],
                        source_sha256=await digests.get(source["data"]), preprocessor=metadata,
                    )
                    links.append({**details, "asset_id": asset["asset_id"], "new": True})
            except (OSError, ValueError, ComfyError) as exc:
                job.error = "已生成图片，但有控制图未能归档。"
                logger.warning("Could not archive control image for %s/%s: %s", job.short_id, branch, exc)
        return links

    async def _archive_images(self, job, graph, refs, image_folder, directory, loras, controlnets=(), refinement=None,
                              *, reference_info=None, prompt_fields, portable):
        originals = await asyncio.to_thread(self.image_reviews.originals, image_folder, job.id, refs, job.workflow)
        caches = list(job.paths)
        for index in range(len(caches), len(refs)):
            cached = None
            if originals[index] is None:
                try:
                    cached = await self.client.download_image(refs[index], directory)
                except (ComfyError, OSError) as exc:
                    logger.warning("Could not archive image %d for %s: %s", index + 1, job.short_id, exc)
            caches.append(cached)
        config = (job.configuration or {}).get("workflow_config")
        features = (job.configuration or {}).get("image_task_features", {})
        prompts = generation_prompts(graph, prompt_fields)
        output_nodes = [ref["output_node"] for ref in refs]
        created = time.time()
        skipped = await asyncio.to_thread(
            self.image_reviews.remember, job.id, job.owner, job.workflow, image_folder, caches, originals,
            refinement=refinement, portable=[
                {**portable[key], "created": created, "job_id": job.id, "index": index} if key in portable else None
                for index, key in enumerate(output_nodes, 1)
            ],
            portable_limit=self.client.max_image_bytes,
            metadata={
                "seed": job.seed, "preset": job.preset,
                "workflow_config": config,
                "loras": [loras[key] for key in output_nodes],
                "output_nodes": output_nodes,
                **({"prompts": prompts} if prompts else {}),
                **({"task_features": [features.get(key, []) for key in output_nodes]} if features else {}),
                **({"reference_info": reference_info} if reference_info else {}),
                **({"controlnets": [controlnets] * len(refs)} if controlnets else {}),
            },
        )
        if not self.closed:
            state = self.image_reviews.pending_state(job.workflow)
            self.thumbnail_queue.extend((job.id, state, i) for i in range(1, len(refs) + 1))
            if self.thumbnail_worker is None or self.thumbnail_worker.done():
                self.thumbnail_worker = asyncio.create_task(self._warm_thumbnails())
        missing = [index for index, key in enumerate(output_nodes, 1) if key not in portable]
        if missing or skipped:
            logger.warning("Could not embed generation metadata for %s, image(s) %s", job.short_id, sorted(missing + (skipped or [])))
            if not job.error:
                job.error = "部分图片未能嵌入生成详情，原图及图集记录已保留。"

    async def _warm_thumbnails(self):
        while self.thumbnail_queue and not self.closed:
            job_id, state, index = self.thumbnail_queue.popleft()
            try:
                await asyncio.to_thread(self.image_reviews.warm_thumbnail, job_id, state, index)
            except (OSError, ValueError, KeyError, IndexError, Image.DecompressionBombError) as exc:
                logger.debug("Could not precompute preview for %s: %s", job_id, exc)

    def delivery_path(self, job, index):
        if not job.kind.endswith("video") and self.image_reviews.local_output is not None:
            try:
                return self.image_reviews.delivery_path(f"{job.id}:{index + 1}", self.client.max_image_bytes)
            except (OSError, WorkflowError):
                pass
        return job.paths[index]

    def _portable_outputs(self, job, graph, outputs, loras, reference_info, prompt_fields):
        result, roots = {}, {}
        config = (job.configuration or {}).get("workflow_config")
        features = (job.configuration or {}).get("image_task_features", {})
        for key in dict.fromkeys(outputs):
            try:
                result[key] = image_metadata(
                    graph, key, workflow=job.workflow, seed=job.seed, loras=loras[key], preset=job.preset,
                    config=config, features=features.get(key, ()), reference_info=reference_info,
                    prompt_fields=prompt_fields, workspace=self.local_workspace, roots=roots,
                )
            except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
                logger.warning("Could not describe image output %s for %s: %s", key, job.short_id, exc)
        return result

    def _prune_jobs(self):
        cutoff = time.monotonic() - JOB_RETENTION_SECONDS
        self.jobs = {
            key: job
            for key, job in self.jobs.items()
            if job.finished is None or job.finished >= cutoff
            or (job.delivery_task and not job.delivery_task.done())
        }

    def recent_jobs(self, owner, media_type=""):
        self._prune_jobs()
        return (
            job for job in reversed(self.jobs.values())
            if job.owner == owner and (not media_type or job.kind.endswith(f"_{media_type}"))
        )

    def queue_jobs(self):
        self._prune_jobs()
        return list(self.jobs.values())

    async def cancel_job(self, job_id):
        self._prune_jobs()
        job = self.jobs.get(job_id)
        if job is None:
            raise ComfyError("没有找到此插件任务，可能已过期。")
        if job.state == "running":
            if not job.prompt_id:
                raise ComfyError("任务正在提交，请稍后再取消。")
            cancelled = await self.client.cancel_prompt(job.prompt_id)
            if not cancelled and job.workflow == VIDEO_DEPTH:
                successor = await self.client.batch_prompt(job.id, exclude=job.prompt_id)
                if successor is not None:
                    job.prompt_id = successor[1]
                    cancelled = await self.client.cancel_prompt(job.prompt_id)
            if job.state == "running" and not cancelled:
                raise ComfyError("ComfyUI 未确认取消，任务可能正在完成。")
        if job.state in {"queued", "running"}:
            job.state, job.error = "cancelled", "任务已取消。"
            job.finished = time.monotonic()
            job.task.cancel()
            job.submission_done.set()
        return job

    async def cancel_all(self, ids=None):
        jobs = [job for job in self.queue_jobs() if job.state in {"queued", "running"}
                and (ids is None or job.id in ids)]
        for job in jobs:
            if job.state == "queued":
                await self.cancel_job(job.id)

        async def cancel_running(job):
            if job.state == "running":
                await job.submission_done.wait()
                try:
                    await self.cancel_job(job.id)
                except ComfyError as exc:
                    return {"id": job.short_id, "message": str(exc)}
            return None

        results = await asyncio.gather(*(cancel_running(job) for job in jobs))
        return {
            "cancelled": sum(job.state == "cancelled" for job in jobs),
            "finished": sum(job.state not in {"queued", "running", "cancelled"} for job in jobs),
            "failed": [result for result in results if result is not None],
        }

    def get_job(self, owner, job_id):
        self._prune_jobs()
        job_id = job_id.lower()
        job = self.jobs.get(job_id)
        if job and (owner is None or job.owner == owner):
            return job
        if JOB_ID_PREFIX_LENGTH <= len(job_id) < 32:
            matches = [
                job for job in self.jobs.values()
                if (owner is None or job.owner == owner) and job.id.startswith(job_id)
            ]
            if len(matches) == 1:
                return matches[0]
            if matches:
                raise ComfyError("任务短 ID 重复，请使用更长的 ID。")
        if owner is None:
            raise ComfyError("没有找到此插件任务，可能已过期。")
        raise ComfyError("没有找到属于当前用户和会话的任务；插件重载后旧任务不可查询。")

    async def _save_history(self, job):
        if not job.owner.startswith("studio:"):
            return
        try:
            await asyncio.to_thread(self.image_reviews.records.finish, job, job.retry_body)
        except Exception:
            logger.exception("Could not persist history for %s", job.short_id)
        finally:
            job.retry_body = job.retry_loras = None

    async def close(self):
        self.closed = True
        tasks = [job.task for job in self.jobs.values() if not job.task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.thumbnail_queue.clear()
        if self.thumbnail_worker is not None:
            await asyncio.gather(self.thumbnail_worker, return_exceptions=True)
        await self.client.close()
