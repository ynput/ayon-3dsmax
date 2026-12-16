"""Tests for custom frames and frame fix handling in ayon-3dsmax."""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import pyblish.api
import pytest

from ayon_core.pipeline.publish import PublishError, PublishValidationError


@pytest.fixture()
def max_env(monkeypatch):
    """Provide stubbed pymxs and UI modules for ayon_max imports."""
    # Clear cached ayon_max modules first so stubs below stay intact
    for mod_name in list(sys.modules):
        if mod_name == "ayon_max" or mod_name.startswith("ayon_max."):
            monkeypatch.delitem(sys.modules, mod_name, raising=False)

    utils_mod = types.ModuleType("ayon_core.tools.utils")
    utils_mod.SimplePopup = type("SimplePopup", (), {})
    utils_mod.host_tools = types.SimpleNamespace()
    monkeypatch.setitem(sys.modules, "ayon_core.tools.utils", utils_mod)

    menu_mod = types.ModuleType("ayon_max.api.menu")
    menu_mod.AYONMenu = type("AYONMenu", (), {})
    monkeypatch.setitem(sys.modules, "ayon_max.api.menu", menu_mod)

    rt = types.SimpleNamespace(
        rendStart=1001,
        rendEnd=1301,
        rendOutputFilename="C:/renders/renderMain..exr",
        renderWidth=1920,
        renderHeight=1080,
        maxFilePath="C:/work/",
        maxFileName="scene.max",
        viewport=types.SimpleNamespace(GetCamera=lambda: None),
        getNodeByName=lambda name: name,
        render=lambda **kwargs: (None, False),
        saveMaxFile=lambda path: None,
    )
    pymxs_mod = types.SimpleNamespace(runtime=rt, byref=lambda val: val)
    monkeypatch.setitem(sys.modules, "pymxs", pymxs_mod)

    return rt


def _make_instance(data: dict, name: str = "maxrenderMain") -> pyblish.api.Instance:
    context = pyblish.api.Context()
    instance = context.create_instance(name)
    instance.data.update(data)
    return instance


def _make_local_aov(
    context: pyblish.api.Context,
    product_name: str = "renderMain_beauty",
    instance_node: str = "maxrenderMain",
) -> pyblish.api.Instance:
    local_aov = context.create_instance(product_name)
    local_aov.data.update({
        "productName": product_name,
        "productBaseType": "render",
        "families": ["render.local"],
        "integrate": True,
        "instance_node": instance_node,
        "representations": [{"ext": "exr", "files": []}],
    })
    return local_aov


def test_lib_frame_helpers(max_env):
    """Test scene render frame range and custom frame parsing helpers."""
    max_lib = importlib.import_module("ayon_max.api.lib")

    assert max_lib.get_scene_render_frames() == list(range(1001, 1302))

    max_env.rendStart = 1010
    max_env.rendEnd = 1001
    with pytest.raises(PublishError, match="Invalid render frame range"):
        max_lib.get_scene_render_frames()

    max_env.rendStart = 1001
    max_env.rendEnd = 1301

    assert max_lib.get_custom_frames(_make_instance({})) is None
    assert max_lib.get_custom_frames(
        _make_instance({"customFrames": " 1001-1015x2 "})
    ) == [1001, 1003, 1005, 1007, 1009, 1011, 1013, 1015]

    with pytest.raises(ValueError):
        max_lib.get_custom_frames(_make_instance({"customFrames": "1001-1010x"}))

    assert (
        max_lib.get_custom_frames(_make_instance({"customFrames": "1010-1001"}))
        == []
    )

    assert max_lib.get_expected_frames(
        _make_instance({"customFrames": "1001-1005x2"})
    ) == [1001, 1003, 1005]
    assert max_lib.get_expected_frames(_make_instance({})) == list(
        range(1001, 1302)
    )


def test_collect_frame_range_keeps_scene_range_with_custom_frames(max_env):
    """CollectFrameRange keeps scene frame range and stores customFrameRange."""
    mod = importlib.import_module("ayon_max.plugins.publish.collect_frame_range")
    instance = _make_instance({
        "productBaseType": "maxrender",
        "customFrames": "1001-1301x2",
    })

    mod.CollectFrameRange().process(instance)

    assert instance.data["frameStartHandle"] == 1001
    assert instance.data["frameEndHandle"] == 1301
    assert instance.data["expectedFrameRange"] == list(range(1001, 1302))
    assert instance.data["customFrameRange"] == list(range(1001, 1302, 2))


