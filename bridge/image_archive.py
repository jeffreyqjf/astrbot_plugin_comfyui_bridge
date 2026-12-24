"""Route generated images and keep favorites in the local archive."""

import errno
import hashlib
import io
import json
import os
import re
import shutil
import time
from collections import OrderedDict
from copy import deepcopy
from itertools import chain
from pathlib import Path, PureWindowsPath
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

from PIL import Image, ImageOps

from .client import image_suffix, output_refs, video_suffix
from .controlnet_archive import ASSET_ID, CONTROL_TOKEN
from .file_index import file_version
from .gallery_index import GalleryIndex, gallery_files
from .image_annotations import ImageAnnotations
from .image_metadata import (
    embed_image_metadata,
    generation_prompts,
    image_metadata,
    legacy_generation_prompts,
    portable_inheritance,
    read_image_metadata,
)
from .records import Records
from .reference_images import file_digest as _file_digest
from .video_layout import moved_video_path
from .workflows.controlnet import CONTROL_BRANCHES
from .workflows.regional import image_task_features
from .workflows.workflow import (
    H3_CLIP_FOLDER,
    IMAGE_OUTPUT_NODES,
    WorkflowError,
    image_loras,
    workflow_slug,
)
from .workflows.workflow_store import atomic_write, profile_bytes

DEFAULT_ARCHIVE = {
    "default_folder": "SFW",
    "rules": [{"tag": "SFW", "folder": "SFW"}],
}


def folder_name(value):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]{1,64}', value)
        or value != value.strip()
        or "%" in value
        or value.endswith(".")
        or PureWindowsPath(value).is_reserved()
    ):
        raise WorkflowError("文件夹名须为单层目录名，不能包含路径符号、变量占位符、首尾空格或保留名称。")
    return value


class ImageArchive:
    def __init__(self, data):
        if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
            raise WorkflowError("图片归档规则格式无效。")
        self.default_folder = folder_name(data.get("default_folder"))
        if self.default_folder.casefold() == "nsfw":
            self.default_folder = "SFW"
        self.rules = []
        self._patterns = []
        seen = set()
        if len(data["rules"]) > 64:
            raise WorkflowError("最多可设置 64 条归档规则。")
        for rule in data["rules"]:
            if not isinstance(rule, dict):
                raise WorkflowError("图片归档规则格式无效。")
            tag = rule.get("tag")
            if (
                not isinstance(tag, str)
                or not tag
                or tag != tag.strip()
                or len(tag) > 64
                or any(c in tag for c in "[]()【】（）\r\n")
                or tag.casefold() in seen
            ):
                raise WorkflowError("归档标签须唯一，且不能包含括号、换行或首尾空格。")
            seen.add(tag.casefold())
            folder = folder_name(rule.get("folder"))
            if "nsfw" in {tag.casefold(), folder.casefold()}:
                continue
            literal = re.escape(tag)
            word = rf"(?<![a-zA-Z0-9_-]){literal}(?![a-zA-Z0-9_-])"
            pattern = re.compile(
                rf"\[{literal}\]|【{literal}】|\({literal}\)|（{literal}）|{word}",
                re.IGNORECASE,
            )
            self.rules.append({"tag": tag, "folder": folder})
            self._patterns.append((pattern, folder))

    def describe(self):
        return {"default_folder": self.default_folder, "rules": self.rules}

    def split(self, prompt):
        folder = None
        cleaned = prompt
        for pattern, destination in self._patterns:
            cleaned, matches = pattern.subn("", cleaned)
            if matches and folder is None:
                folder = destination
        if folder is not None:
            cleaned = re.sub(r"([,，])\s*[,，]+", r"\1", cleaned).strip(" ,，\t\r\n")
        return cleaned, folder


FAVORITES_FOLDER = "Favorites"


class ImageFavorites:
    def __init__(self, data_dir, cache_dir, local_output, configured_directory=""):
        self.index = data_dir / "favorite_sources"
        self.cache_dir = cache_dir
        self.local_output = local_output
        self.configured_directory = configured_directory.strip()
        self.lock = Lock()

    def remember(self, job_id, owner, paths, refs, *, video=False):
        local = self.local_output is not None and self.local_output.is_dir()
        if not local and not video:
            return
        sources = []
        for path, ref in zip(paths, refs, strict=True):
            relative = _output_relative_path(ref) if local else None
            cache_root = self.cache_dir.resolve()
            resolved = path.resolve()
            cache = resolved.relative_to(cache_root).as_posix() if video and resolved.is_relative_to(cache_root) else None
            sources.append([relative, _file_digest(path), cache] if relative or cache else None)
        if any(sources):
            directory = self.index / job_id[:2]
            directory.mkdir(parents=True, exist_ok=True)
            atomic_write(directory / f"{job_id}.json", profile_bytes({
                "owner": owner, "sources": sources, "video": video,
            }))

    def move_original(self, short_id, index, owner, is_admin, *, video=False):
        if not re.fullmatch("[0-9a-f]{8}", short_id):
            raise WorkflowError("任务 ID 无效，请使用 8 位短 ID。")
        matches = list((self.index / short_id[:2]).glob(f"{short_id}*.json"))
        if not matches:
            return None
        if len(matches) != 1:
            raise WorkflowError("任务 ID 重复，无法确认对应媒体。")
        record = json.loads(matches[0].read_bytes())
        record_video = record.get("video", False)
        if video is not None and record_video != video:
            return None
        if record["owner"] != owner and not is_admin:
            raise WorkflowError("只能移动自己在本会话生成的媒体，管理员可以移动其他人的媒体。")
        if not 1 <= index <= len(record["sources"]):
            raise WorkflowError("未找到对应的媒体序号。")
        entry = record["sources"][index - 1]
        if entry is None:
            return None

        relative, digest, *cache = entry
        root = self.local_output.resolve() if self.local_output is not None and relative else None
        source = self._contained_file(root, relative) if root is not None else None
        if record_video and source is not None:
            moved = moved_video_path(relative)
            if moved != relative and not _matches_digest(source, digest):
                candidate = self._contained_file(root, moved)
                if _matches_digest(candidate, digest):
                    source = candidate
        cached = self._contained_file(self.cache_dir.resolve(), cache[0]) if cache and cache[0] else None
        if source is None and cached is None:
            return None
        if record_video and relative and relative.startswith(f"{H3_CLIP_FOLDER}/"):
            return "这段 H3 视频已保存在接续项目库，可从「图集 → 生成视频 → 接续项目库」查看。"
        media = "原视频" if record_video else "原图"
        with self.lock:
            directory = self._directory()
            filename = source or cached
            destination = directory / filename.name
            alternate = directory / f"{filename.stem[:160]}_{matches[0].stem}_{index}{filename.suffix}"
            if source == destination and _matches_digest(destination, digest):
                return f"这份{media}已在收藏文件夹。"
            original = source is not None and _matches_digest(source, digest)
            if not original:
                if any(_matches_digest(path, digest) for path in (destination, alternate)):
                    return f"这份{media}已在收藏文件夹。"
                if cached is None or not _matches_digest(cached, digest):
                    return None
            if (destination.exists() or destination.is_symlink()) and not _matches_digest(destination, digest):
                destination = alternate
            if not _matches_digest(destination, digest):
                _place_file(source if original else cached, destination, digest)
            if original:
                source.unlink()
                return f"已将{media}移到收藏文件夹。"
            return "已将视频缓存保存到收藏文件夹。"

    @staticmethod
    def _contained_file(root, relative):
        path = root / relative
        if not path.is_relative_to(root) or path.resolve() != path:
            raise WorkflowError("媒体路径必须位于对应的输出目录内。")
        return path

    def save_video(self, path, limit):
        if not path.is_file() or path.stat().st_size > limit:
            raise WorkflowError("视频不可读取或超过文件大小上限。")
        with path.open("rb") as handle:
            suffix = video_suffix(handle.read(64), path.suffix.lower())
        if suffix is None:
            raise WorkflowError("收藏支持 MP4、MOV、WebM、MKV 和 GIF。")
        digest = _file_digest(path)
        with self.lock:
            target = self._directory() / f"QQ_{digest}{suffix}"
            if _matches_digest(target, digest):
                return "这份视频已在收藏文件夹。"
            _place_file(path, target, digest)
        return "已将引用视频保存到收藏文件夹。"

    def _directory(self):
        if self.configured_directory:
            directory = Path(self.configured_directory).expanduser()
            if not directory.is_absolute():
                raise WorkflowError("请在插件设置中填写收藏文件夹的完整路径。")
            directory = directory.resolve()
        else:
            root = self.local_output if self.local_output is not None and self.local_output.is_dir() else self.cache_dir
            directory = root.resolve() / FAVORITES_FOLDER
            if directory.resolve() != directory:
                raise WorkflowError("默认收藏文件夹必须位于图片输出目录内。")
        directory.mkdir(parents=True, exist_ok=True)
        return directory



CHARACTER_SHEETS = "video_resources/character_sheets"
CHARACTER_SHEET_MAX_PIXELS = 40_000_000
CHARACTER_SHEET_MAX_SIDE = 16_384
VIDEO_RESOURCE_STATES = (
    "video_resources/characters", "video_resources/environments", "video_resources/other", CHARACTER_SHEETS,
)
ANIME_STATES = ("unevaluate", "favourite", "pass", "hd")
REAL_STATES = tuple(f"real/{state}" for state in ANIME_STATES)
PENDING_STATES = ("unevaluate", "real/unevaluate")
HD_STATES = ("hd", "real/hd")
GALLERY_STATES = (*PENDING_STATES, *ANIME_STATES[1:], *REAL_STATES[1:], "repair", *VIDEO_RESOURCE_STATES)
REVIEW_STATES = GALLERY_STATES
REVIEW_RATINGS = ("SFW", "NSFW")
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
JOB_ID = re.compile(r"[0-9a-f]{32}")
FLAT_IMAGE = re.compile(r"[a-z0-9_]+__([0-9a-f]{32})_[0-9]{4,}_?\.(?:png|jpe?g|webp|gif)", re.I)
IMAGE_SAVER_BATCH = re.compile(r"[a-z0-9_]+__([0-9a-f]{32})_0001_[0-9]{2,}\.(?:png|jpe?g|webp)", re.I)
MANUAL_ID = re.compile(rf"manual:({'|'.join(REVIEW_STATES)}):-?[0-9a-f]+:[0-9a-f]+:(.+)")
UNSAFE_MANUAL_PATH = re.compile(r'[<>:"\\|?*\x00-\x1f]')
IMAGE_FILTERS = ("preset", "workflow", "config", "lora", "model", "tag")
GALLERY_ORDER_LIMIT = 8 * 1024**2
GALLERY_SORT_MODES = ("newest", "oldest", "custom")
INHERITANCE_STAGE_LIMIT = 32
INHERITANCE_FILE_LIMIT = 64 * 1024**2
IMAGE_METADATA_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError,
                         RecursionError, SyntaxError, Image.DecompressionBombError)


