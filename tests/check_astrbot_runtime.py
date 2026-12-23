"""Load an installation ZIP under a temporary AstrBot data root."""

import asyncio
import base64
import hashlib
import importlib
import io
import json
import os
import re
import sys
from argparse import ArgumentParser
from itertools import product
from pathlib import Path
from posixpath import dirname, join, normpath
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

PLUGIN = "astrbot_plugin_comfyui_bridge"


class PluginContext:
    def __init__(self):
        self.routes = set()

    def register_web_api(self, path, handler, methods, description):
        self.routes.update((method, path) for method in methods)


async def check_task_workflow_configs(instance):
    from urllib.parse import unquote

    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request

    route = "studio/workflow/configs"

    async def call(method, path=route, *, query=b"", payload=None):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}

        incoming = Request({"type": "http", "method": method, "path": "/" + path, "headers": [],
                            "query_string": query}, receive)
        with bind_request_context(PluginRequest(incoming, username="test")):
            return await instance.remote_studio.routes[method, path]()

    service = instance.service
    with patch.object(service.client, "node_schemas", side_effect=AssertionError("Unnecessary schema fetch")):
        for name in ("Advanced_Gemma_V40_AstrBot", "Anima_T2I_AstrBot"):
            query = f"workflow={name}&task=1".encode()
            initial = await call("GET", query=query)
            assert initial.status_code == 200, initial.body
            revision = json.loads(initial.body)["revision"]
            payload = {"workflow": name, "name": "任务测试", "revision": revision}
            saved = await call("POST", payload={**payload, "action": "save"})
            assert saved.status_code == 200, saved.body
            apply = {**payload, "action": "apply", "task": True}
            conflict = await call("POST", payload={**apply, "revision": "outdated"})
            assert conflict.status_code == 409, conflict.body
            applied = await call("POST", payload=apply)
            assert applied.status_code == 200, applied.body
            data = json.loads(applied.body)
            assert set(data["settings"]) == {"revision", "branches"}
            assert data["settings"]["branches"]
            assert data["workflow"]["task_inputs"] == instance.studio.task_inputs(service.workflows[name])
            latest = await call("GET", query=query)
            assert json.loads(latest.body)["revision"] == data["settings"]["revision"]
    def schema(method, path):
        assert method == "GET" and path.startswith("/object_info/"), (method, path)
        return {unquote(path.removeprefix("/object_info/")): {"input": {}}}

    for name, path in (("SDXL_Turbo_T2I_AstrBot", "studio/workflow"), ("Anima_T2I_AstrBot", "anima/settings")):
        with patch.object(service.client, "schema_cache", {}), patch.object(service.client, "request", side_effect=schema) as requests:
            opened = await call("GET", path, query=f"name={name}".encode())
            assert opened.status_code == 200, opened.body
            assert requests.await_count > 0
            revision = json.loads(opened.body)["revision"]
            before = requests.await_count
            saved = await call("POST", path, payload={"workflow": name, "revision": revision, "changes": {},
                                                      "branches": {}, "rebuild": False, "positive_prefix": "fixture",
                                                      "use_canvas_seed": False})
            assert saved.status_code == 200, saved.body
            assert requests.await_count == before
            assert json.loads(saved.body)["positive_prefix"] == "fixture"
            if name == "Anima_T2I_AstrBot":
                anima = instance.studio.anima
                revision, graph, _, _ = anima._read()
                service.client.schema_cache.clear()

                async def export(canvas, schemas, graph=graph):
                    assert "easy imageRemBg" in schemas and "PreviewImage" in schemas
                    assert next(node for node in canvas["nodes"] if node["id"] == 124)["mode"] == 0
                    return graph

                with patch.object(anima, "_export", side_effect=export) as converter:
                    toggled = await call("POST", path, payload={
                        "workflow": name, "revision": revision, "branches": {"17": True},
                        "rebuild": True, "update_config": "任务测试",
                    })
                    assert toggled.status_code == 200, toggled.body
                    converter.assert_awaited_once()
                    assert requests.await_count == before
                    assert anima._read()[2]["branches"]["17"] is True
                    assert (await call("POST", path, payload={"revision": revision})).status_code == 409
                latest = json.loads(toggled.body)["revision"]
                original = anima.path.read_bytes()
                anima.editor_snapshot = (latest, 0, {})
                client_module = importlib.import_module(f"data.plugins.{PLUGIN}.bridge.client")
                offline = client_module.ComfyConnectionError("offline")
                with patch.object(service.client, "node_schemas", side_effect=offline):
                    failed = await call("POST", path, payload={
                        "workflow": name, "revision": latest, "branches": {"17": False}, "update_config": "任务测试",
                    })
                assert failed.status_code == 503, failed.body
                assert "尚未保存" in failed.body.decode() and "入队" not in failed.body.decode()
                assert anima.path.read_bytes() == original
    print("PASS: task config apply and Anima branch saves reuse editor schemas without full catalog requests")