def test_collect_render_preserves_custom_frame_family(max_env, monkeypatch):
    """CollectRender keeps supports.customFrameRange in instance families."""
    mod = importlib.import_module("ayon_max.plugins.publish.collect_render")

    class _FakeRenderProducts:
        def __init__(self, settings):
            self.frames_seen = None

        def image_format(self):
            return "exr"

        def get_render_products(self, frames):
            self.frames_seen = frames
            return {"beauty": [f"C:/renders/main.{f:04d}.exr" for f in frames]}

    monkeypatch.setattr(mod, "get_current_renderer", lambda: "Default_Scanline_Renderer")
    monkeypatch.setattr(mod, "RenderProducts", _FakeRenderProducts)
    monkeypatch.setattr(mod, "get_max_version", lambda: "2025")
    monkeypatch.setattr(mod.CollectRender, "get_colorspace_data", lambda self: {})
    monkeypatch.setattr(mod.CollectRender, "_precollect_required_data", lambda self, inst: None)

    instance = _make_instance({
        "folderPath": "/shots/sh010",
        "productBaseType": "maxrender",
        "productType": "maxrender",
        "families": ["maxrender", "supports.customFrameRange"],
        "frameStartHandle": 1001,
        "frameEndHandle": 1005,
        "expectedFrameRange": [1001, 1002, 1003, 1004, 1005],
        "customFrameRange": [1001, 1003, 1005],
        "members": [],
        "creator_attributes": {"render_target": "farm"},
    })
    instance.context.data["currentFile"] = "C:/work/scene_v001.max"
    instance.context.data["project_settings"] = {}

    mod.CollectRender().process(instance)

    assert "supports.customFrameRange" in instance.data["families"]
    assert "maxrender" in instance.data["families"]


def test_collect_local_render_instances_filters_custom_only(max_env, monkeypatch):
    """CollectLocalRenderInstances passes customFrames only when not reusing."""
    mod = importlib.import_module("ayon_max.plugins.publish.collect_render_local")
    captured_calls = []

    def _fake_create_skeleton(instance, families_transfer=None, instance_transfer=None):
        return {
            "productName": "maxrenderMain",
            "productType": "render",
            "productBaseType": "render",
            "families": ["render"],
        }

    def _fake_create_aovs(
        instance, skeleton, aov_filter, skip_integration_repre_list,
        do_not_add_review, frames_to_render=None,
    ):
        captured_calls.append(frames_to_render)
        return []

    monkeypatch.setattr(mod, "create_skeleton_instance", _fake_create_skeleton)
    monkeypatch.setattr(mod, "create_instances_for_aov", _fake_create_aovs)

    class _Anatomy:
        def fill_root(self, value):
            return value

    # Custom Frames Only -> passes customFrames string
    inst_custom = _make_instance({
        "farm": False,
        "customFrames": "1001-1301x2",
        "reuse_last_version": False,
        "expectedFiles": [{"beauty": []}],
    })
    inst_custom.context.data["anatomy"] = _Anatomy()
    mod.CollectLocalRenderInstances().process(inst_custom)

    # Reuse from Last Version -> keeps full sequence (frames_to_render=None)
    inst_reuse = _make_instance({
        "farm": False,
        "customFrames": "1001-1301x2",
        "reuse_last_version": True,
        "expectedFiles": [{"beauty": []}],
    })
    inst_reuse.context.data["anatomy"] = _Anatomy()
    mod.CollectLocalRenderInstances().process(inst_reuse)

    assert captured_calls == ["1001-1301x2", None]


def test_collect_frames_fix_local_reuse_last_version_and_narrows_custom(
    max_env, monkeypatch, tmp_path
):
    """CollectFramesFixDefMax handles local reuse_last_version and farm pass-through."""
    mod = importlib.import_module("ayon_max.plugins.publish.collect_frames_fix")
    plugin = mod.CollectFramesFixDefMax()

    published_files = []
    for frame in (1001, 1002, 1003, 1004, 1005):
        file_path = tmp_path / f"renderMain.{frame:04d}.exr"
        file_path.write_text("")
        published_files.append(str(file_path))

    prev_version = mod.PreviousVersion(
        product={"name": "renderMain_beauty", "productBaseType": "render"},
        version={"version": 1},
        published_files=published_files,
    )
    monkeypatch.setattr(
        plugin, "_get_previous_versions",
        lambda project, folder, names: {name: prev_version for name in names},
    )

    class _Anatomy:
        def fill_root(self, value):
            return value

    # 1. Local + Reuse from Last Version + customFrameRange (no frames_to_fix)
    context = pyblish.api.Context()
    context.data["anatomy"] = _Anatomy()
    main_inst = context.create_instance("maxrenderMain")
    main_inst.data.update({
        "farm": False,
        "instance_node": "maxrenderMain",
        "projectEntity": {"name": "proj"},
        "folderEntity": {"id": "folder1"},
        "expectedFrameRange": [1001, 1002, 1003, 1004, 1005],
        "customFrameRange": [1001, 1003, 1005],
        "reuse_last_version": True,
        "publish_attributes": {},
    })
    local_aov = _make_local_aov(context)

    plugin.process(main_inst)

    assert main_inst.data["frames_to_render"] == [1001, 1003, 1005]
    assert local_aov.data["frames_to_render"] == [1001, 1003, 1005]
    assert local_aov.data["last_version_published_files"] == published_files

    # 2. Farm + Reuse from Last Version + customFrameRange (no frames_to_fix) -> untouched
    farm_inst = _make_instance({
        "farm": True,
        "instance_node": "maxrenderMain",
        "projectEntity": {"name": "proj"},
        "folderEntity": {"id": "folder1"},
        "expectedFrameRange": [1001, 1002, 1003, 1004, 1005],
        "customFrameRange": [1001, 1003, 1005],
        "reuse_last_version": True,
        "publish_attributes": {},
    })
    plugin.process(farm_inst)
    assert "frames_to_render" not in farm_inst.data

    # 3. frames_to_fix narrows customFrameRange when both are set
    fix_ctx = pyblish.api.Context()
    fix_ctx.data["anatomy"] = _Anatomy()
    fix_inst = fix_ctx.create_instance("maxrenderMain")
    fix_inst.data.update({
        "farm": False,
        "instance_node": "maxrenderMain",
        "projectEntity": {"name": "proj"},
        "folderEntity": {"id": "folder1"},
        "expectedFrameRange": [1001, 1002, 1003, 1004, 1005],
        "customFrameRange": [1001, 1003, 1005],
        "publish_attributes": {
            "CollectFramesFixDefMax": {"frames_to_fix": "1003"},
        },
    })
    _make_local_aov(fix_ctx)
    plugin.process(fix_inst)
    assert fix_inst.data["frames_to_render"] == [1003]