class ImageReviews:
    def __init__(self, data_dir, output_dir, local_output, reference_images=None):
        self.local_output = local_output if (
            local_output is not None and local_output.is_absolute() and local_output.parent.is_dir()
        ) else None
        self.root = (self.local_output or output_dir).resolve()
        self.reference_images = reference_images
        self.index = data_dir / "image_reviews"
        self.records = Records(data_dir)
        self.annotations = ImageAnnotations(self.records)
        self.gallery_db = data_dir / "gallery_index.sqlite3"
        self.order_dir = data_dir / "gallery_orders"
        self.order_cache = {}
        self.metadata_dir = data_dir / "generation_metadata"
        self.inheritance_dir = data_dir / "image_inheritance"
        self.rewrite_dir = data_dir / "image_metadata_rewrites"
        self.legacy_metadata = OrderedDict()
        self.embedded_metadata = OrderedDict()
        self.legacy_states = None
        self.lock = Lock()

    def pending_folder(self, folder, workflow=""):
        rating = "NSFW" if folder.casefold() == "nsfw" else "SFW"
        custom = "" if folder.casefold() == rating.casefold() else f"/{folder}"
        state = self.pending_state(workflow)
        return f"{self._path(state).relative_to(self.root).as_posix()}/{rating}{custom}"

    @staticmethod
    def pending_state(workflow):
        return "real/unevaluate" if workflow_slug(workflow).startswith(("krea2_", "moss_image_")) else "unevaluate"

    @staticmethod
    def filename_prefix(workflow, job_id):
        return f"{workflow_slug(workflow)}__{job_id}"

    @staticmethod
    def _job_directory(record):
        directory = record["directory"]
        return f"{directory}/{record['id']}" if record.get("layout") == "flat" else directory

    @staticmethod
    def _image_directory(record, name):
        return record.get("directories", {}).get(name, record["directory"])

    @staticmethod
    def _with_rating(relative, rating):
        _, _, rest = relative.partition("/")
        return f"{rating}/{rest}" if rest else rating

    def initialize(self):
        failures = []
        self.legacy_states = set()
        for state in ANIME_STATES:
            try:
                old = ImageFavorites._contained_file(self.root, state)
                if not old.is_dir():
                    continue
                target = ImageFavorites._contained_file(self.root, f"animes/{state}")
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    target.rmdir()  # Only an empty destination can be replaced.
                old.rename(target)
            except (OSError, ValueError) as exc:
                self.legacy_states.add(state)
                failures.append((state, str(exc)))
        for state in REVIEW_STATES:
            for rating in REVIEW_RATINGS:
                self._path(f"{state}/{rating}").mkdir(parents=True, exist_ok=True)
        return failures

    def physical_states(self):
        return tuple(self._path(state).relative_to(self.root).as_posix() for state in REVIEW_STATES)

    def migrate_legacy_layout(self):
        failures = []
        with self.lock:
            for entry in self.index.glob("*/*.json"):
                if not JOB_ID.fullmatch(entry.stem) or entry.resolve() != entry.absolute():
                    continue
                try:
                    record = self._record(entry.stem)
                    if record and not record.get("directories") and (record.get("layout") != "flat" or "previous_layout" in record):
                        self._flatten_record(record)
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    failures.append((entry.stem, str(exc)))
            for state in REVIEW_STATES:
                for rating in REVIEW_RATINGS:
                    root = self._path(f"{state}/{rating}")
                    for folder in chain(root.glob("*"), root.glob("*/*")):
                        if not JOB_ID.fullmatch(folder.name) or folder.resolve() != folder or not folder.is_dir():
                            continue
                        try:
                            record = self._record(folder.name)
                            if record and (record.get("layout") != "flat" or "previous_layout" in record):
                                continue
                            self._flatten_unindexed(state, folder)
                        except (OSError, ValueError, TypeError, KeyError) as exc:
                            failures.append((folder.name, str(exc)))
        return failures

    def _flatten_record(self, record):
        identity = record["id"]
        if record.get("layout") != "flat":
            old_directory = record["directory"]
            directory, _, leaf = old_directory.rpartition("/")
            if leaf != identity or not JOB_ID.fullmatch(identity):
                raise WorkflowError("旧任务目录与索引不匹配。")
            prefix = ("qq_quote" if record["workflow"] == "QQ 引用图" else workflow_slug(record["workflow"])) + f"__{identity}"
            names = []
            digests = {}
            plans = []
            for index, old_name in enumerate(record["files"], 1):
                if not old_name:
                    names.append(None)
                    continue
                suffix = Path(old_name).suffix.lower()
                if suffix not in IMAGE_TYPES:
                    raise WorkflowError("旧索引包含不支持的图片类型。")
                name = f"{prefix}_{index:04}{suffix}"
                digest = record["digests"][old_name]
                for state in REVIEW_STATES:
                    source = self._path(f"{state}/{old_directory}/{old_name}")
                    target = self._path(f"{state}/{directory}/{name}")
                    if source.is_file():
                        plans.append((source, target, digest))
                    elif target.exists() and not _matches_digest(target, digest):
                        raise WorkflowError("新目录已有不同内容的同名图片。")
                names.append(name)
                digests[name] = digest
            previous = {"directory": old_directory, "files": record["files"]}
            record = {**record, "directory": directory, "files": names, "digests": digests,
                      "layout": "flat", "previous_layout": previous}
            created = []
            try:
                for source, target, digest in plans:
                    if self._copy_for_migration(source, target, digest):
                        created.append(target)
                self._write_record(identity, record)
            except (OSError, ValueError):
                for target in created:
                    target.unlink(missing_ok=True)
                raise
        previous = record["previous_layout"]
        for name, old_name in zip(record["files"], previous["files"], strict=True):
            if not name:
                continue
            digest = record["digests"][name]
            for state in REVIEW_STATES:
                source = self._path(f"{state}/{previous['directory']}/{old_name}")
                if source.is_file():
                    if not _matches_digest(source, digest) or not any(
                        _matches_digest(self._path(f"{section}/{record['directory']}/{name}"), digest)
                        for section in REVIEW_STATES
                    ):
                        raise WorkflowError("旧图与新归档不一致，已保留旧图。")
                    source.unlink()
        del record["previous_layout"]
        self._write_record(identity, record)

    @staticmethod
    def _copy_for_migration(source, target, digest):
        if not _matches_digest(source, digest):
            raise WorkflowError("旧图与索引校验值不一致。")
        if target.exists():
            if not _matches_digest(target, digest):
                raise WorkflowError("新目录已有不同内容的同名图片。")
            return False
        _place_file(source, target, digest)
        if not _matches_digest(target, digest):
            target.unlink(missing_ok=True)
            raise WorkflowError("新图校验失败，已保留旧图。")
        return True

    @staticmethod
    def _recovered_relative(relative):
        path = Path(relative)
        if len(path.parts) not in {3, 4} or not JOB_ID.fullmatch(path.parent.name):
            return relative
        key = hashlib.sha256(relative.encode()).hexdigest()[:16]
        return (path.parent.parent / f"legacy_{path.parent.name}_{key}{path.suffix.lower()}").as_posix()

    def _flatten_unindexed(self, state, folder):
        for source in folder.iterdir():
            if source.suffix.lower() not in IMAGE_TYPES or source.resolve() != source or not source.is_file():
                continue
            relative = source.relative_to(self._path(state)).as_posix()
            target = self._path(f"{state}/{self._recovered_relative(relative)}")
            digest = _file_digest(source)
            self._copy_for_migration(source, target, digest)
            if _matches_digest(source, digest) and _matches_digest(target, digest):
                source.unlink()
        try:
            folder.rmdir()
        except OSError:
            pass

    def _path(self, relative):
        relative = Path(relative).as_posix()
        state, _, tail = relative.partition("/")
        if state in ANIME_STATES:
            legacy = (self.root / state).is_dir() if self.legacy_states is None else state in self.legacy_states
            if not legacy:
                relative = f"animes/{state}/{tail}" if tail else f"animes/{state}"
        return ImageFavorites._contained_file(self.root, relative)

    def originals(self, folder, job_id, refs, workflow=""):
        directory = self.pending_folder(folder, workflow)
        paths = []
        for ref in refs:
            relative = _output_relative_path(ref) if self.local_output is not None else None
            path = None
            if relative:
                parent, _, name = relative.rpartition("/")
                match = FLAT_IMAGE.fullmatch(name) or IMAGE_SAVER_BATCH.fullmatch(name)
                ausboss = workflow_slug(workflow) == "moss_image_ausboss" and name.startswith(
                    self.filename_prefix(workflow, job_id) + "_"
                )
                if (parent == directory and (ausboss or match and match[1] == job_id)) or parent == f"{directory}/{job_id}":
                    path = self._path(relative)
            paths.append(path if path is not None and path.is_file() else None)
        return paths

    def _record(self, job_id):
        path = self.index / job_id[:2] / f"{job_id}.json"
        try:
            return json.loads(path.read_bytes())
        except FileNotFoundError:
            return None

    def _listing_record(self, job_id, listing):
        if listing is None:
            return self._record(job_id)
        if job_id not in listing.records:
            path = self.index / job_id[:2] / f"{job_id}.json"
            try:
                stat = path.stat()
            except FileNotFoundError:
                record = None
            else:
                record = listing.read(path, stat, lambda: self._record(job_id))
            listing.records[job_id] = record
        return listing.records[job_id]

    def _write_record(self, job_id, record):
        path = self.index / job_id[:2] / f"{job_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, profile_bytes(record))

    @staticmethod
    def _read_trace(path, limit=16 * 1024**2):
        try:
            if path.is_symlink():
                return None
            with path.open("rb") as handle:
                raw = handle.read(limit + 1)
            data = json.loads(raw) if len(raw) <= limit else None
        except (OSError, ValueError, RecursionError):
            return None
        return data if isinstance(data, dict) else None

    def _recover_pending_save(self, job_id, parent, record, state):
        """Index verified local SaveImage outputs whose task callback did not archive them."""
        directory = parent.relative_to(self._path(state)).as_posix()
        if record:
            if not record.get("recovered_save") or record["directory"] != directory:
                return record
            names = record["files"]
            loras = record["generation"]["loras"][0]
            task_features = next(iter(record["generation"].get("task_features", [])), None)
        else:
            trace = self._read_trace(self.metadata_dir / f"{job_id}.json")
            if (
                not trace or trace.get("id") != job_id or trace.get("state") not in ("failed", "cancelled", "completed")
                or not trace.get("prompt_id") or type(trace.get("finished_at_unix")) not in (int, float)
                or not isinstance(trace.get("workflow"), str) or not isinstance(trace.get("prompt"), dict)
            ):
                return None
            prefix = self.filename_prefix(trace["workflow"], job_id)
            expected = [f"{parent.relative_to(self.root).as_posix()}/{prefix}"]
            if state == "unevaluate":
                expected.append(f"unevaluate/{directory}/{prefix}")
            savers = [
                key for key, node in trace["prompt"].items()
                if isinstance(node, dict) and node.get("class_type") == "SaveImage"
                and isinstance(node.get("inputs"), dict) and node["inputs"].get("filename_prefix") in expected
            ]
            if not savers:
                return None
            saved_loras = trace.get("image_loras")
            candidates = [saved_loras.get(key, []) for key in savers] if isinstance(saved_loras, dict) else [[]]
            loras = candidates[0] if all(isinstance(row, list) and row == candidates[0] for row in candidates) else []
            task_features = _shared_task_features(trace, trace["workflow"], trace["prompt"], savers)
            names = []
            record = {
                "id": job_id, "owner": None, "workflow": trace["workflow"], "layout": "flat",
                "directory": directory, "files": [], "digests": {}, "recovered_save": True,
                "generation": {
                    "seed": trace.get("seed"), "preset": trace.get("preset"),
                    "workflow_config": trace.get("workflow_config"), "loras": [],
                    "prompts": generation_prompts(trace["prompt"], trace.get("prompt_fields")),
                    **({"task_features": []} if task_features is not None else {}),
                },
            }
        prefix = self.filename_prefix(record["workflow"], job_id)
        filename = re.compile(rf"{re.escape(prefix)}_[0-9]{{5,}}_\.png")
        new_files = {}
        for path in sorted(parent.glob(f"{prefix}_*_.png")):
            if path.name in names or not filename.fullmatch(path.name):
                continue
            try:
                if path.resolve() != path:
                    continue
                before = path.stat()
                if not S_ISREG(before.st_mode):
                    continue
                with Image.open(path, formats=("PNG",)) as image:
                    image.verify()
                digest = _file_digest(path)
                after = path.stat()
                if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
                    new_files[path.name] = (digest, after.st_mtime)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                continue
        if not new_files:
            return record if names else None
        updated = deepcopy(record)
        updated.setdefault("created", min(stamp for _, stamp in new_files.values()))
        for name, (digest, _) in new_files.items():
            updated["files"].append(name)
            updated["digests"][name] = digest
            updated["generation"]["loras"].append(loras)
            if task_features is not None:
                updated["generation"]["task_features"].append(task_features)
        try:
            self._write_record(job_id, updated)
        except OSError:
            return record if names else None
        return updated

    def remember(self, job_id, owner, workflow, folder, caches, originals, *, metadata=None, refinement=None,
                 portable=None, portable_limit=100 * 1024**2, preserve_infotext=()):
        directory = self.pending_folder(folder, workflow)
        prefix = self.filename_prefix(workflow, job_id)
        files = []
        digests = {}
        transfers = []
        skipped = []
        with self.lock:
            for index, (cache, original) in enumerate(zip(caches, originals, strict=True), 1):
                source = cache or original
                if source is None:
                    files.append(None)
                    continue
                with source.open("rb") as handle:
                    suffix = image_suffix(handle.read(16))
                digest = _file_digest(source)
                use_original = original is not None and (original == source or _matches_digest(original, digest))
                if portable and (snapshot := portable[index - 1]):
                    try:
                        with source.open("rb") as handle:
                            data = handle.read(portable_limit + 1)
                        if len(data) > portable_limit or hashlib.sha256(data).hexdigest() != digest:
                            raise ValueError("Image exceeds the size limit or changed while archiving")
                        enriched = embed_image_metadata(data, snapshot, preserve_infotext=index in preserve_infotext)
                        if len(enriched) > portable_limit:
                            raise ValueError("Embedded metadata would exceed the image size limit")
                        if enriched != data:
                            enriched_digest = hashlib.sha256(enriched).hexdigest()
                            # Write the archived source first. A cache write failure must not lose the original.
                            if use_original and original != source:
                                atomic_write(original, enriched)
                                digest = enriched_digest
                            atomic_write(source, enriched)
                            digest = enriched_digest
                        elif suffix == ".gif":
                            skipped.append(index)
                    except (OSError, ValueError, TypeError, OverflowError, SyntaxError, Image.DecompressionBombError):
                        skipped.append(index)
                name = f"{prefix}_{index:04}{suffix}"
                files.append(name)
                digests[name] = digest
                transfers.append((original if use_original else source, self._path(f"{directory}/{name}"), digest, use_original))
            if not transfers:
                return skipped
            record = {"id": job_id, "owner": owner, "workflow": workflow, "created": time.time(), "layout": "flat",
                      "directory": directory.split("unevaluate/", 1)[1], "files": files, "digests": digests}
            if metadata is not None:
                record["generation"] = metadata
            if refinement:
                image = refinement["image"]
                suffix = image_suffix(image)
                relation = {
                    "input_id": job_id, "suffix": suffix, "source": refinement.get("source"),
                    "source_info": deepcopy(refinement.get("source_info") or self._source_info(refinement.get("source"))),
                }
                if self.reference_images:
                    digest = hashlib.sha256(image).hexdigest()
                    try:
                        self.reference_images.put(image, digest, suffix, source=self._reference_file(relation.get("source")))
                    except OSError:
                        pass
                    else:
                        relation["asset_sha256"] = digest
                if "asset_sha256" not in relation:
                    target = self._refinement_path(job_id, suffix)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write(target, image)
                record.setdefault("generation", {"loras": [[] for _ in files]})["refinement"] = relation
            self._write_record(job_id, record)
            for source, target, digest, move in transfers:
                target.parent.mkdir(parents=True, exist_ok=True)
                if source != target:
                    if not _matches_digest(target, digest):
                        _place_file(source, target, digest)
                    if move:
                        source.unlink()
        return skipped

    def _refinement_path(self, identity, suffix):
        if not JOB_ID.fullmatch(identity or "") or suffix not in {*IMAGE_TYPES, ".thumb.webp"}:
            raise WorkflowError("细化原图标识无效。")
        root = self.index.absolute()
        if root.resolve() != root:
            raise WorkflowError("细化原图目录不能是链接。")
        return ImageFavorites._contained_file(root, f"detailer_inputs/{identity}{suffix}")

    def _refinement_file(self, record, relation):
        if self.reference_images and (digest := relation.get("asset_sha256")):
            asset = self.reference_images.path(digest, relation["suffix"])
            if _matches_digest(asset, digest):
                return asset
            raise WorkflowError("历史参考素材已丢失或内容校验失败。")
        return self._refinement_path(record["id"], relation["suffix"])

    def _reference_file(self, source, *, allow_rewrite=False):
        if not source:
            return None
        relative = self._refinement_relative({}, {"source": source})
        matches = self._matches_reference if allow_rewrite else _matches_digest
        for state in REVIEW_STATES:
            path = self._path(f"{state}/{relative}")
            if matches(path, source["digest"]):
                return path
        return None

    def reference_file(self, source):
        with self.lock:
            return self._reference_file(source)

    def legacy_refinement_snapshots(self, limit):
        snapshots = []
        for entry in self.index.glob("*/*.json"):
            if not JOB_ID.fullmatch(entry.stem) or entry.resolve() != entry.absolute():
                continue
            with self.lock:
                record = self._record(entry.stem)
                relation = (record or {}).get("generation", {}).get("refinement")
                if not relation:
                    continue
                path = self._refinement_path(entry.stem, relation["suffix"])
                if not path.is_file():
                    continue
                size = path.stat().st_size
                if size > limit:
                    continue
                digest = _file_digest(path)
                recorded = relation.get("asset_sha256") or (relation.get("source") or {}).get("digest")
                if not recorded or recorded == digest:
                    snapshots.append((entry.stem, digest, size))
        return snapshots

    def migrate_refinement_snapshots(self, snapshots, uploads, limit):
        count = freed = failed = 0
        for job_id, digest, size in snapshots:
            try:
                with self.lock:
                    record = self._record(job_id)
                    relation = (record or {}).get("generation", {}).get("refinement")
                    if not relation:
                        continue
                    path = self._refinement_path(job_id, relation["suffix"])
                    if not path.is_file():
                        continue
                    with path.open("rb") as stream:
                        raw = stream.read(limit + 1)
                    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
                        raise WorkflowError("原图快照在扫描后已变更。")
                    source = (uploads[digest][0][0] if digest in uploads else self._reference_file(relation.get("source")))
                    self.reference_images.put(raw, digest, relation["suffix"], source=source)
                    if relation.get("asset_sha256") != digest:
                        relation["asset_sha256"] = digest
                        self._write_record(job_id, record)
                    links = path.stat().st_nlink
                    path.unlink()
                    count += 1
                    freed += size if links == 1 else 0
            except (OSError, ValueError):
                failed += 1
        return {"snapshots": count, "snapshot_bytes": freed, "snapshot_failed": failed}

    def verify_reference_origin(self, image, origin, *, limit=None):
        if (not isinstance(origin, dict) or not {"id", "state"} <= origin.keys() <= {"id", "state", "sha256"}
                or origin["state"] not in REVIEW_STATES):
            raise WorkflowError("参考图来源无效。")
        expected = origin.get("sha256")
        if "sha256" in origin and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise WorkflowError("参考图校验值无效。")
        with self.lock:
            identity, state = origin["id"], origin["state"]
            if not isinstance(identity, str):
                raise WorkflowError("参考图来源无效。")
            indexed_digest = None
            if identity.startswith("manual:"):
                current, path, _ = self._manual_lookup(identity)
                if current != state:
                    raise WorkflowError("参考图已移走，请重新选择。")
            else:
                record, index = self._lookup(identity)
                name = record["files"][index - 1]
                path = self._path(f"{state}/{self._image_directory(record, name)}/{name}")
                indexed_digest = record["digests"][name]
            if image is None and limit is not None and expected:
                try:
                    with path.open("rb") as handle:
                        image = handle.read(limit + 1)
                except FileNotFoundError as exc:
                    raise WorkflowError("参考图已移走，请重新选择。") from exc
                if not image or len(image) > limit:
                    raise WorkflowError("参考图为空或超过插件配置的大小上限。")
                digest = hashlib.sha256(image).hexdigest()
                if ((digest != expected and expected not in self._previous_digests(digest))
                        or (indexed_digest is not None and digest != indexed_digest)):
                    raise WorkflowError("参考图内容已变更，请重新选择。")
            else:
                digest = hashlib.sha256(image or b"").hexdigest()
                if (expected and expected != digest) or not self._matches_reference(path, digest):
                    raise WorkflowError("参考图与所选原图不匹配，请重新选择。")
            return {"image": image, "source": {"id": identity, "state": state, "digest": digest,
                    "relative": path.relative_to(self._path(state)).as_posix()},
                    "source_info": self._source_info({"id": identity})}

    def capture_refinement(self, image, owner):
        digest = hashlib.sha256(image).hexdigest()
        matches = []
        with self.lock:
            for state in REVIEW_STATES:
                for record in self._records(state):
                    if record.get("owner") != owner:
                        continue
                    for index, path in self._files(record, state):
                        if record["digests"].get(record["files"][index - 1]) == digest and _matches_digest(path, digest):
                            matches.append({"id": f"{record['id']}:{index}", "state": state, "digest": digest,
                                            "relative": path.relative_to(self._path(state)).as_posix()})
            source = matches[0] if len(matches) == 1 else None
            return {"image": image, "source": source, "source_info": self._source_info(source)}

    def _source_info(self, source):
        if not source:
            return {"name": "上传原图"}
        identity = source["id"]
        if identity.startswith("manual:"):
            return {"id": identity, "name": "手动导入原图"}
        try:
            record, index = self._lookup(identity)
            return self._item(record, index, self._legacy_metadata(record))
        except (OSError, ValueError, KeyError):
            return {"id": identity, "name": "历史原图（信息未记录）"}

    def refinement_info(self, image_id):
        with self.lock:
            record, index = self._lookup(image_id)
            relation = self._refinement(record, index)
            if not relation:
                raise WorkflowError("该图片没有细化原图记录。")
            info = deepcopy(relation.get("source_info") or self._source_info(relation.get("source")))
            if relation.get("source"):
                rating = self._refinement_relative(record, relation).split("/", 1)[0].upper()
                if rating in REVIEW_RATINGS:
                    info["rating"] = rating
                info["source_missing"] = self._reference_file(relation["source"], allow_rewrite=True) is None
            return info

    @staticmethod
    def _inheritance_origin(record):
        generation = record.get("generation", {})
        origin = generation.get("reference_info")
        if isinstance(origin, dict) and origin.get("id"):
            return origin
        relation = generation.get("refinement") or {}
        source = relation.get("source")
        if source:
            return {**(relation.get("source_info") or {}), "id": source["id"]}
        return None

    @staticmethod
    def _inheritance_summary(record, index):
        return record.get("generation", {}).get("inheritance", {}).get(str(index))

    def _inheritance_path(self, record, index):
        root = self.inheritance_dir.absolute()
        if root.resolve() != root:
            raise WorkflowError("继承记录目录不能使用链接。")
        return ImageFavorites._contained_file(root, f"{record['id']}/{index}.json")

    def _read_inheritance(self, record, index):
        summary = self._inheritance_summary(record, index)
        if not summary:
            raise WorkflowError("这张图片尚未继承生成记录。")
        snapshot = self._read_trace(self._inheritance_path(record, index), INHERITANCE_FILE_LIMIT)
        stages = snapshot.get("stages") if snapshot else None
        identity = f"{record['id']}:{index}"
        if (not isinstance(stages, list) or not 2 <= len(stages) <= INHERITANCE_STAGE_LIMIT
                or any(not isinstance(stage, dict) or not isinstance(stage.get("summary"), dict) for stage in stages)
                or [stage["summary"] for stage in stages] != summary
                or stages[-1]["summary"].get("id") != identity):
            raise WorkflowError("未找到完整的继承记录。")
        return stages

    @staticmethod
    def _inheritance_stage(item, execution=None, prompts=None):
        generation = item.get("generation", {})
        summary = {key: generation[key] for key in ("workflow", "workflow_config", "preset", "loras", "seed") if key in generation}
        summary.update(id=item["id"], name=item.get("name"), replayable=execution is not None)
        trace = execution["trace"] if execution else {}
        return {
            "summary": summary,
            "execution": execution,
            "prompts": prompts if isinstance(prompts, dict) else generation_prompts(trace.get("prompt", {}), trace.get("prompt_fields")),
        }

    def inherit_generation(self, image_id, state, *, workspace=None, limit=100 * 1024**2):
        with self.lock:
            record, index = self._lookup(image_id)
            original = self._verified_image_path(record, index, state)
            if summary := self._inheritance_summary(record, index):
                return self._inheritance_result(summary, record, index, original, state, workspace, limit)
            if not self._inheritance_origin(record):
                raise WorkflowError("这张图片没有可继承的参考图关联。")
            target, target_index = record, index
            later = []
            seen = set()
            size = 0
            origin = None
            while True:
                identity = f"{record['id']}:{index}" if record else origin["id"]
                if identity in seen or len(later) >= INHERITANCE_STAGE_LIMIT:
                    raise WorkflowError("生成链有循环或超过可保存的轮数。")
                if record and self._inheritance_summary(record, index):
                    earlier = self._read_inheritance(record, index)
                    ids = {stage["summary"]["id"] for stage in earlier}
                    if seen & ids or len(earlier) + len(later) > INHERITANCE_STAGE_LIMIT:
                        raise WorkflowError("生成链有循环或超过可保存的轮数。")
                    later.extend(reversed(earlier))
                    break
                seen.add(identity)
                if record:
                    item = self._item(record, index, self._legacy_metadata(record))
                    try:
                        trace, output, links = self._record_execution(record, index)
                    except WorkflowError:
                        execution = None
                    else:
                        trace.pop("comfyui_history", None)
                        execution = {"trace": trace, "output": output, "links": links} if trace.get("kind") in (
                            "text_to_image", "image_to_image", "auto_image",
                        ) else None
                    stage = self._inheritance_stage(item, execution, record.get("generation", {}).get("prompts"))
                else:
                    stage = self._inheritance_stage(origin)
                size += len(profile_bytes(stage))
                if size > INHERITANCE_FILE_LIMIT:
                    raise WorkflowError("继承记录过大。")
                later.append(stage)
                origin = self._inheritance_origin(record) if record else None
                if not origin:
                    break
                try:
                    record, index = self._lookup(origin["id"])
                except WorkflowError:
                    record = None

            stages = list(reversed(later))
            raw = profile_bytes({"stages": stages})
            if len(raw) > INHERITANCE_FILE_LIMIT:
                raise WorkflowError("继承记录过大。")
            path = self._inheritance_path(target, target_index)
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, raw)
            summary = [stage["summary"] for stage in stages]
            target.setdefault("generation", {"loras": [[] for _ in target["files"]]})
            target["generation"].setdefault("inheritance", {})[str(target_index)] = summary
            try:
                self._write_record(target["id"], target)
            except (OSError, ValueError):
                path.unlink(missing_ok=True)
                raise
            return self._inheritance_result(summary, target, target_index, original, state, workspace, limit)

    def _inheritance_result(self, summary, record, index, path, state, workspace, limit):
        try:
            status = self._backfill_image(path, state, record, index, workspace, limit, {})
        except IMAGE_METADATA_ERRORS:
            status = "failed"
        return {"stages": summary, "metadata": status}

    def _inherited_stage(self, record, index, stage):
        if type(stage) is not int or not 1 <= stage <= INHERITANCE_STAGE_LIMIT:
            raise WorkflowError("生成轮次无效。")
        stages = self._read_inheritance(record, index)
        if stage > len(stages):
            raise WorkflowError("未找到这一轮生成记录。")
        return stages[stage - 1]

    def inherited_parameters(self, image_id, state, stage):
        with self.lock:
            record, index = self._lookup(image_id)
            self._verified_image_path(record, index, state)
            entry = self._inherited_stage(record, index, stage)
            execution = entry.get("execution")
            trace = execution["trace"] if execution else {}
            features = trace.get("image_task_features")
            features = features.get(execution["output"], []) if isinstance(features, dict) else []
            parameters = profile_bytes({"output": execution["output"], "nodes": trace["prompt"]}).decode() if execution else ""
            return {"prompts": entry.get("prompts"), "task_features": features, "parameters": parameters}

    @staticmethod
    def _source_key(source, job_id):
        if not source:
            return f"input:{job_id}"
        if source["id"].startswith("manual:"):
            relative = ImageReviews._recovered_relative(source["relative"])
            return "source:" + hashlib.sha256(f"{source['digest']}/{relative}".encode()).hexdigest()
        return source["id"]

    def lineage(self, image_id):
        with self.lock:
            root_aliases = set()
            if isinstance(image_id, str) and image_id.startswith("manual:"):
                state, path, item = self._manual_lookup(image_id)
                origin = {"id": image_id, "digest": _file_digest(path), "relative": path.relative_to(self._path(state)).as_posix()}
                root = self._source_key(origin, "")
                root_aliases = {
                    self._source_key({**origin, "digest": digest}, "") for digest in self._previous_digests(origin["digest"])
                }
            else:
                record, index = self._lookup(image_id)
                item = self._item(record, index, self._legacy_metadata(record))
                root = image_id
            nodes = {root: {"id": root, "image": item}}
            edges = []
            truncated = False
            for position, entry in enumerate(self.index.glob("*/*.json")):
                if position >= 5000:
                    truncated = True
                    break
                if entry.resolve() != entry.absolute() or not JOB_ID.fullmatch(entry.stem):
                    continue
                record = self._record(entry.stem)
                if not record:
                    continue
                relation = record.get("generation", {}).get("refinement")
                for index, name in enumerate(record["files"], 1):
                    if not name:
                        continue
                    key = f"{record['id']}:{index}"
                    nodes[key] = {"id": key, "image": self._item(record, index, self._legacy_metadata(record))}
                    if relation:
                        source = relation.get("source")
                        parent = self._source_key(source, record["id"])
                        if parent in root_aliases:
                            parent = root
                        nodes.setdefault(parent, {"id": parent, "image": deepcopy(relation.get("source_info") or self._source_info(source))})
                        edges.append({"source": parent, "target": key, "active": index not in relation.get("detached", [])})
            connected = {root}
            while len(connected) < 500:
                expanded = connected | {endpoint for edge in edges if edge["source"] in connected or edge["target"] in connected
                                        for endpoint in (edge["source"], edge["target"])}
                if expanded == connected:
                    break
                if len(expanded) > 500:
                    truncated = True
                    break
                connected = expanded
            if len(connected) >= 500:
                truncated = True
            selected = [edge for edge in edges if edge["source"] in connected and edge["target"] in connected]
            return {"root": root, "nodes": [nodes[key] for key in sorted(connected)], "edges": selected, "truncated": truncated}

    def refinement_input(self, image_id, original, limit):
        with self.lock:
            record, index = self._lookup(image_id)
            relation = self._refinement(record, index)
            if not relation:
                raise WorkflowError("该图片没有细化原图记录。")
            path = self._refinement_file(record, relation)
            if not original:
                path = self._make_thumbnail(self._refinement_path(record["id"], ".thumb.webp"), path)[0]
            if path is None:
                raise WorkflowError("细化原图无法预览。")
            with path.open("rb") as stream:
                image = stream.read(limit + 1)
            if len(image) > limit:
                raise WorkflowError("细化原图超过图片大小上限。")
            return IMAGE_TYPES[path.suffix.lower()], image

    @staticmethod
    def _refinement(record, index):
        relation = record.get("generation", {}).get("refinement")
        return relation if relation and index not in relation.get("detached", []) else None

    def _refinement_relative(self, record, relation):
        source = relation.get("source")
        if not source:
            return f"{record['directory'].split('/')[0]}/detailer_inputs/{record['id']}{relation['suffix']}"
        if not source["id"].startswith("manual:"):
            try:
                original, index = self._lookup(source["id"])
                name = original["files"][index - 1]
                digest = original["digests"][name]
                if digest == source["digest"] or source["digest"] in self._previous_digests(digest):
                    return f"{self._image_directory(original, name)}/{name}"
            except (OSError, ValueError, KeyError):
                pass
        relative = source["relative"]
        recovered = self._recovered_relative(relative)
        if recovered != relative and any(
            self._matches_reference(self._path(f"{state}/{recovered}"), source["digest"]) for state in REVIEW_STATES
        ):
            return recovered
        if source["id"].startswith("manual:") and not any(
            self._matches_reference(self._path(f"{state}/{relative}"), source["digest"]) for state in REVIEW_STATES
        ):
            folder = relative.split("/", 1)[0].upper()
            alternatives = [
                self._with_rating(relative, rating) if folder in REVIEW_RATINGS else f"{rating}/{relative}"
                for rating in REVIEW_RATINGS if rating != folder
            ]
            for alternative in alternatives:
                if any(self._matches_reference(self._path(f"{state}/{alternative}"), source["digest"]) for state in REVIEW_STATES):
                    return alternative
        return relative

    def detach_refinement(self, image_id, state):
        if state not in REVIEW_STATES:
            raise WorkflowError("请选择有效的图片图集。")
        with self.lock:
            record, index = self._lookup(image_id)
            name = record["files"][index - 1]
            if not _matches_digest(self._path(f"{state}/{self._image_directory(record, name)}/{name}"), record["digests"][name]):
                raise WorkflowError("图片已变更或移走，请刷新列表。")
            relation = self._refinement(record, index)
            if not relation:
                return
            origin = relation.get("source")
            snapshot = self._refinement_file(record, relation)
            digest = _file_digest(snapshot)
            if origin and digest != origin["digest"]:
                raise WorkflowError("细化原图快照已变更，未解除关联。")
            relative = self._refinement_relative(record, relation)
            candidates = [self._path(f"{section}/{relative}") for section in REVIEW_STATES]
            if any(path.exists() and not self._matches_reference(path, digest) for path in candidates):
                raise WorkflowError("原图位置已有不同内容，未覆盖或解除关联。")
            target = self._path(f"{'real/hd' if state.startswith('real/') else 'hd'}/{relative}")
            created = not any(self._matches_reference(path, digest) for path in candidates)
            if created:
                target.parent.mkdir(parents=True, exist_ok=True)
                _place_file(snapshot, target, digest)
            relation.setdefault("detached", []).append(index)
            try:
                self._write_record(record["id"], record)
            except (OSError, ValueError):
                if created:
                    target.unlink(missing_ok=True)
                raise

    def set_refinement_preview(self, image_id, state, hidden):
        if state not in REVIEW_STATES or type(hidden) is not bool:
            raise WorkflowError("请选择有效的图集和预览状态。")
        with self.lock:
            record, index = self._lookup(image_id)
            self._verified_image_path(record, index, state)
            relation = self._refinement(record, index)
            if not relation:
                raise WorkflowError("该图片没有细化原图记录。")
            slots = set(relation.get("hidden_previews", []))
            if hidden:
                slots.add(index)
            else:
                slots.discard(index)
            relation["hidden_previews"] = sorted(slots)
            self._write_record(record["id"], record)

    def _hd_source_paths(self, state="hd", *, listing=None):
        hidden = set()
        for record in self._records(state, listing=listing):
            relation = record.get("generation", {}).get("refinement", {})
            if not relation:
                continue
            source = relation.get("source")
            relative = self._refinement_relative(record, relation)
            if source:
                digest = source["digest"]
            else:
                try:
                    digest = _file_digest(self._refinement_file(record, relation))
                except (OSError, ValueError):
                    continue
            if any(self._refinement(record, index) for index, _ in self._files(record, state, listing=listing)) and self._matches_reference(
                self._path(f"{state}/{relative}"), digest,
            ):
                hidden.add(relative)
        return hidden

    def _listing_directory(self, state, record, name, listing):
        relative = f"{state}/{self._image_directory(record, name)}"
        if listing is None:
            return self._path(relative)
        if relative not in listing.directories:
            listing.directories[relative] = self._path(relative)
        return listing.directories[relative]

    def _records(self, state, rating=None, *, listing=None):
        seen = set()
        for section in (rating,) if rating else REVIEW_RATINGS:
            root = self._path(f"{state}/{section}")
            for path in chain(root.glob("*"), root.glob("*/*")):
                flat = FLAT_IMAGE.fullmatch(path.name)
                job = flat[1] if flat else path.name
                if job in seen or not JOB_ID.fullmatch(job):
                    continue
                if state in PENDING_STATES and flat and path.name.endswith("_.png"):
                    record = self._recover_pending_save(job, path.parent, self._record(job), state)
                    if not record:
                        continue
                    if listing is not None:
                        listing.records[job] = record
                else:
                    record = self._listing_record(job, listing)
                if not record:
                    seen.add(job)
                    continue
                if (flat and path.name in record["files"] and path.is_file() and
                        self._listing_directory(state, record, path.name, listing) == path.parent
                        or not flat and path.is_dir() and any(
                            self._path(f"{state}/{self._image_directory(record, name)}") == path
                            for name in record["files"] if name
                        )):
                    seen.add(job)
                    yield record

    def _files(self, record, state, rating=None, *, listing=None):
        for index, name in enumerate(record["files"], 1):
            if name:
                directory = self._image_directory(record, name)
                if rating and directory.split("/", 1)[0] != rating:
                    continue
                if listing is not None and FLAT_IMAGE.fullmatch(name):
                    path = self._listing_directory(state, record, name, listing) / name
                    try:
                        stat = path.lstat()
                    except FileNotFoundError:
                        continue
                    if not S_ISREG(stat.st_mode) or getattr(stat, "st_reparse_tag", 0):
                        path = self._path(f"{state}/{directory}/{name}")
                        if not path.is_file():
                            continue
                    yield index, path
                    continue
                path = self._path(f"{state}/{directory}/{name}")
                if path.is_file():
                    yield index, path

    @staticmethod
    def _item(record, index, legacy=None, *, include_generation=True):
        name = record["files"][index - 1]
        item = {"id": f"{record['id']}:{index}", "index": index, "rating": ImageReviews._image_directory(record, name).split("/", 1)[0],
                "created": record["created"], "name": name}
        if not include_generation:
            return item
        generation = record.get("generation")
        info = {"workflow": record["workflow"]}
        if generation is not None:
            info.update(seed=generation.get("seed"), loras=generation["loras"][index - 1])
            preset = generation.get("preset")
            relation = ImageReviews._refinement(record, index)
            if relation:
                info["refinement"] = {"input_id": relation["input_id"], "linked": bool(relation.get("source"))}
                if index in relation.get("hidden_previews", []):
                    info["refinement"]["preview_hidden"] = True
            origin = generation.get("reference_info") or (relation or {}).get("source_info")
            saved_chain = ImageReviews._inheritance_summary(record, index)
            if saved_chain:
                info["inheritance_count"] = len(saved_chain)
                info["inherited"] = list(reversed(saved_chain[:-1]))
            elif isinstance(origin, dict) and origin.get("id") and origin.get("generation"):
                source = origin["generation"]
                inherited = {key: source[key] for key in ("workflow", "workflow_config", "preset", "loras", "seed") if key in source}
                inherited["id"] = origin["id"]
                info["inherited"] = [inherited, *source.get("inherited", [])[:7]]
            slots = generation.get("controlnets")
            if isinstance(slots, list) and index <= len(slots):
                links = _controlnet_links(slots[index - 1])
                if links:
                    info["controlnets"] = links
        else:
            preset = legacy.get("preset") if legacy else None
            if legacy:
                info["seed"] = legacy.get("seed")
                loras = legacy.get("loras", [])
                if index <= len(loras):
                    info["loras"] = loras[index - 1]
        if isinstance(preset, dict) and isinstance(preset.get("name"), str) and preset["name"]:
            info["preset"] = {key: preset[key] for key in ("id", "account", "name") if key in preset}
        config = (generation if generation is not None else legacy or {}).get("workflow_config")
        if isinstance(config, str) and config:
            info["workflow_config"] = config
        if type(info.get("seed")) is int:
            info["seed"] = str(info["seed"])
        item["generation"] = info
        return item

    def _legacy_metadata(self, record, listing=None):
        if "generation" in record:
            return None
        job_id = record["id"]
        try:
            path = self.metadata_dir / f"{job_id}.json"
            if not JOB_ID.fullmatch(job_id) or path.is_symlink():
                return None
            stat = path.stat()
            stamp = file_version(stat)
            cached = self.legacy_metadata.get(job_id)
            if cached and cached[0] == stamp:
                self.legacy_metadata.move_to_end(job_id)
                return cached[1]
            trace = (listing.read(path, stat, lambda: self._trace_summary(path))
                     if listing is not None else self._trace_summary(path))
        except (OSError, ValueError, RecursionError):
            return None
        if trace is None:
            return None
        self.legacy_metadata[job_id] = (stamp, trace)
        self.legacy_metadata.move_to_end(job_id)
        if len(self.legacy_metadata) > 1024:
            self.legacy_metadata.popitem(last=False)
        return trace

    def _trace_summary(self, path):
        data = self._read_trace(path)
        if not isinstance(data, dict):
            return None
        trace = {"preset": data.get("preset"), "seed": data.get("seed")}
        graph = data.get("prompt")
        history = data.get("comfyui_history")
        if isinstance(graph, dict) and isinstance(history, dict) and isinstance(history.get("outputs"), dict):
            outputs = [key for key in graph if key in history["outputs"]]
            try:
                loras = image_loras(graph, outputs)
                refs = output_refs(history, outputs, include_node=True)
                trace["loras"] = [loras[ref["output_node"]] for ref in refs]
            except (KeyError, TypeError, AttributeError, RecursionError):
                pass
        return trace

    def _verified_image_path(self, record, index, state):
        if state is not None and state not in REVIEW_STATES:
            raise WorkflowError("请选择有效的图集。")
        name = record["files"][index - 1]
        directory = self._image_directory(record, name)
        for folder in (state,) if state else REVIEW_STATES:
            candidate = self._path(f"{folder}/{directory}/{name}")
            if _matches_digest(candidate, record["digests"][name]):
                return candidate
        raise WorkflowError("原图已变更或移走，请刷新图集。")

    def delivery_path(self, image_id, limit):
        with self.lock:
            record, index = self._lookup(image_id)
            path = self._verified_image_path(record, index, None)
            if path.stat().st_size > limit:
                raise WorkflowError("图片超过插件设置的单张大小上限。")
            return path

    def replay_source(self, image_id, state, *, stage=None):
        if image_id.startswith("manual:"):
            raise WorkflowError("手动导入的图片没有 AstrBot 执行记录。")
        with self.lock:
            record, index = self._lookup(image_id)
            path = self._verified_image_path(record, index, state)
            rating = self._image_directory(record, path.name).split("/", 1)[0]
            if stage is not None:
                entry = self._inherited_stage(record, index, stage).get("execution")
                if not entry:
                    raise WorkflowError("这一轮没有可复现的执行记录。")
                return entry["trace"], entry["output"], rating, entry["links"]
            trace, output, links = self._record_execution(record, index)
            return trace, output, rating, links

    def _record_execution(self, record, index):
        trace = self._read_trace(self.metadata_dir / f"{record['id']}.json")
        if (not trace or trace.get("id") != record["id"] or trace.get("workflow") != record["workflow"]
                or not trace.get("prompt_id") or not isinstance(trace.get("prompt"), dict)):
            raise WorkflowError("这张图片没有可用于复现的原任务执行记录。")
        generation = record.get("generation", {})
        slots = generation.get("output_nodes")
        output = slots[index - 1] if isinstance(slots, list) and index <= len(slots) else None
        if output is None:
            output = self._replay_legacy_output(trace, record, index, record["files"][index - 1])
        node = trace["prompt"].get(output) if isinstance(output, str) else None
        if not isinstance(node, dict) or node.get("class_type") not in IMAGE_OUTPUT_NODES:
            raise WorkflowError("历史记录无法确认这张图片对应的输出节点。")
        controls = generation.get("controlnets")
        links = _controlnet_links(controls[index - 1]) if isinstance(controls, list) and index <= len(controls) else []
        return trace, output, links

    @staticmethod
    def _replay_legacy_output(trace, record, index, name):
        graph = trace["prompt"]
        known = trace.get("image_loras")
        candidates = [
            key for key, node in graph.items()
            if isinstance(node, dict) and node.get("class_type") in IMAGE_OUTPUT_NODES
            and (key in known if isinstance(known, dict) else not key.startswith("astrbot_controlnet_"))
        ]
        if isinstance(known, dict):
            candidates = [key for key in known if key in candidates]
        if len(candidates) == 1:
            return candidates[0]
        history = trace.get("comfyui_history")
        if not isinstance(history, dict) or not isinstance(history.get("outputs"), dict):
            return None
        refs = output_refs(history, candidates, include_node=True)
        if record.get("recovered_save"):
            matches = {ref["output_node"] for ref in refs if ref["filename"] == name}
            return next(iter(matches)) if len(matches) == 1 else None
        return refs[index - 1]["output_node"] if index <= len(refs) else None

    def details(self, image_id, state, *, compare=False):
        if state is not None and state not in REVIEW_STATES:
            raise WorkflowError("请选择有效的图集。")
        with self.lock:
            record = None
            if isinstance(image_id, str) and image_id.startswith("manual:"):
                current, path, item = self._manual_lookup(image_id)
                if state is not None and current != state:
                    raise WorkflowError("图片已不在所选图集，请刷新列表。")
            else:
                record, index = self._lookup(image_id)
                path = self._verified_image_path(record, index, state)
                item = self._item(record, index, self._legacy_metadata(record))
                if inheritance := self._inheritance_summary(record, index):
                    item["inheritance"] = inheritance
                elif self._inheritance_origin(record):
                    item["can_inherit"] = True
            with Image.open(path) as image:
                item.update(width=image.width, height=image.height, format=image.format, size=path.stat().st_size)
                portable = read_image_metadata(image)
                graph, embedded = _native_image_metadata(image)
            item["sha256"] = record["digests"][path.name] if record else _file_digest(path)
            if portable:
                item["generation"] = {**portable["generation"], **item.get("generation", {})}
                if portable["inherited_stages"]:
                    item["inherited_stages"] = portable["inherited_stages"]
                if portable["created"] is not None:
                    item.setdefault("created", portable["created"])
                if record is None and portable["original_task"]:
                    item["original_task"] = portable["original_task"]
            if not item.get("generation") and isinstance(embedded, dict) and isinstance(embedded.get("workflow"), str):
                item["generation"] = {"workflow": embedded["workflow"]}
                if type(embedded.get("seed")) is int:
                    item["generation"]["seed"] = str(embedded["seed"])
            saved = (record or {}).get("generation", {})
            snapshot = saved.get("prompts")
            workflow = item.get("generation", {}).get("workflow")
            slots = saved.get("task_features")
            features = slots[index - 1] if record and isinstance(slots, list) and index <= len(slots) else None
            if record and (not isinstance(snapshot, dict) or (
                features is None and workflow in CONTROL_BRANCHES
            )):
                trace = self.metadata_dir / f"{record['id']}.json"
                metadata = self._read_trace(trace)
                if metadata is not None:
                    graph = metadata.get("prompt", graph)
                    embedded = metadata
            if features is None and workflow and (record or not portable) and isinstance(graph, dict) and isinstance(embedded, dict):
                outputs = embedded.get("image_loras")
                if not isinstance(outputs, dict):
                    outputs = [key for key, node in graph.items()
                               if isinstance(node, dict) and node.get("class_type") == "SaveImage"]
                features = _shared_task_features(embedded, workflow, graph, outputs)
            if isinstance(features, list):
                item["generation"]["task_features"] = features
            if portable:
                item["prompts"] = portable["prompts"]
            elif isinstance(snapshot, dict):
                item["prompts"] = snapshot
            elif isinstance(graph, dict):
                fields = embedded.get("prompt_fields", {}) if isinstance(embedded, dict) else {}
                prompts = generation_prompts(graph, fields)
                if not prompts:
                    values = [node["inputs"]["text"][:8000] for node in graph.values() if isinstance(node, dict)
                              and str(node.get("class_type", "")).startswith("CLIPTextEncode")
                              and isinstance(node.get("inputs", {}).get("text"), str) and node["inputs"]["text"].strip()]
                    if values:
                        prompts["historical"] = list(dict.fromkeys(values))[:8]
                item["prompts"] = prompts
            if compare:
                if record:
                    trace = self._read_trace(self.metadata_dir / f"{record['id']}.json")
                    if trace:
                        graph = trace.get("prompt", graph)
                fields = ("sampler_name", "scheduler", "steps", "cfg", "denoise", "start_at_step", "end_at_step")
                item["samplers"] = [
                    {"type": node.get("class_type"), **{key: inputs[key] for key in fields
                        if isinstance(inputs.get(key), (str, int, float))}}
                    for node in (graph or {}).values() if isinstance(node, dict)
                    and isinstance(inputs := node.get("inputs"), dict) and any(key in inputs for key in fields)
                ] if isinstance(graph, dict) else []
            return self.annotations.attach(item)

    def edit_details(self, image_id, state, revision, fields):
        if not isinstance(image_id, str) or not isinstance(state, str) or state not in REVIEW_STATES:
            raise WorkflowError("图片或来源图集无效。")
        with self.lock:
            if image_id.startswith("manual:"):
                current, _, _ = self._manual_lookup(image_id)
                if current != state:
                    raise WorkflowError("图片已移走，请刷新列表。")
            else:
                record, index = self._lookup(image_id)
                self._verified_image_path(record, index, state)
            return self.annotations.save(image_id, revision, fields)

    @staticmethod
    def preset_identity(preset):
        if not preset:
            return ""
        if preset.get("id"):
            return "id:" + preset.get("account", "") + ":" + preset["id"]
        return "name:" + preset["name"]

    @classmethod
    def _filter_values(cls, item):
        info = {**item.get("generation", {}), **item.get("manual", {})}
        sources = [info, *info.get("inherited", [])]
        return {
            "preset": {value for row in sources if (preset := row.get("preset"))
                       for value in (f"name:{preset['name']}", cls.preset_identity(preset))} or {""},
            "workflow": {row.get("workflow") for row in sources if row.get("workflow")} or {""},
            "config": {row.get("workflow_config") for row in sources if row.get("workflow_config")} or {""},
            "lora": {lora["name"] for row in sources for lora in row.get("loras", [])} or {""},
            "model": {info.get("model") or ""},
            "tag": set(info.get("tags", [])) or {""},
        }

    def _matches_filters(self, item, filters, lora_match):
        item = self.annotations.attach(item)
        values = self._filter_values(item)
        for key, selected in filters.items():
            if key == "annotated":
                if not item.get("manual"):
                    return False
                continue
            if key == "keyword":
                info = {**item.get("generation", {}), **item.get("manual", {})}
                terms = [item["name"], str(info.get("seed", "")), info.get("note", "")]
                terms.extend(value for group in values.values() for value in group)
                if not any(query.casefold() in term.casefold() for query in selected for term in terms):
                    return False
                continue
            if key == "lora" and lora_match == "all":
                if not selected.issubset(values[key]):
                    return False
            elif selected and not selected.intersection(values[key]):
                return False
        return True

    def _indexed_names(self, state, directory):
        relative = directory.relative_to(self._path(state))
        if (len(relative.parts) not in {2, 3} or relative.parts[0] not in REVIEW_RATINGS
                or not JOB_ID.fullmatch(directory.name)):
            return ()
        if state in PENDING_STATES:
            # ComfyUI can write to these task directories before the job is indexed.
            return None
        record = self._record(directory.name)
        if record:
            names = {name for name in record["files"] if name and self._image_directory(record, name) == relative.as_posix()}
            if names:
                return names
        previous = record.get("previous_layout", {}) if record else {}
        if previous.get("directory") == relative.as_posix():
            return set(previous["files"])
        return ()

    def _indexed_flat_file(self, state, path, records=None, listing=None):
        match = FLAT_IMAGE.fullmatch(path.name)
        if not match:
            return False
        if state in PENDING_STATES and path.stem.endswith("_"):
            # SaveImage output is indexed by the callback or by pending recovery.
            return True
        identity = match[1]
        if records is None:
            record = self._record(identity)
        else:
            if identity not in records:
                records[identity] = self._record(identity)
            record = records[identity]
        if not record:
            return False
        directory = self._listing_directory(state, record, path.name, listing)
        if record.get("layout") == "flat":
            return directory == path.parent and path.name in record["files"]
        return directory == path.parent / identity

    @staticmethod
    def _manual_item(state, relative, stat):
        rating = "NSFW" if relative.parts[0].casefold() == "nsfw" and len(relative.parts) > 1 else "SFW"
        return {
            "id": f"manual:{state}:{stat.st_mtime_ns:x}:{stat.st_size:x}:{relative.as_posix()}",
            "index": 1, "rating": rating, "name": relative.name, "file_modified": stat.st_mtime,
        }

    def _manual_generation(self, path, stat, listing=None):
        stamp = file_version(stat)
        if (cached := self.embedded_metadata.get(path)) and cached[0] == stamp:
            self.embedded_metadata.move_to_end(path)
            return cached[1]
        summary = (listing.read(path, stat, lambda: self._embedded_summary(path))
                   if listing is not None else self._embedded_summary(path))
        if summary is None:
            return {}
        self.embedded_metadata[path] = (stamp, summary)
        self.embedded_metadata.move_to_end(path)
        if len(self.embedded_metadata) > 2048:
            self.embedded_metadata.popitem(last=False)
        return summary

    @staticmethod
    def _embedded_summary(path):
        summary = {}
        try:
            with Image.open(path) as image:
                portable = read_image_metadata(image)
            if portable:
                generation = portable["generation"]
                summary["generation"] = {key: generation[key] for key in (
                    "workflow", "workflow_config", "preset", "seed", "loras", "inherited",
                ) if key in generation}
                if portable["created"] is not None:
                    summary["created"] = portable["created"]
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            return None  # Retry transient read errors on the next listing.
        return summary

    def save_character_sheet(self, data, rating):
        if rating not in REVIEW_RATINGS:
            raise WorkflowError("请选择 SFW 或 NSFW。")
        try:
            with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as image:
                if (max(image.size) > CHARACTER_SHEET_MAX_SIDE
                        or image.width * image.height > CHARACTER_SHEET_MAX_PIXELS):
                    raise WorkflowError("拼图最大边长为 16384 像素，且总像素不得超过 4000 万。")
                suffix = ".png" if image.format == "PNG" else ".jpg"
                image.load()
        except (OSError, Image.DecompressionBombError) as exc:
            raise WorkflowError("无法读取拼图，请重新导出 PNG 或 JPG。") from exc
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        relative = f"{rating}/character_sheet_{timestamp}_{uuid4().hex[:12]}{suffix}"
        with self.lock:
            path = self._path(f"{CHARACTER_SHEETS}/{relative}")
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, data)
            return self._manual_item(CHARACTER_SHEETS, Path(relative), path.stat())

    def _manual_files(self, state, rating=None, *, include_generation=False, listing=None):
        root = self._path(state)
        records = listing.records if listing is not None else {}
        for directory, subdirs, files in os.walk(root):
            parent = Path(directory)
            indexed = self._indexed_names(state, parent)
            if indexed is None:
                subdirs.clear()
                continue
            subdirs[:] = [
                name for name in subdirs if not (parent / name).is_symlink() and (parent / name).resolve() == parent / name
            ]
            for name in files:
                path = parent / name
                if (path.suffix.lower() not in IMAGE_TYPES or name in indexed or self._indexed_flat_file(state, path, records, listing)
                        or path.is_symlink() or path.resolve() != path):
                    continue
                relative = path.relative_to(root)
                if UNSAFE_MANUAL_PATH.search(relative.as_posix()):
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if not S_ISREG(stat.st_mode):
                    continue
                item = self._manual_item(state, relative, stat)
                if not rating or item["rating"] == rating:
                    if include_generation:
                        item.update(self._manual_generation(path, stat, listing))
                    yield item.get("created", stat.st_mtime), item, path

    def _manual_lookup(self, image_id):
        match = MANUAL_ID.fullmatch(image_id)
        if not match:
            raise WorkflowError("图片 ID 无效。")
        state, relative = match.groups()
        if UNSAFE_MANUAL_PATH.search(relative) or any(
            part in {"", ".", ".."} for part in relative.split("/")
        ):
            raise WorkflowError("图片路径无效。")
        path = self._path(f"{state}/{relative}")
        if path.suffix.lower() not in IMAGE_TYPES or not path.is_file():
            raise WorkflowError("图片已移走，请刷新列表。")
        indexed = self._indexed_names(state, path.parent)
        if indexed is None or path.name in indexed or self._indexed_flat_file(state, path):
            raise WorkflowError("图片属于生成任务，请刷新列表。")
        item = self._manual_item(state, path.relative_to(self._path(state)), path.stat())
        if item["id"] != image_id:
            raise WorkflowError("图片已更新，请刷新列表。")
        return state, path, item

    def pending(self, limit, *, filters=None, page=None, lora_match="any", sort=None):
        filters = filters or {}
        with self.lock:
            jobs = []
            for record in self._records("unevaluate"):
                indices = [index for index, _ in self._files(record, "unevaluate")]
                if not indices:
                    continue
                images = None
                if filters:
                    legacy = self._legacy_metadata(record)
                    images = [self._item(record, index, legacy) for index in indices]
                    images = [item for item in images if self._matches_filters(item, filters, lora_match)]
                    if not images:
                        continue
                jobs.append((record["created"], record["id"], record, indices, images))
            for created, item, _ in self._manual_files("unevaluate", include_generation=True):
                if not filters or self._matches_filters(item, filters, lora_match):
                    jobs.append((created, item["id"], None, (), [item]))
            jobs.sort(key=lambda row: (-row[0] if sort == "newest" else row[0], row[1]))
            start = (page - 1) * limit if page is not None else 0
            end = start + limit
            rows = []
            for _, identity, record, indices, images in jobs[start:end]:
                if record is None:
                    rows.append({"workflow": images[0].get("generation", {}).get("workflow", "手动添加"), "images": images})
                    continue
                if images is None:
                    legacy = self._legacy_metadata(record)
                    images = [self._item(record, index, legacy) for index in indices]
                rows.append({"id": identity[:8], "workflow": record["workflow"], "images": images})
            for job in rows:
                job["images"] = [self.annotations.attach(item) for item in job["images"]]
            result = {"jobs": rows, "limit": limit}
            if page is not None:
                result.update(total=len(jobs), page=page, page_size=limit, has_more=len(jobs) > end)
            return result

    def review_queue(self, controls, rating, page, *, family="", filters=None, lora_match="any", sort="oldest", size=24):
        with self.lock:
            entries = []
            for state, label in zip(PENDING_STATES, ("animes", "real"), strict=True):
                if family and family != label:
                    continue
                rows, _ = self._gallery_entries(state, rating, filters, lora_match, False, False)
                entries.extend((created, {**item, "family": label, "state": state}, record)
                               for created, item, record in rows)
            if not filters and not rating and family in ("", "control"):
                entries.extend((row["created"], {**row, "id": row["asset_id"], "family": "control"}, None)
                               for row in controls)
            self._sort_entries(entries, oldest=sort != "newest")
            start = (page - 1) * size
            images = []
            for _, item, record in entries[start:start + size]:
                if record and not filters:
                    item.update(self._item(record, item["index"], self._legacy_metadata(record)))
                images.append(self.annotations.attach(item))
            return {"images": images, "total": len(entries), "page": page, "page_size": size,
                    "has_more": len(entries) > start + size}

    def _gallery_entries(self, state, rating, filters, lora_match, include_sources, group_sources):
        with GalleryIndex(self.gallery_db) as listing:
            return self._scan_gallery(listing, state, rating, filters, lora_match, include_sources, group_sources)

    def _scan_gallery(self, listing, state, rating, filters, lora_match, include_sources, group_sources):
        hidden = self._hd_source_paths(state, listing=listing) if state in HD_STATES else set()
        root = self._path(state)
        expose_sources = include_sources and not group_sources
        entries = []
        for record in self._records(state, rating, listing=listing):
            legacy = self._legacy_metadata(record, listing) if filters else None
            for index, path in self._files(record, state, rating, listing=listing):
                if not expose_sources and path.relative_to(root).as_posix() in hidden:
                    continue
                item = self._item(record, index, legacy, include_generation=bool(filters))
                if not filters or self._matches_filters(item, filters, lora_match):
                    entries.append((record["created"], item, record))
        entries.extend(
            (created, item, None) for created, item, path in self._manual_files(state, rating, include_generation=True, listing=listing)
            if (expose_sources or path.relative_to(root).as_posix() not in hidden)
            and (not filters or self._matches_filters(item, filters, lora_match))
        )
        return entries, hidden

    def _order_path(self, state):
        if state not in REVIEW_STATES:
            raise WorkflowError("请选择有效的图集。")
        path = self.order_dir / (state.replace("/", "__") + ".json")
        if path.resolve() != path.absolute():
            raise WorkflowError("图集排序目录不能使用链接。")
        return path

    def _read_order(self, path, *, legacy=False):
        stat = path.stat()
        if not S_ISREG(stat.st_mode) or stat.st_size > GALLERY_ORDER_LIMIT:
            raise WorkflowError("图集排序文件无效或过大。")
        version = stat.st_ino, stat.st_mtime_ns, stat.st_size
        cached = self.order_cache.get(path.name)
        if cached and cached[:2] == (path, version):
            return cached[2]
        with path.open("rb") as handle:
            raw = handle.read(GALLERY_ORDER_LIMIT + 1)
        if len(raw) > GALLERY_ORDER_LIMIT:
            raise WorkflowError("图集排序数据过大。")
        data = json.loads(raw)
        if legacy:
            data = {"sort": "custom", "ids": data}
        if (not isinstance(data, dict) or data.get("sort") not in GALLERY_SORT_MODES
                or not isinstance(data.get("ids"), list)
                or any(not isinstance(identity, str) for identity in data["ids"])):
            raise WorkflowError("图集排序数据无效。")
        order = data["sort"], data["ids"], hashlib.sha256(raw).hexdigest()
        self.order_cache[path.name] = path, version, order
        return order

    def _gallery_order(self, state, path):
        try:
            return self._read_order(path)
        except FileNotFoundError:
            pass
        candidates = []
        for account in path.parent.iterdir() if path.parent.is_dir() else ():
            if not re.fullmatch(r"[0-9a-f]{64}", account.name):
                continue
            legacy = account / path.name
            try:
                if legacy.resolve() == legacy.absolute() and legacy.is_file():
                    candidates.append((legacy.stat().st_mtime_ns, account.name, legacy))
            except (OSError, RuntimeError):
                continue
        for _, _, legacy in sorted(candidates, reverse=True):
            try:
                return self._read_order(legacy, legacy=True)
            except (OSError, ValueError, RecursionError):
                continue
        return ("oldest" if state in PENDING_STATES else "newest"), (), ""

    def gallery_order(self, state):
        with self.lock:
            sort, _, revision = self._gallery_order(state, self._order_path(state))
            return {"sort": sort, "revision": revision}

    @staticmethod
    def _write_order(path, sort, ids):
        raw = profile_bytes({"sort": sort, "ids": ids})
        if len(raw) > GALLERY_ORDER_LIMIT:
            raise WorkflowError("图集排序数据过大。")
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, raw)

    def set_gallery_sort(self, state, sort):
        if sort not in GALLERY_SORT_MODES:
            raise WorkflowError("请选择有效的排序方式。")
        with self.lock:
            path = self._order_path(state)
            current, ids, _ = self._gallery_order(state, path)
            if sort != current:
                self._write_order(path, sort, ids)

    @staticmethod
    def _sort_entries(entries, *, oldest, order=()):
        ranks = {identity: index for index, identity in enumerate(order)}
        entries.sort(key=lambda row: (ranks.get(row[1]["id"], len(order)),
                                      row[0] if oldest else -row[0], row[1]["id"]))

    def reorder(self, state, identity, anchor, placement):
        if identity == anchor or placement not in ("before", "after"):
            raise WorkflowError("请选择两张不同的图片来调整顺序。")
        with self.lock:
            path = self._order_path(state)
            _, order, _ = self._gallery_order(state, path)
            entries, _ = self._gallery_entries(state, None, None, "any", False, False)
            self._sort_entries(entries, oldest=state in PENDING_STATES, order=order)
            ids = [item["id"] for _, item, _ in entries]
            if identity not in ids or anchor not in ids:
                raise WorkflowError("图片已移动或删除，请刷新图集后重试。")
            ids.remove(identity)
            ids.insert(ids.index(anchor) + (placement == "after"), identity)
            self._write_order(path, "custom", ids)

    def _flat_page(self, state, rating, start, size, oldest):
        """Fast path for ordinary flat archives. Leave legacy and recovery rules to the full scan."""
        root = self._path(state)
        candidates = {}
        versions = {}
        try:
            for parent, name in gallery_files(root, IMAGE_TYPES, JOB_ID):
                relative = parent.relative_to(root)
                key = (relative / name).as_posix()
                match = FLAT_IMAGE.fullmatch(name)
                if not match:
                    path = parent / name
                    stat = path.lstat()
                    if not S_ISREG(stat.st_mode) or getattr(stat, "st_reparse_tag", 0):
                        return None
                    if UNSAFE_MANUAL_PATH.search(key):
                        continue
                    item = self._manual_item(state, relative / name, stat)
                    if not rating or item["rating"] == rating:
                        candidates[key] = str(file_version(stat)), (None, item, (path, stat))
                    continue
                if (len(relative.parts) not in (1, 2) or relative.parts[0] not in REVIEW_RATINGS
                        or (state in PENDING_STATES and name.endswith("_.png"))):
                    return None
                if rating and relative.parts[0] != rating:
                    continue
                job = match[1]
                if not JOB_ID.fullmatch(job):
                    return None
                if job not in versions:
                    versions[job] = str(file_version((self.index / job[:2] / f"{job}.json").stat()))
                candidates[key] = versions[job], (job, name, relative.as_posix())
        except OSError:
            return None
        if len(candidates) < 48:
            return None

        with GalleryIndex(self.gallery_db) as listing:
            def describe(source):
                job, name, directory = source
                if job is None:
                    _, item, (path, stat) = source
                    item.update(self._manual_generation(path, stat, listing))
                    if path not in self.embedded_metadata:
                        return None
                    return item
                record = self._listing_record(job, listing)
                if (not record or record.get("layout") != "flat" or record.get("id") != job
                        or name not in record["files"] or self._image_directory(record, name) != directory):
                    return None
                return self._item(record, record["files"].index(name) + 1, include_generation=False)

            scope = json.dumps([str(root), rating or ""])
            items = listing.page(scope, candidates, describe, start, size, oldest)
            if items is None:
                return None
            rows = []
            for item in items:
                if item["id"].startswith("manual:"):
                    rows.append((item.get("created", item["file_modified"]), item, None))
                    continue
                job = item["id"].split(":")[0]
                if job not in versions:
                    return None
                record = self._listing_record(job, listing)
                index = item["index"]
                if (not record or type(index) is not int or not 1 <= index <= len(record["files"])
                        or record["files"][index - 1] != item["name"] or item["id"] != f"{job}:{index}"):
                    return None
                rows.append((item["created"], item, record))
            return rows, len(candidates)

    def gallery(self, rating, page, size=24, *, state="favourite", filters=None, lora_match="any",
                include_sources=False, group_sources=False, sort=None):
        with self.lock:
            start = (page - 1) * size
            window = None
            if not filters and sort != "custom" and state not in HD_STATES:
                window = self._flat_page(state, rating, start, size, sort == "oldest")
            if window is None:
                entries, hidden = self._gallery_entries(state, rating, filters, lora_match, include_sources, group_sources)
                order = self._gallery_order(state, self._order_path(state))[1] if sort == "custom" else ()
                self._sort_entries(entries, oldest=sort == "oldest" or (sort == "custom" and state in PENDING_STATES), order=order)
                window = entries[start:start + size], len(entries)
            else:
                hidden = set()
            page_entries, total = window
            page_metadata = {}
            rows = []
            for _, item, record in page_entries:
                if record and not filters:
                    job_id = record["id"]
                    if job_id not in page_metadata:
                        page_metadata[job_id] = self._legacy_metadata(record)
                    item = self._item(record, item["index"], page_metadata[job_id])
                rows.append(self.annotations.attach(item))
            if include_sources or group_sources:
                for item in rows:
                    if item["id"].startswith("manual:"):
                        _, path, _ = self._manual_lookup(item["id"])
                        relative = path.relative_to(self._path(state)).as_posix()
                    else:
                        record, index = self._lookup(item["id"])
                        name = record["files"][index - 1]
                        relative = f"{self._image_directory(record, name)}/{name}"
                        path = self._path(f"{state}/{relative}")
                    try:
                        with Image.open(path) as image:
                            item["width"], item["height"] = image.size
                    except (OSError, ValueError, Image.DecompressionBombError):
                        pass
                    if relative in hidden:
                        item["refinement_source"] = True
                    if group_sources and state in HD_STATES and not item["id"].startswith("manual:"):
                        relation = self._refinement(record, index)
                        if relation:
                            source_relative = self._refinement_relative(record, relation)
                            source_path = self._path(f"{state}/{source_relative}")
                            source = relation.get("source")
                            if source_path.is_file() and (not source or self._matches_reference(source_path, source["digest"])):
                                if source and not source["id"].startswith("manual:"):
                                    low_id = source["id"]
                                else:
                                    low_id = self._manual_item(state, source_path.relative_to(self._path(state)), source_path.stat())["id"]
                                try:
                                    with Image.open(source_path) as image:
                                        width, height = image.size
                                    item["variants"] = [
                                        {"id": item["id"], "name": "高清结果", "width": item.get("width"), "height": item.get("height"),
                                         "rating": item["rating"]},
                                        {"id": low_id, "name": "修复前原图", "width": width, "height": height,
                                         "rating": source_relative.split("/", 1)[0].upper()},
                                    ]
                                except (OSError, ValueError, Image.DecompressionBombError):
                                    pass
            result = {
                "images": rows, "has_more": total > start + size,
                "total": total, "page": page, "page_size": size,
            }
            if sort == "custom":
                end = start + size
                result["order_neighbors"] = {
                    "previous": entries[start - 1][1]["id"] if 0 < start < len(entries) else None,
                    "next": entries[end][1]["id"] if end < len(entries) else None,
                }
            return result

    def filter_options(self, state, rating, *, include_sources=False):
        with self.lock, GalleryIndex(self.gallery_db) as listing:
            hidden = self._hd_source_paths(state, listing=listing) if state in HD_STATES else set()
            root = self._path(state)
            facets = {key: {} for key in IMAGE_FILTERS}

            def collect(item):
                for key, values in self._filter_values(self.annotations.attach(item)).items():
                    for value in values - {""}:
                        if key != "preset":
                            facets[key][value] = value
                        elif value.startswith("name:"):
                            facets[key][value] = value[5:]

            for record in self._records(state, rating, listing=listing):
                legacy = self._legacy_metadata(record, listing)
                for index, path in self._files(record, state, rating, listing=listing):
                    if include_sources or path.relative_to(root).as_posix() not in hidden:
                        collect(self._item(record, index, legacy))
            for _, item, path in self._manual_files(state, rating, include_generation=True, listing=listing):
                if include_sources or path.relative_to(root).as_posix() not in hidden:
                    collect(item)
            return facets

    def _lookup(self, image_id):
        match = re.fullmatch(r"([0-9a-f]{32}):([1-9][0-9]{0,5})", image_id or "")
        if not match:
            raise WorkflowError("图片 ID 无效。")
        record, index = self._record(match[1]), int(match[2])
        if not record or index > len(record["files"]) or not record["files"][index - 1]:
            raise WorkflowError("未找到此图片。")
        return record, index

    def _move(self, record, index, state, *, source_state="unevaluate", from_pass=False):
        name = record["files"][index - 1]
        digest = record["digests"][name]
        relative = f"{self._image_directory(record, name)}/{name}"
        target = self._path(f"{state}/{relative}")
        if target.is_file():
            if not _matches_digest(target, digest):
                raise WorkflowError("目标目录已有同名图片，未覆盖。")
            return False
        source = self._path(f"{source_state}/{relative}")
        if not source.is_file() and from_pass:
            family, separator, _ = source_state.rpartition("/")
            source = self._path(f"{family}{separator}pass/{relative}")
        if not source.is_file():
            raise WorkflowError("这张图片已评价或已移走。")
        if not _matches_digest(source, digest):
            raise WorkflowError("原图内容已变更，未移动。")
        if state.rsplit("/", 1)[-1] in {"favourite", "hd"}:
            self._thumbnail(record, index, source)
        target.parent.mkdir(parents=True, exist_ok=True)
        _place_file(source, target, digest)
        try:
            source.unlink()
        except OSError:
            target.unlink()
            raise
        if record.get("layout") != "flat":
            try:
                source.parent.rmdir()
            except OSError:
                pass
        return True

    def _move_refinement_hd(self, record, index, source_state, state):
        relation = record.get("generation", {}).get("refinement", {})
        origin = relation.get("source")
        if not origin:
            snapshot = self._refinement_file(record, relation)
            digest = _file_digest(snapshot)
            target = self._path(f"{state}/{self._refinement_relative(record, relation)}")
            created = not target.exists()
            if not created and not _matches_digest(target, digest):
                raise WorkflowError("高清图集已有不同的同名原图，未覆盖或移动。")
            if created:
                target.parent.mkdir(parents=True, exist_ok=True)
                _place_file(snapshot, target, digest)
            try:
                return self._move(record, index, state, source_state=source_state)
            except (OSError, ValueError):
                if created:
                    target.unlink(missing_ok=True)
                raise
        name = record["files"][index - 1]
        relative = f"{self._image_directory(record, name)}/{name}"
        plans = [(self._path(f"{source_state}/{relative}"), self._path(f"{state}/{relative}"), record["digests"][name])]
        origin_relative = self._refinement_relative(record, relation)
        candidates = [self._path(f"{section}/{origin_relative}") for section in REVIEW_STATES]
        existing = [path for path in candidates if path.is_file()]
        matches = [path for path in existing if self._matches_reference(path, origin["digest"])]
        if existing and not matches:
            raise WorkflowError("细化原图已变更，未移动任何图片。")
        if len(matches) > 1:
            raise WorkflowError("细化原图存在多份，无法安全确定移动来源。")
        original_hd = self._path(f"{state}/{origin_relative}")
        if matches and matches[0] != original_hd:
            plans.append((matches[0], original_hd, _file_digest(matches[0])))
        created, removed = [], []
        for source, target, digest in plans:
            if target.exists() and not _matches_digest(target, digest):
                raise WorkflowError("高清图集已有不同的同名图片，未覆盖或移动。")
            if not _matches_digest(source, digest) and not _matches_digest(target, digest):
                raise WorkflowError("图片已变更或移走，请刷新后重试。")
        try:
            for source, target, digest in plans:
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    _place_file(source, target, digest)
                    created.append(target)
            if any(not _matches_digest(target, digest) for _, target, digest in plans):
                raise WorkflowError("高清图片校验失败，未移除来源图片。")
            for source, target, digest in plans:
                if source != target and source.is_file():
                    source.unlink()
                    removed.append((source, target, digest))
        except (OSError, ValueError):
            for source, target, digest in removed:
                _place_file(target, source, digest)
            for path in created:
                path.unlink(missing_ok=True)
            raise
        return bool(created or removed)

    def rate(self, image_id, state, *, source="unevaluate"):
        if state not in GALLERY_STATES or source not in REVIEW_STATES or source == state:
            raise WorkflowError("图片的来源或目标分类无效。")
        with self.lock:
            if image_id.startswith("manual:"):
                self._rate_manual(image_id, state, source)
            else:
                record, index = self._lookup(image_id)
                if state in HD_STATES and self._refinement(record, index):
                    self._move_refinement_hd(record, index, source, state)
                else:
                    self._move(record, index, state, source_state=source)

    def reclassify(self, image_id, state, rating):
        if state not in REVIEW_STATES or rating not in REVIEW_RATINGS:
            raise WorkflowError("请选择有效的图片图集与分级。")
        with self.lock:
            record = updated = None
            if image_id.startswith("manual:"):
                current, source, _ = self._manual_lookup(image_id)
                if current != state:
                    raise WorkflowError("图片已移走，请刷新列表。")
                relative = source.relative_to(self._path(state)).as_posix()
                digest = _file_digest(source)
            else:
                record, index = self._lookup(image_id)
                name = record["files"][index - 1]
                relative = f"{self._image_directory(record, name)}/{name}"
                source = self._path(f"{state}/{relative}")
                digest = record["digests"][name]
            destination = (self._with_rating(relative, rating) if relative.split("/", 1)[0].upper() in REVIEW_RATINGS
                           else f"{rating}/{relative}")
            if not _matches_digest(source, digest):
                raise WorkflowError("原图已变更或移走，请刷新列表。")
            if relative == destination:
                return
            target = self._path(f"{state}/{destination}")
            if target.exists() and not _matches_digest(target, digest):
                raise WorkflowError("目标分级已有不同的同名图片，未覆盖。")
            if record:
                updated = deepcopy(record)
                directories = updated.setdefault("directories", {})
                directory = destination.rsplit("/", 1)[0]
                if directory == record["directory"]:
                    directories.pop(name, None)
                else:
                    directories[name] = directory
                if not directories:
                    del updated["directories"]
            placed = not target.exists()
            if placed:
                target.parent.mkdir(parents=True, exist_ok=True)
                _place_file(source, target, digest)
            indexed = False
            try:
                if updated:
                    self._write_record(record["id"], updated)
                    indexed = True
                else:
                    moved_id = self._manual_item(state, Path(destination), target.stat())["id"]
                    self.annotations.move(image_id, moved_id)
                    indexed = True
                source.unlink()
            except (OSError, ValueError):
                if indexed and not updated:
                    self.annotations.move(moved_id, image_id)
                elif indexed:
                    self._write_record(record["id"], record)
                if placed:
                    target.unlink(missing_ok=True)
                raise

    def delete(self, image_id, state, *, owner=None):
        if state not in REVIEW_STATES:
            raise WorkflowError("请选择有效的图片图集。")
        with self.lock:
            if image_id.startswith("manual:"):
                current, path, _ = self._manual_lookup(image_id)
                if current != state:
                    raise WorkflowError("图片来源已变更，请刷新列表。")
                thumbnail = self._manual_thumbnail(image_id)
            else:
                record, index = self._lookup(image_id)
                name = record["files"][index - 1]
                path = self._path(f"{state}/{self._image_directory(record, name)}/{name}")
                if not _matches_digest(path, record["digests"][name]):
                    raise WorkflowError("原图已变更或移走，请刷新列表。")
                thumbnail = self._thumbnail_path(record, index)
            thumbnail.unlink(missing_ok=True)
            thumbnail.with_suffix(".alpha.webp").unlink(missing_ok=True)
            if owner is None:
                path.unlink()
                self.annotations.move(image_id)
            else:
                digest = _file_digest(path) if image_id.startswith("manual:") else record["digests"][name]
                self.records.recycle(self, owner, path, state, digest, _place_file, image_id=image_id)

    def trash_action(self, owner, identity, restore):
        with self.lock:
            item, _ = self.records.get("trash", owner, identity)
            source = self._path(f".astrbot-trash/{identity}")
            if restore:
                relative = item["relative"]
                if (item["state"] not in REVIEW_STATES or UNSAFE_MANUAL_PATH.search(relative)
                        or any(part in ("", ".", "..") for part in relative.split("/"))
                        or Path(relative).suffix.lower() not in IMAGE_TYPES):
                    raise WorkflowError("回收站路径无效")
                target = self._path(f"{item['state']}/{relative}")
                if target.exists():
                    raise WorkflowError("原位置已有同名文件，未覆盖。请先移开该文件。")
                if not _matches_digest(source, item["digest"]):
                    raise WorkflowError("回收站文件已变化或缺失")
                target.parent.mkdir(parents=True, exist_ok=True)
                _place_file(source, target, item["digest"])
            if not restore and item.get("image_id"):
                self.annotations.move(item["image_id"])
            source.unlink(missing_ok=True)
            self.records.forget("trash", owner, identity)

    def _rate_manual(self, image_id, state, source_state):
        current, source, item = self._manual_lookup(image_id)
        if current != source_state:
            raise WorkflowError("图片来源已变更，请刷新列表。")
        relative = source.relative_to(self._path(current))
        folders = relative.parts[1:-1] if relative.parts[0].upper() in REVIEW_RATINGS and len(relative.parts) > 1 else relative.parts[:-1]
        directory = self._path(Path(state, item["rating"], *folders))
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / source.name
        index = 2
        while target.exists() or target.is_symlink():
            target = directory / f"{source.stem[:160]}_{index}{source.suffix}"
            index += 1
        digest = _file_digest(source)
        self._manual_lookup(image_id)
        _place_file(source, target, digest)
        try:
            item = self._manual_item(state, target.relative_to(self._path(state)), target.stat())
            self.annotations.move(image_id, item["id"])
            try:
                source.unlink()
            except OSError:
                self.annotations.move(item["id"], image_id)
                raise
        except (OSError, ValueError):
            target.unlink()
            raise
        if state.rsplit("/", 1)[-1] in {"favourite", "hd"}:
            self._make_thumbnail(self._manual_thumbnail(item["id"]), target)

    def favorite_qq(self, short_id, index, owner, is_admin, allow_nsfw):
        if not re.fullmatch("[0-9a-f]{8}", short_id):
            raise WorkflowError("任务 ID 无效，请使用 8 位短 ID。")
        with self.lock:
            matches = list((self.index / short_id[:2]).glob(f"{short_id}*.json"))
            if not matches:
                return None
            if len(matches) != 1:
                raise WorkflowError("任务 ID 重复，无法确认对应图片。")
            record, _ = self._lookup(f"{matches[0].stem}:{index}")
            if record["owner"] != owner and not is_admin:
                raise WorkflowError("只能移动自己在本会话生成的媒体，管理员可以移动其他人的媒体。")
            if self._item(record, index, include_generation=False)["rating"] == "NSFW" and not allow_nsfw:
                raise WorkflowError("此图片只能在管理员私聊中收藏。")
            name = record["files"][index - 1]
            relative = f"{self._image_directory(record, name)}/{name}"
            real = any(self._path(f"real/{state}/{relative}").is_file() for state in ("unevaluate", "pass", "favourite"))
            family = "real/" if real else ""
            pending_state = f"{family}unevaluate"
            added = self._move(record, index, f"{family}favourite", source_state=pending_state, from_pass=True)
            count = 0
            selected = record["created"], record["id"]
            for pending in list(self._records(pending_state)):
                order = pending["created"], pending["id"]
                if pending["owner"] != record["owner"] or order > selected:
                    continue
                for earlier, _ in self._files(pending, pending_state, None if allow_nsfw else "SFW"):
                    if order < selected or earlier < index:
                        count += self._move(pending, earlier, f"{family}pass", source_state=pending_state)
            reply = "已将原图移到收藏文件夹。" if added else "这份原图已在收藏文件夹。"
            return f"{reply}已跳过前面 {count} 张未评价图片。" if count else reply

    def save_quoted(self, data):
        digest = hashlib.sha256(data).hexdigest()
        job_id = digest[:32]
        with self.lock:
            name = f"qq_quote__{job_id}_0001{image_suffix(data)}"
            record = self._record(job_id) or {
                "id": job_id, "owner": "", "workflow": "QQ 引用图", "created": time.time(), "layout": "flat",
                "directory": "SFW", "files": [name], "digests": {name: digest},
            }
            name = record["files"][0]
            target = self._path(f"favourite/{self._image_directory(record, name)}/{name}")
            if _matches_digest(target, digest):
                return "这张引用图已在收藏文件夹。"
            if target.exists():
                raise WorkflowError("收藏文件夹内已有同名文件，未覆盖。")
            target.parent.mkdir(parents=True, exist_ok=True)
            self._write_record(job_id, record)
            atomic_write(target, data)
            self._thumbnail(record, 1, target)
        return "已将引用图保存到收藏文件夹。"

    def _thumbnail_path(self, record, index):
        return self._path(f".astrbot-thumbnails/{self._job_directory(record)}/{index:04}.webp")

    def _manual_thumbnail(self, image_id):
        key = hashlib.sha256(image_id.encode("utf-8")).hexdigest()
        return self._path(f".astrbot-thumbnails/manual/{key}.webp")

    def _thumbnail(self, record, index, source):
        return self._make_thumbnail(self._thumbnail_path(record, index), source)[0]

    @staticmethod
    def _make_thumbnail(path, source):
        try:
            if source.suffix.lower() != ".png" and path.is_file():
                return path, False
            if source.resolve() != source or not source.is_file():
                return None, False
            with Image.open(source, formats=("PNG", "JPEG", "WEBP", "GIF")) as image:
                keyed_png = image.format == "PNG" and "transparency" in image.info
                if keyed_png:
                    # Older WebP previews can discard the PNG color key during resizing.
                    path = path.with_suffix(".alpha.webp")
                    if path.resolve() != path:
                        return None, False
                if path.is_file():
                    return path, False
                preview = image.convert("RGBA") if keyed_png else image
                preview.thumbnail((384, 384), Image.Resampling.LANCZOS)
                preview = ImageOps.exif_transpose(preview)
                with io.BytesIO() as data:
                    preview.save(data, "WEBP", quality=78)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write(path, data.getvalue())
                return path, True
        except (OSError, ValueError, Image.DecompressionBombError):
            return None, False

    def warm_thumbnail(self, job_id, state, index):
        with self.lock:
            record = self._record(job_id)
            if not record or not (1 <= index <= len(record["files"])):
                return
            name = record["files"][index - 1]
            if name:
                source = self._path(f"{state}/{self._image_directory(record, name)}/{name}")
                if source.is_file():
                    self._thumbnail(record, index, source)

    def generate_gallery_thumbnails(self, state="favourite"):
        with self.lock:
            files = [
                (self._thumbnail_path(record, index), source)
                for record in self._records(state) for index, source in self._files(record, state)
            ]
            files.extend((self._manual_thumbnail(item["id"]), source)
                         for _, item, source in self._manual_files(state))
        counts = {"created": 0, "existing": 0, "failed": 0}
        for thumbnail, source in files:
            with self.lock:
                path, created = self._make_thumbnail(thumbnail, source)
            if path is None:
                counts["failed"] += 1
            else:
                counts["created" if created else "existing"] += 1
        return counts

    def _rewrite_record_path(self, digest):
        root = self.rewrite_dir.absolute()
        return ImageFavorites._contained_file(root, f"{digest[:2]}/{digest}.json")

    def _previous_digests(self, digest):
        entry = self._read_trace(self._rewrite_record_path(digest), 256 * 1024)
        versions = entry.get("previous") if entry else None
        if not isinstance(versions, list):
            return set()
        return {value for value in versions if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)}

    def _matches_reference(self, path, digest):
        if path.resolve() != path or not path.is_file():
            return False
        actual = _file_digest(path)
        return actual == digest or digest in self._previous_digests(actual)

    def _old_image_snapshot(self, record, index, path, graph, embedded, workspace, roots, *, include_summary):
        if record:
            item = self._item(record, index, self._legacy_metadata(record))
            known, saved = item["generation"], record.get("generation", {})
            try:
                trace, output, _ = self._record_execution(record, index)
            except WorkflowError:
                trace = self._read_trace(self.metadata_dir / f"{record['id']}.json")
                if not trace or trace.get("id") != record["id"] or trace.get("workflow") != record["workflow"]:
                    trace = None
                output = None
            if trace and isinstance(trace.get("prompt"), dict):
                graph, embedded = trace["prompt"], trace
                slots = saved.get("output_nodes")
                if isinstance(slots, list) and index <= len(slots) and isinstance(slots[index - 1], str):
                    if slots[index - 1] in graph:
                        output = slots[index - 1]
            if output is None:
                output = self._replay_legacy_output({**embedded, "prompt": graph}, record, index, path.name)
            saved_features = saved.get("task_features")
            features = saved_features[index - 1] if isinstance(saved_features, list) and index <= len(saved_features) else None
        else:
            known, saved, features = embedded, {}, None
            output = self._replay_legacy_output({**embedded, "prompt": graph}, {}, 1, path.name)
            if not output or not known.get("workflow"):
                return None
            workspace = None
        workflow = known.get("workflow")
        if not isinstance(workflow, str) or not 0 < len(workflow) <= 96:
            return None
        seed = known.get("seed")
        if seed is None:
            seed = embedded.get("seed")
        seed = str(seed) if type(seed) in (str, int) and re.fullmatch(r"[0-9]{1,20}", str(seed)) else None
        config = known.get("workflow_config") or embedded.get("workflow_config")
        preset = known.get("preset") or embedded.get("preset")
        loras = known.get("loras")
        if loras is None:
            if output and isinstance(embedded.get("image_loras"), dict):
                loras = embedded["image_loras"].get(output)
            if loras is None and output:
                loras = image_loras(graph, [output])[output]
        if features is None and output:
            features = _shared_task_features(embedded, workflow, graph, [output])
        prompts = saved.get("prompts")
        if not include_summary and not (output or seed is not None or config or preset or loras or prompts):
            return None
        snapshot = image_metadata(
            graph, output, workflow=workflow, seed=seed, loras=loras or (), prompt_fields=embedded.get("prompt_fields"),
            preset=preset if isinstance(preset, dict) else None, config=config, features=features or (),
            reference_info=self._inheritance_origin(record) if record else None,
            created=record["created"] if record else embedded.get("started_at_unix"), workspace=workspace, roots=roots,
        )
        if not snapshot["prompts"]:
            snapshot["prompts"] = prompts if isinstance(prompts, dict) and prompts else legacy_generation_prompts(graph, output)
        return snapshot

    def _backfill_image(self, path, state, record, index, workspace, limit, roots):
        if path.resolve() != path or not path.is_file():
            return "failed"
        before = path.stat()
        if path.suffix.lower() == ".gif" or before.st_size > limit:
            return "unavailable"
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
        digest = hashlib.sha256(data).hexdigest()
        if len(data) > limit or record and (
            (expected := record["digests"][path.name]) != digest and expected not in self._previous_digests(digest)
        ):
            return "failed"
        stages = self._read_inheritance(record, index) if record and self._inheritance_summary(record, index) else None
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in {"PNG", "JPEG", "WEBP"}:
                return "unavailable"
            portable = read_image_metadata(image)
            if portable:
                if not stages or portable["inherited_stages"]:
                    if record and expected != digest:
                        record["digests"][path.name] = digest
                        self._write_record(record["id"], record)
                    return "existing"
                snapshot = {"version": 1, "generation": portable["generation"], "prompts": portable["prompts"],
                            "created": portable["created"]}
                for key in ("models", "loras", "samplers"):
                    snapshot["generation"].setdefault(key, [])
            else:
                graph, embedded = _native_image_metadata(image)
                snapshot = self._old_image_snapshot(
                    record, index, path, graph, embedded, workspace, roots, include_summary=bool(stages),
                )
                if snapshot is None:
                    return "unavailable"
        if record:
            snapshot.update(job_id=record["id"], index=index)
        if stages:
            snapshot["inherited_stages"] = portable_inheritance(stages, workspace)
        updated = embed_image_metadata(data, snapshot, preserve_infotext=True)
        if len(updated) > limit:
            return "unavailable"
        if updated == data:
            return "existing"
        after = path.stat()
        if (after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (
            before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns,
        ):
            return "failed"
        self._write_image_metadata(path, state, record, before, data, updated, digest)
        return "written"

    def _write_image_metadata(self, path, state, record, before, original, updated, digest):
        new_digest = hashlib.sha256(updated).hexdigest()
        rewrite = self._rewrite_record_path(new_digest)
        # Only local metadata rewrites can establish equivalence for saved reference links.
        previous = self._previous_digests(new_digest) | self._previous_digests(digest) | {digest}
        previous.discard(new_digest)
        rewrite.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(rewrite, profile_bytes({"previous": sorted(previous)}))
        order = None
        if not record:
            order_path = self._order_path(state)
            sort, ids, _ = self._gallery_order(state, order_path)
            relative = path.relative_to(self._path(state))
            old_id = self._manual_item(state, relative, before)["id"]
            if old_id in ids:
                order = order_path, sort, ids, old_id, relative
        atomic_write(path, updated)
        try:
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            if record:
                record["digests"][path.name] = new_digest
                self._write_record(record["id"], record)
            elif order:
                order_path, sort, ids, old_id, relative = order
                new_id = self._manual_item(state, relative, path.stat())["id"]
                self._write_order(order_path, sort, [new_id if identity == old_id else identity for identity in ids])
        except (OSError, ValueError):
            atomic_write(path, original)
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            if record:
                record["digests"][path.name] = digest
            raise

    def backfill_gallery_metadata(self, workspace, limit, progress, stop):
        files = []
        for state in REVIEW_STATES:
            if stop.is_set():
                return
            with self.lock:
                files.extend((state, path, record["id"], index) for record in self._records(state)
                             for index, path in self._files(record, state))
                files.extend((state, path, None, item["id"]) for _, item, path in self._manual_files(state))
        progress["total"] = len(files)
        roots = {}
        for state, path, job, index in files:
            if stop.is_set():
                return
            try:
                with self.lock:
                    record = self._record(job) if job else None
                    if job:
                        name = record["files"][index - 1] if record else None
                        if not name or path != self._path(f"{state}/{self._image_directory(record, name)}/{name}"):
                            raise WorkflowError("图片已移走。")
                    else:
                        _, path, _ = self._manual_lookup(index)
                    outcome = self._backfill_image(path, state, record, index, workspace, limit, roots)
            except IMAGE_METADATA_ERRORS:
                outcome = "failed"
            progress[outcome] += 1

    def write_gallery_zip(self, state, archive):
        if state not in REVIEW_STATES:
            raise WorkflowError("请选择有效的图片图集。")
        with self.lock:
            hidden = self._hd_source_paths(state) if state in HD_STATES else set()
            paths = {
                path
                for record in self._records(state) for _, path in self._files(record, state)
            }
            paths.update(path for _, _, path in self._manual_files(state))
            paths = {path for path in paths if path.relative_to(self._path(state)).as_posix() not in hidden}
            inputs = []
            if state in HD_STATES:
                for record in self._records(state):
                    relation = record.get("generation", {}).get("refinement")
                    if relation and any(self._refinement(record, index) for index, _ in self._files(record, state)):
                        inputs.append((self._refinement_file(record, relation),
                                       f"{self._job_directory(record)}/input/original{relation['suffix']}"))
        root = self._path(state)
        for path in sorted(paths):
            relative = path.relative_to(root).as_posix()
            with self.lock:
                source = self._path(f"{state}/{relative}")
                if source.suffix.lower() not in IMAGE_TYPES or UNSAFE_MANUAL_PATH.search(relative) or not source.is_file():
                    raise WorkflowError("图集文件已变动或不可读取，请刷新后重新导出。")
                archive.write(source, relative)
        for path, relative in inputs:
            with self.lock:
                archive.write(path, relative)

    def read(self, image_id, original, limit, *, state=None):
        with self.lock:
            digest = None
            if image_id and image_id.startswith("manual:"):
                current, path, _ = self._manual_lookup(image_id)
                if state is not None and state != current:
                    raise WorkflowError("图片已不在所选图集，请刷新列表。")
                if not original:
                    path, _ = self._make_thumbnail(self._manual_thumbnail(image_id), path)
            else:
                record, index = self._lookup(image_id)
                name = record["files"][index - 1]
                for current in (state,) if state else REVIEW_STATES:
                    path = self._path(f"{current}/{self._image_directory(record, name)}/{name}")
                    if path.is_file():
                        break
                else:
                    raise WorkflowError("图片已移走，请刷新列表。")
                if original:
                    digest = record["digests"][name]
                else:
                    path = self._thumbnail(record, index, path)
            if path is None:
                raise WorkflowError("无法生成这张图片的缩略图。")
            with path.open("rb") as handle:
                data = handle.read(limit + 1)
            if len(data) > limit:
                raise WorkflowError("图片超过插件设置的单张大小上限。")
            if digest is not None and hashlib.sha256(data).hexdigest() != digest:
                raise WorkflowError("原图内容已变更。")
            return IMAGE_TYPES[path.suffix.lower()], data


def _native_image_metadata(image):
    def read(key):
        try:
            value = json.loads(image.info.get(key, "{}"))
        except (TypeError, ValueError, RecursionError):
            return {}
        return value if isinstance(value, dict) else {}

    return read("prompt"), read("astrbot")


def _shared_task_features(metadata, workflow, graph, outputs):
    if not outputs:
        return None
    snapshots = metadata.get("image_task_features")
    if not isinstance(snapshots, dict):
        sources = {row["branch"]: row for row in _controlnet_links(metadata.get("controlnets"))}
        snapshots = image_task_features(workflow, graph, outputs, control_sources=sources)
    rows = [snapshots.get(output) for output in outputs]
    if isinstance(rows[0], list) and all(row == rows[0] for row in rows):
        return rows[0]
    return None


def _controlnet_links(slot):
    if not isinstance(slot, list):
        return []
    links = []
    for link in slot:
        if not isinstance(link, dict):
            continue
        if all(isinstance(link.get(key), str) and pattern.fullmatch(link[key]) for key, pattern in (
            ("asset_id", ASSET_ID), ("branch", CONTROL_TOKEN), ("type", CONTROL_TOKEN),
        )):
            links.append({
                "asset_id": link["asset_id"], "branch": link["branch"], "type": link["type"],
                "new": link.get("new") is True,
            })
    return links


def _place_file(source, destination, digest):
    try:
        destination.hardlink_to(source)
        return
    except OSError as exc:
        if exc.errno not in {errno.EXDEV, errno.EPERM, errno.ENOTSUP, errno.EACCES}:
            raise
    # Stage the copy on the destination drive before publishing the finished file.
    with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        shutil.copy2(source, temporary)
        if not _matches_digest(temporary, digest):
            raise WorkflowError("复制后的原图校验失败，请重试。")
        if os.name == "nt":
            temporary.rename(destination)  # Windows refuses to replace an existing file.
        else:
            destination.hardlink_to(temporary)
    finally:
        temporary.unlink(missing_ok=True)


def _output_relative_path(ref):
    if ref.get("type", "output") != "output":
        return None
    filename = ref["filename"]
    folder = ref.get("subfolder", "")
    if not isinstance(folder, str) or PureWindowsPath(filename).name != filename:
        return None
    path = PureWindowsPath(folder) / filename
    if path.anchor or not path.parts or any(
        part == ".." or PureWindowsPath(part).is_reserved() or re.search(r'[<>:"|?*\x00-\x1f]', part)
        for part in path.parts
    ):
        return None
    return path.as_posix()


def _matches_digest(path, digest):
    return path.resolve() == path and path.is_file() and _file_digest(path) == digest
