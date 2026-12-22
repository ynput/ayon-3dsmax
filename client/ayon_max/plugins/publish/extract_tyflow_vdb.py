# -*- coding: utf-8 -*-
"""Extractor for VDB files written by TyFlow's 'Export VDB' operator."""
import contextlib
import os
import re

import pyblish.api
from pymxs import runtime as rt

from ayon_core.pipeline import publish
from ayon_core.pipeline.publish import PublishError
from ayon_max.api.lib import (
    animation_range_without_loop,
    maintained_selection,
    maintained_slider_time,
    maintained_tyflow_vdb_export,
)


class ExtractTyFlowVDB(publish.Extractor):
    """Extract VDB files with a TyFlow 'Export VDB' operator.

    TyFlow writes the VDB files after each simulation timestep, so the
    time slider is moved through the frame range explicitly instead of
    playing the animation (which can skip frames). The operator is
    switched into 'auto export' mode only for the duration of the
    extraction, and the exported files are validated against the instance
    frame range before a representation is created.
    """

    order = pyblish.api.ExtractorOrder - 0.2
    label = "Extract VDB (TyFlow)"
    hosts = ["max"]
    families = ["tyflow_vdb"]

    def process(self, instance):
        self.log.debug("Extracting VDB...")

        stagingdir = self.staging_dir(instance)
        operator = instance.data["operator"]
        representations = instance.data.setdefault("representations", [])
        start_frame = int(instance.data["frameStartHandle"])
        end_frame = int(instance.data["frameEndHandle"])

        product_name = instance.data["productName"]
        filepath = os.path.join(stagingdir, f"{product_name}.vdb")

        with contextlib.ExitStack() as stack:
            # Entered first so the current frame is restored after the
            #   animation range has been restored.
            stack.enter_context(maintained_slider_time())
            stack.enter_context(maintained_selection())
            stack.enter_context(
                animation_range_without_loop(start_frame, end_frame)
            )
            stack.enter_context(
                maintained_tyflow_vdb_export(operator, filepath)
            )
            for frame in range(start_frame, end_frame + 1):
                self._export_vdb_frame(operator, frame)

        files = self._get_exported_files(
            stagingdir, product_name, start_frame, end_frame)

        representation = {
            "name": "vdb",
            "ext": "vdb",
            "files": files if len(files) > 1 else files[0],
            "stagingDir": stagingdir,
        }
        representations.append(representation)
        self.log.debug(
            f"Extracted {len(files)} VDB file(s) to: {stagingdir}")

    def _export_vdb_frame(self, operator, frame):
        """Turn the time slider to the frame so TyFlow exports it.

        TyFlow exports the VDB files after each simulation timestep, so
        every frame of the range has to be evaluated. Playing the
        animation can skip frames, therefore the time slider is moved
        frame by frame. The current frame is restored by
        'maintained_slider_time' when the extraction is done.

        Args:
            operator (rt.MXSWrapperBase): TyFlow 'Export VDB' operator.
            frame (int): Frame to export.
        """
        self.log.debug(
            f"Exporting VDB frame {frame} with '{operator.name}'...")
        rt.sliderTime = frame

    def _get_exported_files(
            self, stagingdir, product_name, start_frame, end_frame):
        """Get the exported VDB files and validate the frame range.

        Args:
            stagingdir (str): Directory where the VDB files were written.
            product_name (str): Product name used for the exported files.
            start_frame (int): Expected first frame.
            end_frame (int): Expected last frame.

        Returns:
            list[str]: Exported VDB filenames sorted by frame.
        """
        exported_files = []
        for filename in os.listdir(stagingdir):
            if not filename.lower().endswith(".vdb"):
                continue
            if not self._matches_product_name(
                    os.path.splitext(filename)[0], product_name):
                # Files of other products, or files left over from a
                #   previous run, must not be published.
                continue
            frame = self._get_frame_from_filename(filename)
            if frame is None and start_frame == end_frame:
                # A single frame export does not have to contain the
                #   frame number in the filename.
                frame = start_frame
            exported_files.append((frame, filename))
        exported_files.sort(key=lambda item: (item[0] is None, item[0] or 0))

        if not exported_files:
            raise PublishError(
                "No VDB files for product '{}' were exported to '{}'. Make "
                "sure the TyFlow flow is simulated and that an 'Export "
                "VDB' operator is added to the instance.".format(
                    product_name, stagingdir)
            )

        filenames = [filename for _, filename in exported_files]
        expected_frames = set(range(start_frame, end_frame + 1))
        exported_frames = {
            frame for frame, _ in exported_files if frame is not None
        }
        missing_frames = expected_frames - exported_frames
        if missing_frames:
            raise PublishError(
                "Exported VDB files do not match the expected frame range "
                "({}-{}). Missing frames: {}. Exported files: {}".format(
                    start_frame,
                    end_frame,
                    ", ".join(
                        str(frame) for frame in sorted(missing_frames)),
                    ", ".join(filenames),
                )
            )
        return filenames

    @staticmethod
    def _matches_product_name(filename_stem, product_name):
        """Check whether an exported VDB file belongs to the product.

        TyFlow writes the files by appending the frame number to the
        filename it was given, optionally separated by '_', '.' or '-'.

        Args:
            filename_stem (str): Filename without the '.vdb' extension.
            product_name (str): Product name used for the export.

        Returns:
            bool: Whether the file was written for the product.
        """
        if filename_stem == product_name:
            return True
        if not filename_stem.startswith(product_name):
            return False
        suffix = filename_stem[len(product_name):]
        return bool(re.fullmatch(r"[_.\-]?\d+", suffix))

    @staticmethod
    def _get_frame_from_filename(filename):
        """Get the frame number from a VDB filename, if there is any.

        Args:
            filename (str): Name of the exported VDB file.

        Returns:
            int | None: Frame number parsed from the filename.
        """
        match = re.search(r"(\d+)(?!.*\d)", os.path.splitext(filename)[0])
        if match is None:
            return None
        return int(match.group(1))
