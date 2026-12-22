# -*- coding: utf-8 -*-
import pyblish.api
from pymxs import runtime as rt
from ayon_max.api.lib import (
    get_custom_frames,
    get_scene_render_frames
)


class CollectFrameRange(pyblish.api.InstancePlugin):
    """Collect Frame Range."""

    # move the collector order later to ensure
    # it run after CollectCustomFrameRange in Core addon
    order = pyblish.api.CollectorOrder + 0.019
    label = "Collect Frame Range"
    hosts = ['max']
    families = ["camera", "maxrender",
                "pointcache", "pointcloud",
                "review", "tycache",
                "tyspline", "redshiftproxy",
                "vdbcache"]

    def process(self, instance):
        if instance.data["productBaseType"] == "maxrender":
            frame_range = get_scene_render_frames()
            instance.data["frameStartHandle"] = frame_range[0]
            instance.data["frameEndHandle"] = frame_range[-1]
            instance.data["expectedFrameRange"] = frame_range

            custom_frames = get_custom_frames(instance)
            if custom_frames is not None:
                instance.data["customFrameRange"] = custom_frames

        elif instance.data["productBaseType"] in {"tycache", "tyspline"}:
            operator = instance.data["operator"]
            instance.data["frameStartHandle"] = rt.getProperty(operator, "frameStart")
            instance.data["frameEndHandle"] = rt.getProperty(operator, "frameEnd")
        elif "tyflow_vdb" in instance.data["families"]:
            operator = instance.data["operator"]
            # The TyFlow timing interval values have to be cast to int so
            #   they can be compared with the folder frame range.
            instance.data["frameStartHandle"] = int(
                rt.getProperty(operator, "timingIntervalStart"))
            instance.data["frameEndHandle"] = int(
                rt.getProperty(operator, "timingIntervalEnd"))
        else:
            instance.data["frameStartHandle"] = int(rt.animationRange.start)
            instance.data["frameEndHandle"] = int(rt.animationRange.end)
