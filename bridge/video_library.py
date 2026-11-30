"""List generated videos and playable H3 project clips."""

import json
import os
from pathlib import PureWindowsPath
from stat import S_ISREG

from .client import VIDEO_MIME, video_suffix
from .image_archive import _output_relative_path
from .video_layout import VIDEO_FOLDER_MOVES, moved_video_path
from .workflows.workflow import (
    H3_CLIP_FOLDER,
    H3_DUAL,
    TOOLBOX_OUTPUT_PREFIXES,
    VIDEO_FOLDER,
    WorkflowError,
)

PAGE_SIZE = 24
PROJECT_SOURCE = "h3_project/"
OUTPUT_SOURCE = "output/"
VIDEO_TREES = ("h3_long", *VIDEO_FOLDER_MOVES, *dict.fromkeys(VIDEO_FOLDER_MOVES.values()))


def h3_clip_video_ref(rows, output, suffix):
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise WorkflowError("H3 未返回已保存的项目片段。")
    project, clip = (rows[0].get(key) for key in ("project", "clip_id"))
    if not isinstance(project, str) or not isinstance(clip, str) or not (
        clip.startswith("clip_") and PureWindowsPath(clip).name == clip
    ):
        raise WorkflowError("H3 返回的项目片段标识无效。")
    project = "".join(char for char in project if char.isalnum() or char in "_- ").strip() or "Default_Project"
    variant = "一采" if output == "45" else "二采"
    ref = {"filename": f"video_{variant}{suffix}", "subfolder": f"{H3_CLIP_FOLDER}/{project}/{clip}", "type": "output"}
    if _output_relative_path(ref) is None:
        raise WorkflowError("H3 返回的项目片段路径无效。")
    return ref


