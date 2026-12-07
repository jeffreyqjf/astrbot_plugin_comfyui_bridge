import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from bridge.image_archive import ImageReviews
from bridge.service import ComfyService
from bridge.video_library import VideoLibrary
from bridge.workflows.h3_toolbox import select_delivery
from bridge.workflows.workflow import H3_CLIP_FOLDER, H3_DUAL, WorkflowError
from bridge.workflows.workflow_store import workflow_from_profile

ROOT = Path(__file__).resolve().parents[1]


@asynccontextmanager
async def shared_prompt_clients():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        routes = web.RouteTableDef()
        manager = SimpleNamespace(get_request_user_filepath=lambda request, *_args, **_kwargs:
                                  str(root / request.headers.get("Comfy-User", "default")))
        server = SimpleNamespace(routes=routes, user_manager=manager)
        path = ROOT / "comfyui/ComfyUI-AstrBot-H3-Shared/__init__.py"
        spec = importlib.util.spec_from_file_location("shared_h3_test", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"server": SimpleNamespace(PromptServer=SimpleNamespace(instance=server))}):
            spec.loader.exec_module(module)
        app = web.Application()
        app.add_routes(routes)
        async with TestClient(TestServer(app)) as workbench, TestClient(workbench.server) as comfyui:
            yield workbench, comfyui


