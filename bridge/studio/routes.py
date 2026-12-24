"""Bind the embedded and remote workbench to the same API handlers."""


def register_workbench_routes(plugin, context, plugin_name):
    studio, anima = plugin.studio, plugin.anima
    history = plugin.service.reverse_history
    remote_routes = plugin.remote_studio.routes

    def register(path, *, get=None, post=None, remote=False, name=None):
        route = f"/{plugin_name}/{path}"
        for method, handler in (("GET", get), ("POST", post)):
            if handler is not None:
                context.register_web_api(route, handler, [method], name or path)
                if remote:
                    remote_routes[method, path] = handler

    def shared(path, **handlers):
        register(path, **handlers, remote=True)

    shared("studio", get=studio.get)
    shared("studio/navigation-order", post=studio.save_navigation_order)
    shared("studio/workflow", get=studio.workflow, post=studio.save_workflow)
    shared("studio/workflow/layout", post=studio.save_parameter_layout)
    shared("studio/workflow/alias", post=studio.save_workflow_alias)
    shared("studio/workflow/configs", get=studio.workflow_configs, post=studio.edit_workflow_config)
    shared("studio/workflow/configs/export", get=studio.export_workflow_config)
    shared("studio/workflow/configs/import", post=studio.import_workflow_config)
    shared("studio/lora-order", get=studio.lora_order, post=studio.save_lora_order)
    shared("studio/lora-tags", get=studio.lora_tags, post=studio.import_lora_tags)
    shared("studio/controlnet/profiles", get=studio.controlnet_profiles, post=studio.save_controlnet_profiles)
    shared("studio/queue/ip-adapter", get=studio.ip_adapter_options)
    shared("studio/queue/role-ref-kv", get=studio.role_ref_options)
    shared("studio/workflows/export", get=studio.export_workflows)
    shared("studio/workflow/export", get=studio.export_workflow)
    register("studio/workflows/save", post=studio.save_workflows)
    register("studio/workflows/open", post=studio.open_workflow_directory)
    shared("studio/workflows/import", post=studio.import_workflows)
    shared("studio/workflows/replace", post=studio.replace_workflows)
    register("studio/archive", post=studio.archive)
    register("studio/persona", get=studio.persona, post=studio.save_persona)
    shared("studio/presets", get=studio.presets, post=studio.save_presets)
    shared("studio/presets/accounts", get=studio.preset_accounts)
    shared("studio/presets/import", post=studio.preview_preset_import)
    shared("studio/prompt-tags", get=studio.prompt_tags)
    shared("studio/prompt-tags/preview", get=studio.prompt_preview)
    shared("studio/records", get=studio.records, post=studio.records)
    shared("studio/queue", get=studio.queue, post=studio.add_jobs)
    shared("studio/queue/video-source", post=studio.upload_video_source)
    shared("studio/queue/details", get=studio.queue_details)
    shared("studio/queue/comparison", get=studio.queue_comparison)
    shared("studio/model-catalog", get=studio.model_catalog)
    shared("studio/gallery-pages", get=studio.gallery_pages, post=studio.gallery_pages)
    shared("studio/task-memory", get=studio.task_memory, post=studio.task_memory)
    register("studio/task-draft", get=studio.task_draft, post=studio.task_draft)
    shared("studio/model-links", get=studio.model_links.api, post=studio.model_links.api)
    register("studio/model-links/open", post=studio.model_links.open_page)
    shared("studio/model-downloads", get=studio.model_downloads.api, post=studio.model_downloads.api)
    shared("studio/reverse-history", get=history.records_api)
    shared("studio/reverse-history/image", get=history.image_api)
    shared("studio/reverse-history/delete", post=history.delete_api)
    shared("studio/queue/loras", get=studio.queue_loras)
    shared("studio/h3/media", get=studio.h3_media.state)
    shared("studio/h3/prompt-templates", get=studio.h3_media.prompt_templates, post=studio.h3_media.save_prompt_template)
    shared("studio/regional/presets", get=studio.regional_presets.get, post=studio.regional_presets.save)
    shared("studio/h3/media/rpc", post=studio.h3_media.rpc)
    shared("studio/h3/media/upload", post=studio.h3_media.upload)
    shared("studio/h3/media/preview", post=studio.h3_media.preview)
    shared("studio/h3/toolbox/rpc", post=studio.h3_toolbox.rpc)
    shared("studio/h3/toolbox/upload", post=studio.h3_toolbox.upload)
    shared("studio/h3/toolbox/result", get=studio.h3_toolbox.result)
    shared("studio/queue/command", post=plugin.run_studio_command)
    shared("studio/queue/command/workflow", post=plugin.studio_command_workflow)
    shared("studio/queue/templates", get=studio.command_templates, post=studio.save_command_template)
    shared("studio/queue/templates/import", post=studio.import_command_templates)
    shared("studio/queue/cancel", post=studio.cancel_job)
    shared("studio/queue/cancel-all", post=studio.cancel_all)
    shared("studio/input", get=studio.input_entries)
    shared("studio/input/preview", get=studio.input_preview)
    register("studio/input/pick", post=studio.pick_input_file)
    shared("studio/control-assets", get=studio.control_assets, post=studio.rate_control_asset)
    shared("studio/control-assets/preview", get=studio.control_asset_preview)
    shared("studio/images", get=studio.images, post=studio.rate_image)
    shared("studio/images/order", get=studio.image_order, post=studio.save_image_order)
    shared("studio/images/delete", post=studio.delete_image)
    shared("studio/images/batch", post=studio.batch_images)
    shared("studio/images/file", get=studio.image_file)
    shared("studio/images/details", get=studio.image_details, post=studio.edit_image_details)
    shared("studio/images/replay", post=studio.replay_image)
    shared("studio/images/inherit", get=studio.inherit_image, post=studio.inherit_image)
    shared("studio/images/copy-task", get=studio.image_task_copy, post=studio.image_task_copy)
    shared("studio/images/copy-task/input", get=studio.image_task_copy_input)
    shared("studio/images/refinement", get=studio.refinement_image)
    shared("studio/images/lineage", get=studio.image_lineage)
    shared("studio/images/refinement/detach", post=studio.detach_refinement)
    shared("studio/images/export", get=studio.export_gallery)
    shared("studio/images/thumbnails", post=studio.generate_thumbnails)
    shared("studio/images/metadata-backfill", get=studio.backfill_image_metadata, post=studio.backfill_image_metadata)
    shared("studio/images/storage", get=studio.image_storage, post=studio.image_storage)
    shared("studio/images/character-sheet", post=studio.save_character_sheet)
    shared("studio/videos", get=studio.videos)
    shared("studio/videos/play", post=studio.video_play)
    shared("studio/videos/delete", post=studio.delete_video)
    shared("studio/queue/qq-timeout", post=studio.save_qq_timeout)
    register("anima/lora-order", get=anima.get_lora_order, post=anima.save_lora_order)
    shared("anima/settings", get=anima.get, post=studio.save_anima)
    shared("anima/branches", get=anima.check_branches)

    for family, catalog in studio.lora_families.items():
        if family != "anima":
            path = f"{family}/lora-order"
            register(path, get=catalog.get_lora_order, post=catalog.save_lora_order,
                     name=f"/{plugin_name}/{path}")
