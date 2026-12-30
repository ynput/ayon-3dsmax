import os

from ayon_core.pipeline import load
from ayon_max.api import lib
from ayon_max.api.lib import (
    unique_namespace,
    get_namespace,
    object_transform_set,
    object_transform_restore,
)
from ayon_max.api.pipeline import (
    containerise,
    get_previous_loaded_object,
    update_custom_attribute_data,
    remove_container_data,
)


class FbxLoader(load.LoaderPlugin):
    """Fbx Loader."""

    product_base_types = {"camera", "model"}
    product_types = product_base_types
    label = "Load FBX"
    representations = {"*"}
    extensions = {"fbx"}
    order = -9
    icon = "code-fork"
    color = "white"

    def _set_import_params(self, rt, context, is_update=False):
        product_entity = context["product"]
        product_base_type = (
            product_entity.get("productBaseType")
            or product_entity.get("productType")
        )
        is_model = product_base_type == "model"
        mode = "merge" if (is_update and not is_model) else "create"
        rt.FBXImporterSetParam("Animation", not is_model)
        rt.FBXImporterSetParam("Cameras", not is_model)
        rt.FBXImporterSetParam("Mode", rt.Name(mode))
        rt.FBXImporterSetParam("Preserveinstances", True)

    def load(self, context, name=None, namespace=None, data=None):
        from pymxs import runtime as rt

        filepath = os.path.normpath(self.filepath_from_context(context))
        self._set_import_params(rt, context, is_update=False)
        rt.importFile(filepath, rt.name("noPrompt"), using=rt.FBXIMP)

        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
        selections = rt.GetCurrentSelection()

        for selection in selections:
            selection.name = f"{namespace}:{selection.name}"

        return containerise(
            name, selections, context,
            namespace, loader=self.__class__.__name__,
        )

    def update(self, container, context):
        from pymxs import runtime as rt

        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node_name = container["instance_node"]
        node = rt.getNodeByName(node_name)
        if node and rt.isValidNode(node):
            namespace, _ = get_namespace(node_name)
        else:
            namespace = container["namespace"]
        if not node or not rt.isValidNode(node):
            node = containerise(
                container["name"],
                [],
                context,
                namespace,
                loader=self.__class__.__name__,
            )
            node.name = node_name

        node_list = get_previous_loaded_object(node)
        rt.Select(node_list)
        prev_fbx_objects = rt.GetCurrentSelection()
        transform_data = object_transform_set(prev_fbx_objects)
        for prev_fbx_obj in prev_fbx_objects:
            if rt.isValidNode(prev_fbx_obj):
                rt.Delete(prev_fbx_obj)

        self._set_import_params(rt, context, is_update=True)
        rt.importFile(path, rt.name("noPrompt"), using=rt.FBXIMP)

        current_fbx_objects = rt.GetCurrentSelection()
        fbx_objects = []
        for fbx_object in current_fbx_objects:
            fbx_object.name = f"{namespace}:{fbx_object.name}"
            fbx_objects.append(fbx_object)
            object_transform_restore(fbx_object, transform_data)

        update_custom_attribute_data(node, fbx_objects)
        lib.imprint(container["instance_node"], {
            "representation": repre_entity["id"],
            "project_name": context["project"]["name"],
        })

    def switch(self, container, context):
        self.update(container, context)

    def remove(self, container):
        from pymxs import runtime as rt

        node = rt.GetNodeByName(container["instance_node"])
        remove_container_data(node)


class FbxModelLoader(FbxLoader):
    """Backwards-compatibility shim for existing scenes."""

    product_base_types = set()
    product_types = set()
