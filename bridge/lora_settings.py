"""LoRA catalogs, numbering, trigger words, and next-job selections."""

import asyncio
import hashlib
import json
import re
from copy import copy
from pathlib import Path
from threading import Lock
from weakref import WeakValueDictionary

from astrbot.api.web import error_response, json_response, request

from .file_index import FileIndex
from .image_archive import MANUAL_ID
from .trained_loras import DEFAULT_TRAINING_OUTPUT, TrainingOutputs
from .workflows.workflow import WorkflowError
from .workflows.workflow_store import atomic_write

# The tags are taken from the training metadata of these Anima weights.
ANIMA_LORAS = {
    "alya": (
        "艾莉莎（Alya）", "alisa_mikhailovna_kujou", "alisa mikhailovna kujou (roshidere)"
    ),
    "masha": (
        "玛利亚（Masha）", "maria_mikhailovna_kujou", "maria mikhailovna kujou (roshidere)"
    ),
    "yuki": ("周防有希（Yuki）", "yuki_suou", "yuki suou (roshidere)"),
}
LORA_ALIASES = {
    f"{stem}-roshidere_s1-ana-anime-soralz": (key, title, tag)
    for key, (title, stem, tag) in ANIMA_LORAS.items()
}
LORA_CATEGORIES = {"C": "人物", "S": "风格", "O": "其他"}
LORA_CATEGORY_FOLDERS = {
    "c": "C", "character": "C", "characters": "C", "人物": "C", "角色": "C",
    "s": "S", "style": "S", "styles": "S", "风格": "S",
    "o": "O", "other": "O", "others": "O", "其他": "O",
}
LORA_TAG_LIMIT = 1000
LORA_TAG_PRESET_LIMIT = 20
LORA_SETTINGS_LIMIT = 2 * 1024 * 1024


def task_lora_versions(entry):
    return [version for version in entry.get("versions", ()) if not version.get("trashed")]


def task_lora_filename(entry):
    if not entry.get("versions"):
        return entry["filename"]
    versions = task_lora_versions(entry)
    if versions:
        return next((row["id"] for row in versions if row["id"] == entry["recommended_version"]), versions[0]["id"])
    return ""


