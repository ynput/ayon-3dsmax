# -*- coding: utf-8 -*-
"""Collect Render"""
from __future__ import annotations
import copy
import os
import pyblish.api
import ayon_api
from typing import Dict

import pymxs
from pymxs import runtime as rt
from ayon_max.api import colorspace
from ayon_max.api.lib import (
    get_ayon_data,
    get_max_version,
    get_current_renderer,
)
from ayon_max.api.lib_renderproducts import RenderProducts


def get_cameras_from_node(members) -> list:
    """Get deduplicated camera nodes from instance members.

    Excludes camera target nodes (`rt.Targetobject`) for Physical/Target
    cameras by checking membership in `rt.Camera.classes`.

    Args:
        members (list): The list of instance members.

    Returns:
        list: A list of camera objects.
    """
    cameras = []
    seen = set()

    def _add_if_camera(node):
        if node is None:
            return
        if rt.classOf(node) not in rt.Camera.classes:
            return
        key = getattr(node, "handle", node.name)
        if key not in seen:
            seen.add(key)
            cameras.append(node)

    for member in members:
        if member is None:
            continue
        _add_if_camera(member)
        if hasattr(member, "children"):
            for child in member.children:
                _add_if_camera(child)
    return cameras


def _copy_instance_data(source_data: dict) -> dict:
    """Shallow-copy instance data while deepcopying nested dict/list fields."""
    copied = dict(source_data)
    for key in ("families", "creator_attributes", "publish_attributes"):
        if key in source_data:
            copied[key] = copy.deepcopy(source_data[key])
    if "transientData" in source_data:
        copied["transientData"] = dict(source_data["transientData"])
    return copied


class CollectRenderCameras(pyblish.api.InstancePlugin):
    """Spawn per-camera `maxrender` instances from `renderlayer` containers.

    Runs before `CollectInstanceEntities` (`CollectorOrder - 0.4`) and
    `CollectRenderedFiles` (`CollectorOrder - 0.2`) so every spawned render
    instance has its final `folderPath`, `task`, and `productName` before
    entity and rendered-file collection.
    """

    order = pyblish.api.CollectorOrder - 0.49
    label = "Collect 3dsmax Render Cameras"
    hosts = ["max"]
    families = ["renderlayer"]

    def process(self, instance):
        context = instance.context
        members = self._get_container_members(instance)
        cameras = get_cameras_from_node(members)
        if not cameras:
            viewport_camera = rt.viewport.GetCamera()
            cameras = [viewport_camera] if viewport_camera is not None else [None]

        base_product_name = str(
            instance.data.get("productName") or instance.name
        )
        base_variant = instance.data.get("variant", "")
        base_product_type = instance.data.get("productType")
        if (
            not base_product_type
            or base_product_type == instance.data.get("productBaseType")
        ):
            base_product_type = "maxrender"

        base_families = [
            fam for fam in (instance.data.get("families") or [])
            if fam != "renderlayer"
        ]
        if "maxrender" not in base_families:
            base_families.insert(0, "maxrender")

        multi_camera = len(cameras) > 1
        for camera_node in cameras:
            if multi_camera:
                camera_clean = camera_node.name.replace(":", "_")
                cam_product_name = f"{base_product_name}_{camera_clean}"
                cam_variant = (
                    f"{base_variant}_{camera_clean}"
                    if base_variant
                    else camera_clean
                )
                cam_label = cam_product_name
            else:
                cam_product_name = base_product_name
                cam_variant = base_variant
                cam_label = instance.data.get("label") or cam_product_name
            cam_instance = context.create_instance(cam_product_name)
            cam_data = _copy_instance_data(instance.data)
            cam_data.update({
                "name": cam_product_name,
                "label": cam_label,
                "productName": cam_product_name,
                "variant": cam_variant,
                "productBaseType": "maxrender",
                "productType": base_product_type,
                "family": "maxrender",
                "families": list(base_families),
                "cameras": [camera_node.name] if camera_node is not None else None,
                "members": [camera_node] if camera_node is not None else [],
            })
            cam_instance.data.update(cam_data)

        # Remove the parent `renderlayer` container instance so Deadline global
        # farm plugins (which match `renderlayer` in FARM_FAMILIES) only run
        # on the spawned `maxrender` instances.
        context.remove(instance)

    @staticmethod
    def _get_container_members(instance) -> list:
        """Read member nodes directly from the instance container modifier."""
        instance_node = instance.data.get("instance_node")
        if not instance_node:
            return []
        container = rt.GetNodeByName(instance_node)
        if not container or not container.modifiers:
            return []
        ayon_data = get_ayon_data(container.modifiers[0])
        if not ayon_data:
            return []
        return [
            member.node for member in ayon_data.all_handles
            if member is not None and member.node is not None
        ]


