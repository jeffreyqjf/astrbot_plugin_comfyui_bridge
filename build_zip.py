"""Build an AstrBot-compatible archive with an explicit runtime file allowlist."""

import json
import zipfile
from argparse import ArgumentParser
from pathlib import Path

from bridge.studio.assets import ASSETS, PACKAGE_ONLY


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
        "bridge/file_index.py",
        "bridge/gallery_index.py",
        "bridge/reference_images.py",
        "bridge/image_metadata.py",
        "bridge/lora_settings.py",
        "bridge/trained_loras.py",
        "bridge/qq/__init__.py",
        "bridge/qq/qq_commands.py",
        "bridge/qq/qq_messages.py",
        "bridge/qq/reference.py",
        "bridge/records.py",
        "bridge/image_annotations.py",
        "bridge/service.py",
        "bridge/video_library.py",
        "bridge/video_layout.py",
        "bridge/video_layout.json",
        "scripts/migrate_video_layout.py",
        "bridge/studio/__init__.py",
        "bridge/studio/page_memory.py",
        "bridge/studio/assets.py",
        "bridge/studio/routes.py",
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
        "bridge/studio/job_details.py",
        "bridge/studio/reverse_history.py",
        "bridge/studio/model_catalog.py",
        "bridge/studio/model_downloads.py",
        "bridge/studio/model_links.py",
        "templates/model_sources.json",
        "comfyui/ai_toolkit_model_paths.yaml",
        "bridge/workflows/illustrious.py",
        "bridge/workflows/ip_adapter.py",
        "bridge/workflows/krea2.py",
        "bridge/workflows/lightning.py",
        "bridge/workflows/minimax_h3.py",
        "bridge/workflows/moss.py",
        "bridge/workflows/h3_toolbox.py",
        "bridge/workflows/parameter_layout.py",
        "bridge/workflows/svi.py",
        "bridge/workflows/video_duration.py",
        "bridge/workflows/video_tools.py",
        "bridge/workflows/v40.py",
        "bridge/workflows/workflow.py",
        "bridge/workflows/workflow_archive.py",
        "bridge/workflows/workflow_fields.py",
        "bridge/workflows/workflow_store.py",
        "templates/drawing_persona.txt",
        "templates/Anima_T2I_AstrBot.json",
        "templates/Anima_Detailer_AstrBot.json",
        "templates/MiniMax_H3_Dual_Continuation_AstrBot.json",
        "templates/MiniMax_H3_Motion_Transfer_AstrBot.json",
        "templates/Video_Depth_AstrBot.json",
        "templates/PH3_Image_Edit_AstrBot.json",
        "templates/Detailer_V40_AstrBot.json",
        "templates/Anima_I2I_AIO_AstrBot.json",
        "templates/Anima_WD14_Caption_AstrBot.json",
        "templates/Krea2_T2I_AstrBot.json",
        "templates/Krea2_Moody_4K_HD_AstrBot.json",
        "templates/MOSS_Image_AusBoss_AstrBot.json",
        "comfyui/workflows/api/MOSS_Image_AusBoss_AstrBot_API.json",
        "comfyui/workflows/api/Krea2_T2I_AstrBot_API.json",
        "comfyui/workflows/api/Krea2_Moody_4K_HD_AstrBot_API.json",
        "comfyui/ComfyUI-AstrBot-H3-Shared/__init__.py",
        "comfyui/ComfyUI-AstrBot-H3-Shared/web/extension.js",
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
        "user docs/KREA2.md",
        "user docs/MOSS_AUSBOSS.md",
        "user docs/REGIONAL_PROMPT.md",
        "user docs/ANIMA_DETAILER.md",
        "LICENSE",
    ]
    files.extend("views/workbench/" + name for name in (*PACKAGE_ONLY, *ASSETS))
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