async def check_anima_role_refs(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    studio, service = instance.studio, instance.service
    name = "Anima_T2I_AstrBot"
    version = "anima-role-ref-kv-v3.1.safetensors"
    role = "astrbot_role_ref_kv"
    schemas = {
        "LoadImage": {"input": {"required": {"image": [["other.png"]]}}},
        "AnimaRoleRefKVApply": {"input": {"required": {
            "model": ["MODEL"], "vae": ["VAE"], "adapter": [[version]],
            "inject": [["cond only", "both"]], "ref_megapixels": ["FLOAT", {"min": 0.1, "max": 2}],
            "sigma": [["auto", "timestep", "model_sampling"]],
        }, "optional": {"strength": ["FLOAT", {"min": 0, "max": 2}],
                       "image": ["IMAGE"], "pose_image": ["IMAGE"]}}},
    }
    image = io.BytesIO()
    Image.new("RGB", (2, 2)).save(image, "PNG")
    pixels = image.getvalue()
    encoded = base64.b64encode(pixels).decode()

    async def call(method, route, payload=None):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}

        incoming = Request({"type": "http", "method": method, "path": "/" + route, "headers": [],
                            "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username="test")):
            return await instance.remote_studio.routes[method, route]()

    base = service.workflows[name]
    canvas = json.loads(studio.anima.canvas_source().read_bytes())
    adapter_module = importlib.import_module(f"data.plugins.{PLUGIN}.bridge.workflows.anima_role_ref")
    archive_module = importlib.import_module(f"data.plugins.{PLUGIN}.bridge.workflows.workflow_archive")
    legacy = adapter_module.base_anima_canvas(canvas)
    if adapter_module.has_role_ref_canvas(canvas):
        old = next(node for node in legacy["nodes"] if node["id"] == 50)
        old["widgets_values"][1] = 29
        restored = archive_module.preserve_anima_layout(legacy, canvas)
        assert adapter_module.has_role_ref_canvas(restored)
        assert next(node for node in restored["nodes"] if node["id"] == 50)["widgets_values"][1] == 29
    original = base.graph["27"]["inputs"]["model"]
    assert "role_ref_kv" in {row["id"] for row in studio.task_inputs(base)["features"]}
    fields = adapter_module.role_ref_fields(legacy, schemas)
    assert {field["name"] for field in fields.values()} == {"adapter", "inject", "ref_megapixels", "sigma", "strength"}
    overrides = {"overrides": {"518.inject": {"class_type": "AnimaRoleRefKVApply", "value": "both"}}}
    candidate = adapter_module.prepare_role_ref(
        base, legacy, overrides, {"images": {"pose_image": encoded}}, schemas, len(pixels),
    )
    assert candidate.graph[role]["inputs"]["inject"] == "both"
    assert candidate.graph[role]["inputs"]["strength"] == 1
    assert base.graph["27"]["inputs"]["model"] == original
    controlled = type(base)(name, base.graph, base.mapping)
    controlled.graph["131"] = {"class_type": "AnimaLLLiteApply", "inputs": {"model": original}}
    controlled.graph["27"]["inputs"]["model"] = ["131", 0]
    controlled.active.add("131")
    result = adapter_module.prepare_role_ref(
        controlled, legacy, {}, {"images": {"image": encoded}}, schemas, len(pixels),
    )
    assert result.graph[role]["inputs"]["model"] == ["131", 0] and "131" in result.active
    with patch.object(service.client, "node_schemas", return_value=schemas), patch.object(service, "_run") as run:
        options = await call("GET", "studio/queue/role-ref-kv")
        assert options.status_code == 200, options.body
        assert {row["name"] for row in json.loads(options.body)["fields"]} == {"strength"}
        for slots in ((), ("image",), ("pose_image",), ("image", "pose_image")):
            payload = {"workflow": name, "positive": "fixture",
                       "role_ref_kv": {"images": {key: encoded for key in slots}, "fields": {"518.strength": 0.65}}}
            response = await call("POST", "studio/queue", payload)
            assert response.status_code == 200, response.body
            graph = run.call_args.args[1]
            assert (role in graph) == bool(slots)
            if slots:
                inputs = graph[role]["inputs"]
                assert set(inputs) & {"image", "pose_image"} == set(slots)
                assert inputs["strength"] == 0.65 and inputs["model"] == original
                assert graph["27"]["inputs"]["model"] == [role, 0]
                assert run.call_args.kwargs["input_images"] == {f"{role}_{key}": pixels for key in slots}
        response = await call("POST", "studio/queue/command", {
            "command": "/comfy gen --wf t2i fixture --raw", "role_ref_kv": {"images": {"pose_image": encoded}},
        })
        assert response.status_code == 200, response.body
        assert run.call_args.args[1][role]["inputs"]["pose_image"] == [f"{role}_pose_image", 0]
        response = await call("POST", "studio/queue", {"workflow": name, "positive": "fixture",
                              "role_ref_kv": {"images": {"image": encoded}, "fields": {"518.adapter": version}}})
        assert response.status_code == 400, response.body
    print("PASS: Anima Role Ref KV reference combinations, task overrides, legacy configurations and command submission")


async def check_qq_reply_timeout(instance, module):
    from PIL import Image

    service = instance.service
    workflow = service.workflows["SDXL_Turbo_T2I_AstrBot"]
    cached = service.output_dir / "qq-reply-timeout-fixture.png"
    Image.new("RGB", (4, 4)).save(cached)
    complete, notified = asyncio.Event(), asyncio.Event()
    notices = []
    event = SimpleNamespace()

    async def wait(prompt_id, timeout):
        assert prompt_id == "reply-fixture" and timeout is None
        await complete.wait()
        return {"outputs": {workflow.outputs[0]: {"images": [{"filename": cached.name, "type": "output"}]}}}

    async def notify(event, job, message):
        notices.append(message)
        notified.set()

    with (
        patch.object(service.client, "submit", new=AsyncMock(return_value="reply-fixture")),
        patch.object(service.client, "wait", side_effect=wait),
        patch.object(service.client, "download_outputs", new=AsyncMock(return_value=([cached], 1))),
        patch.object(service.client, "delete_queued", new=AsyncMock()) as delete_queued,
        patch.object(module, "monotonic", return_value=float("inf")),
        patch.object(instance, "_notify", side_effect=notify),
        patch.object(instance, "_deliver", new=AsyncMock()) as deliver,
    ):
        job = await service.start("qq-fixture", "delayed sunset", workflow, timeout_seconds=5)
        instance._watch_delivery(event, job)
        await asyncio.wait_for(notified.wait(), 3)
        assert len(notices) == 1 and "仍在后台处理" in notices[0]
        assert job.state == "running" and not job.task.done()
        assert not deliver.called and not delete_queued.called
        complete.set()
        await asyncio.wait_for(asyncio.shield(job.delivery_task), 3)
        assert job.state == "completed" and len(notices) == 1
        deliver.assert_awaited_once_with(event, job)
        delete_queued.assert_not_awaited()
        item = service.image_reviews.details(f"{job.id}:1", "unevaluate")
        assert item["prompts"]["positive"] == ["delayed sunset"]
        assert item["sha256"] and item["generation"]["workflow"] == workflow.name
        assert item["generation"]["samplers"] and item["generation"]["models"]
        with Image.open(cached) as image:
            assert "Steps: " in image.info["parameters"]
            assert json.loads(image.info["astrbot_generation"])["job_id"] == job.id
        service.image_reviews.delete(item["id"], "unevaluate")
    print("PASS: QQ reply timeout preserves generation, full image archive metadata and later delivery")


async def check_h3_final_inputs(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request

    name = "MiniMax_H3_Seed_Final_AstrBot"
    path = instance.service.workflow_dir / (name + ".json")
    before = path.read_bytes()
    capabilities = instance.studio.task_inputs(instance.service.workflows[name])
    assert capabilities["reference"] and not capabilities["negative"] and capabilities["h3_final"]
    settings = {**capabilities["h3_final"], "base_seed": "9007199254740999", "second_seed": "9007199254740997",
                "width": 960, "height": 1632, "steps": 4, "denoise": 0.4}

    async def post(data):
        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode()}
        incoming = Request({"type": "http", "method": "POST", "path": "/studio/queue", "headers": [], "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username="final-test")):
            return await instance.studio.add_jobs()

    with patch.object(instance.service, "_run") as run:
        response = await post({"workflow": name, "positive": "Final scene", "count": 2, "h3_final": settings, "video_duration": 5})
        assert response.status_code == 200, response.body
        await asyncio.sleep(0)
        assert run.call_count == 2
        for call in run.call_args_list:
            job, graph = call.args[:2]
            assert job.seed == 9007199254740999 and graph["16"]["inputs"]["value"] == job.seed
            assert graph["63"]["inputs"]["noise_seed"] == 9007199254740997
            assert graph["61"]["inputs"]["width"] == 960 and graph["62"]["inputs"]["steps"] == 4
            assert graph["5"]["inputs"]["length"] == 124
        response = await post({"workflow": name, "positive": "Final scene", "h3_final": {**settings, "width": 111}})
        assert response.status_code == 400 and run.call_count == 2
    assert path.read_bytes() == before
    print("PASS: H3 final task inputs, exact base/second seeds, dimensions, validation and saved defaults")


async def check_video_duration(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    service = instance.service
    assert all(
        bool(inputs["video_duration"]) == (
            workflow.is_video and not inputs["h3_toolbox"] and not inputs.get("video_tool")
        )
        for workflow in service.workflows.values() if (inputs := instance.studio.task_inputs(workflow))
    )
    image = io.BytesIO()
    Image.new("RGB", (16, 16)).save(image, "PNG")
    reference = base64.b64encode(image.getvalue()).decode()

    async def post(name, **params):
        payload = {"workflow": name, "positive": "Video duration test", **params}

        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}

        incoming = Request({"type": "http", "method": "POST", "path": "/studio/queue", "headers": [],
                            "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username="duration-test")):
            return await instance.studio.add_jobs()

    wan = "WAN22_T2V_AstrBot"
    h3 = "MiniMax_H3_Seed_Hunter_V3_AstrBot"
    with patch.object(service, "_run") as run:
        for name, duration, expected, params in (
            (wan, 5, (81,), {}),
            (wan, None, (49,), {}),
            ("WAN22_I2V_AstrBot", 5, (81,), {"image": reference}),
            ("WAN22_SVI_I2V_AstrBot", 3, (49,), {"image": reference}),
            ("WAN22_Lightning_Long_I2V_AstrBot", 3, (49,), {"image": reference}),
            ("MiniMax_H3_Seed_Hunter_AstrBot", 5, (124,), {}),
            (h3, 6, (), {}),
        ):
            before = service.workflows[name].graph
            if duration is not None:
                params["video_duration"] = duration
            response = await post(name, **params)
            assert response.status_code == 200, response.body
            await asyncio.sleep(0)
            graph = run.call_args.args[1]
            if name == h3:
                assert json.loads(graph["597"]["inputs"]["SlidersState"])["sliders"][5]["value"] == 6
            else:
                classes = {"WanImageToVideo", "EmptyHunyuanLatentVideo", "WanImageToVideoSVIPro",
                           "PainterI2VAdvanced", "PainterLongVideo", "MiniMaxH3ReferenceToVideo"}
                assert tuple(node["inputs"]["length"] for node in graph.values() if node["class_type"] in classes) == expected
            assert service.workflows[name].graph is before
        for invalid in (0, -1, True, None, "5", 100000):
            assert (await post(wan, video_duration=invalid)).status_code == 400
        assert (await post("SDXL_Turbo_T2I_AstrBot", video_duration=5)).status_code == 400
        await instance.studio.change_preset("test:video", "Motion", positive="Wind over the shore")
        assert (await post(h3, preset="Motion", preset_account="test:video")).status_code == 400
        response = await post(wan, preset="Motion", preset_account="test:video", positive="sunset")
        assert response.status_code == 200, response.body
        await asyncio.sleep(0)
        graph = run.call_args.args[1]
        assert all(graph[field.node]["inputs"][field.name] == "Wind over the shore, sunset" for field in service.workflows[wan].positive)
        assert run.call_count == 8
    assert service.workflows[wan].graph["7"]["inputs"]["length"] == 49
    print("PASS: simple queue video duration, prompt presets, invalid inputs and saved workflow isolation")


async def check_h3_toolbox(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request

    service = instance.service
    dual = "MiniMax_H3_Dual_Continuation_AstrBot"
    ph3 = "PH3_Image_Edit_AstrBot"

    async def call(method, route, payload=None, owner="toolbox-test", query=b""):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}
        incoming = Request({"type": "http", "method": method, "path": "/" + route, "headers": [],
                            "query_string": query}, receive)
        with bind_request_context(PluginRequest(incoming, username=owner)):
            return await instance.remote_studio.routes[(method, route)]()

    caps = {name: instance.studio.task_inputs(service.workflows[name])["h3_toolbox"] for name in (dual, ph3)}
    assert set(caps[dual]) == {"references", "settings", "picker", "cut", "join"}
    assert set(caps[ph3]) == {"images"}
    with patch.object(service, "_run") as run:
        for workflow, positive, values, action, delivery in (
            (dual, "A shot", {"settings": {"seconds": 6.5}}, None, "46"),
            (dual, "A draft", {"picker": {"draft_only": True}}, None, "45"),
            (dual, "", {"picker": {"refine_clip": "clip_test", "refine_revision": "revision"}}, None, "46"),
            (dual, "", {"cut": {"video": "demo.mp4"}}, "cut", "6103"),
            (dual, "", {"join": {"output_name": "movie.mp4"}}, "join", "6104"),
            (ph3, "A reference" * 900, {"images": {"media_files": '[{"filename":"fixture.png"}]'}}, None, "62"),
        ):
            payload = {"workflow": workflow, "positive": positive, "h3_toolbox": values}
            if action:
                payload["h3_toolbox_action"] = action
            response = await call("POST", "studio/queue", payload)
            assert response.status_code == 200, response.body
            await asyncio.sleep(0)
            job, graph, outputs = run.call_args.args[:3]
            assert outputs == [delivery]
            if action:
                assert set(graph) == {delivery}
            elif workflow == dual:
                assert run.call_args.kwargs["execution_outputs"] == [delivery, "50"]
                assert graph["50"]["inputs"]["link"] == ["6108", 2]
                assert graph["41"]["inputs"]["template"] == ["40", 0]
                assert graph["41"]["inputs"]["keep_video_refs"] is True
                assert graph["41"]["inputs"]["first_pass"] == ["6010", 0]
                assert 0 <= graph["38"]["inputs"]["seed"] == job.seed <= 1125899906842624
                assert graph["6005:5995"]["inputs"]["noise_seed"] == ["38", 0]
                assert graph["6011:6007"]["inputs"]["noise_seed"] == ["38", 0]
                assert "6103" not in graph and "6104" not in graph
                assert graph["45"]["inputs"]["filename_prefix"] == "videos/h3_dual/pass_1/h3_dual_pass_1"
                assert graph["46"]["inputs"]["filename_prefix"] == "videos/h3_dual/pass_2/h3_dual_pass_2"
                assert not any(graph[node]["inputs"]["save_output"] for node in ("45", "46"))
                assert graph["21"]["inputs"]["seconds"] == values.get("settings", {}).get("seconds", 6)
            else:
                assert graph["24"]["inputs"]["value"] == positive
                assert graph["62"]["inputs"]["filename_prefix"] == f"animes/unevaluate/SFW/ph3_image_edit__{job.id}"
                assert json.loads(graph["65"]["inputs"]["media_files"])[0]["filename"] == "fixture.png"
        assert service.workflows[dual].graph["21"]["inputs"]["seconds"] == 6
        assert service.workflows[ph3].graph["65"]["inputs"]["media_files"] == "[]"
        bad = {"workflow": ph3, "positive": "test", "h3_toolbox": {"images": {"media_files": '[{"filename":"../escape.png"}]'}}}
        assert (await call("POST", "studio/queue", bad)).status_code == 400
        assert (await call("POST", "studio/queue", {"workflow": dual, "h3_toolbox_action": "join",
                      "h3_toolbox": {"join": {"output_name": "../escape.mp4"}}})).status_code == 400
        assert run.call_count == 6
        filename = "MiniMaxH3/detail.safetensors"
        schema = {"LoraLoader": {"input": {"required": {"lora_name": [[filename]]}}}}
        with patch.object(service.client, "node_schemas", return_value=schema):
            listed = await call("GET", "studio/queue/loras", query=f"workflow={dual}".encode())
            assert json.loads(listed.body)["files"] == [filename]
            payload = {"workflow": dual, "h3_toolbox": {"picker": {"refine_clip": "clip_test",
                       "refine_revision": "revision"}}, "h3_loras": [{"id": filename, "strength": 0.7, "target": "second"}]}
            result = await call("POST", "studio/queue", payload)
            assert result.status_code == 200, result.body
            await asyncio.sleep(0)
            graph = run.call_args.args[1]
            assert graph["17"]["inputs"]["lora_1"]["strength"] == 0.7
            assert "lora_1" not in graph["18"]["inputs"]
            assert graph["41"]["inputs"]["keep_video_refs"] is True
            assert run.call_args.kwargs["execution_outputs"] == ["46", "50"]
            assert "lora_1" not in service.workflows[dual].graph["17"]["inputs"]
    route = "studio/h3/toolbox/rpc"
    assert (await call("POST", route, {"method": "GET", "path": "/history"}, owner=None)).status_code == 401
    assert (await call("POST", route, {"method": "GET", "path": "/history"})).status_code == 400
    assert (await call("POST", route, {"method": "GET", "path": "/view?filename=../escape.mp4"})).status_code == 400
    with patch.object(service.client, "request", new=AsyncMock(return_value={"entries": [], "revision": "fixture"})) as request:
        for family in ("h3-dual", "ph3"):
            path = "/astrbot_h3_shared/prompts/" + family
            response = await call("POST", route, {"method": "GET", "path": path})
            assert response.status_code == 200
            request.assert_awaited_with("GET", path, params={})
            body = {"name": "Example", "text": "A prompt", "revision": "fixture"}
            response = await call("POST", route, {"method": "POST", "path": path, "body": body})
            assert response.status_code == 200
            request.assert_awaited_with(
                "POST", path, params={}, payload=body, headers={"Origin": instance.service.client.url},
            )
    print("PASS: native H3 Toolbox task settings, draft/refine routing, PH3 reference, tool isolation and RPC guards")


async def check_refinement_pairs(instance, root):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    review = instance.service.image_reviews
    original, result = root / "detailer-original.png", root / "detailer-result.png"
    Image.new("RGB", (20, 30), "red").save(original)
    Image.new("RGB", (40, 60), "blue").save(result)
    source_id, output_id = "d" * 32, "e" * 32
    review.remember(source_id, "pair-test", "generator", "SFW", [original], [None])
    review.rate(f"{source_id}:1", "favourite")
    origin = review.verify_reference_origin(original.read_bytes(), {"id": f"{source_id}:1", "state": "favourite"})
    review.remember(output_id, "pair-test", "Detailer_V40_AstrBot", "SFW", [result], [None], refinement=origin)

    async def get(identity, username="test"):
        incoming = Request({"type": "http", "method": "GET", "path": "/studio/images/refinement", "headers": [],
                            "query_string": f"id={identity}&original=1".encode()})
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await instance.remote_studio.routes["GET", "studio/images/refinement"]()

    assert (await get(f"{output_id}:1", None)).status_code == 401
    assert (await get("../invalid")).status_code == 400
    review.rate(f"{output_id}:1", "hd")
    response = await get(f"{output_id}:1")
    assert response.status_code == 200, response.body
    assert base64.b64decode(json.loads(response.body)["src"].split(",", 1)[1]) == original.read_bytes()
    assert not any(item["id"] == f"{source_id}:1" for item in review.gallery("", 1)["images"])
    assert [item["id"] for item in review.gallery("", 1, state="hd")["images"]] == [f"{output_id}:1"]
    async def call(method, route, *, query=b"", payload=None, username="test"):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}
        incoming = Request({"type": "http", "method": method, "path": "/" + route, "headers": [],
                            "query_string": query}, receive)
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await instance.remote_studio.routes[method, route]()

    gallery = await call("GET", "studio/images", query=b"state=hd&include_sources=1")
    assert gallery.status_code == 200, gallery.body
    assert any(item.get("refinement_source") for item in json.loads(gallery.body)["images"])
    query = f"id={source_id}:1&state=hd&original=1&digest=1".encode()
    response = await call("GET", "studio/images/file", query=query)
    assert response.status_code == 200, response.body
    origin = {"id": f"{source_id}:1", "state": "hd", "sha256": json.loads(response.body)["sha256"]}
    reference = instance.studio.read_queue_reference({"reference_origin": origin})
    assert reference == original.read_bytes()
    route = "studio/images/refinement/detach"
    payload = {"id": f"{output_id}:1", "state": "hd"}
    lineage_route = "studio/images/lineage"
    assert (await call("GET", lineage_route, query=f"id={output_id}:1".encode(), username=None)).status_code == 401
    assert (await call("GET", lineage_route, query=b"id=../invalid")).status_code == 400
    lineage = await call("GET", lineage_route, query=f"id={output_id}:1".encode())
    assert lineage.status_code == 200, lineage.body
    assert len(json.loads(lineage.body)["edges"]) == 1
    assert (await call("POST", route, payload=payload, username=None)).status_code == 401
    assert (await call("POST", route, payload={"id": "../invalid", "state": "hd"})).status_code == 400
    hidden = await call("POST", route, payload={**payload, "preview_hidden": True})
    assert hidden.status_code == 200, hidden.body
    assert review.details(payload["id"], "hd")["generation"]["refinement"]["preview_hidden"]
    assert len(review.gallery("", 1, state="hd")["images"]) == 1
    shown = await call("POST", route, payload={**payload, "preview_hidden": False})
    assert shown.status_code == 200, shown.body
    response = await call("POST", route, payload=payload)
    assert response.status_code == 200, response.body
    assert len(review.gallery("", 1, state="hd")["images"]) == 2
    inheritance = "studio/images/inherit"
    trace = {
        "id": source_id, "workflow": "generator", "kind": "text_to_image", "prompt_id": "fixture", "seed": 123,
        "seed_fields": [["1", "seed"]],
        "prompt": {
            "1": {"class_type": "KSampler", "inputs": {"seed": 123, "steps": 24, "sampler_name": "euler"}},
            "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
        },
    }
    review.metadata_dir.mkdir(exist_ok=True)
    trace_path = review.metadata_dir / f"{source_id}.json"
    trace_path.write_text(json.dumps(trace), encoding="utf-8")
    assert (await call("POST", inheritance, payload=payload, username=None)).status_code == 401
    response = await call("POST", inheritance, payload=payload)
    assert response.status_code == 200, response.body
    inherited = json.loads(response.body)
    assert inherited["metadata"] == "written", inherited
    assert [row["id"] for row in inherited["stages"]] == [f"{source_id}:1", f"{output_id}:1"]
    params = f"id={output_id}:1&state=hd&stage=1".encode()
    assert (await call("GET", inheritance, query=params, username=None)).status_code == 401
    stage = await call("GET", inheritance, query=params)
    assert stage.status_code == 200, stage.body
    assert json.loads(json.loads(stage.body)["parameters"])["nodes"] == trace["prompt"]

    source_record = review._record(source_id)
    original_path = review._verified_image_path(source_record, 1, "hd")
    hidden_path = root / "deleted-source.png"
    original_path.rename(hidden_path)
    trace_path.unlink()
    with patch.object(instance.service, "_run", new_callable=AsyncMock):
        response = await call("POST", "studio/images/replay", payload={**payload, "stage": 1})
        assert response.status_code == 200, response.body
        identity = json.loads(response.body)["job"]["id"]
        job = instance.service.jobs.pop(identity)
        await job.task
        assert job.workflow == "generator" and job.seed == 123
        assert job.configuration["graph"]["1"]["inputs"]["seed"] == 123
    hidden_path.rename(original_path)
    trace_path.write_text(json.dumps(trace), encoding="utf-8")
    batch = "studio/images/metadata-backfill"
    assert (await call("GET", batch, username=None)).status_code == 401
    assert (await call("POST", batch, payload={}, username=None)).status_code == 401
    initial = await call("POST", batch, payload={})
    assert initial.status_code == 200 and json.loads(initial.body)["running"], initial.body
    await asyncio.wait_for(asyncio.shield(instance.studio.metadata_backfill_task), timeout=20)
    finished = await call("GET", batch)
    progress = json.loads(finished.body)
    assert not progress["running"] and progress["written"] >= 1 and progress["existing"] >= 1, progress
    assert not progress["failed"] and "error" not in progress, progress
    assert review.details(f"{source_id}:1", "hd")["generation"]["samplers"][0]["seed"] == "123"
    response = await call("POST", "studio/images/delete", payload=payload)
    assert response.status_code == 200, response.body
    assert review.read(f"{source_id}:1", True, 1000000, state="hd")[1] != original.read_bytes()
    # Keep later isolated gallery assertions independent.
    review.rate(f"{source_id}:1", "pass", source="hd")
    review.delete(f"{source_id}:1", "pass")

    assets_module = importlib.import_module(f"data.plugins.{PLUGIN}.bridge.reference_images")
    input_dir = root / "storage-fixture" / "input"
    input_dir.mkdir(parents=True)
    assets = assets_module.ReferenceImages(input_dir)
    assets.root.mkdir()
    aliases = [assets.root / f"astrbot_{letter * 32}.png" for letter in "ab"]
    for path in aliases:
        path.write_bytes(original.read_bytes())
    storage = "studio/images/storage"
    with (
        patch.object(instance.service, "reference_images", assets),
        patch.object(review, "reference_images", assets),
        patch.object(instance.service.client, "request", new=AsyncMock(return_value={"queue_running": [], "queue_pending": []})),
    ):
        assert (await call("GET", storage, username=None)).status_code == 401
        assert (await call("POST", storage, payload={"action": "merge"})).status_code == 400
        scanned = await call("POST", storage, payload={"action": "scan"})
        assert scanned.status_code == 200, scanned.body
        await asyncio.wait_for(asyncio.shield(instance.studio.image_storage_task), timeout=20)
        preview = json.loads((await call("GET", storage)).body)
        assert not preview["running"] and preview["duplicates"] == 1 and preview["snapshots"] == 1, preview
        assert preview["duplicate_bytes"] == aliases[0].stat().st_size, preview
        assert (await call("POST", storage, payload={"action": "merge", "scan_id": "stale"})).status_code == 400
        applied = await call("POST", storage, payload={"action": "merge", "scan_id": preview["scan_id"]})
        assert applied.status_code == 200, applied.body
        await asyncio.wait_for(asyncio.shield(instance.studio.image_storage_task), timeout=20)
        outcome = json.loads((await call("GET", storage)).body)
        assert not outcome["running"] and outcome["snapshots"] == 1 and "error" not in outcome, outcome
        assert all(path.read_bytes() == original.read_bytes() for path in aliases)
    print("PASS: Detailer paired HD gallery, independent delete and inherited first-pass replay after removal")
    print("PASS: image storage scan, preview token, old upload paths, and snapshot migration")


async def check_model_catalog(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request
    route = "studio/model-catalog"
    incoming = Request({"type": "http", "method": "GET", "path": "/" + route, "headers": [], "query_string": b""})
    with bind_request_context(PluginRequest(incoming, username=None)):
        assert (await instance.studio.gallery_pages()).status_code == 401
        assert (await instance.studio.task_memory()).status_code == 401
    payload_page = {"key": 'comfy-gallery-page:["images",[["state","hd"]]]', "page": 3}
    async def receive_page():
        return {"type":"http.request", "body":json.dumps(payload_page).encode()}
    page_request = Request({"type":"http", "method":"POST", "path":"/pages", "headers":[], "query_string":b""}, receive_page)
    with bind_request_context(PluginRequest(page_request, username="page-test")):
        assert (await instance.studio.gallery_pages()).status_code == 200
    with bind_request_context(PluginRequest(incoming, username="page-test")):
        assert json.loads((await instance.studio.gallery_pages()).body)["pages"][payload_page["key"]] == 3
    with bind_request_context(PluginRequest(incoming, username=None)):
        assert (await instance.remote_studio.routes["GET", route]()).status_code == 401
    with bind_request_context(PluginRequest(incoming, username="test")):
        response = await instance.remote_studio.routes["GET", route]()
    assert response.status_code == 200, response.body
    data = json.loads(response.body)
    assert len(data["workflows"]) == len(instance.service.workflows)
    for workflow in data["workflows"]:
        assert workflow["models"], workflow["name"]
        assert all("installed" in row and "locations" in row for row in workflow["models"])
    for method in ("GET", "POST"):
        with bind_request_context(PluginRequest(incoming, username=None)):
            assert (await instance.remote_studio.routes[method, "studio/model-downloads"]()).status_code == 401
    with bind_request_context(PluginRequest(incoming, username="test")):
        response = await instance.remote_studio.routes["GET", "studio/model-downloads"]()
        assert json.loads(response.body)["jobs"] == []
    assert ("POST", "studio/model-links/open") not in instance.remote_studio.routes
    links_request = Request({"type": "http", "method": "GET", "path": "/studio/model-links", "headers": [],
                             "query_string": b"workflow=SDXL_Turbo_T2I_AstrBot"})
    with bind_request_context(PluginRequest(links_request, username=None)):
        assert (await instance.studio.model_links.api()).status_code == 401
    with bind_request_context(PluginRequest(links_request, username="test")):
        exported = await instance.studio.model_links.api()
        document = json.loads(exported.body)
        assert exported.status_code == 200 and document["models"]
    payload = {"workflow": document["workflow"], **document["models"][0], "action": "save",
               "revision": document["revision"], "links": ["https://example.com/first", "https://example.com/second"]}
    async def receive_links():
        return {"type": "http.request", "body": json.dumps(payload).encode()}
    posted = Request({"type": "http", "method": "POST", "path": "/studio/model-links", "headers": [], "query_string": b""}, receive_links)
    with bind_request_context(PluginRequest(posted, username="test")):
        assert (await instance.studio.model_links.api()).status_code == 200
    with bind_request_context(PluginRequest(links_request, username="test")):
        updated = json.loads((await instance.studio.model_links.api()).body)
        assert updated["models"][0]["links"] == payload["links"]
    print("PASS: model catalog authentication, all installed workflows and source metadata")


async def check_reverse_history(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    history = instance.service.reverse_history
    pixels = io.BytesIO()
    Image.new("RGB", (40, 60)).save(pixels, "PNG")
    identity = history.save("<b>literal prompt</b>", pixels.getvalue(), "WD14")

    async def call(route, method="GET", query=b"", data=None, username="test"):
        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode()}
        incoming = Request({"type": "http", "method": method, "path": "/" + route, "headers": [],
                            "query_string": query}, receive)
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await instance.remote_studio.routes[method, route]()

    route = "studio/reverse-history"
    for path, method in ((route, "GET"), (route + "/image", "GET"), (route + "/delete", "POST")):
        assert (await call(path, method, username=None)).status_code == 401
    response = await call(route)
    saved = json.loads(response.body)
    assert saved["total"] == 1 and saved["records"][0]["prompt"] == "<b>literal prompt</b>"
    response = await call(route + "/image", query=f"id={identity}&original=1".encode())
    assert response.status_code == 200
    assert base64.b64decode(json.loads(response.body)["src"].split(",", 1)[1]) == pixels.getvalue()
    assert (await call(route, query=b"page=invalid")).status_code == 400
    assert (await call(route + "/delete", "POST", data={"id": "../elsewhere"})).status_code == 400
    assert (await call(route + "/delete", "POST", data={"id": identity})).status_code == 200
    assert history.list()["total"] == 0 and not list(history.root.iterdir())
    print("PASS: reverse history persistence, authentication, original image, deletion and invalid paths")


async def check_drawing_guidance(instance, module):
    from astrbot.api.provider import ProviderRequest
    from astrbot.core.agent.message import Message, TextPart, dump_messages_with_checkpoints

    extras = {}
    event = SimpleNamespace(
        get_message_str=lambda: "请帮我画一只猫", is_admin=lambda: False,
        is_private_chat=lambda: True, set_extra=extras.__setitem__,
    )
    job = SimpleNamespace(id="a" * 32, short_id="a" * 8, kind="text_to_image", state="queued",
                          delivery_state="pending", delivered=False, sent_count=0, paths=[])
    tools = [SimpleNamespace(name=name, active=True) for name in (
        "comfyui_execute", "comfyui_query_wait", "comfyui_list_workflows", "comfyui_reverse_prompt",
    )]
    with patch.object(instance.service, "owner", return_value="guidance-test"), patch.object(
        instance.service, "recent_jobs", return_value=[job]
    ), patch.object(instance.studio, "persona_prompt", return_value="fixture drawing persona"):
        for state in ("queued", "completed"):
            job.state = state
            original = TextPart(text="existing user content")
            req = ProviderRequest(prompt="original user prompt", system_prompt="stable system", func_tool=tools,
                                  contexts=[{"role": "user", "content": "prior turn"}], extra_user_content_parts=[original])
            await instance.drawing_guidance(event, req)
            assert req.system_prompt == "stable system" and req.prompt == "original user prompt"
            assert req.contexts == [{"role": "user", "content": "prior turn"}]
            assert len(req.extra_user_content_parts) == 2 and req.extra_user_content_parts[0] is original
            added = req.extra_user_content_parts[-1]
            assert isinstance(added, TextPart) and added._no_save
            assert all(value in added.text for value in ("fixture drawing persona", job.id, state, "comfyui_reverse_prompt"))
            saved = dump_messages_with_checkpoints([Message(role="user", content=req.extra_user_content_parts)])
            assert saved[0]["content"] == [original.model_dump()]
        req = ProviderRequest(system_prompt="stable system", func_tool=[])
        await instance.drawing_guidance(event, req)
        assert req.system_prompt == "stable system" and "comfyui_execute" in req.extra_user_content_parts[0].text
        assert extras[module.DRAW_REQUEST_KEY]
        event.get_message_str = lambda: "hello"
        req = ProviderRequest(system_prompt="stable system")
        await instance.drawing_guidance(event, req)
        assert not req.extra_user_content_parts and req.system_prompt == "stable system"
        for settings in ({"enabled": False}, {"admin_only": True}):
            with patch.dict(instance.config, settings):
                req = ProviderRequest(system_prompt="stable system", func_tool=tools)
                await instance.drawing_guidance(event, req)
                assert not req.extra_user_content_parts and req.system_prompt == "stable system"
    print("PASS: temporary drawing context, stable system prompt, retained guidance and permission gates")


async def check_queue_details_auth(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request

    async def get(identity, username):
        incoming = Request({"type": "http", "method": "GET", "path": "/studio/queue/details", "headers": [],
                            "query_string": f"id={identity}".encode()})
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await instance.studio.queue_details()
    assert (await get("0" * 32, None)).status_code == 401
    assert (await get("../other", "test")).status_code == 400
    assert (await get("0" * 32, "test")).status_code == 404


async def check_input_picker(instance, root):
    if sys.platform != "win32":
        return
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    library = instance.studio.input_library
    folder = root / "input"
    image = folder / "pose" / "参考图.png"
    image.parent.mkdir(parents=True)
    Image.new("RGB", (2, 2)).save(image)
    request = Request({
        "type": "http", "method": "POST", "path": "/studio/input/pick",
        "headers": [], "query_string": b"",
    })
    with patch.object(library, "root", return_value=folder), patch.object(
        library, "_configured_root", return_value=folder
    ), patch("subprocess.run") as dialog:
        with bind_request_context(PluginRequest(request)):
            assert (await instance.studio.pick_input_file()).status_code == 401
            dialog.assert_not_called()
        with bind_request_context(PluginRequest(request, username="test", plugin_name=PLUGIN)):
            dialog.return_value = CompletedProcess([], 0, stdout=f"{image}\n")
            response = await instance.studio.pick_input_file()
            assert response.status_code == 200, response.body
            assert json.loads(response.body) == {"id": "pose/参考图.png"}
            assert dialog.call_args.args[0][-1] == str(folder)
            dialog.return_value = CompletedProcess([], 0, stdout=f"{root / 'other.png'}\n")
            assert (await instance.studio.pick_input_file()).status_code == 400
            dialog.return_value = CompletedProcess([], 0, stdout="\n")
            assert json.loads((await instance.studio.pick_input_file()).body) == {"cancelled": True}


async def check_queue_loras(instance, root, name):
    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request

    service = instance.service
    studio = instance.studio
    folder = root / "models" / "loras" / "illustrious"
    folder.mkdir(parents=True)
    entries = {
        key: {"id": key, "title": key, "number": number, "category": number[0],
              "filename": f"illustrious/{key}.safetensors", "default_strength": 0.7, "tag": ""}
        for key, number in (("alpha", "C1"), ("beta", "C2"), ("style", "S1"), ("style2", "S2"), ("other", "O1"))
    }

    async def call(method, route, query=b"", data=None):
        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode()}

        incoming = Request({
            "type": "http", "method": method, "path": f"/api/{route}",
            "headers": [], "query_string": query,
        }, receive)
        with bind_request_context(PluginRequest(incoming, username="remote")):
            return await instance.remote_studio.routes[method, route]()

    entries["alpha"].update(tag_presets={"制服": "uniform trigger", "便装": ""},
                            tag_preset="便装")
    options = {"input": {"required": {"lora_name": [[row["filename"] for row in entries.values()]]}}}
    with patch.object(studio.lora_families["illustrious"], "lora_catalog", return_value=entries), patch.object(
        service.client, "request", return_value={"LoraLoader": options}
    ), patch.object(studio.lora_families["illustrious"], "task_catalog", return_value=entries), patch.object(
        studio.lora_families["illustrious"], "generation_catalog", return_value=entries
    ), patch.object(service, "_run") as run:
        catalog = await call("GET", "studio/queue/loras", f"workflow={name}".encode())
        assert catalog.status_code == 200, catalog.body
        assert [row["id"] for row in json.loads(catalog.body)["entries"]] == list(entries)
        assert json.loads(catalog.body)["entries"][0]["tag_presets"] == ["制服", "便装"]
        variants = await studio._queue_lora_variants(service.workflows[name], [{"id": "alpha", "tag_preset": "制服"}],
                                                     False, 1, {})
        assert "uniform trigger" in variants[0].positive_prefix
        assert entries["alpha"]["tag"] == ""
        stacked = [{"id": "alpha", "strength": 0.4}, {"id": "style", "strength": -0.25}]
        response = await call("POST", "studio/queue", data={"workflow": name, "positive": "fixture", "loras": stacked})
        assert response.status_code == 200, response.body
        assert len(json.loads(response.body)["jobs"]) == 1
        identity = json.loads(response.body)["jobs"][0]["id"]
        details = await call("GET", "studio/queue/details", f"id={identity}".encode())
        assert details.status_code == 200, details.body
        config = json.loads(details.body)["configuration"]
        strengths = {(row["model"], row["clip"]) for rows in config["loras"].values() for row in rows}
        assert strengths == {(0.4, 0.4), (-0.25, -0.25)}, strengths
        assert any(row["text"] == "fixture" for row in config["positive"])
        graph = run.call_args.args[1]
        assert graph["astrbot_v40_lora"]["inputs"]["strength_model"] == 0.4
        assert graph["astrbot_v40_lora_2"]["inputs"]["strength_model"] == -0.25
        assert graph["astrbot_v40_lora_2"]["inputs"]["model"] == ["astrbot_v40_lora", 0]
        run.reset_mock()
        response = await call("POST", "studio/queue", data={
            "workflow": name, "positive": "fixture", "lora_sweep": True, "count": 2,
        })
        assert response.status_code == 200, response.body
        jobs = json.loads(response.body)["jobs"]
        assert len(jobs) == 4
        assert jobs[0]["seed"] == jobs[1]["seed"] and jobs[2]["seed"] == jobs[3]["seed"]
        assert [
            row.args[1]["astrbot_v40_lora"]["inputs"]["lora_name"] for row in run.call_args_list
        ] == [entries[key]["filename"] for key in ("alpha", "beta", "alpha", "beta")]
        run.reset_mock()
        response = await call("POST", "studio/queue", data={
            "workflow": name, "positive": "fixture", "lora_sweep": True, "loras": [stacked[1]],
        })
        assert response.status_code == 200, response.body
        assert len(json.loads(response.body)["jobs"]) == 2
        for character, item in zip(("alpha", "beta"), run.call_args_list, strict=True):
            graph = item.args[1]
            assert graph["astrbot_v40_lora"]["inputs"]["lora_name"] == entries["style"]["filename"]
            assert graph["astrbot_v40_lora"]["inputs"]["strength_model"] == -0.25
            assert graph["astrbot_v40_lora_2"]["inputs"]["lora_name"] == entries[character]["filename"]
        run.reset_mock()
        fixed = [stacked[1], {"id": "style2", "strength": 0.6}, {"id": "other", "strength": 0}]
        for characters in ([], [{"id": "C2", "strength": 0.45}]):
            run.reset_mock()
            response = await call("POST", "studio/queue", data={
                "workflow": name, "positive": "fixture", "lora_sweep": True, "count": 2,
                "loras": fixed + characters,
            })
            assert response.status_code == 200, response.body
            expected = ["beta", "beta"] if characters else ["alpha", "beta", "alpha", "beta"]
            jobs = json.loads(response.body)["jobs"]
            assert len(jobs) == len(expected)
            if not characters:
                assert jobs[0]["seed"] == jobs[1]["seed"] and jobs[2]["seed"] == jobs[3]["seed"]
            for character, item in zip(expected, run.call_args_list, strict=True):
                graph = item.args[1]
                for suffix, key, strength in (("", "style", -0.25), ("_2", "style2", 0.6), ("_3", "other", 0)):
                    inputs = graph[f"astrbot_v40_lora{suffix}"]["inputs"]
                    assert inputs["lora_name"] == entries[key]["filename"]
                    assert inputs["strength_model"] == strength
                assert graph["astrbot_v40_lora_4"]["inputs"]["lora_name"] == entries[character]["filename"]
                assert graph["astrbot_v40_lora_4"]["inputs"]["strength_model"] == (0.45 if characters else 0.7)
        run.reset_mock()
        with patch.object(service, "queue_limit_for", return_value=1):
            response = await call("POST", "studio/queue", data={
                "workflow": name, "positive": "fixture", "lora_sweep": True, "loras": [stacked[1]],
            })
        assert response.status_code == 400, response.body
        run.assert_not_called()
        with patch.object(studio.lora_families["illustrious"], "generation_catalog", return_value={"style": entries["style"]}):
            response = await call("POST", "studio/queue", data={
                "workflow": name, "positive": "fixture", "lora_sweep": True, "loras": [stacked[1]],
            })
        assert response.status_code == 400, response.body
        run.assert_not_called()
        run.reset_mock()
        invalid = await call("POST", "studio/queue", data={
            "workflow": name, "positive": "fixture", "loras": [{"id": "alpha", "strength": 101}],
        })
        assert invalid.status_code == 400
        run.assert_not_called()
        await check_command_controls(instance, root, name, call, run)


async def check_command_controls(instance, root, name, call, run):
    from PIL import Image

    studio = instance.studio
    (root / "input").mkdir(exist_ok=True)
    with io.BytesIO() as buffer:
        Image.new("RGB", (2, 2)).save(buffer, "PNG")
        image = buffer.getvalue()
    supplied = {"any": {"type": "canny", "mode": "preprocess", "image": base64.b64encode(image).decode()}}
    schemas = {
        "LoadImage": {}, "ControlNetApplyAdvanced": {}, "PreviewImage": {},
        "ControlNetLoader": {"input": {"required": {"control_net_name": [["control-lora-canny-rank256.safetensors"]]}}},
        "AIO_Preprocessor": {"input": {"optional": {"preprocessor": [["none", "CannyEdgePreprocessor"]]}}},
    }
    presets = [{"name": "fixture", "positive": "fixture", "negative": ""}]
    schemas["LoraLoader"] = {"input": {"required": {"lora_name": [[
        f"illustrious/{key}.safetensors" for key in ("alpha", "beta", "style", "style2", "other")
    ]]}}}
    resolution = "studio/queue/command/workflow"
    with patch.dict(instance.service.selections, {"studio:remote": name}):
        for command, wanted in (
            ("/comfy gen subject", name),
            ('/comfy gen --wf="v40" subject', name),
            ("/comfy lora sweep-loras --wf v40 subject", name),
            ("/comfy sweep presets --wf v40 --lora C1", name),
            ("/comfy gen --wf t2i fixture", instance.service.resolve("studio:remote", "t2i").name),
            ("/comfy gen --wf v40 --help", None),
            ("/comfy lora --wf v40 list", None),
        ):
            response = await call("POST", resolution, data={"command": command, "has_reference": False})
            assert response.status_code == 200, response.body
            assert json.loads(response.body)["workflow"] == wanted
    with patch.object(instance.service.client, "node_schemas", return_value=schemas), patch.object(
        studio, "preset_rows", return_value=presets
    ):
        for command, count in (
            ("/comfy gen --wf v40 fixture", 1),
            ("/comfy sweep lora --wf v40 fixture", 2),
            ("/comfy sweep presets --wf v40 --lora C1", 1),
        ):
            run.reset_mock()
            response = await call("POST", "studio/queue/command", data={
                "command": command, "account": "fixture", "controlnets": supplied,
            })
            assert response.status_code == 200, response.body
            assert json.loads(response.body)["queued"]
            assert run.call_count == count
            for submitted in run.call_args_list:
                graph = submitted.args[1]
                assert graph["165"]["inputs"]["image"] == ["172", 0]
                assert submitted.kwargs["control_sources"]["any"]["data"] == image
                assert submitted.kwargs["control_outputs"] == {"any": "astrbot_controlnet_any"}
        run.reset_mock()
        rejected = await call("POST", "studio/queue/command", data={
            "command": "/comfy gen --wf sdxl fixture", "controlnets": supplied,
        })
        assert rejected.status_code == 400
        run.assert_not_called()


async def check_gallery_export(instance, root):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    result = io.BytesIO()
    Image.new("RGB", (2, 2)).save(result, "PNG")
    pixels = result.getvalue()
    reviews = instance.service.image_reviews
    for state in ("favourite", "pass", "unevaluate", "hd", "repair"):
        file = reviews._path(state) / "NSFW" / "自定义" / "原图.png"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(pixels)
        if state == "hd":
            os.utime(file, (300, 300))
    source = root / "original.png"
    source.write_bytes(pixels)
    job = "a" * 32
    reviews.remember(job, "test", "test", "SFW", [source], [None])
    reviews.rate(f"{job}:1", "favourite")
    control_archive = instance.studio._control_archive()
    control_files = {}
    for index, state in enumerate(("favourite", "pass", "unevaluated")):
        control = control_archive.record(job, "any", index, pixels, control_type="canny")
        asset_id = control["asset_id"]
        if state != "unevaluated":
            control_archive.rate(asset_id, state)
        control_files[state] = f"{asset_id}.png"

    async def export(kind, state, username="test"):
        route = "studio/images/export"
        incoming = Request({
            "type": "http", "method": "GET", "path": f"/api/{route}", "headers": [],
            "query_string": f"kind={kind}&state={state}".encode(),
        })
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await instance.remote_studio.routes["GET", route]()

    for kind, states in (("images", ("favourite", "pass", "unevaluate", "hd", "repair")), ("controls", control_files)):
        for state in states:
            response = await export(kind, state)
            assert response.status_code == 200, getattr(response, "body", "")
            payload = b"".join([chunk async for chunk in response.body_iterator])
            assert len(payload) == int(response.headers["content-length"])
            assert response.headers["content-disposition"] == f'attachment; filename="astrbot-{kind}-{state}.zip"'
            expected = {control_files[state]} if kind == "controls" else {"NSFW/自定义/原图.png"}
            if kind == "images" and state == "favourite":
                expected.add(f"SFW/test__{job}_0001.png")
            with ZipFile(io.BytesIO(payload)) as archive:
                assert set(archive.namelist()) == expected
                assert all(archive.read(name) == pixels for name in expected)
    assert (await export("images", "favourite", username=None)).status_code == 401
    assert (await export("images", "..")).status_code == 400
    assert (await export("invalid", "favourite")).status_code == 400
    workflow = instance.service.resolve("test", "v40").name
    for state in ("favourite", "pass", "unevaluate", "hd", "repair"):
        manual = reviews._path(state) / "NSFW" / "自定义" / "原图.png"
        identity = reviews._manual_item(state, manual.relative_to(reviews._path(state)), manual.stat())["id"]
        for mode in ("direct", "preprocess"):
            binding = {"type": "canny", "mode": mode, "gallery": {"id": identity, "state": state}}
            bindings, sources, archive = instance.studio.prepare_controls(workflow, {"any": binding})
            assert bindings["any"]["mode"] == mode
            assert sources["any"]["data"] == pixels and sources["any"]["label"] == "原图.png"
            assert sources["any"]["kind"] == "gallery" and (archive is not None) == (mode == "preprocess")
    binding["gallery"]["state"] = "pass"
    try:
        instance.studio.prepare_controls(workflow, {"any": binding})
    except ValueError:
        pass
    else:
        raise AssertionError("ControlNet accepted an image from a different gallery")
    control_archive.record(job, "lllite", 0, pixels, control_type="depth")
    for control_type in ("canny", "depth"):
        page = control_archive.list("unevaluated", 1, 1, control_type=control_type)
        assert page["total"] == 1 and page["assets"][0]["type"] == control_type
    (reviews._path("pass") / "NSFW" / "自定义" / "原图.png").unlink()
    assert (await export("images", "pass")).status_code == 400

    async def batch(data, username="test"):
        route = "studio/images/batch"

        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode()}

        incoming = Request({"type": "http", "method": "POST", "path": f"/api/{route}", "headers": [],
                            "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await instance.remote_studio.routes["POST", route]()

    payload = {"kind": "images", "source": "favourite", "action": "move", "destination": "repair"}
    assert (await batch({**payload, "ids": [f"{job}:1", f"{job}:1"]})).status_code == 400
    assert (await batch({**payload, "ids": [f"{job}:1"]}, username=None)).status_code == 401
    moved = json.loads((await batch({**payload, "ids": [f"{job}:1", "missing:1"]})).body)
    assert moved["completed"] == [f"{job}:1"] and [row["id"] for row in moved["failed"]] == ["missing:1"]
    assert reviews.read(f"{job}:1", True, 1000000, state="repair")[1] == pixels
    deleted = json.loads((await batch({"kind": "images", "source": "repair", "action": "delete", "ids": [f"{job}:1"]})).body)
    assert deleted == {"completed": [f"{job}:1"], "failed": []}
    pose = control_archive.record(job, "openpose", 0, pixels, control_type="openpose")["asset_id"]
    payload = {"kind": "controls", "source": "unevaluated", "ids": [pose]}
    moved = json.loads((await batch({**payload, "action": "move", "destination": "favourite"})).body)
    assert moved == {"completed": [pose], "failed": []}
    stale = json.loads((await batch({**payload, "action": "delete"})).body)
    assert not stale["completed"] and stale["failed"][0]["id"] == pose
    assert control_archive.lookup(pose)["state"] == "favourite"
    removed = json.loads((await batch({**payload, "source": "favourite", "action": "delete"})).body)
    assert removed == {"completed": [pose], "failed": []}
    print("PASS: image batch operations report per-item failures and reject stale control states")


async def check_controlnet_profiles(instance, root, name):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    route = "studio/controlnet/profiles"
    query = f"workflow={name}&branch=any".encode()

    async def call(method, data=None, user="test", endpoint=route):
        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode()}

        incoming = Request({
            "type": "http", "method": method, "path": f"/api/{endpoint}", "headers": [], "query_string": query,
        }, receive)
        with bind_request_context(PluginRequest(incoming, username=user)):
            return await instance.remote_studio.routes[method, endpoint]()

    schemas = {
        "LoadImage": {}, "ControlNetApplyAdvanced": {}, "PreviewImage": {},
        "ControlNetLoader": {
            "input": {"required": {"control_net_name": [["test\\tile.safetensors", "test\\tile-alt.safetensors"]]}},
        },
        "AIO_Preprocessor": {"input": {"optional": {"preprocessor": [["none", "TilePreprocessor"]]}}},
    }
    with patch.object(instance.service.client, "node_schemas", return_value=schemas):
        assert (await call("GET", user=None)).status_code == 401
        initial = json.loads((await call("GET")).body)
        assert initial["models"] == ["test/tile.safetensors", "test/tile-alt.safetensors"]
        assert initial["preprocessors"] == ["TilePreprocessor"] and not initial["profiles"]
        row = {
            "label": "Tile", "type": "tile", "model": "test/tile.safetensors", "preprocessor": "TilePreprocessor",
            "resolution": 768, "strength": 1.25, "start_percent": 0, "end_percent": 0.55,
        }
        filtered = {"workflow": name, "branch": "any", "profile": row, "revision": initial["revision"]}
        bad = await call("POST", {**filtered, "profile": {**row, "model": "missing.safetensors"}})
        assert bad.status_code == 400
        created = await call("POST", filtered)
        assert created.status_code == 200, created.body
        first = json.loads(created.body)
        assert (await call("POST", filtered)).status_code == 409
        request = {**filtered, "profile": {
            **row, "label": "Tile Direct", "preprocessor": "", "model": "test/tile-alt.safetensors",
        }, "revision": first["revision"]}
        second = json.loads((await call("POST", request)).body)
        assert second["capabilities"]["any"]["types"] == ["tile"]
        path = instance.studio.controlnet_profiles_path
        assert path.is_relative_to(root) and len(json.loads(path.read_bytes())["profiles"]) == 2
        png = io.BytesIO()
        Image.new("RGB", (2, 2)).save(png, "PNG")
        binding = {"type": "tile", "mode": "direct", "image": base64.b64encode(png.getvalue()).decode()}
        resolved, _, _ = instance.studio.prepare_controls(name, {"any": binding})
        assert resolved["any"]["profile"]["id"] == first["id"]
        with patch.object(instance.service, "_run") as run:
            queued = await call("POST", {
                "workflow": name, "positive": "fixture",
                "controlnets": {"any": {**binding, "profile": first["id"], "mode": "preprocess"}},
            }, endpoint="studio/queue")
            assert queued.status_code == 200, queued.body
            graph = run.call_args.args[1]
            assert graph["178"]["inputs"]["control_net_name"] == "test\\tile.safetensors"
            assert graph["165"]["inputs"]["strength"] == 1.25
            assert graph["172"]["inputs"]["resolution"] == 768
            assert run.call_args.kwargs["control_outputs"] == {"any": "astrbot_controlnet_any"}
        binding["profile"] = second["id"]
        resolved, _, _ = instance.studio.prepare_controls(name, {"any": binding})
        assert resolved["any"]["profile"]["model"] == "test/tile-alt.safetensors"
        try:
            instance.studio.prepare_controls(name, {"any": {**binding, "mode": "preprocess"}})
        except ValueError:
            pass
        else:
            raise AssertionError("A direct-only ControlNet profile accepted preprocess")
        for saved in (second, first):
            removed = await call("POST", {
                **filtered, "id": saved["id"], "profile": None, "revision": second["revision"],
            })
            assert removed.status_code == 200, removed.body
            second = json.loads(removed.body)
        assert second["capabilities"]["any"]["types"] == ["canny", "depth"]


async def check_shared_gallery_order(instance, context):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    studio, remote = instance.studio, instance.remote_studio
    order_route, images_route = "studio/images/order", "studio/images"
    state = "video_resources/characters"
    query = f"state={state}"
    reviews = instance.service.image_reviews
    folder = reviews.root / state / "SFW"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(3):
        path = folder / f"order_{index}.png"
        Image.new("RGB", (2, 2)).save(path)
        os.utime(path, (100 + index, 100 + index))
    original = [row["id"] for row in reviews.gallery(None, 1, state=state)["images"]]
    legacy = reviews.order_dir / hashlib.sha256(b"remote").hexdigest() / "video_resources__characters.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps(original[::-1]), encoding="utf-8")

    async def embedded(handler, route=order_route, *, sort=None, payload=None, username="admin"):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}

        method = "GET" if payload is None else "POST"
        path = f"/{PLUGIN}/{route}"
        assert (method, path) in context.routes
        params = query if sort is None else f"{query}&sort={sort}"
        incoming = Request({"type": "http", "method": method, "path": path, "headers": [],
                            "query_string": params.encode()}, receive)
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await handler()

    app = web.Application(middlewares=[remote.authorize])
    for method, route in (("GET", order_route), ("GET", images_route), ("POST", order_route)):
        assert (method, route) in remote.routes
        app.router.add_route(method, f"/api/{route}", remote._api)
    remote.token = "test-multi-device-gallery-order"
    try:
        async with TestClient(TestServer(app)) as client:
            headers = {"Authorization": f"Bearer {remote.token}"}
            url = f"/api/{order_route}?{query}"
            assert (await client.get(url)).status == 401
            assert (await embedded(studio.image_order, username=None)).status_code == 401
            first = await (await client.get(url, headers=headers)).json()
            assert first["sort"] == "custom" and first["revision"]
            status = await embedded(studio.image_order)
            assert status.headers["cache-control"] == "no-store"
            assert json.loads(status.body) == first
            images = await embedded(studio.images, images_route, sort="custom")
            assert [row["id"] for row in json.loads(images.body)["images"]] == original[::-1]

            response = await client.post(url, json={
                "state": state, "id": original[0], "anchor": original[-1], "placement": "before",
            }, headers=headers)
            assert response.status == 200, await response.text()
            changed = json.loads((await embedded(studio.image_order)).body)
            assert changed["revision"] != first["revision"] and changed["sort"] == "custom"
            images = await embedded(studio.images, images_route, sort="custom")
            expected = [original[0], *original[:0:-1]]
            assert [row["id"] for row in json.loads(images.body)["images"]] == expected

            for sort in ("newest", "custom"):
                response = await embedded(studio.save_image_order, payload={"state": state, "sort": sort})
                assert response.status_code == 200, response.body
                status = await (await client.get(url, headers=headers)).json()
                assert status["sort"] == sort
                images = await (await client.get(f"/api/{images_route}?{query}&sort={sort}", headers=headers)).json()
                assert [row["id"] for row in images["images"]] == (expected if sort == "custom" else original)
    finally:
        remote.token = ""


async def check_video_tools(instance, root):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    service, studio = instance.service, instance.studio
    motion = "MiniMax_H3_Motion_Transfer_AstrBot"
    depth = "Video_Depth_AstrBot"
    assert [row["id"] for row in studio.task_inputs(service.workflows[motion])["video_tool"]["slots"]] == [
        "rgb", "depth", "image1", "image2", "image3",
    ]
    assert "studio/queue/video-source" in {path for method, path in instance.remote_studio.routes if method == "POST"}

    async def queue(data):
        async def receive():
            return {"type": "http.request", "body": json.dumps(data).encode()}
        incoming = Request({"type": "http", "method": "POST", "path": "/studio/queue", "headers": [],
                            "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username="test")):
            return await studio.add_jobs()

    image = io.BytesIO()
    Image.new("RGB", (2, 2)).save(image, "PNG")
    image = image.getvalue()
    uploaded = "astrbot_bridge/astrbot_video_" + "a" * 64 + ".mp4"
    video = root / "gallery.mp4"
    video.write_bytes(b"\0\0\0\x18ftypisom")
    selection = {"source": "comfyui", "name": "gallery.mp4", "version": "123"}
    media = {"rgb": selection, "depth": uploaded, "image1": {"image": base64.b64encode(image).decode()},
             "image2": {"id": "gallery", "state": "favourite"}}
    with (
        patch.object(service, "_run") as run,
        patch.object(service.video_library, "file", return_value=video),
        patch.object(service.image_reviews, "read", return_value=("gallery.png", image)) as read,
        patch.object(service.client, "upload_video", new=AsyncMock(return_value=uploaded)) as upload_video,
        patch.object(service.client, "upload_image", new=AsyncMock(side_effect=["first.png", "second.png"])),
    ):
        missing = await queue({"workflow": motion, "video_sources": {"rgb": selection}})
        assert missing.status_code == 400 and not run.called and not upload_video.called
        added = await queue({"workflow": motion, "video_sources": media})
        assert added.status_code == 200, added.body
        graph = run.call_args.args[1]
        assert graph["5402"]["inputs"]["video"] == graph["6542"]["inputs"]["video"] == uploaded
        assert graph["264"]["inputs"]["image"] == "first.png" and graph["6406"]["inputs"]["image"] == "second.png"
        read.assert_called_once_with("gallery", True, service.client.max_image_bytes, state="favourite")
        added = await queue({"workflow": depth, "video_sources": {"source": uploaded},
                             "depth_method": "video_depth_anything"})
        assert added.status_code == 200, added.body
        assert run.call_args.args[2] == ["134"] and "126" not in run.call_args.args[1]
    print("PASS: video task media validation, gallery selection, upload binding and depth method override")


async def check(root, archive, core, *, anima_workspace=None, anima_schemas=None):
    os.environ["ASTRBOT_ROOT"] = str(root)
    plugins = root / "data" / "plugins"
    with ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        bundle.extractall(plugins)
    sys.path[:0] = [str(root), str(core)]
    module = importlib.import_module(f"data.plugins.{PLUGIN}.main")
    validate_presets = importlib.import_module(f"data.plugins.{PLUGIN}.bridge.studio.studio_settings").validate_presets
    for state in ("favourite", "pass", "unevaluate", "hd"):
        row = {"name": "gallery preview", "positive": "fixture", "negative": "", "preview": f"manual:{state}:abc:12:example.png"}
        assert validate_presets([row]) == [row]
    try:
        validate_presets([{"name": "invalid", "positive": "fixture", "preview": "manual:other:abc:12:example.png"}])
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid preview gallery accepted")
    plugin = plugins / PLUGIN
    assert Path(module.__file__).is_relative_to(plugin)
    from astrbot.dashboard.services.plugin_page_service import PluginPageService

    page_service = PluginPageService(SimpleNamespace(plugin_store_path=plugins))
    pages = await page_service.discover_plugin_pages(SimpleNamespace(root_dir_name=PLUGIN, reserved=False))
    assert [page.name for page in pages] == ["workbench"]
    remote_studio = importlib.import_module(f"data.plugins.{PLUGIN}.bridge.studio.remote_studio")
    assert remote_studio.VIEW == plugin / "views" / "workbench"
    assert all((remote_studio.VIEW / asset).is_file() for asset in remote_studio.ASSETS)
    for asset in remote_studio.ASSETS:
        if Path(asset).suffix not in {".js", ".mjs"}:
            continue
        imports = re.findall(r'''(?:from\s*|import\s*\(\s*|import\s*)["'](\.{1,2}/[^"']+)["']''', (remote_studio.VIEW / asset).read_text(encoding="utf-8"))
        for dependency in imports:
            dependency = dependency.split("?", 1)[0].split("#", 1)[0]
            assert normpath(join(dirname(asset), dependency)) in remote_studio.ASSETS, (asset, dependency)
    schema = json.loads((plugin / "_conf_schema.json").read_text(encoding="utf-8"))
    config = module.AstrBotConfig(config_path=str(root / "plugin-config.json"), schema=schema)
    for key, value in {"anima_workspace": str(root), "remote_studio_enabled": False}.items():
        config[key] = value
        for group, section in schema.items():
            if section["type"] == "object" and key in section["items"]:
                config[group][key] = value
    context = PluginContext()
    instance = module.ComfyUIBridge(context, config)
    try:
        await instance.initialize()
        service = instance.service
        assert service.data_dir.is_relative_to(root)
        assert not service.errors, service.errors
        await check_h3_final_inputs(instance)
        await check_video_duration(instance)
        await check_video_tools(instance, root)
        await check_krea2_tasks(instance, root)
        await check_h3_toolbox(instance)
        await check_refinement_pairs(instance, root)
        await check_model_catalog(instance)
        await check_reverse_history(instance)
        await check_qq_reply_timeout(instance, module)
        await check_drawing_guidance(instance, module)
        assert len(service.workflows) == len(list((plugin / "workflows").glob("*.json")))
        assert ("GET", f"/{PLUGIN}/studio/images") in context.routes
        assert ("GET", "studio/images") in instance.remote_studio.routes
        assert ("POST", f"/{PLUGIN}/studio/input/pick") in context.routes
        assert ("POST", "studio/input/pick") not in instance.remote_studio.routes
        await check_input_picker(instance, root)
        await check_queue_details_auth(instance)
        assert ("GET", f"/{PLUGIN}/studio/queue/loras") in context.routes
        await check_queue_loras(instance, root, module.ADVANCED_V40_WORKFLOW)
        assert ("GET", f"/{PLUGIN}/studio/images/export") in context.routes
        await check_gallery_export(instance, root)
        await check_shared_gallery_order(instance, context)
        assert ("GET", f"/{PLUGIN}/studio/controlnet/profiles") in context.routes
        assert ("POST", f"/{PLUGIN}/studio/controlnet/profiles") in context.routes
        await check_controlnet_profiles(instance, root, module.ADVANCED_V40_WORKFLOW)
        await check_h3_media(instance, root)
        await check_detailer_features(instance)
        await check_anima_detailer(instance)
        if anima_workspace and anima_schemas:
            await check_anima_features(instance, anima_workspace, anima_schemas)
        assert (plugin / "user docs" / "MINIMAX_H3_SEED_HUNTER.md").is_file()
        with patch.object(service, "_run") as run:
            result = await instance.run_remote_command("/comfy gen --wf h3 --seed 1000 A fox --raw", "", None)
            assert result["queued"]
            assert run.call_args.args[2] == ["15", "35", "55"]
            assert run.call_args.args[1]["16"]["inputs"]["value"] == 1000
            response = await instance.run_remote_command("/comfy gen --wf h3-final --seed 2000 A fox --raw", "", None)
            assert response["queued"] and run.call_args.args[2] == ["67"]
            assert run.call_args.args[1]["16"]["inputs"]["value"] == 2000
            response = await instance.run_remote_command("/comfy gen --wf h3-v3 --seed 3000 A fox --raw", "", None)
            assert response["queued"] and run.call_args.args[2] == ["18", "134", "144"]
            graph = run.call_args.args[1]
            assert graph["16"]["inputs"]["seed"] == 3000
            assert graph["365"]["inputs"]["prompt"] == "A fox"
        await check_anima_role_refs(instance)
        await check_task_workflow_configs(instance)
        print(f"Loaded {len(service.workflows)} workflows and {len(context.routes)} web routes.")
    finally:
        await instance.terminate()


async def check_h3_media(instance, root):
    from astrbot.api.web import PluginRequest, bind_request_context
    from starlette.requests import Request

    async def call(route, payload=None, method="POST", username="test"):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}
        incoming = Request({
            "type": "http", "method": method, "path": "/api/" + route,
            "headers": [(b"authorization", b"Bearer test-session")], "query_string": b"",
        }, receive)
        with bind_request_context(PluginRequest(incoming, username=username)):
            return await instance.remote_studio.routes[(method, route)]()

    service = instance.service
    source = service.workflows["MiniMax_H3_Seed_Hunter_V3_AstrBot"].graph["416"]["inputs"]["media_state"]
    response = await call("studio/regional/presets", method="GET")
    assert response.status_code == 200, response.body
    preset_catalog = json.loads(response.body)
    regional = {"base_strength": 1, "regions": [{"text": text, "strength": 1} for text in ("Red fox", "Green tree", "Blue bird")]}
    response = await call("studio/regional/presets", {"name": "RGB subjects", "preset": regional, "revision": preset_catalog["revision"]})
    assert response.status_code == 200 and json.loads(response.body)["presets"]["RGB subjects"] == regional, response.body
    response = await call("studio/regional/presets", {"name": "RGB subjects", "preset": None, "revision": preset_catalog["revision"]})
    assert response.status_code == 409
    assert (await call("studio/regional/presets", method="GET", username=None)).status_code == 401
    preset_path = service.data_dir / "regional_prompt_presets.json"
    saved_presets = preset_path.read_bytes()
    invalid_presets = json.dumps({"version": 1, "presets": {"": regional}}).encode()
    preset_path.write_bytes(invalid_presets)
    assert (await call("studio/regional/presets", method="GET")).status_code == 400
    assert preset_path.read_bytes() == invalid_presets
    preset_path.write_bytes(saved_presets)
    from PIL import Image

    rgb = io.BytesIO()
    Image.new("RGB", (12, 8), "white").save(rgb, "PNG")
    regional = {**regional, "mask": base64.b64encode(rgb.getvalue()).decode()}
    with patch.object(service, "_run") as regional_run:
        for pre, post, second in ((False, False, False), (True, False, False), (False, True, False), (False, False, True), (True, True, True)):
            sampling = {"hires_pre": pre, "hires_post": post, "second_sampler": second}
            response = await call("studio/queue", {"workflow": "Advanced_Gemma_V40_AstrBot", "positive": "Scene", "sampling": sampling})
            assert response.status_code == 200, response.body
            graph = regional_run.call_args.args[1]
            assert ("109" in graph) == pre and ("110" in graph) == post and ("81" in graph) == second
        response = await call("studio/queue/command", {"command": "/comfy gen --wf v40 Scene --raw", "sampling": sampling})
        assert response.status_code == 200 and "81" in regional_run.call_args.args[1], response.body
        for pre, post in ((False, False), (True, False), (False, True), (True, True)):
            response = await call("studio/queue", {"workflow": "Advanced_Gemma_V40_AstrBot", "positive": "Scene", "upscale": {"pre": pre, "post": post}})
            assert response.status_code == 200, response.body
            graph = regional_run.call_args.args[1]
            assert ("126" in graph) == pre and ("130" in graph) == post
        response = await call("studio/queue/command", {"command": "/comfy gen --wf v40 Scene --raw", "upscale": {"pre": True, "post": True}})
        assert response.status_code == 200 and "130" in regional_run.call_args.args[1], response.body
        for route, data in (
            ("studio/queue", {"workflow": "Advanced_Gemma_V40_AstrBot", "positive": "Three subjects", "count": 2}),
            ("studio/queue/command", {"command": "/comfy gen --wf v40 --seed 42 Three subjects --raw", "account": ""}),
        ):
            response = await call(route, {**data, "regional": regional})
            assert response.status_code == 200, response.body
            assert "51" in regional_run.call_args.args[1]
            assert regional_run.call_args.args[1]["5"]["inputs"]["populated_text"] == "Green tree"
            assert set(regional_run.call_args.kwargs["input_images"]) == {"1", "2", "3"}
        response = await call("studio/queue", {"workflow": "Advanced_Gemma_V40_AstrBot", "positive": "No regions", "regional": None})
        assert response.status_code == 200 and "51" not in regional_run.call_args.args[1], response.body
        before = regional_run.call_count
        response = await call("studio/queue", {"workflow": "SDXL_Turbo_T2I_AstrBot", "positive": "Test", "regional": regional})
        assert response.status_code == 400 and regional_run.call_count == before
    family = type(instance.studio.lora_families["illustrious"])(
        SimpleNamespace(config={"anima_workspace": str(root / "fast-lora")}, data_dir=root), "illustrious", "Test")
    model = family.workspace / "models/loras/illustrious/C/test.safetensors"
    model.parent.mkdir(parents=True)
    header = json.dumps({"__metadata__": {"modelspec.architecture": "sdxl"}, "lora_up.weight": {}}).encode()
    model.write_bytes(len(header).to_bytes(8, "little") + header + b"weights")
    with patch.object(family, "_lora_sha256", side_effect=AssertionError("task list must not hash weights")):
        fast = family.task_catalog()
    full = family.lora_catalog()
    assert [(x["id"], x["number"], x["default_strength"]) for x in fast.values()] == [
        (x["id"], x["number"], x["default_strength"]) for x in full.values()]
    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (2, 2)).save(png, "PNG")
    archive = instance.studio._control_archive()
    asset = archive.record("d" * 32, "openpose", 1, png.getvalue(), control_type="openpose")
    response = await call("studio/control-assets", {"id": asset["asset_id"], "name": "Renamed pose"})
    assert response.status_code == 200 and json.loads(response.body)["asset"]["name"] == "Renamed pose.png", response.body
    response = await call("studio/control-assets", {"id": asset["asset_id"], "delete": True}, username=None)
    assert response.status_code == 401
    response = await call("studio/control-assets", {"id": asset["asset_id"], "delete": True})
    assert response.status_code == 200, response.body
    response = await call("studio", method="GET")
    descriptions = json.loads(response.body)["workflows"]
    for row in descriptions:
        workflow = service.workflows[row["name"]]
        inputs = row["task_inputs"]
        assert inputs["positive"] == bool(workflow.positive)
        assert inputs["negative"] == bool(workflow.negative)
        assert inputs["presets"] == (inputs["positive"] and not inputs["h3_prompt"] and not inputs["h3_toolbox"])
        if inputs["reference"] and not inputs.get("prompt_from_reference"):
            assert workflow.image_inputs or workflow.name == "Anima_I2I_AIO_AstrBot" or (
                workflow.name.startswith("MiniMax_H3") and "5" in workflow.active)
        print("Task inputs:", row["name"], json.dumps(inputs, ensure_ascii=False))
    template_route = "studio/h3/prompt-templates"
    assert (await call(template_route, method="GET", username=None)).status_code == 401
    assert (await call(template_route, {}, username=None)).status_code == 401
    response = await call(template_route, method="GET")
    assert response.status_code == 200, response.body
    catalog = json.loads(response.body)
    assert catalog["templates"] == {}
    template = {"prompt": '  summary:\n<Picture 1> says "--seed 42"\n', "mode": "ref2va"}
    payload = {"name": " 多图模板 ", "template": template, "revision": catalog["revision"]}
    response = await call(template_route, payload)
    assert response.status_code == 200, response.body
    saved = json.loads(response.body)
    assert saved["templates"] == {"多图模板": template}
    assert json.loads((service.data_dir / "h3_prompt_templates.json").read_text("utf-8"))["templates"] == saved["templates"]
    response = await call(template_route, method="GET")
    assert json.loads(response.body) == saved
    incoming = {"version": 1, "templates": {"多图模板": {"prompt": "Changed", "mode": "auto"}, "导入模板": template},
                "replace": False, "revision": saved["revision"]}
    response = await call(template_route, incoming)
    assert response.status_code == 200, response.body
    merged = json.loads(response.body)
    assert merged["imported"] == 1 and merged["skipped"] == 1 and merged["templates"]["多图模板"] == template
    response = await call(template_route, {**incoming, "replace": True, "revision": merged["revision"]})
    merged = json.loads(response.body)
    assert merged["imported"] == 2 and merged["templates"]["多图模板"]["prompt"] == "Changed"
    corrupt_import = {**incoming, "templates": {"有效": template, "无效": {"prompt": ""}}, "revision": merged["revision"]}
    response = await call(template_route, corrupt_import)
    assert response.status_code == 400
    assert json.loads((await call(template_route, method="GET")).body)["templates"] == merged["templates"]
    response = await call(template_route, {"name": "导入模板", "template": None, "revision": merged["revision"]})
    saved = json.loads(response.body)
    response = await call(template_route, {**payload, "revision": saved["revision"]})
    saved = json.loads(response.body)
    response = await call(template_route, {**payload, "template": None})
    assert response.status_code == 409
    for invalid in ({**template, "prompt": " "}, {**template, "prompt": "x" * 8001}, {**template, "mode": []}):
        response = await call(template_route, {**payload, "template": invalid, "revision": saved["revision"]})
        assert response.status_code == 400, response.body
    response = await call(template_route, {**payload, "name": "bad\nname", "revision": saved["revision"]})
    assert response.status_code == 400
    updated = {"prompt": "summary:\nUpdated", "mode": "auto"}
    response = await call(template_route, {**payload, "template": updated, "revision": saved["revision"]})
    assert response.status_code == 200, response.body
    saved = json.loads(response.body)
    assert saved["templates"] == {"多图模板": updated}
    response = await call(template_route, {"name": "多图模板", "template": None, "revision": saved["revision"]})
    assert response.status_code == 200 and json.loads(response.body)["templates"] == {}
    path = service.data_dir / "h3_prompt_templates.json"
    original = path.read_bytes()
    damaged = b'{"version": 1, "templates": {"broken": {}}}'
    path.write_bytes(damaged)
    assert (await call(template_route, method="GET")).status_code == 400
    assert (await call(template_route, payload)).status_code == 400
    assert path.read_bytes() == damaged
    path.write_bytes(original)
    response = await call("studio/h3/media", method="GET")
    assert response.status_code == 200 and json.loads(response.body)["available"]
    items = [{"kind": "picture", "file": "minimax_h3/portrait.png [input]", "mirror": True, "rotate": 90},
             {"kind": "video", "file": "minimax_h3/clip.mp4 [input]", "trim": {"start": 1, "end": 4},
              "has_audio": True, "audio_mode": "paired"}]
    with patch.object(service, "_run") as run:
        for invalid in ({"negative": "unsupported"}, {"preset": "1"}, {"reference_id": "not-an-image"}):
            response = await call("studio/queue", {"workflow": "MiniMax_H3_Seed_Hunter_V3_AstrBot", "positive": "A fox", **invalid})
            assert response.status_code == 400 and run.call_count == 0, response.body
        for route, payload in (
            ("studio/queue", {"workflow": "MiniMax_H3_Seed_Hunter_V3_AstrBot", "positive": "A fox", "count": 1}),
            ("studio/queue/command", {"command": "/comfy gen --wf h3-v3 --seed 42 A fox --raw", "account": ""}),
        ):
            response = await call(route, {**payload, "h3_media": items})
            assert response.status_code == 200, response.body
            assert json.loads(run.call_args.args[1]["416"]["inputs"]["media_state"]) == items
        rich_prompt = 'summary:\n<Picture 1> says <d>[English] "Look --seed 999"</d>\n\noverall_soundscape:\nWind.'
        response = await call("studio/queue/command", {
            "command": "/comfy gen --wf h3-v3 --seed 42 --raw", "account": "",
            "h3_media": items, "h3_prompt": rich_prompt,
        })
        assert response.status_code == 200, response.body
        graph = run.call_args.args[1]
        assert graph["365"]["inputs"]["prompt"] == rich_prompt
        assert graph["16"]["inputs"]["seed"] == 42
        response = await call("studio/queue/command/workflow", {
            "command": "/comfy gen --wf h3-v3 Literal words --raw", "has_reference": False,
        })
        assert json.loads(response.body)["positive"] == "Literal words"
        before = run.call_count
        response = await call("studio/queue/command", {
            "command": "/comfy gen --wf sdxl --raw", "account": "", "h3_prompt": rich_prompt,
        })
        assert response.status_code == 400 and run.call_count == before
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (2, 2)).save(buffer, "PNG")
        encoded = base64.b64encode(buffer.getvalue()).decode()
        for name in ("WAN22_I2V_AstrBot", "WAN22_SVI_I2V_AstrBot", "WAN22_Lightning_Long_I2V_AstrBot", "Anima_I2I_AIO_AstrBot"):
            response = await call("studio/queue/command/workflow", {
                "command": f'/comfy gen --wf "{name}" --raw', "has_reference": False,
            })
            resolved = json.loads(response.body)
            assert resolved["workflow"] == name and resolved["task_inputs"]["reference"], response.body
            response = await call("studio/queue", {"workflow": name, "positive": "A fox", "image": encoded, "count": 1})
            assert response.status_code == 200, (name, response.body)
            args = run.call_args.args
            assert args[3] == buffer.getvalue() and args[4], name
        with patch.object(instance.studio, "get_preset", return_value={
            "id": "test", "name": "Preset", "positive": "A fox", "negative": "Avoid blur",
        }) as get_preset:
            before = run.call_count
            for row in descriptions:
                if not row["task_inputs"]["presets"]:
                    response = await call("studio/queue", {
                        "workflow": row["name"], "preset": "1", "preset_account": "test", "count": 1,
                    })
                    assert response.status_code == 400 and run.call_count == before, (row["name"], response.body)
            get_preset.assert_not_awaited()
            response = await call("studio/queue", {
                "workflow": "SDXL_Turbo_T2I_AstrBot", "preset": "1", "preset_account": "test", "count": 1,
            })
            assert response.status_code == 200, response.body
            get_preset.assert_awaited_once_with("test", "1")
            graph = run.call_args.args[1]
            assert graph["29"]["inputs"]["string"] == "A fox"
            assert graph["7"]["inputs"]["text"] == "Avoid blur"
    assert service.workflows["MiniMax_H3_Seed_Hunter_V3_AstrBot"].graph["416"]["inputs"]["media_state"] == source
    calls = []

    async def native(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if path == "/minimax_h3/token":
            return {"token": "native-private-token"}
        if path == "/view":
            kwargs["output_path"].write_bytes(b"preview")
            return kwargs["output_path"]
        if path == "/minimax_h3/upload":
            assert kwargs["headers"] == {"X-MiniMaxH3-Token": "native-private-token"}
            assert kwargs["form"].is_multipart
            return {"file": "minimax_h3/picture.png [input]", "kind": "picture", "name": "picture.png"}
        return {"presets": []}

    with patch.object(service.client, "request", side_effect=native):
        response = await call("studio/h3/media/rpc", {
            "method": "POST", "path": "/minimax_h3/presets/save", "body": {"name": "fixture", "items": items},
        })
        assert response.status_code == 200, response.body
        assert calls[-1][2]["headers"] == {"X-MiniMaxH3-Token": "native-private-token"}
        assert b"native-private-token" not in response.body
        response = await call("studio/h3/media/preview", {"file": items[0]["file"]})
        assert response.status_code == 200, response.body
        url = json.loads(response.body)["src"]
        assert url.startswith("/h3-media/")
        preview, owner, mime = instance.studio.h3_media.remote_file(url.rsplit("/", 1)[-1])
        assert preview.is_relative_to(root) and preview.read_bytes() == b"preview"
        assert owner == "Bearer test-session" and mime == "image/png"
        before = len(calls)
        assert (await call("studio/h3/media/preview", {"file": items[0]["file"]})).status_code == 200
        assert len(calls) == before
        response = await call("studio/h3/media/rpc", {"method": "POST", "path": "/interrupt", "body": {}})
        assert response.status_code == 400 and len(calls) == before
        upload_body = (
            b'--fixture\r\nContent-Disposition: form-data; name="file"; filename="picture.png"\r\n'
            b'Content-Type: image/png\r\n\r\nimage-fixture\r\n--fixture--\r\n'
        )

        async def receive_upload():
            return {"type": "http.request", "body": upload_body}

        upload = Request({
            "type": "http", "method": "POST", "path": "/api/studio/h3/media/upload",
            "headers": [(b"content-type", b"multipart/form-data; boundary=fixture")], "query_string": b"",
        }, receive_upload)
        try:
            with bind_request_context(PluginRequest(upload, username="test")):
                response = await instance.studio.h3_media.upload()
                assert response.status_code == 200, response.body
                assert json.loads(response.body)["kind"] == "picture"
        finally:
            await upload.close()


async def check_anima_detailer(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    async def call(route, payload=None, *, method="POST", query=b""):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}
        incoming = Request({"type": "http", "method": method, "path": "/api/" + route,
                            "headers": [], "query_string": query}, receive)
        with bind_request_context(PluginRequest(incoming, username="anima-detailer-check")):
            return await instance.remote_studio.routes[method, route]()

    name = "Anima_Detailer_AstrBot"
    service, studio = instance.service, instance.studio
    assert service.resolve("test", "anima-detailer").name == name
    assert service.resolve("test", "animadetailer").name == name
    assert service.workflows[name].sweep_lora_family == "anima"
    path = service.workflow_dir / (name + ".json")
    defaults = path.read_bytes()
    family = studio.anima
    (family.workspace / "models/loras/anima").mkdir(parents=True, exist_ok=True)
    catalog = {key: {"id": key, "title": key, "filename": f"anima/{key}.safetensors", "tag": key,
                     "category": "C", "number": f"C{index}", "default_strength": 0.7}
               for index, key in enumerate(("alpha", "beta"), 1)}
    catalog["style"] = {**catalog["alpha"], "id": "style", "title": "style", "filename": "anima/style.safetensors",
                        "tag": "style-tag", "category": "S", "number": "S1"}
    schemas = {"ModelPatchLoader": {"input": {"required": {"name": [["anima-lllite-inpainting-v2.safetensors"]]}}},
               "LoraLoader": {"input": {"required": {"lora_name": [[row["filename"] for row in catalog.values()]]}}}}
    pixels, painted = io.BytesIO(), io.BytesIO()
    Image.new("RGB", (16, 12), "white").save(pixels, "PNG")
    Image.new("RGBA", (16, 12), (255, 255, 255, 200)).save(painted, "PNG")
    images = {"image": base64.b64encode(pixels.getvalue()).decode(), "mask": base64.b64encode(painted.getvalue()).decode()}
    keys = ("hires_pre", "hires_post", "inoutpaint", "mask", "upscale")
    with patch.object(service, "_run") as run, patch.object(service.client, "node_schemas", return_value=schemas) as node_schemas, patch.object(
        service.client, "request", return_value=schemas
    ), patch.object(family, "lora_catalog", return_value=catalog), patch.object(family, "generation_catalog", return_value=catalog):
        response = await call("studio/workflow", method="GET", query=f"name={name}".encode())
        assert response.status_code == 200, response.body
        description = json.loads(response.body)
        assert len(description["branches"]) == 32
        assert any(row["node"] == "103" and row["kind"] == "select" for row in description["fields"])
        assert description["requires_image"]
        for flags in product([False, True], repeat=5):
            choices = dict(zip(keys, flags, strict=True))
            response = await call("studio/queue", {"workflow": name, "positive": "Scene", "anima_detailer": choices, **images})
            assert response.status_code == 200, response.body
            graph = run.call_args.args[1]
            for node, enabled in zip(("79", "80", "87", "36", "48"), flags, strict=True):
                assert (node in graph) == enabled, (node, choices)
            assert run.call_args.args[2] == ["15"]
        response = await call("studio/queue/command", {
            "command": "/comfy gen --wf anima-detailer --face off --lora C1:0.4 Scene --raw", **images,
        })
        assert response.status_code == 200, response.body
        assert "45" not in run.call_args.args[1]
        assert "astrbot_anima_detailer_lora_1" in run.call_args.args[1]
        response = await call("studio/queue", {"workflow": name, "positive": "Scene", **images,
                                              "loras": [{"id": "alpha"}, {"id": "beta"}]})
        assert response.status_code == 200 and "astrbot_anima_detailer_lora_2" in run.call_args.args[1], response.body
        response = await call("studio/queue", {"workflow": name, "positive": "Scene", "lora_sweep": True, **images})
        assert response.status_code == 200 and len(json.loads(response.body)["jobs"]) == 2, response.body
        run.reset_mock()
        response = await call("studio/queue", {"workflow": name, "positive": "Scene", "lora_sweep": True,
                                              "loras": [{"id": "S1", "strength": -0.3}], **images})
        assert response.status_code == 200 and len(json.loads(response.body)["jobs"]) == 2, response.body
        for character, item in zip(("alpha", "beta"), run.call_args_list, strict=True):
            graph = item.args[1]
            assert graph["astrbot_anima_detailer_lora_1"]["inputs"]["lora_name"] == "anima/style.safetensors"
            assert graph["astrbot_anima_detailer_lora_1"]["inputs"]["strength_model"] == -0.3
            assert graph["astrbot_anima_detailer_lora_2"]["inputs"]["lora_name"] == catalog[character]["filename"]
            assert "style-tag" in graph["3"]["inputs"]["text"], graph["3"]
        pending_key = ("studio:anima-detailer-check", name)
        family.pending_loras[pending_key] = [{"id": "alpha", "strength": 0.5}]
        response = await call("studio/queue", {"workflow": name, "positive": "Scene", **images})
        assert response.status_code == 200 and pending_key not in family.pending_loras, response.body
        assert "astrbot_anima_detailer_lora_1" in run.call_args.args[1]
        response = await call("studio/queue/command", {"command": "/comfy sweep lora --wf anima-detailer Scene --raw", **images})
        assert response.status_code == 200, response.body
        before = run.call_count
        node_schemas.return_value = {"ModelPatchLoader": {"input": {"required": {"name": [["other.safetensors"]]}}}}
        response = await call("studio/queue", {"workflow": name, "positive": "Scene", **images,
                                              "anima_detailer": {**dict.fromkeys(keys, False), "inoutpaint": True}})
        assert response.status_code == 400 and b"103" in response.body and run.call_count == before
        response = await call("studio/queue", {"workflow": name, "positive": "Scene", "anima_detailer": {}})
        assert response.status_code == 400 and run.call_count == before
        response = await call("studio/queue", {"workflow": name, "positive": "Scene"})
        assert response.status_code == 400 and run.call_count == before
    assert defaults == path.read_bytes()
    print("PASS: Anima Detailer 32 combinations, parameter panel, command, LoRA stack/sweep/reservation, masks and missing model")


async def check_detailer_features(instance):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    async def call(route, payload):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}
        incoming = Request({"type": "http", "method": "POST", "path": "/api/" + route,
                            "headers": [], "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username="detailer-check")):
            return await instance.remote_studio.routes["POST", route]()

    studio, service = instance.studio, instance.service
    name = "Detailer_V40_AstrBot"
    path = service.workflow_dir / (name + ".json")
    defaults = path.read_bytes()
    keys = ("hires", "inpaint", "outpaint", "mask", "upscale")
    image, mask = io.BytesIO(), io.BytesIO()
    Image.new("RGB", (16, 12), "white").save(image, "PNG")
    Image.new("RGBA", (16, 12), (255, 255, 255, 180)).save(mask, "PNG")
    images = {"image": base64.b64encode(image.getvalue()).decode(), "mask": base64.b64encode(mask.getvalue()).decode()}
    loader_schema = {"ControlNetLoader": {"input": {"required": {"control_net_name": [["noobaiInpainting_v10.safetensors"]]}}}}
    with patch.object(service, "_run") as run, patch.object(service.client, "node_schemas", return_value=loader_schema) as schemas:
        for flags in product([False, True], repeat=5):
            choices = dict(zip(keys, flags, strict=True))
            response = await call("studio/queue", {"workflow": name, "positive": "Scene", "detailer": choices, **images})
            assert response.status_code == 200, response.body
            graph = run.call_args.args[1]
            for node, enabled in zip(("7", "77", "96", "37", "33"), flags, strict=True):
                assert (node in graph) == enabled, (node, choices)
            with Image.open(io.BytesIO(run.call_args.args[3])) as uploaded:
                assert uploaded.getchannel("A").getpixel((0, 0)) == 75
        for enabled in (False, True):
            response = await call("studio/queue/command", {
                "command": "/comfy gen --wf detailer Scene --raw", "detailer": dict.fromkeys(keys, enabled), **images,
            })
            assert response.status_code == 200, response.body
            graph = run.call_args.args[1]
            assert all((node in graph) == enabled for node in ("7", "77", "96", "37", "33"))
        before = run.call_count
        for value in (None, {}, {**dict.fromkeys(keys, False), "hires": 1}):
            for route, data in (("studio/queue", {"workflow": name, "positive": "Scene"}),
                                ("studio/queue/command", {"command": "/comfy gen --wf detailer Scene --raw"})):
                response = await call(route, {**data, **images, "detailer": value})
                assert response.status_code == 400 and run.call_count == before, response.body
        response = await call("studio/queue", {"workflow": "SDXL_Turbo_T2I_AstrBot", "positive": "Scene", "detailer": dict.fromkeys(keys, False)})
        assert response.status_code == 400 and run.call_count == before
        assert service.workflows[name].sweep_lora_family == "illustrious"
        family = studio.lora_families["illustrious"]
        entries = {key: {"id": key, "title": key, "number": number, "category": number[0],
                         "filename": f"illustrious/{key}.safetensors", "default_strength": 0.7, "tag": ""}
                   for key, number in (("hero", "C1"), ("other", "C2"), ("style", "S1"))}
        schemas.return_value = {**loader_schema, "LoraLoader": {"input": {"required": {
            "lora_name": [[row["filename"] for row in entries.values()]],
        }}}}
        with patch.object(family, "generation_catalog", return_value=entries), patch.object(family, "lora_catalog", return_value=entries):
            loras = [{"id": "style", "strength": 0.4}, {"id": "hero", "strength": 0.65}]
            sample = {"workflow": name, "positive": "Scene", **images, "detailer": dict.fromkeys(keys, True)}
            response = await call("studio/queue", {**sample, "loras": loras})
            assert response.status_code == 200, response.body
            graph = run.call_args.args[1]
            assert graph["3"]["inputs"]["model"] == ["astrbot_v40_lora_2", 0] and "58" not in graph
            assert graph["astrbot_v40_lora_2"]["inputs"]["strength_model"] == 0.65
            assert graph["37"]["inputs"]["basic_pipe"] == ["113", 0]
            response = await call("studio/queue", {**sample, "loras": loras[:1], "lora_sweep": True})
            assert response.status_code == 200 and len(json.loads(response.body)["jobs"]) == 2, response.body
            actual = [item.args[1]["astrbot_v40_lora_2"]["inputs"]["lora_name"] for item in run.call_args_list[-2:]]
            assert actual == [entries[key]["filename"] for key in ("hero", "other")]
            response = await call("studio/queue/command", {
                "command": "/comfy gen --wf detailer --lora C1:0.8 Scene --raw", **images,
            })
            assert response.status_code == 200, response.body
            assert run.call_args.args[1]["astrbot_v40_lora"]["inputs"]["strength_model"] == 0.8
        before = run.call_count
        schemas.return_value = {"ControlNetLoader": {"input": {"required": {"control_net_name": [["installed.safetensors"]]}}}}
        for key, node in (("inpaint", "35"), ("outpaint", "36")):
            response = await call("studio/queue", {"workflow": name, "positive": "Scene", **images,
                                                   "detailer": {**dict.fromkeys(keys, False), key: True}})
            assert response.status_code == 400 and run.call_count == before and node.encode() in response.body, response.body
        schemas.return_value = loader_schema
        saved = service.workflows[name]
        modified = json.loads(defaults)
        for branch in ("15", "27", "28", "mask", "30", "face"):
            modified["astrbot"]["v40"]["branches"][branch]["enabled"] = False
        store = importlib.import_module(f"data.plugins.{PLUGIN}.bridge.workflows.workflow_store")
        try:
            path.write_text(json.dumps(modified), encoding="utf-8")
            service.workflows[name] = store.workflow_from_profile(name, modified)
            inputs = studio.task_inputs(service.workflows[name])
            assert inputs["positive"] and inputs["negative"] and inputs["mask"]
            response = await call("studio/queue", {"workflow": name, "positive": "Scene", "detailer": dict.fromkeys(keys, True), **images})
            assert response.status_code == 200 and "77" in run.call_args.args[1], response.body
        finally:
            path.write_bytes(defaults)
            service.workflows[name] = saved
    assert defaults == path.read_bytes()
    print("PASS: Detailer 32 combinations, shared model and CLIP LoRA stacking/sweep, commands and masks")


async def check_anima_features(instance, workspace, schemas_path):
    """Use local node schemas and the installed converter; never submit a ComfyUI prompt."""
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    async def call(route, payload):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}
        incoming = Request({"type": "http", "method": "POST", "path": "/api/" + route,
                            "headers": [], "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username="anima-check")):
            return await instance.remote_studio.routes["POST", route]()

    studio, service = instance.studio, instance.service
    schemas = json.loads(schemas_path.read_bytes())
    files = schemas["LoraLoaderModelOnly"]["input"]["required"]["lora_name"][0]
    filenames = [name for name in files if name.replace("\\", "/").startswith("anima/")][:2]
    assert len(filenames) == 2, "Choose two installed Anima LoRAs for the integration check"
    catalog = {key: {"id": key, "title": key, "number": f"C{index}", "category": "C", "tag": "",
                     "filename": name.replace("\\", "/"), "default_strength": 0.7}
               for index, (key, name) in enumerate(zip(("alpha", "beta"), filenames, strict=True), 1)}
    rgb = io.BytesIO()
    Image.new("RGB", (12, 8), "white").save(rgb, "PNG")
    feature_data = {
        "regional": {"mask": base64.b64encode(rgb.getvalue()).decode(), "base_strength": 0.7,
                     "regions": [{"text": text, "strength": 1} for text in ("Red fox", "Green tree", "Blue bird")]},
        "sampling": {"hires_pre": True, "hires_post": True, "second_sampler": True}, "anima_upscale": True,
    }
    defaults = studio.anima.path.read_bytes()
    with patch.object(studio.anima, "workspace", workspace), patch.object(service.client, "request", return_value=schemas), patch.object(
        studio.anima, "generation_catalog", return_value=catalog
    ), patch.object(service, "_run") as run:
        base = service.workflows["Anima_T2I_AstrBot"]
        for pre, post, second, ultimate, regional in product([False, True], repeat=5):
            workflow = await studio.anima.for_generation(base, {
                "sampling": {"hires_pre": pre, "hires_post": post, "second_sampler": second},
                "anima_upscale": ultimate, "regional": feature_data["regional"] if regional else None, "loras": [],
            }, False, {})
            for node, enabled in (("93", pre), ("94", post), ("51", second), ("91", ultimate), ("20", regional)):
                assert (node in workflow.active) == enabled, (node, enabled)
            assert set(workflow.input_images) == ({"0", "1", "2"} if regional else set())
            for key, row in workflow.graph.items():
                for value in row["inputs"].values():
                    if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                        assert value[0] in workflow.graph, (key, value)
        for route, payload in (
            ("studio/queue", {"workflow": "Anima_T2I_AstrBot", "positive": "Scene"}),
            ("studio/queue/command", {"command": "/comfy gen --wf t2i Scene --raw"}),
            ("studio/queue", {"workflow": "Anima_T2I_AstrBot", "positive": "Scene", "loras": [{"id": "alpha"}, {"id": "beta"}]}),
            ("studio/queue", {"workflow": "Anima_T2I_AstrBot", "positive": "Scene", "lora_sweep": True, "count": 2}),
        ):
            run.reset_mock()
            response = await call(route, {**payload, **feature_data})
            assert response.status_code == 200, response.body
            expected = 4 if payload.get("lora_sweep") else 1
            assert run.call_count == expected, run.call_count
            for item in run.call_args_list:
                graph = item.args[1]
                assert {"20", "93", "94", "51", "91"}.issubset(graph)
                assert graph["4"]["inputs"]["populated_text"] == "Green tree"
                assert set(item.kwargs["input_images"]) == {"0", "1", "2"}
        response = await call("studio/queue", {"workflow": "Anima_T2I_AstrBot", "positive": "Scene", "regional": None,
                                             "sampling": {key: False for key in feature_data["sampling"]}, "anima_upscale": False})
        assert response.status_code == 200, response.body
        assert not {"20", "93", "94", "51", "91"}.intersection(run.call_args.args[1])
        before = run.call_count
        for value in ("yes", 1, None):
            for route, data in (("studio/queue", {"workflow": "Anima_T2I_AstrBot", "positive": "Scene"}),
                                ("studio/queue/command", {"command": "/comfy gen --wf t2i Scene --raw"})):
                response = await call(route, {**data, "anima_upscale": value})
                assert response.status_code == 400 and run.call_count == before, response.body
    assert defaults == studio.anima.path.read_bytes()
    print("PASS: Anima 32 feature combinations, queue, command, stacked LoRAs, sweep, explicit off and invalid switches")


async def check_krea2_tasks(instance, root):
    from astrbot.api.web import PluginRequest, bind_request_context
    from PIL import Image
    from starlette.requests import Request

    source = root / "krea-reference.png"
    Image.new("RGB", (12, 12), "blue").save(source)
    mask = root / "krea-mask.png"
    Image.new("RGBA", (12, 12), (255, 255, 255, 255)).save(mask)
    review = instance.service.image_reviews
    job_id = "ac" * 16
    gallery_id = f"{job_id}:1"
    review.remember(job_id, "studio:test", "fixture", "SFW", [source], [None])
    review.rate(gallery_id, "favourite")
    route = "studio/queue"

    async def queue(payload):
        async def receive():
            return {"type": "http.request", "body": json.dumps(payload).encode()}
        incoming = Request({"type": "http", "method": "POST", "path": "/" + route, "headers": [],
                            "query_string": b""}, receive)
        with bind_request_context(PluginRequest(incoming, username="test")):
            return await instance.remote_studio.routes["POST", route]()

    try:
        with patch.object(instance.service, "_run", new_callable=AsyncMock) as run:
            response = await queue({
                "workflow": "Krea2_T2I_AstrBot", "reference_id": gallery_id, "positive": "",
                "krea2": {"second_pass": False, "grain": True, "civitai": True},
            })
            assert response.status_code == 200, response.body
            identity = json.loads(response.body)["jobs"][0]["id"]
            job = instance.service.jobs.pop(identity)
            await job.task
            graph = job.configuration["graph"]
            assert graph["56:55"]["inputs"]["image"] == ["36", 0] and "109:100" not in graph
            assert graph["158"]["inputs"]["images"] == ["82", 0]
            assert "156:155" not in graph and "138" not in graph
            assert run.call_args.kwargs["reference_origin"]["id"] == gallery_id
            response = await queue({
                "workflow": "Krea2_Moody_4K_HD_AstrBot", "image": base64.b64encode(source.read_bytes()).decode(),
                "mask": base64.b64encode(mask.read_bytes()).decode(), "positive": "restore fine detail",
            })
            assert response.status_code == 200, response.body
            identity = json.loads(response.body)["jobs"][0]["id"]
            job = instance.service.jobs.pop(identity)
            await job.task
            graph = job.configuration["graph"]
            assert graph["868"]["inputs"]["image"] == "__astrbot_upload_pending__.png"
            assert graph["734"]["inputs"]["image"] == ["868", 0] and "609" not in graph
            assert graph["730"]["inputs"]["text"] == "restore fine detail"
            assert run.call_args.args[3].startswith(b"\x89PNG")
    finally:
        review.delete(gallery_id, "favourite")
    print("PASS: Krea 2 gallery reference, processing overrides, and Moody local mask submission")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--astrbot-core", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--anima-workspace", type=Path)
    parser.add_argument("--anima-schemas", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="astrbot-comfy-bridge-") as directory:
        asyncio.run(check(Path(directory).resolve(), args.archive.resolve(), args.astrbot_core.resolve(),
                          anima_workspace=args.anima_workspace, anima_schemas=args.anima_schemas))
