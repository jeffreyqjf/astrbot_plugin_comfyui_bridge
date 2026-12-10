"""Store API workflow profiles and move old built-in names to their current paths."""

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .detailer import add_feet_to_profile, detailer_workflow
from .h3_toolbox import toolbox_workflow
from .krea2 import krea_workflow
from .lightning import lightning_workflow
from .minimax_h3 import h3_v3_workflow
from .moss import moss_workflow
from .parameter_layout import preserve_parameter_layout
from .svi import svi_workflow
from .v40 import (
    V40_WORKFLOWS,
    remove_detailer_eye_lora,
    remove_metadata_savers,
    upgrade_detailer,
    v40_workflow,
)
from .video_tools import video_tool_workflow
from .workflow import (
    ADVANCED_V40_WORKFLOW,
    AIO_WORKFLOW,
    ANIMA_DETAILER_WORKFLOW,
    ANIMA_WORKFLOW,
    DETAILER_WORKFLOW,
    H3_DUAL,
    H3_MOTION,
    H3_SEED_FINAL,
    H3_SEED_FULL,
    H3_SEED_HUNTER,
    KREA2_WORKFLOW,
    KREA2_WORKFLOWS,
    LIGHTNING_WORKFLOW,
    MOODY_KREA2_WORKFLOW,
    MOSS_AUSBOSS_WORKFLOW,
    MOSS_WORKFLOW,
    PH3_IMAGE,
    REVERSE_WORKFLOW,
    SDXL_WORKFLOW,
    SVI_WORKFLOW,
    TOOLBOX_WORKFLOWS,
    VIDEO_DEPTH,
    VIDEO_TOOLS,
    WAI_WORKFLOW,
    Workflow,
    WorkflowError,
    profile_parts,
)

WORKFLOW_LIMIT = 4 * 1024 * 1024
RENAMED_WORKFLOWS = {
    "AnimaAdvancedV10_AstrBot": ANIMA_WORKFLOW,
    "Anima_反推流_AstrBot": REVERSE_WORKFLOW,
    "sdxlturbo": SDXL_WORKFLOW,
}
RETIRED_WORKFLOWS = {"Anima_I2I_QQ", "AnimaAdvancedV10_Image_AstrBot"}
WORKFLOW_SHORT_NAMES = {
    ANIMA_WORKFLOW: "t2i",
    ANIMA_DETAILER_WORKFLOW: "anima-detailer",
    AIO_WORKFLOW: "i2i",
    DETAILER_WORKFLOW: "detailer",
    ADVANCED_V40_WORKFLOW: "v40",
    WAI_WORKFLOW: "wai",
    SDXL_WORKFLOW: "sdxl",
    KREA2_WORKFLOW: "krea2",
    MOODY_KREA2_WORKFLOW: "krea2-moody",
    MOSS_WORKFLOW: "moss",
    MOSS_AUSBOSS_WORKFLOW: "moss-ausboss",
    "WAN22_T2V_AstrBot": "wan-t2v",
    "WAN22_I2V_AstrBot": "wan-i2v",
    SVI_WORKFLOW: "svi",
    LIGHTNING_WORKFLOW: "lightning",
    H3_SEED_HUNTER: "h3",
    H3_SEED_FINAL: "h3-final",
    H3_SEED_FULL: "h3-v3",
    H3_DUAL: "h3-dual",
    H3_MOTION: "h3-motion",
    VIDEO_DEPTH: "video-depth",
    PH3_IMAGE: "ph3",
    REVERSE_WORKFLOW: "reverse",
}
WORKFLOW_ALIASES = {
    **{old.casefold(): new for old, new in RENAMED_WORKFLOWS.items()},
    **{old.casefold(): AIO_WORKFLOW for old in RETIRED_WORKFLOWS},
    **{short: name for name, short in WORKFLOW_SHORT_NAMES.items()},
    "advanced-v40": ADVANCED_V40_WORKFLOW,
    "animadetailer": ANIMA_DETAILER_WORKFLOW,
    "adetailer": ANIMA_DETAILER_WORKFLOW,
    "illustrious": WAI_WORKFLOW,
    "wai-illustrious t2i": WAI_WORKFLOW,
}


def renamed_keys(values):
    migrated = {}
    for old, new in RENAMED_WORKFLOWS.items():
        if old in values:
            migrated[new] = values[old]
    migrated.update((key, value) for key, value in values.items() if key not in RENAMED_WORKFLOWS)
    return migrated


def profile_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def workflow_revision(raw, canvas=None):
    return hashlib.sha256(raw if canvas is None else raw + b"\0" + canvas).hexdigest()


def workflow_path(directory, name):
    root = directory.resolve()
    path = root / f"{name}.json"
    if path.parent != root or path.is_symlink() or path.resolve() != path:
        raise WorkflowError("工作流文件必须位于插件工作流目录内。")
    return path


def read_profile(path):
    with path.open("rb") as stream:
        raw = stream.read(WORKFLOW_LIMIT + 1)
    if len(raw) > WORKFLOW_LIMIT:
        raise WorkflowError("工作流文件超过 4 MB。")
    return raw


