import os


try:
    from pymxs import runtime as rt

except ImportError:
    rt = None


from ayon_core.lib import Logger
from ayon_core.settings import get_project_settings
from ayon_core.pipeline import get_current_project_name
from ayon_core.pipeline.context_tools import get_current_folder_entity

from ayon_max.api.lib import (
    set_render_frame_range,
    get_current_renderer,
    get_frame_range,
    get_default_render_folder,
    get_multipass_setting,
    get_vray_settings,
    is_vray_exr_saverawfile,
)


# Note that V-Ray is handled as a special case
# in the `is_supported_renderer` function
SUPPORTED_RENDERERS = {
    "ART_Renderer",
    "Redshift_Renderer",
    "Default_Scanline_Renderer",
    "Quicksilver_Hardware_Renderer",
}

def is_supported_renderer(renderer_name: str) -> bool:
    """Whether ayon-max supports the relevant renderer."""
    if renderer_name in SUPPORTED_RENDERERS:
        return True
    return False


def get_arnold_driver_for_image_format(image_format: str):
    """Get the corresponding Arnold driver class for a given image format."""
    ARNOLD_DRIVERS = {
        "exr": rt.ArnoldEXRDriver,
        "png": rt.ArnoldPNGDriver,
        "jpg": rt.ArnoldJPEGDriver,
        "tif": rt.ArnoldTIFFDriver,
    }
    return ARNOLD_DRIVERS.get(image_format)


