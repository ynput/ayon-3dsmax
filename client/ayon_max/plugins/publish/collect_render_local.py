
import pyblish.api

from ayon_core.pipeline.farm.pyblish_functions import (
    create_skeleton_instance,
    create_instances_for_aov
)


class CollectLocalRenderInstances(pyblish.api.InstancePlugin):
    """Collect instances for local render.
    """
    order = pyblish.api.CollectorOrder + 0.31
    families = ["maxrender"]

    label = "Collect local render instances"

    transfer_keys = {
        "creator_attributes",
        "instance_node",
        "members",
        "cameras",
        "colorspaceConfig",
        "colorspace",
        "sceneDisplay",
        "sceneView",
    }

    def process(self, instance):
        if instance.data.get("farm"):
            self.log.debug("Render on farm is enabled. "
                           "Skipping local render collecting.")
            return

        self.log.debug("Expected files for local render: %s",
                       instance.data.get("expectedFiles"))

        # Use same logic as how instances get created for farm submissions
        skeleton = create_skeleton_instance(
            instance,
            # TODO: These should be fixed in core to just allow the default
            #  None to work
            families_transfer=[],
            instance_transfer={},
        )

        custom_frames = instance.data.get("customFrames")
        reuse_last_version = instance.data.get("reuse_last_version", False)
        frames_to_render = (
            custom_frames
            if custom_frames and not reuse_last_version
            else None
        )

        aov_instances = create_instances_for_aov(
            instance=instance,
            skeleton=skeleton,
            aov_filter={"max": [r".*"]},  # allow all as reviewables
            skip_integration_repre_list=[],
            do_not_add_review=False,
            frames_to_render=frames_to_render,
        )

        # Add non-picklable instance data to AOV instances after creation
        for aov_instance in aov_instances:
            for key in self.transfer_keys:
                if key in instance.data:
                    aov_instance[key] = instance.data[key]

        # Create instances for each AOV
        context = instance.context
        anatomy = context.data["anatomy"]

        render_target = instance.data.get("creator_attributes", {}).get(
            "render_target", "local"
        )
        custom_frame_range = instance.data.get("customFrameRange")

        # Add the instances directly to the current publish context
        for aov_instance_data in aov_instances:
            # The `create_instances_for_aov` makes some paths rootless paths,
            # like the "stagingDir" for each representation which we will make
            # absolute again.
            for repre in aov_instance_data["representations"]:
                repre["stagingDir"] = anatomy.fill_root(repre["stagingDir"])
            aov_instance = context.create_instance(
                aov_instance_data["productName"]
            )
            aov_instance.data.update(aov_instance_data)
            aov_instance.data["families"] = [f"render.{render_target}"]

            # Pass customFrameRange as frames_to_render so ExtractLastPublished
            # fills the remaining expected frames from the previous version even
            # when CollectFramesFixDefMax is disabled.
            if render_target == "local" and reuse_last_version and custom_frame_range:
                aov_instance.data["frames_to_render"] = list(custom_frame_range)

            # The hasExplicitFrames flag would ensure the preset frame ranges are
            # preserved and not renumbered to consecutive frame ranges on publish.
            aov_instance.data["hasExplicitFrames"] = True

            # Pass on 'review' family
            if "review" in aov_instance_data["families"]:
                aov_instance.data["families"].append("review")

        # Skip integrating original render instance.
        # We are not removing it because it's used to trigger the render.
        instance.data["integrate"] = False
