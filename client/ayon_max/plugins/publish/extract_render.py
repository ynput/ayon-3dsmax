from __future__ import annotations

import os

from ayon_core.pipeline import publish
from ayon_core.pipeline.publish import PublishError
from ayon_max.api.lib import get_current_renderer, get_vray_settings


try:
    import pymxs
    from pymxs import runtime as rt

except ImportError:
    rt = None


def _append_camera_tag(filepath: str, camera_tag: str) -> str:
    """Insert `.<camera_tag>` before extension, preserving trailing dots."""
    if not filepath or not camera_tag:
        return filepath
    stem, ext = os.path.splitext(filepath)
    has_trailing_dot = stem.endswith(".")
    stem = stem.rstrip(".")
    suffix = "." if has_trailing_dot else ""
    return f"{stem}.{camera_tag}{suffix}{ext}"


class ExtractLocalRender(publish.Extractor):
    """Extract local render for 3dsmax"""

    label = "Extract Local Render"
    families = ["maxrender"]

    def process(self, instance):
        # Skip if explicitly marked for farm
        if instance.data.get("farm"):
            self.log.debug("Instance marked for farm, skipping local render.")
            return

        if instance.data.get("creator_attributes", {}).get(
            "render_target"
        ) != "local":
            self.log.debug(
                "Instance render target is not local, skipping local render."
            )
            return

        camera = next(iter(instance.data.get("cameras") or []), None)
        camera_node = (
            rt.getNodeByName(camera)
            if camera else rt.viewport.GetCamera()
        )
        kwargs = {
            "camera": camera_node,
            "cancelled": pymxs.byref(None),
            "vfb": False,
        }

        # `CollectFramesFixDefMax` decides which frames have to be rendered
        # when frames to fix are used; otherwise render custom frames if
        # configured, or fall back to the full expected frame range.
        frames_to_render = (
            instance.data.get("frames_to_render")
            or instance.data.get("customFrameRange")
        )
        if frames_to_render:
            self.log.info("Rendering only: %s", frames_to_render)
        else:
            frames_to_render = instance.data["expectedFrameRange"]

        camera_tag = instance.data.get("cameraFilenameTag", "")
        # `rt.render()` renders into memory unless an output file is given,
        # the scene output is not written for a single frame (headless 3ds
        # Max writes no file at all). Every frame is rendered into its own
        # output file, for all renderers, not only for Arnold.
        output_stem, output_ext = os.path.splitext(rt.rendOutputFilename)
        output_stem = output_stem.rstrip(".")

        orig_elements = []
        orig_vray = []
        orig_arnold = []
        if camera_tag:
            elem_mgr = rt.maxOps.GetCurRenderElementMgr()
            for index in range(elem_mgr.NumRenderElements()):
                elem = elem_mgr.GetRenderElement(index)
                if not elem or not elem.enabled:
                    continue
                orig_path = elem_mgr.GetRenderElementFilename(index)
                if not orig_path:
                    continue
                orig_elements.append((elem_mgr, index, orig_path))
                elem_mgr.SetRenderElementFilename(
                    index, _append_camera_tag(orig_path, camera_tag)
                )

            renderer = get_current_renderer()
            renderer_name = str(renderer).split(":")[0]
            if renderer_name.startswith("V_Ray_"):
                vray_settings = get_vray_settings(renderer_name, renderer)
                for attr in ("output_rawfilename", "output_splitfilename"):
                    val = getattr(vray_settings, attr, "")
                    if val:
                        orig_vray.append((vray_settings, attr, val))
                        setattr(
                            vray_settings,
                            attr,
                            _append_camera_tag(val, camera_tag),
                        )
            elif renderer_name.startswith("Arnold"):
                aov_mgr = getattr(renderer, "AOVManager", None)
                for driver in (getattr(aov_mgr, "drivers", None) or []):
                    orig_suffix = getattr(driver, "filenameSuffix", "")
                    if orig_suffix:
                        orig_arnold.append((driver, orig_suffix))
                        base = orig_suffix.rstrip(".")
                        driver.filenameSuffix = f"{base}.{camera_tag}."

        try:
            for frame in frames_to_render:
                if camera_tag:
                    output_file = (
                        f"{output_stem}.{camera_tag}.{frame:04d}{output_ext}"
                    )
                else:
                    output_file = f"{output_stem}.{frame:04d}{output_ext}"
                _, cancelled = rt.render(
                    frame=frame,
                    outputFile=output_file,
                    **kwargs,
                )
                if cancelled:
                    raise PublishError(f"Render cancelled at frame {frame}.")
        finally:
            for elem_mgr, index, orig_path in orig_elements:
                elem_mgr.SetRenderElementFilename(index, orig_path)
            for vray_settings, attr, orig_val in orig_vray:
                setattr(vray_settings, attr, orig_val)
            for driver, orig_suffix in orig_arnold:
                driver.filenameSuffix = orig_suffix

        self.log.debug("Local render extraction completed.")