class LoraSettings:
    def __init__(self, service, family, title):
        self.service = service
        self.family = family
        self.title = title
        self.workspace = Path(service.config.get("anima_workspace", r"G:\ComfyUI"))
        self.training = TrainingOutputs(service.config.get("ai_toolkit_output_directory", DEFAULT_TRAINING_OUTPUT))
        filename = "lora_order.json" if family == "anima" else f"lora_order_{family}.json"
        self.lora_order_path = service.data_dir / filename
        self.lora_lock = Lock()
        self.lora_index = service.data_dir / "lora_index.sqlite3"
        self.lora_hashes = {}
        self.lora_headers = {}
        self.lora_versions = {}
        self.pending_loras = {}
        self.submission_locks = WeakValueDictionary()

    def directory_names(self):
        root = (self.workspace / "models/loras").resolve()
        names = {path.name for path in root.iterdir() if path.is_dir() and path.resolve() == path} if root.is_dir() else set()
        if self.training.root and self.training.root.is_dir():
            names.update(name for name in ("krea2", "MOSS") if name.casefold() not in {value.casefold() for value in names})
        return sorted(names, key=str.casefold)

    def validate_sweep_directory(self, family, previous):
        if not isinstance(family, str) or (family != previous and family not in self.directory_names()):
            raise WorkflowError("所选 LoRA 文件夹已不可用，请刷新后重新选择。")

    def saved_tags(self):
        with self.lora_lock:
            saved = self._read_lora_file()
            _, legacy, tags, _, _ = self._lora_settings(saved)
            if legacy:
                _, _, _, tags, _, _ = self._load_lora_catalog()
            return self._tag_file(tags, self._tag_presets(saved))

    def _read_lora_file(self):
        try:
            saved = json.loads(self.lora_order_path.read_bytes())
        except (OSError, ValueError):
            return {}
        if isinstance(saved, list):
            return {"order": saved}
        return saved if isinstance(saved, dict) else {}

    @staticmethod
    def _lora_settings(saved):
        order, legacy, tags = saved.get("order"), saved.get("tags"), saved.get("tags_by_sha256")
        return (
            order if isinstance(order, list) else [],
            {key: tag for key, tag in legacy.items() if isinstance(tag, str)}
            if isinstance(legacy, dict) else {},
            {sha256: tag for sha256, tag in tags.items() if isinstance(tag, str)}
            if isinstance(tags, dict) else {},
            {key: code for key, code in saved["categories"].items()
             if isinstance(code, str) and code in LORA_CATEGORIES}
            if isinstance(saved.get("categories"), dict) else {},
            {key: value for key, value in saved["default_strengths"].items()
             if type(value) in (int, float) and -100 <= value <= 100}
            if isinstance(saved.get("default_strengths"), dict) else {},
        )

    @staticmethod
    def _previews(saved):
        previews = saved.get("previews")
        return {key: value for key, value in previews.items() if isinstance(value, str)} if isinstance(previews, dict) else {}

    @classmethod
    def _tag_preset_settings(cls, value):
        if not isinstance(value, dict) or value.keys() != {"items", "active"}:
            raise WorkflowError("LoRA 触发词预设格式无效。")
        items, active = value["items"], value["active"]
        if not isinstance(items, dict) or len(items) > LORA_TAG_PRESET_LIMIT:
            raise WorkflowError(f"每个 LoRA 最多保存 {LORA_TAG_PRESET_LIMIT} 条触发词预设。")
        names = set()
        for name in items:
            if (not isinstance(name, str) or not 1 <= len(name) <= 40 or name != name.strip()
                    or not name.isprintable() or name.casefold() in names):
                raise WorkflowError("触发词预设名称须为 1 到 40 个可显示字符，且不能重名。")
            names.add(name.casefold())
        if active is not None and (not isinstance(active, str) or active not in items):
            raise WorkflowError("请选择可用的 LoRA 默认触发词预设。")
        return {"items": {name: cls._lora_tag(tag) for name, tag in items.items()}, "active": active}

    def _tag_presets(self, saved):
        rows = saved.get("tag_presets")
        presets = {}
        if isinstance(rows, dict):
            for key, row in rows.items():
                try:
                    presets[key] = self._tag_preset_settings(row)
                except WorkflowError:
                    continue
        return presets

    @staticmethod
    def _tag_file(tags, presets):
        return {"version": 1, "tags": tags, **({"tag_presets": presets} if presets else {})}

    @staticmethod
    def _preview(value):
        if value is None or value == "":
            return ""
        if not isinstance(value, str) or len(value) > 2048 or not (
            re.fullmatch(r"[0-9a-f]{32}:[1-9][0-9]*", value)
            or (MANUAL_ID.fullmatch(value) and not re.search(r"[\x00-\x1f]", value))
        ):
            raise WorkflowError("请选择有效的 LoRA 图集预览图。")
        return value

    def _write_lora_settings(self, order, legacy, tags, categories, strengths, *, previews, presets,
                             training_versions, training_trash):
        directory = self.lora_order_path.parent
        if directory.resolve() != directory.absolute():
            raise WorkflowError("LoRA 设置临时文件必须位于插件数据目录。")
        data = {"order": order, "tags_by_sha256": tags}
        if presets:
            data["tag_presets"] = presets
        if previews:
            data["previews"] = previews
        if categories:
            data["categories"] = categories
        if strengths:
            data["default_strengths"] = strengths
        if legacy:
            data["tags"] = legacy
        if training_versions:
            data["training_versions"] = training_versions
        if training_trash:
            data["training_trash"] = training_trash
        atomic_write(self.lora_order_path, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    @staticmethod
    def _training_versions(saved):
        raw = saved.get("training_versions")
        return {key: value for key, value in raw.items() if isinstance(value, str)} if isinstance(raw, dict) else {}

    @staticmethod
    def _training_trash(saved):
        raw = saved.get("training_trash")
        return {
            key: sorted({value for value in values if isinstance(value, str)})
            for key, values in raw.items() if isinstance(values, list) and values
        } if isinstance(raw, dict) else {}

    @staticmethod
    def _lora_file_version(path):
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns

    def _lora_sha256(self, path, version, index):
        cached = self.lora_hashes.get(path)
        if cached is not None and cached[0] == version:
            return cached[1]
        row = index.read_version(f"digest:{path}", version, lambda: {"sha256": self._hash_weights(path, version)})
        sha256 = row.get("sha256")
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            sha256 = self._hash_weights(path, version)
        self.lora_hashes[path] = (version, sha256)
        return sha256

    def _hash_weights(self, path, version):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if self._lora_file_version(path) != version:
            raise OSError("LoRA 文件在计算哈希时发生变化。")
        return digest.hexdigest()

    @staticmethod
    def _default_category(relative, metadata):
        folder, separator, _ = relative.partition("/")
        if separator and folder.casefold() in LORA_CATEGORY_FOLDERS:
            return LORA_CATEGORY_FOLDERS[folder.casefold()]
        stem = Path(relative).stem
        title = str(metadata.get("modelspec.title", "")).casefold()
        if re.search(r"(?:^|[ _-])style(?:$|[ _-])", f"{stem.casefold()} {title}"):
            return "S"
        if stem in LORA_ALIASES or title.endswith(("-ana-anime-soralz", "-ixl-anime-soralz", "-ixl-game-soralz")):
            return "C"
        return "O"

    def _lora_metadata(self, path, version, index):
        cached = self.lora_headers.get(path)
        if cached is not None and cached[0] == version:
            return cached[1]
        meta = index.read_version(path, version, lambda: self._read_header(path))
        self.lora_headers[path] = (version, meta)
        return meta

    @staticmethod
    def _read_header(path):
        with path.open("rb") as stream:
            size = int.from_bytes(stream.read(8), "little")
            if not 0 < size <= 16 * 1024 * 1024:
                return None
            header = json.loads(stream.read(size))
        meta = None
        if isinstance(header, dict) and any(
            part in name.lower() for name in header for part in ("lora_", "hada_w", "lokr_w", "oft_blocks")
        ) and isinstance(header.get("__metadata__", {}), dict):
            source = header.get("__metadata__", {})
            meta = {key: source.get(key, "") for key in (
                "modelspec.title", "modelspec.trigger_phrase", "modelspec.architecture", "ss_base_model_version",
            )}
        return meta

    def _load_lora_catalog(self, *, hash_files=True, cached_hashes=False, candidates=None, index=None):
        if index is not None:
            return self._scan_catalog(hash_files, cached_hashes, candidates, index)
        with FileIndex(self.lora_index) as index:
            return self._scan_catalog(hash_files, cached_hashes, candidates, index)

    def _scan_catalog(self, hash_files, cached_hashes, candidates, index):
        saved = self._read_lora_file()
        order, legacy, tags, categories, strengths = self._lora_settings(saved)
        previews = self._previews(saved)
        presets = self._tag_presets(saved)
        root = (self.workspace / "models/loras").resolve() / self.family
        if root.resolve() != root:
            raise WorkflowError("LoRA 分类目录必须位于 ComfyUI 的 models/loras 下。")
        catalog = {}
        files, scanned, versions = set(), set(), {}
        for path in sorted(root.rglob("*.safetensors"), key=lambda item: item.as_posix().casefold()):
            try:
                resolved = path.resolve()
                if not resolved.is_relative_to(root):
                    continue
                version = self._lora_file_version(resolved)
                scanned.add(resolved)
                meta = self._lora_metadata(resolved, version, index)
            except (OSError, ValueError):
                continue
            if meta is None:
                continue
            architecture = " ".join(
                str(meta.get(field, "")) for field in ("modelspec.architecture", "ss_base_model_version")
            ).casefold()
            if self.family == "anima" and "anima" not in architecture and any(
                family in architecture for family in (
                    "sdxl", "stable-diffusion", "sd1", "sd2", "illustrious", "flux", "wan", "qwen", "z-image"
                )
            ):
                continue
            if self.family == "illustrious" and not any(
                family in architecture for family in ("illustrious", "sdxl", "stable-diffusion-xl")
            ) and any(
                family in architecture for family in (
                    "anima", "stable-diffusion", "sd1", "sd2", "flux", "wan", "qwen", "z-image"
                )
            ):
                continue
            relative = path.relative_to(root).as_posix()
            stem = path.with_suffix("").relative_to(root).as_posix()
            tag = meta.get("modelspec.trigger_phrase", "")
            aliases = LORA_ALIASES if self.family == "anima" else {}
            key, title, tag = aliases.get(stem, (
                f"{self.family}/{stem}", path.stem,
                tag.strip() if isinstance(tag, str) and len(tag) <= LORA_TAG_LIMIT else "",
            ))
            try:
                cached = self.lora_hashes.get(resolved)
                if hash_files is True or isinstance(hash_files, set) and key in hash_files:
                    sha256 = self._lora_sha256(resolved, version, index)
                else:
                    sha256 = cached[1] if cached_hashes and cached and cached[0] == version else ""
            except OSError:
                continue
            files.add(resolved)
            versions[key] = version
            if candidates is not None:
                candidates[key] = resolved, version
            catalog[key] = {
                "id": key, "title": title, "filename": f"{self.family}/{relative}", "sha256": sha256,
                "default_tag": tag, "category": categories.get(key) or self._default_category(relative, meta),
                "default_strength": strengths.get(key, 1),
                "preview": previews.get(key, ""),
            }
            preset_row = presets.get(key)
            catalog[key].update(tag_presets=preset_row["items"] if preset_row else {},
                                tag_preset=preset_row["active"] if preset_row else None)
        training_versions = self._training_versions(saved)
        training_trash = self._training_trash(saved)
        for key, project in self.training.projects(self.family).items():
            trashed = set(training_trash.get(key, ()))
            choices = [dict(row, trashed=row["id"] in trashed) for row in project["versions"]]
            pinned = training_versions.get(key)
            selected = next((row for row in choices if row["id"] == pinned), choices[0])
            preset_row = presets.get(key)
            catalog[key] = {
                **project, "versions": choices, "id": key, "filename": selected["id"], "sha256": "",
                "recommended_version": pinned or "",
                "project_tag": legacy.get(key), "default_strength": strengths.get(key, 1),
                "category": categories.get(key) or "O", "preview": previews.get(key, ""),
                "tag_presets": preset_row["items"] if preset_row else {}, "tag_preset": preset_row["active"] if preset_row else None,
            }
            versions[key] = [choices, pinned, project["default_tag"]]
        self.lora_headers = {path: item for path, item in self.lora_headers.items() if path in scanned}
        self.lora_versions = versions
        if hash_files is True:
            self.lora_hashes = {path: self.lora_hashes[path] for path in files}
        migrated = {key for key in legacy.keys() & catalog.keys() if not catalog[key].get("versions")} if hash_files is True else set()
        if migrated:
            for key in catalog:
                if key in migrated:
                    tags.setdefault(catalog[key]["sha256"], legacy.pop(key))
            self._write_lora_settings(order, legacy, tags, categories, strengths, previews=previews, presets=presets,
                                      training_versions=training_versions, training_trash=training_trash)
        ordered = dict.fromkeys(key for key in order if isinstance(key, str) and key in catalog)
        ordered.update(dict.fromkeys(catalog))
        return {key: catalog[key] for key in ordered}, order, legacy, tags, categories, strengths

    @staticmethod
    def _decorate_catalog(catalog, tags):
        counts = dict.fromkeys(LORA_CATEGORIES, 0)
        for entry in catalog.values():
            code = entry["category"]
            counts[code] += 1
            override = entry.get("project_tag") if entry.get("versions") else tags.get(entry["sha256"])
            active = entry.get("tag_preset")
            tag = entry["default_tag"] if override is None else override
            if active:
                tag = entry["tag_presets"][active]
            entry.update(number=f"{code}{counts[code]}", tag=tag, tag_override=override)
        return catalog

    def lora_catalog(self):
        with self.lora_lock:
            catalog, _, _, tags, _, _ = self._load_lora_catalog()
            return self._decorate_catalog(catalog, tags)

    def task_catalog(self):
        with self.lora_lock:
            catalog, *_ = self._load_lora_catalog(hash_files=False)
            return self._decorate_catalog(catalog, {})

    def generation_catalog(self, loras, sweep=False, *, task_only=False):
        with self.lora_lock, FileIndex(self.lora_index) as index:
            candidates = {}
            catalog, _, legacy, tags, _, _ = self._load_lora_catalog(hash_files=False, candidates=candidates, index=index)
            rows = self.parse_loras(loras, self._decorate_catalog(catalog, {}), task_only=task_only)
            selected = {row["id"] for row in rows}
            if sweep and not any(catalog[key]["category"] == "C" for key in selected):
                selected.update(key for key, row in catalog.items()
                                if row["category"] == "C" and (not task_only or task_lora_filename(row)))
            for key in selected:
                entry = catalog[key]
                if entry.get("versions"):
                    continue
                # Task consumers only need the digest to resolve saved trigger overrides.
                if task_only and not tags and not legacy:
                    continue
                path, version = candidates[key]
                try:
                    digest = self._lora_sha256(path, version, index)
                except OSError as exc:
                    raise WorkflowError(f"LoRA 文件不可用或已变更，请刷新后重试 {key}") from exc
                entry["sha256"] = digest
                if key in legacy:
                    tags.setdefault(digest, legacy[key])
            return self._decorate_catalog(catalog, tags)

    def _lora_order_snapshot(self, catalog, tags, *, light=False, legacy=None):
        entries = list(self._decorate_catalog(catalog, tags).values())
        tag_file = self._tag_file(tags, self._tag_presets(self._read_lora_file()))
        revision_data = [entries, tag_file]
        if light:
            for entry in entries:
                if entry["tag_override"] is None and entry["id"] in (legacy or {}):
                    entry["tag_override"] = legacy[entry["id"]]
                    if not entry.get("tag_preset"):
                        entry["tag"] = entry["tag_override"]
            revision_data = [[
                [entry["id"], entry["category"], entry["default_strength"], entry["preview"], self.lora_versions[entry["id"]]]
                for entry in entries
            ], tag_file, legacy or {}]
        revision = hashlib.sha256(json.dumps(revision_data, sort_keys=True).encode()).hexdigest()
        return {"entries": entries, "tag_file": tag_file, "revision": revision}

    def _get_lora_order(self, *, light=False, selected=None):
        with self.lora_lock:
            catalog, _, legacy, tags, _, _ = self._load_lora_catalog(
                hash_files=(set() if selected is None else {selected}) if light else True, cached_hashes=light,
            )
            if selected is not None and selected not in catalog:
                raise WorkflowError("所选 LoRA 已移走或无法读取，请刷新列表。")
            return self._lora_order_snapshot(catalog, tags, light=light, legacy=legacy)

    @staticmethod
    def _lora_tag(tag):
        if not isinstance(tag, str) or len(tag) > LORA_TAG_LIMIT or "\0" in tag:
            raise WorkflowError(f"LoRA 附带提示词最多 {LORA_TAG_LIMIT} 个字符，不能包含空字符。")
        return tag.strip()

    def _parse_lora_tag_file(self, data):
        if (
            not isinstance(data, dict) or type(data.get("version")) is not int
            or data["version"] != 1 or not isinstance(data.get("tags"), dict)
        ):
            raise WorkflowError("请选择版本为 1 的 LoRA 附带词 JSON。")
        tags = {}
        for sha256, tag in data["tags"].items():
            if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256) or sha256.lower() in tags:
                raise WorkflowError("LoRA 附带词 JSON 包含无效或重复的 SHA-256。")
            tags[sha256.lower()] = self._lora_tag(tag)
        presets = data.get("tag_presets", {})
        if not isinstance(presets, dict) or any(
            not 1 <= len(key) <= 1024 or not key.isprintable() for key in presets
        ):
            raise WorkflowError("LoRA 预设备份的模型 ID 无效。")
        return tags, {key: self._tag_preset_settings(row) for key, row in presets.items()}

    def import_tags(self, tags):
        return self._update_lora_order({"import_tags": tags}, check_revision=False)["imported"]

    def _update_lora_order(self, data, *, check_revision=True):
        with self.lora_lock:
            light = data.get("light") == "1"
            key = data.get("id")
            hashes = ({key} if "tag" in data and isinstance(key, str) else set()) if light and "import_tags" not in data else True
            catalog, order, legacy, tags, categories, strengths = self._load_lora_catalog(hash_files=hashes, cached_hashes=light)
            saved = self._read_lora_file()
            previews = self._previews(saved)
            presets = self._tag_presets(saved)
            training_versions = self._training_versions(saved)
            training_trash = self._training_trash(saved)
            if check_revision and data.get("revision") != self._lora_order_snapshot(catalog, tags, light=light, legacy=legacy)["revision"]:
                return None
            imported = None
            if "import_tags" in data:
                incoming, imported_presets = self._parse_lora_tag_file(data["import_tags"])
                matched = incoming.keys() & {entry["sha256"] for entry in catalog.values()}
                imported = {"matched": len(matched), "missing": len(incoming) - len(matched)}
                tags.update(incoming)
                presets.update(imported_presets)
                for key in imported_presets.keys() & catalog.keys():
                    catalog[key].update(tag_presets=presets[key]["items"], tag_preset=presets[key]["active"])
                if imported_presets:
                    imported["presets"] = sum(len(row["items"]) for row in imported_presets.values())
            elif "order" in data:
                order = data["order"]
                if not isinstance(order, list) or any(not isinstance(key, str) for key in order):
                    raise WorkflowError("LoRA 编号顺序须为 LoRA ID 列表。")
                if len(order) != len(catalog) or set(order) != set(catalog):
                    raise WorkflowError("新顺序必须包含当前目录中每个 LoRA，且不能重复。")
                catalog = {key: catalog[key] for key in order}
            else:
                key = data.get("id")
                if (not isinstance(key, str) or key not in catalog
                        or not {"tag", "tag_presets", "category", "default_strength", "preview",
                                "recommended_version", "training_trash"} & data.keys()):
                    raise WorkflowError("请选择目录中的 LoRA，并指定要修改的设置。")
                if "training_trash" in data:
                    choices = catalog[key].get("versions", [])
                    known = {row["id"] for row in choices}
                    selected = data["training_trash"]
                    if (not choices or not isinstance(selected, list) or len(selected) > len(known)
                            or any(not isinstance(item, str) or item not in known for item in selected)):
                        raise WorkflowError("垃圾堆只能包含此训练项目的步数。")
                    trashed = set(selected) | (set(training_trash.get(key, ())) - known)
                    if trashed:
                        training_trash[key] = sorted(trashed)
                    else:
                        training_trash.pop(key, None)
                    for row in choices:
                        row["trashed"] = row["id"] in trashed
                if "recommended_version" in data:
                    pin = data["recommended_version"]
                    choices = catalog[key].get("versions", [])
                    if not choices or (pin is not None and (not isinstance(pin, str) or pin not in {row["id"] for row in choices})):
                        raise WorkflowError("请选择此训练项目的版本。")
                    if pin is None:
                        training_versions.pop(key, None)
                    else:
                        training_versions[key] = pin
                    catalog[key].update(recommended_version=pin or "", filename=pin or choices[0]["id"])
                    self.lora_versions[key][1] = pin
                if "category" in data:
                    code = data["category"]
                    if not isinstance(code, str) or code not in LORA_CATEGORIES:
                        raise WorkflowError("LoRA 分类须为人物、风格或其他。")
                    categories[key] = catalog[key]["category"] = code
                if "default_strength" in data:
                    strength = data["default_strength"]
                    if type(strength) not in (int, float) or not -100 <= strength <= 100:
                        raise WorkflowError("LoRA 默认权重必须是 -100 到 100 的数值。")
                    strengths[key] = catalog[key]["default_strength"] = strength
                if "preview" in data:
                    preview = self._preview(data["preview"])
                    if preview:
                        previews[key] = preview
                    else:
                        previews.pop(key, None)
                    catalog[key]["preview"] = preview
                if "tag" in data:
                    sha256 = catalog[key]["sha256"]
                    target, identity = (legacy, key) if catalog[key].get("versions") else (tags, sha256)
                    if target is tags:
                        legacy.pop(key, None)
                    if data["tag"] is None:
                        target.pop(identity, None)
                    else:
                        target[identity] = self._lora_tag(data["tag"])
                    if target is legacy:
                        catalog[key]["project_tag"] = target.get(identity)
                if "tag_presets" in data:
                    row = self._tag_preset_settings(data["tag_presets"])
                    if row["items"]:
                        presets[key] = row
                    else:
                        presets.pop(key, None)
                    catalog[key].update(tag_presets=row["items"], tag_preset=row["active"])
            self._write_lora_settings(order, legacy, tags, categories, strengths, previews=previews, presets=presets,
                                      training_versions=training_versions, training_trash=training_trash)
            snapshot = self._lora_order_snapshot(catalog, tags, light=light, legacy=legacy)
            if imported is not None:
                snapshot["imported"] = imported
            return snapshot

    async def get_lora_order(self):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            return json_response(await asyncio.to_thread(
                self._get_lora_order, light=request.query.get("light") == "1", selected=request.query.get("id"),
            ))
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    async def save_lora_order(self, data=None):
        if not request.username:
            return error_response("请登录 AstrBot 面板。", status_code=401)
        try:
            if data is None:
                body = await request.body()
                if len(body) > LORA_SETTINGS_LIMIT:
                    raise WorkflowError("LoRA 设置文件过大。")
                data = json.loads(body)
            if not isinstance(data, dict):
                raise WorkflowError("LoRA 设置格式无效。")
            await self.service.initialize()
            snapshot = await asyncio.to_thread(self._update_lora_order, data)
            if snapshot is None:
                return error_response("LoRA 目录或设置已有更新，请刷新后再调整。", status_code=409)
            return json_response(snapshot)
        except (OSError, ValueError) as exc:
            return error_response(str(exc), status_code=400)

    def parse_loras(self, value, catalog=None, *, task_only=False):
        if not isinstance(value, list):
            raise WorkflowError("LoRA 请填写列表，空列表表示关闭。")
        if value and catalog is None:
            catalog = self.lora_catalog()
        numbers = {str(index): key for index, key in enumerate(catalog or {}, 1)}
        numbers.update((entry["number"].casefold(), key) for key, entry in (catalog or {}).items())
        rows, seen = [], set()
        for item in value:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise WorkflowError("LoRA 每项须包含目录中的 id。")
            key = item["id"]
            if key not in catalog:
                key = numbers.get(key.casefold(), key)
            if key not in catalog:
                matches = [
                    entry["id"] for entry in catalog.values()
                    if key.casefold() in (entry["id"].casefold(), entry["title"].casefold())
                ]
                if len(matches) != 1:
                    raise WorkflowError(f"找不到唯一的 LoRA「{key}」。请用 /comfy lora --wf 工作流简称 list 查看编号或 ID。")
                key = matches[0]
            if key in seen:
                raise WorkflowError(f"LoRA {key} 重复选择。")
            strength = item.get("strength", catalog[key]["default_strength"])
            if type(strength) not in (int, float) or not -100 <= strength <= 100:
                raise WorkflowError("LoRA 强度必须是 -100 到 100 的数值。")
            row = {"id": key, "strength": strength}
            if versions := catalog[key].get("versions"):
                if task_only:
                    versions = task_lora_versions(catalog[key])
                    if not versions:
                        raise WorkflowError(f"训练项目「{catalog[key]['title']}」的步数均在垃圾堆中。")
                choice = item.get("version", task_lora_filename(catalog[key]) if task_only else catalog[key]["filename"])
                if not isinstance(choice, str) or choice not in {version["id"] for version in versions}:
                    if task_only and any(v["id"] == choice and v.get("trashed") for v in catalog[key]["versions"]):
                        raise WorkflowError(f"训练步数「{choice}」在垃圾堆中，请恢复或重新选择。")
                    raise WorkflowError(f"训练项目「{catalog[key]['title']}」的步数文件已不可用，请重新选择。")
                row["version"] = choice
            elif "version" in item:
                raise WorkflowError("此 LoRA 没有训练版本。")
            if "tag_preset" in item:
                preset = item["tag_preset"]
                if not isinstance(preset, str) or preset not in catalog[key].get("tag_presets", {}):
                    raise WorkflowError(f"LoRA「{catalog[key]['title']}」的触发词预设已不可用，请重新选择。")
                row["tag_preset"] = preset
            if self.family == "illustrious" and "clip_strength" in item:
                clip_strength = item["clip_strength"]
                if type(clip_strength) not in (int, float) or not -100 <= clip_strength <= 100:
                    raise WorkflowError("LoRA 文本编码器强度必须是 -100 到 100 的数值。")
                row["clip_strength"] = clip_strength
            rows.append(row)
            seen.add(key)
        return rows

    def set_next_loras(self, owner, rows):
        self.pending_loras.pop(owner, None)
        if rows is not None:
            self.pending_loras[owner] = rows
            if len(self.pending_loras) > 4096:
                self.pending_loras.pop(next(iter(self.pending_loras)))

    def with_lora_tags(self, workflow, filenames, *, canvas=False):
        if not filenames:
            return workflow
        entries = {
            row["filename"].casefold().removesuffix(".safetensors"): row
            for row in self.lora_catalog().values()
        }
        tags = []
        for filename in filenames:
            name = filename.replace("\\", "/").casefold().removesuffix(".safetensors")
            entry = entries.get(name)
            if not entry and canvas and "/" not in name:
                matches = [row for path, row in entries.items() if path.rsplit("/", 1)[-1] == name]
                if len(matches) == 1:
                    entry = matches[0]
            if entry:
                tags.append(entry["tag_override"] if canvas and not entry.get("tag_preset") else entry["tag"])
        prefix = ", ".join(dict.fromkeys(filter(None, [workflow.positive_prefix, *tags])))
        if prefix == workflow.positive_prefix:
            return workflow
        candidate = copy(workflow)
        candidate.positive_prefix = prefix
        return candidate
