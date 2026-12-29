# -*- coding: utf-8 -*-
"""Creator plugin for creating render instances."""
import os

from ayon_core.lib import EnumDef
from ayon_core.pipeline import CreatorError, registered_host

from ayon_max.api.plugin import MaxCreator
from ayon_max.api.lib_rendersettings import RenderSettings

from pymxs import runtime as rt


class CreateRender(MaxCreator):
    """Creator plugin for Renders."""

    identifier = "io.ayon.creators.max.render"
    label = "Render"
    product_base_type = "renderlayer"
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
        return ["renderlayer", "supports.customFrameRange"]