def workflow_from_profile(name, data, mapping=None):
    if name == MOSS_AUSBOSS_WORKFLOW:
        graph, settings = profile_parts(data)
        return moss_workflow(graph, settings, mapping)
    if name in KREA2_WORKFLOWS:
        graph, settings = profile_parts(data)
        return krea_workflow(name, graph, settings, mapping)
    if name in VIDEO_TOOLS:
        graph, settings = profile_parts(data)
        return video_tool_workflow(name, graph, settings, mapping)
    if name in TOOLBOX_WORKFLOWS:
        graph, settings = profile_parts(data)
        return toolbox_workflow(name, graph, settings, mapping)
    if name in V40_WORKFLOWS:
        if name == DETAILER_WORKFLOW:
            remove_detailer_eye_lora(data)
        graph, settings = profile_parts(data)
        if isinstance(settings, dict) and "v40" in settings:
            return v40_workflow(name, graph, settings, mapping)
    builder = {
        DETAILER_WORKFLOW: detailer_workflow, SVI_WORKFLOW: svi_workflow, LIGHTNING_WORKFLOW: lightning_workflow,
        H3_SEED_FULL: h3_v3_workflow,
    }.get(name)
    if builder:
        graph, settings = profile_parts(data)
        return builder(graph, settings, mapping)
    return Workflow(name, data, mapping)


def atomic_write(path, raw):
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(raw)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def initialize_workflows(directory, bundled):
    directory.mkdir(parents=True, exist_ok=True)
    backup = directory.parent / "workflow_backup"
    for old, new in RENAMED_WORKFLOWS.items():
        source, target = (workflow_path(directory, name) for name in (old, new))
        if source.is_file() and not target.exists():
            source.rename(target)
    obsolete = set(RENAMED_WORKFLOWS)
    if (bundled / f"{AIO_WORKFLOW}.json").is_file() or (directory / f"{AIO_WORKFLOW}.json").is_file():
        obsolete.update(RETIRED_WORKFLOWS)
    for name in sorted(obsolete):
        source = workflow_path(directory, name)
        if not source.is_file():
            continue
        if backup.is_symlink():
            raise WorkflowError("旧工作流备份目录无效。")
        backup.mkdir(exist_ok=True)
        target = workflow_path(backup, name)
        suffix = 1
        while target.exists():
            target = workflow_path(backup, f"{name}.{suffix}")
            suffix += 1
        source.rename(target)
    for source in sorted(bundled.glob("*.json")):
        if source.stem in RETIRED_WORKFLOWS or source.stem in RENAMED_WORKFLOWS:
            continue
        target = workflow_path(directory, source.stem)
        if not target.exists():
            atomic_write(target, read_profile(source))
        elif source.stem == ADVANCED_V40_WORKFLOW:
            try:
                original = read_profile(target)
                profile = json.loads(original)
                updated = remove_metadata_savers(profile)
            except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError):
                continue
            if updated and read_profile(target) == original:
                if backup.is_symlink():
                    raise WorkflowError("旧工作流备份目录无效。")
                backup.mkdir(exist_ok=True)
                legacy = workflow_path(backup, f"{source.stem}.before-output-cleanup")
                if not legacy.exists():
                    atomic_write(legacy, original)
                atomic_write(target, profile_bytes(profile))
        elif source.stem == DETAILER_WORKFLOW:
            try:
                original = read_profile(target)
                profile = json.loads(original)
                removed_eye_lora = remove_detailer_eye_lora(profile)
                bundled_profile = json.loads(read_profile(source))
                bundled_graph, bundled_settings = profile_parts(bundled_profile)
                upgraded = upgrade_detailer(profile, bundled_profile) if "v40" in bundled_settings else None
                _, settings = profile_parts(profile)
                updated = upgraded is not None or (
                    "v40" not in settings and add_feet_to_profile(profile, bundled_graph)
                )
            except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError):
                # Keep independently edited profiles for the usual loader to validate.
                continue
            if upgraded is not None or removed_eye_lora:
                if read_profile(target) != original:
                    continue
                if backup.is_symlink():
                    raise WorkflowError("旧工作流备份目录无效。")
                backup.mkdir(exist_ok=True)
                suffix = "before-branches" if upgraded is not None else "before-shared-lora"
                legacy = workflow_path(backup, f"{source.stem}.{suffix}")
                if not legacy.exists():
                    atomic_write(legacy, original)
                atomic_write(target, profile_bytes(upgraded if upgraded is not None else profile))
            elif updated:
                atomic_write(target, profile_bytes(profile))


def load_workflows(directory, mappings, *, admit_custom=False, known_workflows=()):
    workflows, errors = {}, {}
    existing_names = {name.casefold() for name in WORKFLOW_SHORT_NAMES.keys() | set(known_workflows)}
    for source in sorted(directory.glob("*.json")):
        if source.stem in RETIRED_WORKFLOWS or source.stem in RENAMED_WORKFLOWS:
            continue
        try:
            path = workflow_path(directory, source.stem)
            original = read_profile(path)
            data = json.loads(original)
            workflow = workflow_from_profile(path.stem, data, mappings.get(path.stem))
            if admit_custom and path.stem.casefold() not in existing_names:
                admitted = preserve_parameter_layout(data, None, create=True)
                if admitted is not data:
                    raw = profile_bytes(admitted)
                    if len(raw) > WORKFLOW_LIMIT:
                        raise WorkflowError("工作流与参数布局合计超过 4 MB。")
                    if read_profile(path) != original:
                        raise WorkflowError("工作流刚刚更新，请重新读取。")
                    atomic_write(path, raw)
            workflows[path.stem] = workflow
        except (ValueError, OSError, KeyError, TypeError, RecursionError) as exc:
            errors[source.stem] = str(exc)[:400]
    return workflows, errors
