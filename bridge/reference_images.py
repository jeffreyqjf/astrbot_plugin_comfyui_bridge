"""Verified local reference assets and maintenance for old ComfyUI upload paths."""

import hashlib
import os
import re
import time
from collections import defaultdict
from stat import S_ISREG
from threading import Lock
from uuid import uuid4

IMAGE_SUFFIXES = {".png", ".jpg", ".webp", ".gif"}
SHA256 = re.compile(r"[0-9a-f]{64}")
ASSET_NAME = re.compile(r"astrbot_sha256_([0-9a-f]{64})(\.(?:png|jpg|webp|gif))")
OLD_UPLOAD = re.compile(r"astrbot_[0-9a-f]{32}(?: \([1-9][0-9]*\))?\.(?:png|jpe?g|webp|gif)", re.I)
LEASE_SECONDS = 24 * 3600
REFERENCE_TOKEN = re.compile(rb"[0-9a-f]{64}")


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _file_stat(path):
    if path.resolve() != path:
        raise ValueError("参考图存储不能使用链接目录或符号链接。")
    info = path.stat()
    if not S_ISREG(info.st_mode):
        raise ValueError("参考图存储路径不是普通文件。")
    return info


def _version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


class ReferenceImages:
    def __init__(self, input_directory):
        self.root = input_directory.absolute() / "astrbot_bridge"
        self.lock = Lock()

    def path(self, digest, suffix):
        if not isinstance(digest, str) or not SHA256.fullmatch(digest) or suffix not in IMAGE_SUFFIXES:
            raise ValueError("参考素材标识无效。")
        return self.root / f"astrbot_sha256_{digest}{suffix}"

    def _lease_path(self, path):
        receipt = self.root / ".leases" / path.stem
        if receipt.resolve() != receipt:
            raise ValueError("参考素材使用记录路径无效。")
        return receipt

    def _lease(self, path):
        receipt = self._lease_path(path)
        receipt.parent.mkdir(exist_ok=True)
        receipt.touch()

    def put(self, raw, digest, suffix, *, source=None):
        target = self.path(digest, suffix)
        with self.lock:
            if target.resolve() != target:
                raise ValueError("参考素材路径无效。")
            target.parent.mkdir(exist_ok=True)
            if target.exists():
                if file_digest(target) != digest:
                    raise ValueError("同名参考素材的内容校验失败。")
            else:
                if raw is None and source is None:
                    raise ValueError("缺少参考素材。")
                staged = self.root / f".{uuid4().hex}.upload"
                try:
                    if source is not None:
                        try:
                            _file_stat(source)
                            staged.hardlink_to(source)
                            if file_digest(staged) != digest:
                                staged.unlink()
                        except (OSError, ValueError):
                            staged.unlink(missing_ok=True)
                    if not staged.exists():
                        if raw is None or hashlib.sha256(raw).hexdigest() != digest:
                            raise ValueError("参考素材内容已变更。")
                        with staged.open("xb") as handle:
                            handle.write(raw)
                    try:
                        # Publish without overwriting an asset also being created by another instance.
                        staged.rename(target) if os.name == "nt" else target.hardlink_to(staged)
                    except FileExistsError:
                        if file_digest(target) != digest:
                            raise ValueError("同名参考素材的内容校验失败。") from None
                finally:
                    staged.unlink(missing_ok=True)
            self._lease(target)
        return target

    def touch_ref(self, ref):
        if ref.get("type") == "input" and ref.get("subfolder") == self.root.name:
            name = ref.get("filename", "")
            if ASSET_NAME.fullmatch(name):
                with self.lock:
                    path = self.root / name
                    if path.resolve() == path and path.is_file():
                        self._lease(path)

    def _uploads(self):
        if self.root.resolve() != self.root:
            raise ValueError("参考图存储目录无效。")
        if not self.root.is_dir():
            return
        for path in self.root.iterdir():
            if OLD_UPLOAD.fullmatch(path.name) or ASSET_NAME.fullmatch(path.name):
                try:
                    yield path, _file_stat(path)
                except FileNotFoundError:
                    continue

    def scan_uploads(self, gallery_root=None, states=()):
        groups = defaultdict(list)
        hashed = {}
        sizes = set()
        for path, info in self._uploads():
            version = _version(info)
            if version not in hashed:
                hashed[version] = file_digest(path)
            digest = hashed[version]
            asset = ASSET_NAME.fullmatch(path.name)
            if asset and asset[1] != digest:
                raise ValueError("参考素材校验失败，请先检查存储目录。")
            groups[digest].append((path, info))
            sizes.add(info.st_size)
        for state in states:
            for path in _walk(gallery_root / state):
                if path.suffix.lower() not in IMAGE_SUFFIXES | {".jpeg"}:
                    continue
                info = path.stat()
                if info.st_size not in sizes:
                    continue
                version = _version(info)
                if version not in hashed:
                    hashed[version] = file_digest(path)
                group = groups.get(hashed[version])
                if group and info.st_dev == group[0][1].st_dev:
                    group.append((path, info))
        aliases = []
        for group in groups.values():
            group.sort(key=lambda pair: (pair[0].parent == self.root, -pair[1].st_nlink,
                                         not ASSET_NAME.fullmatch(pair[0].name), pair[0].name))
            keeper, original = group[0]
            by_inode = defaultdict(list)
            for path, info in group[1:]:
                if path.parent == self.root and not os.path.samestat(original, info) and info.st_dev == original.st_dev:
                    by_inode[info.st_ino].append((path, info))
            for duplicates in by_inode.values():
                if len(duplicates) == duplicates[0][1].st_nlink:
                    aliases.append((keeper, original, duplicates))
        return groups, aliases

    def merge_uploads(self, aliases):
        merged = released = failures = 0
        for keeper, original, duplicates in aliases:
            with self.lock:
                changed = 0
                for path, previous in duplicates:
                    temporary = self.root / f".{uuid4().hex}.link"
                    try:
                        existing = _file_stat(path)
                        if (_version(_file_stat(keeper)) != _version(original) or _version(existing) != _version(previous)
                                or existing.st_nlink != previous.st_nlink - changed):
                            raise ValueError("扫描后文件发生变化。")
                        temporary.hardlink_to(keeper)
                        if _version(_file_stat(temporary)) != _version(original):
                            raise ValueError("硬链接目标发生变化。")
                        temporary.replace(path)
                        changed += 1
                    except (OSError, ValueError):
                        failures += 1
                    finally:
                        temporary.unlink(missing_ok=True)
                merged += changed
                if changed == len(duplicates):
                    released += duplicates[0][1].st_size
        return {"merged": merged, "released": released, "failed": failures}

    def index_uploads(self, groups):
        indexed = failed = 0
        for digest, group in groups.items():
            path = group[0][0]
            suffix = ".jpg" if path.suffix.lower() == ".jpeg" else path.suffix.lower()
            try:
                target = self.path(digest, suffix)
                if not target.exists():
                    self.put(None, digest, suffix, source=path)
                    indexed += 1
            except (OSError, ValueError):
                failed += 1
        return {"indexed": indexed, "index_failed": failed}

    def unused(self, data_dir, workspace, gallery_root, states, *, blobs=()):
        with self.lock:
            available = {}
            cutoff = time.time() - LEASE_SECONDS
            for path, info in self._uploads():
                asset = ASSET_NAME.fullmatch(path.name)
                if not asset or info.st_nlink != 1 or info.st_mtime > cutoff:
                    continue
                lease = self._lease_path(path)
                if not lease.is_file() or lease.stat().st_mtime > cutoff:
                    continue
                available[asset[1]] = (path, info)
            if not available:
                return []
            roots = [data_dir / name for name in (
                "generation_metadata", "image_inheritance", "image_reviews", "task_drafts", "task_memory",
                "workflows", "workflow_configs", "controlnet_assets", "reverse_history",
            )]
            for root in (*roots, workspace / "user"):
                for path in _walk(root):
                    if path.suffix.lower() == ".json":
                        with path.open("rb") as handle:
                            raw = handle.read(64 * 1024**2 + 1)
                        if len(raw) > 64 * 1024**2:
                            raise ValueError("有引用记录超过扫描上限，未清理参考素材。")
                        _protect(available, raw)
            for raw in blobs:
                _protect(available, raw)
            sizes = {info.st_size for _, info in available.values()}
            for state in states:
                for path in _walk(gallery_root / state):
                    if path.suffix.lower() in IMAGE_SUFFIXES | {".jpeg"} and path.stat().st_size in sizes:
                        available.pop(file_digest(path), None)
            return list(available.values())

    def clear_unused(self, reviewed, current):
        confirmed = {path: _version(info) for path, info in reviewed}
        files = released = failures = 0
        with self.lock:
            for path, info in current:
                if confirmed.get(path) != _version(info):
                    continue
                try:
                    lease = self._lease_path(path)
                    actual = _file_stat(path)
                    if (_version(actual) != _version(info) or actual.st_nlink != 1
                            or lease.stat().st_mtime > time.time() - LEASE_SECONDS):
                        continue
                    path.unlink()
                    files += 1
                    released += info.st_size
                    lease.unlink(missing_ok=True)
                except (OSError, ValueError):
                    failures += 1
        return {"removed": files, "released": released, "failed": failures}


def _protect(available, raw):
    for match in REFERENCE_TOKEN.finditer(raw):
        available.pop(match.group().decode(), None)


def _walk(root):
    if root.resolve() != root.absolute():
        raise ValueError("引用目录无法安全扫描。")
    if not root.is_dir():
        return
    pending = [root.absolute()]
    while pending:
        for path in pending.pop().iterdir():
            if path.resolve() != path:
                raise ValueError("引用目录含有无法核对的链接。")
            if path.is_dir():
                pending.append(path)
            elif path.is_file():
                yield path