class RenderSettings(object):

    log = Logger.get_logger("RenderSettings")

    _aov_chars = {
        "dot": ".",
        "dash": "-",
        "underscore": "_"
    }

    def __init__(self, project_settings=None, data: dict=None):
        """
        Set up the naming convention for the render
        elements for the deadline submission
        """

        self._project_settings = project_settings
        if not self._project_settings:
            self._project_settings = get_project_settings(
                get_current_project_name()
            )
        self._data = data if data else {}

    def set_render_camera(self, selection):
        for sel in selection:
            # to avoid Attribute Error from pymxs wrapper
            if rt.classOf(sel) in rt.Camera.classes:
                rt.viewport.setCamera(sel)
                return
        raise RuntimeError("Active Camera not found")

    def render_output(self):
        # Set output paths for current workfile using project settings templates.
        file = rt.maxFileName
        # Resolve project settings used for output path formatting.
        setting = self._project_settings
        container = self._data["instance_node"]
        render_folder = get_default_render_folder(self._data, setting)
        filename, _ = os.path.splitext(file)
        sync_name = self._data.get("sync_current_workfile_name", True)
        output_dir = os.path.join(render_folder, filename.strip(".")) if sync_name else render_folder
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)
        # hard-coded, should be customized in the setting
        folder_attributes = get_current_folder_entity()["attrib"]

        # get project resolution
        width = folder_attributes.get("resolutionWidth")
        height = folder_attributes.get("resolutionHeight")
        # Set Frame Range
        frame_range = get_frame_range()
        set_render_frame_range(
            frame_range["frameStartHandle"], frame_range["frameEndHandle"]
        )
        # get the production render
        renderer = get_current_renderer()
        renderer_name = str(renderer).split(":")[0]

        img_fmt = self._project_settings["max"]["RenderSettings"]["image_format"]   # noqa
        output = os.path.join(output_dir, container)
        try:
            aov_separator = self._aov_chars[(
                self._project_settings["max"]
                                      ["RenderSettings"]
                                      ["aov_separator"]
            )]
        except KeyError:
            aov_separator = "."
        output_filename = f"{output}..{img_fmt}"
        output_filename = output_filename.replace("{aov_separator}",
                                                  aov_separator)
        multipass_enabled = get_multipass_setting(renderer_name, setting)
        if renderer_name == "VUE_File_Renderer":
            rt.rendOutputFilename = output_filename
            return
        # TODO: Finish the arnold render setup
        elif renderer_name == "Arnold":
            # We should remove this
            rt.rendOutputFilename = output_filename
            self.arnold_setup(output_dir, container, multipass_enabled)

        elif is_supported_renderer(renderer_name):
            rt.rendOutputFilename = output_filename
            self.render_element_layer(output, width, height, img_fmt)

        elif renderer_name.startswith("V_Ray_"):
            vr_settings = get_vray_settings(renderer_name, renderer)
            vr_settings.output_force32bit_3dsmax_vfb = True
            vr_settings.output_splitgbuffer = multipass_enabled
            if img_fmt == "exr":
                vr_settings.output_saverawfile = True
                vr_settings.output_rawfilename = f"{output}.{img_fmt}"
            else:
                if hasattr(vr_settings, "output_saverawfile"):
                    vr_settings.output_saverawfile = False
                if hasattr(vr_settings, "output_rawfilename"):
                    vr_settings.output_rawfilename = ""

            if multipass_enabled:
                rt.rendOutputFilename = output_filename
                vr_settings.output_splitfilename = f"{output}.{img_fmt}"
            else:
                # Keep the scene render output in sync with the current
                # naming even when raw EXR is the actual beauty output. It is
                # not written while `rendSaveFile` is off.
                rt.rendOutputFilename = f"{output}..{img_fmt}"
                # Do not keep a split filename from a previous publish. A
                # stale value would wrongly make the beauty pass look like it
                # is not written (issue #138).
                if hasattr(vr_settings, "output_splitfilename"):
                    vr_settings.output_splitfilename = ""

            self.render_element_layer(output, width, height, img_fmt)
        # TODO: supports multipass for different renderers
        elif renderer_name == "Redshift_Renderer":
            rt.rendOutputFilename = output_filename
            rt.renderers.production.separateAovFiles = multipass_enabled
            if img_fmt == "exr" and multipass_enabled:
                rt.renderers.production.OutputExrMultipart = multipass_enabled

        # prevent rendering extra files when using V-Ray
        rt.rendSaveFile = not (
            renderer_name.startswith("V_Ray_")
            and is_vray_exr_saverawfile(img_fmt, vr_settings)
        )
        rt.renderSceneDialog.update()

    def arnold_setup(self, output_dir, container, multipass_enabled):
        # get Arnold RenderView run in the background
        # for setting up renderable camera
        multipass = str(multipass_enabled).lower()
        arv = rt.MAXToAOps.ArnoldRenderView()
        render_camera = rt.viewport.GetCamera()
        if render_camera:
            arv.setOption("Camera", str(render_camera))

        # TODO: add AOVs and extension
        img_fmt = self._project_settings["max"]["RenderSettings"]["image_format"]   # noqa
        # TODO: enhance this maxscript to make sure it supports separate AOVs
        # with Arnold drivers.
        setup_cmd = (
            f"""
        amw = MaxtoAOps.AOVsManagerWindow()
        amw.close()
        aovmgr = renderers.current.AOVManager
        aovmgr.drivers = #()
        aovmgr.outputPath = "{output_dir}"
        img_fmt = "{img_fmt}"
        if img_fmt == "png" then driver = ArnoldPNGDriver()
        if img_fmt == "jpg" then driver = ArnoldJPEGDriver()
        if img_fmt == "exr" then driver = ArnoldEXRDriver()
        if img_fmt == "tif" then driver = ArnoldTIFFDriver()
        if img_fmt == "tiff" then driver = ArnoldTIFFDriver()
        append aovmgr.drivers driver
        aovmgr.drivers[1].aov_list = #()
        aovmgr.drivers[1].filenameSuffix  = "{container}."
        if aovmgr.drivers[1] == ArnoldEXRDriver() then (
            aovmgr.drivers[1].multipart = {multipass})
            """)

        rt.execute(setup_cmd)
        arv.close()

    def render_element_layer(self, dir, width, height, ext):
        """For Renderers with render elements"""
        rt.renderWidth = width
        rt.renderHeight = height
        render_elem = rt.maxOps.GetCurRenderElementMgr()
        render_elem_num = render_elem.NumRenderElements()
        if render_elem_num < 0:
            return

        for i in range(render_elem_num):
            renderlayer = render_elem.GetRenderElement(i)
            if not renderlayer.enabled:
                continue
            renderpass = renderlayer.elementname
            aov_name = f"{dir}_{renderpass}..{ext}"
            render_elem.SetRenderElementFileName(i, aov_name)

    def get_render_output(self, container, output_dir):
        output = os.path.join(output_dir, container)
        img_fmt = self._project_settings["max"]["RenderSettings"]["image_format"]   # noqa
        output_filename = f"{output}..{img_fmt}"
        return output_filename

    def get_render_element(self):
        orig_render_elem = []
        render_elem = rt.maxOps.GetCurRenderElementMgr()
        render_elem_num = render_elem.NumRenderElements()
        if render_elem_num < 0:
            return

        for i in range(render_elem_num):
            render_element = render_elem.GetRenderElementFilename(i)
            orig_render_elem.append(render_element)

        return orig_render_elem

    def get_batch_render_elements(self, container,
                                  output_dir, camera):
        render_element_list = list()
        output = os.path.join(output_dir, container)
        render_elem = rt.maxOps.GetCurRenderElementMgr()
        render_elem_num = render_elem.NumRenderElements()
        if render_elem_num < 0:
            return
        img_fmt = self._project_settings["max"]["RenderSettings"]["image_format"]   # noqa

        for i in range(render_elem_num):
            renderlayer_name = render_elem.GetRenderElement(i)
            target, renderpass = str(renderlayer_name).split(":")
            camera = camera.replace(":", "_")
            aov_name = f"{output}_{camera}_{renderpass}..{img_fmt}"
            render_element_list.append(aov_name)
        return render_element_list

    def get_batch_render_output(self, camera):
        target_layer_no = rt.batchRenderMgr.FindView(camera)
        target_layer = rt.batchRenderMgr.GetView(target_layer_no)
        return target_layer.outputFilename

    def batch_render_elements(self, camera):
        target_layer_no = rt.batchRenderMgr.FindView(camera)
        target_layer = rt.batchRenderMgr.GetView(target_layer_no)
        outputfilename = target_layer.outputFilename
        directory = os.path.dirname(outputfilename)
        render_elem = rt.maxOps.GetCurRenderElementMgr()
        render_elem_num = render_elem.NumRenderElements()
        if render_elem_num < 0:
            return
        ext = self._project_settings["max"]["RenderSettings"]["image_format"]   # noqa

        for i in range(render_elem_num):
            renderlayer_name = render_elem.GetRenderElement(i)
            target, renderpass = str(renderlayer_name).split(":")
            aov_name = f"{directory}_{camera}_{renderpass}..{ext}"
            render_elem.SetRenderElementFileName(i, aov_name)

    def batch_render_layers_by_multi_camera(self, output_dir, cameras):
        """Get the list of renderlayers for the multi-camera from batch render
        manager.

        Args:
            output_dir (str): output render directory
            cameras (list): Cameras to create render layers for.

        Returns:
            list: List of output filenames for the render layers
        """
        outputs = list()
        container = self._data["instance_node"]
        output = os.path.join(output_dir, container)
        img_fmt = self._project_settings["max"]["RenderSettings"]["image_format"]   # noqa
        for cam in cameras:
            camera = rt.getNodeByName(cam)
            layer_no = rt.batchRenderMgr.FindView(cam)
            renderlayer = None
            if layer_no == 0:
                renderlayer = rt.batchRenderMgr.CreateView(camera)
            else:
                renderlayer = rt.batchRenderMgr.GetView(layer_no)
            # use camera name as renderlayer name
            renderlayer.name = cam
            cam = cam.replace(":", "_")
            renderlayer.outputFilename = f"{output}_{cam}..{img_fmt}"
            outputs.append(renderlayer.outputFilename)
        return outputs
