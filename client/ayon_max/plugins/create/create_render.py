# -*- coding: utf-8 -*-
"""Creator plugin for creating render instances."""
import os

from ayon_core.lib import EnumDef
from ayon_core.pipeline import CreatorError, registered_host

from ayon_max.api.lib import maintained_selection
from ayon_max.api.plugin import MaxCreator
from ayon_max.api.lib_rendersettings import RenderSettings

from pymxs import runtime as rt


def _get_selected_cameras(nodes) -> list:
    """Return deduplicated camera nodes from a selection.

    Excludes camera target nodes (`rt.Targetobject`) for Physical/Target
    cameras by checking membership in `rt.Camera.classes`.
    """
    cameras = []
    seen = set()
    for node in nodes:
        if rt.classOf(node) in rt.Camera.classes and node not in seen:
            seen.add(node)
            cameras.append(node)
        if hasattr(node, "children"):
            for child in node.children:
                if (
                    rt.classOf(child) in rt.Camera.classes
                    and child not in seen
                ):
                    seen.add(child)
                    cameras.append(child)
    return cameras


class CreateRender(MaxCreator):
    """Creator plugin for Renders."""

    identifier = "io.ayon.creators.max.render"
    label = "Render"
    product_base_type = "maxrender"
    product_type = product_base_type
    icon = "gear"

    render_target = "farm"

    def create(self, product_name, instance_data, pre_create_data):
        file = rt.maxFileName
        host = registered_host()
        current_file = host.get_current_workfile()
        if not current_file or not file:
            raise CreatorError(
                "Please save the scene before creating render instance"
            )
        filename, _ = os.path.splitext(file)
        instance_data["original_workfile_pattern"] = filename.strip(".")
        instance_data["families"] = self.get_published_families()

        selected_cameras = []
        if pre_create_data.get("use_selection"):
            selected_cameras = _get_selected_cameras(
                rt.GetCurrentSelection()
            )

        if len(selected_cameras) > 1:
            base_variant = instance_data.get("variant", "")
            first_instance = None
            with maintained_selection():
                for camera_node in selected_cameras:
                    camera_clean = camera_node.name.replace(":", "_")
                    cam_product_name = f"{product_name}_{camera_clean}"
                    cam_instance_data = dict(instance_data)
                    cam_instance_data["variant"] = (
                        f"{base_variant}_{camera_clean}"
                        if base_variant
                        else camera_clean
                    )
                    rt.Select([camera_node])
                    instance = super(CreateRender, self).create(
                        cam_product_name,
                        cam_instance_data,
                        pre_create_data,
                    )
                    if first_instance is None:
                        first_instance = instance
            if first_instance is not None:
                RenderSettings(data=first_instance.data).render_output()
            return

        if len(selected_cameras) == 1:
            with maintained_selection():
                rt.Select([selected_cameras[0]])
                instance = super(CreateRender, self).create(
                    product_name,
                    instance_data,
                    pre_create_data,
                )
        else:
            instance = super(CreateRender, self).create(
                product_name,
                instance_data,
                pre_create_data,
            )

        # set output paths for rendering (mandatory for deadline)
        RenderSettings(data=instance.data).render_output()

    def get_instance_attr_defs(self):
        render_target_items: dict[str, str] = {
            "local": "Local machine rendering",
            "local_no_render": "Use existing frames (local)",
            "farm": "Farm Rendering",
        }
        return [
            EnumDef("render_target",
                    items=render_target_items,
                    label="Render target",
                    default=self.render_target),
        ]

    def get_pre_create_attr_defs(self):
        return super(CreateRender, self).get_pre_create_attr_defs()

    def get_published_families(self):
        return ["maxrender", "supports.customFrameRange"]