def test_validate_frame_range_frames_to_fix_uses_custom_frame_range(max_env):
    """ValidateFrameRangeFramesToFix validates against customFrameRange when set."""
    mod = importlib.import_module(
        "ayon_max.plugins.publish.validate_frame_range_frames_to_fix"
    )
    plugin = mod.ValidateFrameRangeFramesToFix()

    valid_inst = _make_instance({
        "expectedFrameRange": [1001, 1002, 1003, 1004, 1005],
        "customFrameRange": [1001, 1003, 1005],
        "frames_to_fix": "1003",
    })
    plugin.process(valid_inst)

    invalid_inst = _make_instance({
        "expectedFrameRange": [1001, 1002, 1003, 1004, 1005],
        "customFrameRange": [1001, 1003, 1005],
        "frames_to_fix": "1002",
    })
    with pytest.raises(PublishValidationError, match="not rendered"):
        plugin.process(invalid_inst)


def test_extract_local_render_uses_custom_frame_range(max_env):
    """ExtractLocalRender renders customFrameRange when frames_to_render is absent."""
    mod = importlib.import_module("ayon_max.plugins.publish.extract_render")
    rendered_frames = []
    max_env.render = lambda **kwargs: (
        rendered_frames.append(kwargs["frame"]),
        (None, False),
    )[1]

    instance = _make_instance({
        "farm": False,
        "multiCamera": False,
        "cameras": [],
        "creator_attributes": {"render_target": "local"},
        "expectedFrameRange": [1001, 1002, 1003, 1004, 1005],
        "customFrameRange": [1001, 1003, 1005],
    })

    mod.ExtractLocalRender().process(instance)

    assert rendered_frames == [1001, 1003, 1005]


def test_save_scenes_for_cameras_embeds_custom_frame_range(
    max_env, monkeypatch, tmp_path
):
    """SaveScenesForCamera uses customFrameRange when frames_to_render is absent."""
    mod = importlib.import_module(
        "ayon_max.plugins.publish.save_scenes_for_cameras"
    )
    max_env.maxFilePath = str(tmp_path) + "/"
    max_env.maxFileName = "scene.max"

    class _FakeRenderProducts:
        def image_format(self):
            return "exr"

    class _FakeRenderSettings:
        def __init__(self, data=None):
            pass

        def get_batch_render_output(self, camera):
            return str(tmp_path / f"out_{camera}..exr")

        def batch_render_elements(self, camera):
            pass

    captured_scripts = []

    def _fake_run_subprocess(cmd, logger=None, env=None):
        script_path = Path(cmd[1])
        captured_scripts.append(script_path.read_text(encoding="utf-8"))
        # Create expected output camera scene file
        cam_dir = tmp_path / "_scene"
        cam_dir.mkdir(parents=True, exist_ok=True)
        (cam_dir / "scene_Cam01.max").write_text("")

    monkeypatch.setattr(mod, "RenderProducts", _FakeRenderProducts)
    monkeypatch.setattr(mod, "RenderSettings", _FakeRenderSettings)
    monkeypatch.setattr(mod, "run_subprocess", _fake_run_subprocess)
    monkeypatch.setattr(
        mod.SaveScenesForCamera, "get_maxbatch_executable",
        staticmethod(lambda: "3dsmaxbatch.exe"),
    )

    instance = _make_instance({
        "multiCamera": True,
        "cameras": ["Cam01"],
        "farm": False,
        "customFrameRange": [1001, 1003, 1005],
    })

    mod.SaveScenesForCamera().process(instance)

    assert len(captured_scripts) == 1
    assert "for frame in [1001, 1003, 1005]:" in captured_scripts[0]