class SharedH3Tests(unittest.IsolatedAsyncioTestCase):
    async def test_same_comfy_user_shares_prompts_and_keeps_library_scopes(self):
        async with shared_prompt_clients() as (workbench, comfyui):
            route = "/astrbot_h3_shared/prompts/h3-dual"
            first = await (await workbench.get(route)).json()
            prompt = {"name": "分镜", "text": "镜头一\n镜头二", "revision": first["revision"]}
            saved = await workbench.post(route, json=prompt)
            self.assertEqual(saved.status, 200)
            visible = await (await comfyui.get(route)).json()
            self.assertEqual(visible["entries"], [{"name": prompt["name"], "text": prompt["text"]}])
            self.assertEqual((await comfyui.post(route, json=prompt)).status, 409)
            for target, headers in (
                ("/astrbot_h3_shared/prompts/ph3", {}),
                (route, {"Comfy-User": "another"}),
            ):
                isolated = await (await comfyui.get(target, headers=headers)).json()
                self.assertEqual(isolated["entries"], [])
            removed = await comfyui.post(route, json={**prompt, "text": None, "revision": visible["revision"]})
            self.assertEqual(removed.status, 200)
            self.assertEqual((await (await workbench.get(route)).json())["entries"], [])

    def test_existing_installs_convert_only_the_old_defaults(self):
        cases = {
            "MiniMax_H3_Dual_Continuation_AstrBot": ("46", ("vedio/H3_二采", "最终版万物皆可接续/2采/2采"), "videos/h3_dual/pass_2/h3_dual_pass_2"),
            "PH3_Image_Edit_AstrBot": ("62", ("PH3", "鸣潮画风测试/wuwa_style", "images/ph3/ph3"), "animes/unevaluate/SFW/ph3_image_edit"),
        }
        for name, (node, previous, current) in cases.items():
            profile = json.loads((ROOT / "workflows" / f"{name}.json").read_bytes())
            for prefix, expected in (*((old, current) for old in previous), ("custom/prefix", "custom/prefix")):
                profile["prompt"][node]["inputs"]["filename_prefix"] = prefix
                workflow = workflow_from_profile(name, profile)
                graph, _ = workflow.prepare("A test prompt")
                self.assertEqual(graph[node]["inputs"]["filename_prefix"], expected)
                self.assertEqual(profile["prompt"][node]["inputs"]["filename_prefix"], prefix)

    def test_video_library_reuses_the_comfyui_original(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            library = VideoLibrary(root / "cache", root / "output")
            for directory in ("videos/h3_dual/pass_2", "最终版万物皆可接续/2采", "vedio", "videos"):
                path = root / "output" / directory / "test.mp4"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"\x00\x00\x00\x18ftypisom")
                ref = {"filename": path.name, "subfolder": directory, "type": "output"}
                self.assertEqual(library.original(ref), path)
            self.assertEqual(len(library.list(1)["videos"]), 4)

    def test_video_library_finds_workflow_folders_and_moved_originals(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            library = VideoLibrary(root / "cache", root / "output")
            data = b"\x00\x00\x00\x18ftypisom"
            for old, new in (
                ("h3_long/default", "h3_long/default"),
                ("video/legacy", "videos/legacy"),
                ("vedio/previous", "videos/previous"),
                ("vedios/wan22_i2v", "videos/wan22_i2v"),
            ):
                path = root / "output" / new / "test.mp4"
                path.parent.mkdir(parents=True)
                path.write_bytes(data)
                self.assertEqual(library.original({"filename": path.name, "subfolder": old}), path)
            rows = library.list(1)["videos"]
            self.assertEqual(len(rows), 4)
            for row in rows:
                self.assertEqual(library.file(row["source"], row["name"], row["version"]).read_bytes(), data)
            with self.assertRaises(WorkflowError):
                library.file("output/videos/../h3_long/default", "test.mp4")
            with self.assertRaises(WorkflowError):
                library.file("output/videos_backup/default", "test.mp4")

    def test_video_library_lists_the_saved_project_variants_separately(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            output = root / "output"
            library = VideoLibrary(root / "cache", output)
            video = b"\x00\x00\x00\x18ftypisom"
            for subfolder, shot, names, metadata in (
                ("clip_dual", "Shot 15", ("video_一采.mp4", "video_二采.mp4", "unlisted.mp4"), {"variants": {
                    "一采": {"video_file": "video_一采.mp4"}, "二采": {"video_file": "video_二采.mp4"},
                    "missing": {"video_file": "missing.mp4"},
                }}),
                ("clip_single", "Shot 16", ("video.mp4",), {"video_file": "video.mp4"}),
                ("clip_invalid", "Shot 17", (), {"video_file": "../clip_single/video.mp4"}),
            ):
                path = output / H3_CLIP_FOLDER / "测试项目" / subfolder
                path.mkdir(parents=True)
                (path / "meta.json").write_text(json.dumps({"shot_tag": shot, **metadata}), encoding="utf-8")
                for name in names:
                    (path / name).write_bytes(video)
            generated = output / "videos" / "output.mp4"
            generated.parent.mkdir()
            generated.write_bytes(video)

            self.assertEqual([row["name"] for row in library.list(1)["videos"]], [generated.name])
            project = library.list(1, "project")["videos"]
            self.assertCountEqual([(row["project"], row["shot"], row["stage"]) for row in project], [
                ("测试项目", "Shot 15", "一采"), ("测试项目", "Shot 15", "二采"), ("测试项目", "Shot 16", ""),
            ])
            for row in project:
                source, name, version = (row[key] for key in ("source", "name", "version"))
                self.assertEqual(library.file(source, name, version).read_bytes(), video)
                with self.assertRaises(WorkflowError):
                    library.file(source, name, "old-version")
                with self.assertRaises(WorkflowError):
                    library.delete(source, name, version)
            with self.assertRaises(WorkflowError):
                library.file("h3_project/../clip_single", "video.mp4")
            with self.assertRaises(WorkflowError):
                library.list(1, "unknown")
            self.assertEqual(VideoLibrary(root / "cache", None).list(1, "project")["videos"], [])
            ordinary = library.list(1)["videos"][0]
            library.delete(ordinary["source"], ordinary["name"], ordinary["version"])
            self.assertFalse(generated.exists())

    async def test_h3_delivers_the_project_video_without_a_download_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            clip = root / "output" / "amiaomiao-h3-clips" / "test" / "clip_fixture"
            clip.mkdir(parents=True)
            service = ComfyService({"anima_workspace": str(root)}, root / "data", ROOT / "workflows")
            try:
                await service.initialize()
                workflow = service.workflows[H3_DUAL]
                for output, variant, draft in (("45", "一采", True), ("46", "二采", False)):
                    path = clip / f"video_{variant}.mp4"
                    path.write_bytes(b"\x00\x00\x00\x18ftypisom")
                    workflow.graph["6108"]["inputs"]["draft_only"] = draft
                    workflow.graph[output]["inputs"].update(filename_prefix="vedios/h3_dual/old", save_output=True)
                    select_delivery(workflow)
                    record = {"outputs": {
                        output: {"gifs": [{"filename": "preview.mp4", "type": "temp"}]},
                        "50": {"h3_clip_v2": [{"project": "test", "clip_id": "clip_fixture"}]},
                    }}
                    with patch.object(service.client, "submit", return_value="fixture") as submit, patch.object(
                        service.client, "wait", return_value=record,
                    ), patch.object(service.client, "download_video") as download:
                        job = await service.start("owner", "A shot", workflow)
                        await job.task
                        self.assertEqual(job.state, "completed", job.error)
                        self.assertEqual(job.paths, [path])
                        self.assertEqual(submit.call_args.kwargs["outputs"], [output, "50"])
                        submitted = submit.call_args.args[0]
                        for node_id, stage in (("45", "pass_1"), ("46", "pass_2")):
                            inputs = submitted[node_id]["inputs"]
                            self.assertEqual(inputs["filename_prefix"], f"videos/h3_dual/{stage}/h3_dual_{stage}")
                            self.assertFalse(inputs["save_output"])
                        download.assert_not_awaited()
                        result = service.favorites.move_original(job.id[:8], 1, "owner", False, video=True)
                        self.assertIn("接续项目库", result)
                        self.assertTrue(path.is_file())
            finally:
                await service.close()

    def test_ph3_review_moves_the_only_saved_image(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            reviews = ImageReviews(root / "data", root / "cache", root / "output")
            reviews.initialize()
            name = "PH3_Image_Edit_AstrBot"
            workflow = workflow_from_profile(name, json.loads((ROOT / "workflows" / f"{name}.json").read_bytes()))
            for rating, job in (("SFW", "a" * 32), ("NSFW", "b" * 32)):
                directory = reviews.pending_folder(rating)
                prefix = reviews.filename_prefix(name, job)
                graph, _ = workflow.prepare("A prompt", image_folder=directory, image_prefix=prefix)
                self.assertEqual(graph["62"]["inputs"]["filename_prefix"], f"{directory}/{prefix}")
                filename = f"{prefix}_00001_.png"
                path = reviews.root / directory / filename
                Image.new("RGB", (4, 4), "blue").save(path)
                data = path.read_bytes()
                refs = [{"filename": filename, "subfolder": directory, "type": "output"}]
                originals = reviews.originals(rating, job, refs)
                self.assertEqual(originals, [path])
                reviews.remember(job, "owner", name, rating, [None], originals)
                self.assertFalse(path.exists())
                self.assertEqual((path.parent / f"{prefix}_0001.png").read_bytes(), data)
            self.assertFalse((reviews.root / "images" / "ph3").exists())
