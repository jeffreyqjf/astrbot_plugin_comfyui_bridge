"""Preview or apply the video output layout to a local ComfyUI workspace."""

import argparse
import json
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

LAYOUT = Path(__file__).resolve().parents[1] / "bridge" / "video_layout.json"
sys.path.insert(0, str(LAYOUT.parents[1]))
from bridge.video_layout import moved_video_path  # noqa: E402


def inside(root, relative):
    path = root / relative
    if not path.is_relative_to(root) or path.resolve() != path:
        raise ValueError(f"Unsafe or redirected path: {path}")
    return path


def migration_plan(workspace, layout):
    output = inside(workspace, "output")
    directories = {inside(output, layout["workflow_root"])}
    directories.update(inside(output, f"{layout['workflow_root']}/{slug}") for slug in layout["workflows"].values())
    moves = []
    destinations = set()
    for old, new in {**layout["moves"], layout["workflow_root"]: layout["workflow_root"]}.items():
        source = inside(output, old)
        target = inside(output, new)
        directories.add(target)
        if not source.exists():
            continue
        if not source.is_dir():
            raise ValueError(f"Expected a directory: {source}")
        entries = source.iterdir() if old == new else source.rglob("*")
        for entry in entries:
            relative = entry.relative_to(source)
            inside(source, relative)
            destination = inside(output, moved_video_path(f"{old}/{relative.as_posix()}", layout))
            if entry == destination:
                continue
            if entry.is_dir():
                directories.add(destination)
            elif entry.is_file():
                if destination.exists() or destination in destinations:
                    raise FileExistsError(f"Destination already exists: {destination}")
                directories.add(destination.parent)
                destinations.add(destination)
                moves.append((entry, destination))
            else:
                raise ValueError(f"Unsupported entry: {entry}")
    return sorted(directories), sorted(moves)


def comfyui_updates(workspace, layout):
    workflow_root = inside(workspace, "user/default/workflows")
    for name, slug in layout["workflows"].items():
        legacy = rb'(?<=")videos/' + re.escape(slug.encode()) + rb'(?=[_"])'
        previous = rb'(?<=")vedios/' + re.escape(slug.encode()) + rb"/"
        folder = f"{layout['workflow_root']}/{slug}/".encode()
        for relative in (f"AstrBot/{name}.json", f"api/{name}_API.json"):
            path = inside(workflow_root, relative)
            if path.is_file():
                original = path.read_bytes()
                result = re.sub(previous, folder, re.sub(legacy, folder + slug.encode(), original))
                if result != original:
                    json.loads(result)
                    yield path, result


def replace_file(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="ComfyUI root directory")
    parser.add_argument("--apply", action="store_true", help="Apply instead of previewing")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    if not inside(workspace, "output").is_dir():
        parser.error("ComfyUI output directory does not exist")
    layout = json.loads(LAYOUT.read_bytes())
    directories, moves = migration_plan(workspace, layout)
    updates = list(comfyui_updates(workspace, layout))
    for path in directories:
        if path.exists() and not path.is_dir():
            raise FileExistsError(f"Expected a directory: {path}")
        if not path.exists():
            print(f"Directory: {path}")
            if args.apply:
                path.mkdir(parents=True, exist_ok=True)
    for source, target in moves:
        print(f"Move: {source} -> {target}")
        if args.apply:
            if target.exists():
                raise FileExistsError(f"Destination already exists: {target}")
            source.rename(target)
    for path, content in updates:
        print(f"Update: {path}")
        if args.apply:
            replace_file(path, content)
    if args.apply:
        output = inside(workspace, "output")
        for old in layout["moves"]:
            folder = inside(output, old)
            if folder.is_dir():
                for directory in sorted(folder.rglob("*"), reverse=True):
                    if directory.is_dir() and not any(directory.iterdir()):
                        directory.rmdir()
                if not any(folder.iterdir()):
                    folder.rmdir()
    print(f"{'Applied' if args.apply else 'Preview'}: {len(moves)} moves, {len(updates)} ComfyUI files")


if __name__ == "__main__":
    main()
