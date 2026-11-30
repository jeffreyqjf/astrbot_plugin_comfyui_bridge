"""Output paths shared by workflow submission, gallery browsing and migration."""

import json
from pathlib import Path

VIDEO_LAYOUT = json.loads(Path(__file__).with_suffix(".json").read_bytes())
WORKFLOW_VIDEO_ROOT = VIDEO_LAYOUT["workflow_root"]
VIDEO_FOLDER_MOVES = VIDEO_LAYOUT["moves"]


def moved_video_path(relative, layout=VIDEO_LAYOUT):
    folder, separator, rest = relative.partition("/")
    output = layout["workflow_root"]
    if not separator or folder not in (output, *layout["moves"]):
        return relative
    if "/" not in rest:
        prefixes = {slug: slug for slug in layout["workflows"].values()} | layout.get("legacy_prefixes", {})
        for prefix in sorted(prefixes, key=len, reverse=True):
            if rest.casefold().startswith((f"{prefix}_", f"{prefix}.")):
                return f"{output}/{prefixes[prefix]}/{rest}"
        if Path(rest).suffix.casefold() in {".mp4", ".webm", ".mov", ".mkv", ".gif"}:
            return f"{output}/legacy/{rest}"
    return f"{output}/{rest}"
