"""Group AI Toolkit checkpoints without reading model weights."""

import json
import re
from pathlib import Path

import yaml

DEFAULT_TRAINING_OUTPUT = r"G:\ai-toolkit\output"
TRAINED_FAMILIES = {"krea2", "moss"}
MAX_HEADER = 16 * 1024 * 1024


def _architecture(value):
    name = re.split(r"[:/ ]", str(value).strip().casefold().replace("-", "_"), maxsplit=1)[0]
    return {"krea2": "krea2", "krea_2": "krea2", "moss_image": "moss", "moss": "moss"}.get(name)


def _job_details(folder):
    path = folder / "config.yaml"
    try:
        if path.resolve() != path or path.stat().st_size > 256 * 1024:
            return None, ""
        process = yaml.safe_load(path.read_bytes())["config"]["process"][0]
        trigger = process.get("trigger_word")
        return _architecture(process.get("model", {}).get("arch")), trigger.strip()[:1000] if isinstance(trigger, str) else ""
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError, yaml.YAMLError):
        return None, ""


def _version_info(path):
    with path.open("rb") as handle:
        size = int.from_bytes(handle.read(8), "little")
        if not 0 < size <= MAX_HEADER:
            return None
        data = handle.read(size)
        if len(data) != size:
            return None
        header = json.loads(data)
    if not isinstance(header, dict) or not any(".lora_" in key.lower() for key in header):
        return None
    metadata = header.get("__metadata__", {})
    if not isinstance(metadata, dict):
        return None
    architecture = metadata.get("ss_base_model_version") or metadata.get("modelspec.architecture")
    match = re.search(r"_([0-9]{6,})$", path.stem)
    try:
        step = json.loads(metadata.get("training_info", "{}")).get("step")
    except (TypeError, ValueError, AttributeError, RecursionError):
        step = None
    if type(step) is not int or step < 0:
        step = int(match[1]) if match else None
    return architecture, step, bool(match)


class TrainingOutputs:
    def __init__(self, path):
        self.root = Path(path).resolve() if path and Path(path).is_absolute() else None
        self.headers = {}

    def projects(self, family):
        family = family.casefold()
        if family not in TRAINED_FAMILIES or self.root is None or not self.root.is_dir():
            return {}
        projects, seen = {}, set()
        for folder in sorted(self.root.iterdir(), key=lambda path: path.name.casefold()):
            if not folder.is_dir() or folder.resolve() != folder:
                continue
            versions = []
            job_family, trigger = _job_details(folder)
            for path in sorted(folder.glob("*.safetensors")):
                try:
                    if path.resolve() != path or not path.is_file():
                        continue
                    stat = path.stat()
                    stamp = stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
                    cached = self.headers.get(path)
                    if cached is None or cached[0] != stamp:
                        cached = self.headers[path] = stamp, _version_info(path)
                    seen.add(path)
                    if cached[1] is None:
                        continue
                    architecture, step, numbered = cached[1]
                except (OSError, ValueError, AttributeError, RecursionError):
                    continue
                if (_architecture(architecture) if architecture else job_family) != family:
                    continue
                versions.append({"id": path.relative_to(self.root).as_posix(), "step": step, "numbered": numbered})
            if versions:
                versions.sort(key=lambda row: (row["step"] if row["step"] is not None else -1, row["numbered"]), reverse=True)
                projects[f"trained/{family}/{folder.name}"] = {
                    "title": folder.name, "default_tag": trigger, "versions": versions,
                }
        self.headers = {path: self.headers[path] for path in seen}
        return projects
