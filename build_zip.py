"""Build an AstrBot-compatible archive with an explicit runtime file allowlist."""

import json
import zipfile
from argparse import ArgumentParser
from pathlib import Path


def build(target=None):
    root = Path(__file__).resolve().parent
    target = Path(target).resolve() if target is not None else root.parent / (root.name + ".zip")
    files = [
        "__init__.py",
        "main.py",
        "bridge/__init__.py",
        "bridge/client.py",
        "bridge/controlnet_archive.py",
        "bridge/image_archive.py",
        "bridge/lora_settings.py",
        "bridge/qq/__init__.py",
        "bridge/qq/qq_commands.py",
        "bridge/qq/qq_messages.py",
        "bridge/qq/reference.py",
        "bridge/service.py",
        "bridge/video_library.py",
        "bridge/video_layout.py",
        "bridge/video_layout.json",
        "scripts/migrate_video_layout.py",
        "bridge/studio/__init__.py",
        "bridge/studio/input_library.py",
        "bridge/studio/h3_media.py",
        "bridge/studio/h3_toolbox.py",
        "bridge/studio/mask_image.py",
        "bridge/studio/prompt_library.py",
        "bridge/studio/remote_studio.py",
        "bridge/studio/studio_settings.py",
        "bridge/studio/image_task_copy.py",
        "bridge/workflows/__init__.py",
        "bridge/workflows/anima_aio.py",
        "bridge/workflows/anima_export.py",
        "bridge/workflows/detailer.py",
        "bridge/workflows/anima_role_ref.py",
        "bridge/workflows/anima_settings.py",
        "bridge/workflows/controlnet.py",
        "bridge/workflows/regional.py",
        "bridge/studio/regional_presets.py",
        "views/workbench/task_features.js",
        "views/workbench/task_inspect.js",
        "views/workbench/image_task_copy.js",
        "bridge/studio/job_details.py",
        "bridge/studio/reverse_history.py",
        "bridge/studio/model_catalog.py",
        "bridge/studio/model_downloads.py",
        "bridge/studio/model_links.py",
        "templates/model_sources.json",
        "views/workbench/model_catalog.js",
        "views/workbench/reverse_history.js",
        "views/workbench/page_memory.js",
        "views/workbench/task_memory.js",
        "bridge/workflows/illustrious.py",
        "bridge/workflows/ip_adapter.py",
        "bridge/workflows/lightning.py",
        "bridge/workflows/minimax_h3.py",
        "bridge/workflows/h3_toolbox.py",
        "bridge/workflows/parameter_layout.py",
        "bridge/workflows/svi.py",
        "bridge/workflows/video_duration.py",
        "bridge/workflows/v40.py",
        "bridge/workflows/workflow.py",
        "bridge/workflows/workflow_archive.py",
        "bridge/workflows/workflow_fields.py",
        "bridge/workflows/workflow_store.py",
        "templates/drawing_persona.txt",
        "templates/Anima_T2I_AstrBot.json",
        "templates/Anima_Detailer_AstrBot.json",
        "templates/MiniMax_H3_Dual_Continuation_AstrBot.json",
        "templates/PH3_Image_Edit_AstrBot.json",
        "templates/Detailer_V40_AstrBot.json",
        "templates/Anima_I2I_AIO_AstrBot.json",
        "templates/Anima_WD14_Caption_AstrBot.json",
        "views/workbench/index.html",
        "views/workbench/app.js",
        "views/workbench/image_review.js",
        "views/workbench/videos.js",
        "views/workbench/mask_editor.js",
        "views/workbench/remote.js",
        "views/workbench/h3_media.js",
        "views/workbench/h3_toolbox.js",
        "views/workbench/h3_toolbox.css",
        "comfyui/ComfyUI-AstrBot-H3-Shared/__init__.py",
        "comfyui/ComfyUI-AstrBot-H3-Shared/web/extension.js",
        "views/workbench/h3_media_transport.js",
        "views/workbench/h3_media_vendor.js",
        "views/workbench/h3_media_vendor.css",
        "views/workbench/h3_media_LICENSE.txt",
        "views/workbench/h3_prompt.js",
        "views/workbench/h3_prompt_transport.js",
        "views/workbench/h3_prompt_vendor.js",
        "views/workbench/h3_prompt_vendor.css",
        "views/workbench/h3_prompt_LICENSE.txt",
        "views/workbench/h3_prompt_NOTICE.txt",
        "views/workbench/h3_prompt_ide_core.mjs",
        "views/workbench/h3_prompt_completion_core.mjs",
        "views/workbench/h3_prompt_schema_core.mjs",
        "views/workbench/h3_prompt_ide_settings_core.mjs",
        "views/workbench/h3_legacy_widget_width.mjs",
        "views/workbench/prompt_library.js",
        "views/workbench/style.css",
        "metadata.yaml",
        "logo.png",
        "_conf_schema.json",
        "requirements.txt",
        "README.md",
        "user docs/AstrBot-ComfyUI-Workflow-Output-Guide.md",
        "user docs/COMMANDS.md",
        "user docs/CONFIGURATION.md",
        "user docs/MODEL_GUIDE.md",
        "user docs/MINIMAX_H3_SEED_HUNTER.md",
        "user docs/H3_TOOLBOX.md",
        "user docs/REGIONAL_PROMPT.md",
        "user docs/ANIMA_DETAILER.md",
        "LICENSE",
    ]
    files.extend(path.relative_to(root).as_posix() for path in sorted(
        (root / "views/workbench/toolbox").rglob("*")
    ) if path.is_file() and not path.is_symlink())
    json.loads((root / "_conf_schema.json").read_text(encoding="utf-8"))
    temp = target.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative in files:
            archive.write(root / relative, f"{root.name}/{relative}")
        for name in ("shared_prompt.js", "shared_prompt.css"):
            archive.write(root / "views/workbench/toolbox" / name,
                          f"{root.name}/comfyui/ComfyUI-AstrBot-H3-Shared/web/{name}")
        archive.write(root / "LICENSE", f"{root.name}/comfyui/ComfyUI-AstrBot-H3-Shared/LICENSE")
        for path in sorted((root / "workflows").glob("*.json")):
            json.loads(path.read_text(encoding="utf-8-sig"))
            archive.write(path, f"{root.name}/workflows/{path.name}")
    with zipfile.ZipFile(temp) as archive:
        assert archive.testzip() is None
        assert f"{root.name}/main.py" in archive.namelist()
        assert f"{root.name}/metadata.yaml" in archive.namelist()
    temp.replace(target)
    print(f"Created {target} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write the ZIP to this path.")
    build(parser.parse_args().output)
