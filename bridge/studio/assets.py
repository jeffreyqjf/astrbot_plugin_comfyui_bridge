"""Explicit workbench resources shared by the ZIP builder and remote server."""

from .. import PACKAGE_ROOT

VIEW = PACKAGE_ROOT / "views" / "workbench"
ASSETS = (
    "navigation.js", "workbench_tools.js", "gallery_loading.js", "page_memory.js", "task_memory.js", "video_task.js", "moss_task.js",
    "style.css", "app.js", "image_review.js", "image_annotations.js", "remote.js", "prompt_library.js", "mask_editor.js", "videos.js", "reverse_history.js", "model_catalog.js",
    "h3_media.js", "h3_media_transport.js", "h3_media_vendor.js", "h3_media_vendor.css", "h3_media_LICENSE.txt",
    "h3_prompt.js", "h3_prompt_transport.js", "h3_prompt_vendor.js", "h3_prompt_vendor.css", "h3_prompt_LICENSE.txt",
    "h3_prompt_ide_core.mjs", "h3_prompt_completion_core.mjs", "h3_prompt_schema_core.mjs",
    "h3_prompt_ide_settings_core.mjs", "h3_legacy_widget_width.mjs", "task_features.js", "task_inspect.js", "image_task_copy.js",
    "h3_toolbox.js", "h3_loras.js", "h3_toolbox.css", "collage.js", "image_reorder.js",
    *(path.relative_to(VIEW).as_posix() for path in sorted((VIEW / "toolbox").rglob("*"))
      if path.is_file() and not path.is_symlink()),
)

PACKAGE_ONLY = ("index.html", "h3_prompt_NOTICE.txt")
