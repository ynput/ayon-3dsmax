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
    extraction.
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
            self._export_vdb_frame(operator, start_frame, end_frame)

        files = self._get_exported_files(stagingdir, product_name)

        representation = {
            "name": "vdb",
            "ext": "vdb",
            "files": files if len(files) > 1 else files[0],
            "stagingDir": stagingdir,
        }
        representations.append(representation)
        self.log.debug(
            f"Extracted {len(files)} VDB file(s) to: {stagingdir}")

    def _export_vdb_frame(self, operator, start_frame, end_frame):
        """Export VDB files via autoExport frame stepping or exportVDB().

        When the operator supports 'autoExport', stepping the time slider
        writes VDB files after each simulation timestep. Playing the
        animation can skip frames, therefore the time slider is moved
        frame by frame. The current frame is restored by
        'maintained_slider_time' when the extraction is done.

        When 'autoExport' is unavailable or disabled, fall back to calling
        ``operator.exportVDB()`` once for the full configured frame range.

        Args:
            operator (rt.MXSWrapperBase): TyFlow 'Export VDB' operator.
            start_frame (int): First frame to export.
            end_frame (int): Last frame to export.
        """
        if rt.hasProperty(operator, "autoExport"):
            for frame in range(start_frame, end_frame + 1):
                self.log.debug(
                    f"Exporting VDB frame {frame} with '{operator.name}'...")
                rt.sliderTime = frame
            return

        export_vdb = getattr(operator, "exportVDB", None)
        if not callable(export_vdb):
            raise PublishError(
                f"TyFlow operator '{operator.name}' supports neither "
                "'autoExport' nor 'exportVDB()'."
            )
        self.log.debug(
            f"Exporting VDB with '{operator.name}.exportVDB()'."
        )
        export_vdb()

    def _get_exported_files(self, stagingdir, product_name):
        """Get the exported VDB files sorted by filename.

        Args:
            stagingdir (str): Directory where the VDB files were written.
            product_name (str): Product name used for the exported files.

        Returns:
            list[str]: Exported VDB filenames sorted by name.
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
            exported_files.append(filename)

        if not exported_files:
            raise PublishError(
                f"No VDB files for product '{product_name}' were exported "
                f"to '{stagingdir}'. Make sure the TyFlow flow is simulated "
                "and that an 'Export VDB' operator is added to the instance."
            )

        return sorted(exported_files)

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
        suffix = filename_stem.removeprefix(product_name)
        return bool(re.fullmatch(r"[_.\-]?\d+", suffix))