class CollectRender(pyblish.api.InstancePlugin):
    """Collect Render for Deadline"""

    order = pyblish.api.CollectorOrder + 0.02
    label = "Collect 3dsmax Render Layers"
    hosts = ["max"]
    families = ["maxrender"]
    settings_category = "max"

    # Settings
    sync_workfile_version = False
    sync_current_workfile_name = True

    def process(self, instance):
        context = instance.context

        filepath = context.data["currentFile"]

        if self.sync_current_workfile_name:
            filename = os.path.basename(filepath)
            filename_pattern = os.path.splitext(filename)[0].strip(".")
            instance.data["original_workfile_pattern"] = filename_pattern
        else:
            # Backwards compatibility for render pre-create settings.
            filename_pattern = (
                instance.data.get("original_workfile_pattern")
                or instance.data.get("AssetName", "").strip(".")
            )
            instance.data["original_workfile_pattern"] = filename_pattern
        renderer = get_current_renderer()
        renderer_name = str(renderer).split(":")[0]
        renderproducts = RenderProducts(context.data["project_settings"])
        img_format = renderproducts.image_format()
        expected_frames = instance.data.get("expectedFrameRange", [])
        custom_frames = instance.data.get("customFrameRange", [])
        if custom_frames:
            expected_frames = sorted(set(expected_frames) | set(custom_frames))
        render_instances = [
            inst for inst in context
            if inst.data.get("productBaseType") == "maxrender"
            or "maxrender" in (inst.data.get("families") or [])
        ]
        existing_cameras = instance.data.get("cameras") or []
        if existing_cameras:
            camera_name_raw = existing_cameras[0]
        else:
            camera = rt.viewport.GetCamera()
            camera_list = get_cameras_from_node(
                instance.data.get("members") or []
            )
            if camera_list:
                camera = camera_list[-1]
            camera_name_raw = camera.name if camera else ""
            instance.data["cameras"] = (
                [camera_name_raw] if camera_name_raw else None
            )

        camera_name = (
            camera_name_raw
            if len(render_instances) > 1 and camera_name_raw
            else ""
        )
        instance.data["cameraFilenameTag"] = (
            camera_name.replace(":", "_") if camera_name else ""
        )
        files_by_aov: Dict[str, list[str]] = renderproducts.get_render_products(
            expected_frames, camera=camera_name
        )

        if "expectedFiles" not in instance.data:
            instance.data["expectedFiles"] = list()
            instance.data["files"] = list()
            instance.data["expectedFiles"].append(files_by_aov)
            instance.data["files"].append(files_by_aov)
        # OCIO config not support in
        # most of the 3dsmax renderers
        # so this is currently hard coded
        colorspace_data = self.get_colorspace_data() or {}
        self.log.debug(f"Collected colorspace data: {colorspace_data}")
        if colorspace_data:
            instance.data.update(colorspace_data)

        instance.data["publishJobState"] = "Suspended"
        instance.data["attachTo"] = []

        product_base_type = "maxrender"

        # Keep custom product type only if is not the same
        #   as product base type
        product_type = instance.data["productType"]
        if product_type == instance.data["productBaseType"]:
            product_type = product_base_type

        creator_attribute = instance.data.get("creator_attributes", {})
        farm_render: bool = (
            creator_attribute.get("render_target", "farm") == "farm"
        )
        self._precollect_required_data(instance)

        # set the colorspace data for each AOV in the instance data
        colorspace_product = colorspace.ARenderProduct(
            instance.data["frameStartHandle"],
            instance.data["frameEndHandle"]
        )
        if colorspace_data:
            for aov_name in files_by_aov.keys():
                colorspace_product.add_colorspace_data(
                    product_name=aov_name,
                    colorspace=colorspace_data["colorspace"],
                    view=colorspace_data["sceneView"],
                    display=colorspace_data["sceneDisplay"]
                )

        instance.data["renderProducts"] = colorspace_product

        families = list(instance.data.get("families") or [])
        if product_base_type not in families:
            families.append(product_base_type)

        data = {
            "folderPath": instance.data["folderPath"],
            "productName": str(instance.name),
            "publish": True,
            "maxversion": str(get_max_version()),
            "imageFormat": img_format,
            "productBaseType": product_base_type,
            "productType": product_type,
            "family": product_base_type,
            "families": families,
            "renderer": renderer_name,
            "source": filepath,
            "plugin": "3dsmax",
            "frameStart": instance.data["frameStartHandle"],
            "frameEnd": instance.data["frameEndHandle"],
            "resolutionWidth": rt.renderWidth,
            "resolutionHeight": rt.renderHeight,
            "farm": farm_render,
            "sync_current_workfile_name": self.sync_current_workfile_name,
        }

        # sync workfile version
        if self.sync_workfile_version:
            version = context.data.get("version")
            if version is None:
                self.log.warning(
                    "Unable to sync workfile version because no context "
                    "version was found. Make sure the workfile is saved "
                    "with a version number in its name."
                )
            else:
                data["version"] = version
                for _instance in context:
                    if _instance.data["productBaseType"] == "workfile":
                        _instance.data["version"] = version

        instance.data.update(data)
        # TODO: this should be unified with maya and its "multipart" flag
        #       on instance.
        if renderer_name == "Redshift_Renderer":
            instance.data.update(
                {"separateAovFiles": rt.Execute(
                    "renderers.current.separateAovFiles")})

        self.log.info("data: {0}".format(data))

    def get_colorspace_data(self) -> Dict[str, str]:
        """Get colorspace data from the ColorPipelineMgr.

        Returns:
            Dict[str, str]: A dictionary containing colorspace data. Empty dict
                is returned when colorspace data is not available.
        """
        if int(get_max_version()) < 2024:
            return {}

        colorspace_mgr = rt.ColorPipelineMgr
        ocio_path: str = colorspace_mgr.OCIOConfigPath
        if not ocio_path:
            return {}
        display_ref = pymxs.byref("")
        view_ref = pymxs.byref("")
        _, display, view =colorspace_mgr.GetDefaultDisplayViewTransform(
            rt.Name("Global"),
            False,
            display_ref,
            view_ref
        )

        return {
            "colorspaceConfig": ocio_path,
            "sceneDisplay": display,
            "sceneView": view,
            "colorspace": colorspace_mgr.RenderingColorSpace
        }

    def _precollect_required_data(self, instance: pyblish.api.Instance) -> None:
        """Ensure required data is present.

        Some data may not exist yet in the instance at this point, so we need
        to ensure it is there for certain function calls, like
        `create_instances_for_aov` requiring `taskEntity` in instance data
        if setting `use_legacy_product_names_for_renders` is disabled which is
        usually collected at a later order by `CollectAnatomyInstanceData`.

        Args:
            instance (pyblish.api.Instance): The instance to ensure data for.
        """

        project_name: str = instance.context.data["projectName"]

        # Add folderEntity
        if "folderEntity" not in instance.data:
            self.log.debug("Collecting folder entity for instance...")
            instance.data["folderEntity"] = ayon_api.get_folder_by_path(
                project_name=project_name,
                folder_path=instance.data["folderPath"],
            )
        folder_entity = instance.data["folderEntity"]

        # Add taskEntity
        if "taskEntity" not in instance.data:
            self.log.debug("Collecting task entity for instance...")
            project_name: str = instance.context.data["projectName"]
            instance.data["taskEntity"] = ayon_api.get_task_by_name(
                project_name=project_name,
                task_name=instance.data["task"],
                folder_id=folder_entity["id"],
            )