class VideoLibrary:
    def __init__(self, output_dir, local_output):
        self.cache_dir = output_dir.resolve() / VIDEO_FOLDER
        self.cache_roots = {self.cache_dir, output_dir.resolve() / "vedio"}
        self.directories = {"cache": self.cache_dir, "cache_legacy": output_dir.resolve() / "vedio"}
        self.local_output = local_output.resolve() if local_output is not None else None
        if local_output is not None:
            output = self.local_output
            prefixes = TOOLBOX_OUTPUT_PREFIXES[H3_DUAL]
            self.directories.update({
                "comfyui": output / VIDEO_FOLDER,
                "legacy": output / "video",
                "legacy_vedio": output / "vedio",
                "h3_first": output / prefixes["45"].rsplit("/", 1)[0],
                "h3_second": output / prefixes["46"].rsplit("/", 1)[0],
                "h3_first_legacy": output / "最终版万物皆可接续" / "1采",
                "h3_second_legacy": output / "最终版万物皆可接续" / "2采",
                "h3_long": output / "h3_long",
            })

    def cache(self):
        if self.cache_dir.resolve() != self.cache_dir:
            raise WorkflowError("视频目录必须位于插件输出目录内。")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return self.cache_dir

    def original(self, ref):
        relative = _output_relative_path(ref)
        if self.local_output is None or not relative:
            return None
        for location in dict.fromkeys((relative, moved_video_path(relative))):
            path = self.local_output / location
            if not (path.parent in self.directories.values() and path.parent not in self.cache_roots
                    or any(path.is_relative_to(self.local_output / folder) for folder in (*VIDEO_TREES, H3_CLIP_FOLDER))):
                continue
            try:
                return self._video_file(path)
            except (OSError, ValueError):
                continue
        return None

    def file(self, source, filename, version=None):
        if not isinstance(source, str):
            raise WorkflowError("视频路径无效。")
        root = self.directories.get(source)
        if source.startswith(PROJECT_SOURCE) and self.local_output is not None:
            parts = source.removeprefix(PROJECT_SOURCE).split("/")
            if (len(parts) == 2 and parts[1].startswith("clip_") and all(
                part and part not in {".", ".."} and PureWindowsPath(part).name == part
                and _output_relative_path({"filename": part}) is not None for part in parts
            )):
                root = self.local_output.joinpath(H3_CLIP_FOLDER, *parts)
        if source.startswith(OUTPUT_SOURCE) and self.local_output is not None:
            folder = source.removeprefix(OUTPUT_SOURCE)
            if (_output_relative_path({"subfolder": folder, "filename": "video.mp4"}) == f"{folder}/video.mp4"
                    and any(folder == tree or folder.startswith(f"{tree}/") for tree in VIDEO_TREES)):
                root = self.local_output / folder
        if (
            root is None
            or not isinstance(filename, str) or len(filename) > 255
            or PureWindowsPath(filename).name != filename or PureWindowsPath(filename).is_reserved()
            or any(ord(char) < 32 or char in '<>:"/\\|?*' for char in filename)
        ):
            raise WorkflowError("视频路径无效。")
        return self._video_file(root / filename, version)

    @staticmethod
    def _video_file(path, version=None):
        suffix = path.suffix.lower()
        if suffix not in VIDEO_MIME or path.is_symlink() or path.resolve() != path:
            raise WorkflowError("视频路径无效。")
        stat = path.stat()
        if not S_ISREG(stat.st_mode) or (version is not None and version != VideoLibrary._version(stat)):
            raise WorkflowError("视频已发生变化，请刷新列表。")
        with path.open("rb") as stream:
            if video_suffix(stream.read(64), suffix) != suffix:
                raise WorkflowError("无法识别视频格式。")
        return path

    @staticmethod
    def _version(stat):
        return f"{stat.st_mtime_ns:x}-{stat.st_size:x}-{stat.st_ino:x}"

    def _generated_directories(self):
        yield from self.directories.items()
        if self.local_output is None:
            return
        existing = set(self.directories.values())
        for tree in VIDEO_TREES:
            root = self.local_output / tree
            if root.resolve() != root:
                continue
            for folder, subdirs, _ in os.walk(root):
                path = self.local_output / folder
                subdirs[:] = [name for name in subdirs if (path / name).resolve() == path / name]
                if path not in existing:
                    yield OUTPUT_SOURCE + path.relative_to(self.local_output).as_posix(), path

    def _generated(self):
        for source, root in self._generated_directories():
            if root.resolve() != root or not root.is_dir():
                continue
            for path in root.iterdir():
                if path.suffix.lower() not in VIDEO_MIME or path.is_symlink():
                    continue
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
                if not S_ISREG(stat.st_mode) or not stat.st_size:
                    continue
                yield {
                    "source": source, "name": path.name, "size": stat.st_size,
                    "modified": stat.st_mtime, "version": self._version(stat),
                }

    def _project_videos(self):
        if self.local_output is None:
            return
        root = self.local_output / H3_CLIP_FOLDER
        if root.resolve() != root:
            return
        for metadata in root.glob("*/clip_*/meta.json"):
            if metadata.resolve() != metadata:
                continue
            try:
                with metadata.open("rb") as stream:
                    raw = stream.read(2 * 1024 * 1024 + 1)
                if len(raw) > 2 * 1024 * 1024:
                    continue
                clip = json.loads(raw)
            except (OSError, ValueError, RecursionError):
                continue
            if not isinstance(clip, dict):
                continue
            folder = metadata.parent
            project = folder.parent.name
            source = f"{PROJECT_SOURCE}{project}/{folder.name}"
            shot = clip.get("shot_tag")
            shot = shot if isinstance(shot, str) and shot else folder.name
            variants = clip.get("variants")
            entries = variants.items() if isinstance(variants, dict) and variants else (("", clip),)
            seen = set()
            for stage, entry in entries:
                name = entry.get("video_file") if isinstance(entry, dict) else None
                if not isinstance(name, str) or name in seen:
                    continue
                try:
                    path = self.file(source, name)
                    stat = path.stat()
                except (OSError, ValueError):
                    continue
                seen.add(name)
                yield {
                    "source": source, "name": name, "size": stat.st_size,
                    "modified": stat.st_mtime, "version": self._version(stat),
                    "project": project, "shot": shot, "stage": stage,
                }

    def list(self, page, scope="generated"):
        if scope not in {"generated", "project"}:
            raise WorkflowError("视频列表来源无效。")
        rows = list(self._project_videos() if scope == "project" else self._generated())
        rows.sort(key=lambda row: (-row["modified"], row["name"], row["source"]))
        pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, pages)
        return {"videos": rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], "page": page, "pages": pages}

    def delete(self, source, filename, version):
        if isinstance(source, str) and source.startswith(PROJECT_SOURCE):
            raise WorkflowError("接续项目的视频须在接续控制台中管理。")
        self.file(source, filename, version).unlink()
