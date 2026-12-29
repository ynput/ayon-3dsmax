from __future__ import annotations

import os

from ayon_core.pipeline import publish
from ayon_core.pipeline.publish import PublishError


try:
    import pymxs
    from pymxs import runtime as rt

except ImportError:
    rt = None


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
        if not instance.data.get("multiCamera"):
            camera = next(iter(instance.data.get("cameras", [])), None)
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

            # `rt.render()` renders into memory unless an output file is given,
            # the scene output is not written for a single frame (headless 3ds
            # Max writes no file at all). Every frame is rendered into its own
            # output file, for all renderers, not only for Arnold.
            output_name, output_ext = os.path.splitext(rt.rendOutputFilename)
            for frame in frames_to_render:
                output_file = f"{output_name}{frame:04d}{output_ext}"
                _, cancelled = rt.render(
                    frame=frame,
                    outputFile=output_file,
                    **kwargs
                )
                if cancelled:
                    raise PublishError(f"Render cancelled at frame {frame}.")
            self.log.debug("Local render extraction completed.")
        else:
            self.log.debug(
                "Local render extraction for multi-camera is already "
                "performed during multi-camera scene extraction."
            )
