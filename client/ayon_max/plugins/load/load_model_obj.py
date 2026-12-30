import os

from ayon_max.api import lib
from ayon_max.api.lib import (
    unique_namespace,
    get_namespace,
    object_transform_set,
    object_transform_restore
)
from ayon_max.api.pipeline import (
    containerise,
    get_previous_loaded_object,
    update_custom_attribute_data,
    remove_container_data
)
from ayon_core.pipeline import load
from ayon_core.pipeline.load import LoadError


class ObjLoader(load.LoaderPlugin):
    """Obj Loader."""

    product_base_types = {"model"}
    product_types = product_base_types
    label = "Load Model (Obj)"
    representations = {"*"}
    extensions = {"obj"}
    order = -9
    icon = "code-fork"
    color = "white"

    def load(self, context, name=None, namespace=None, data=None):
        from pymxs import runtime as rt

        filepath = os.path.normpath(self.filepath_from_context(context))
        self.log.debug("Executing command to import..")

        nodes_before = set(rt.rootNode.Children)
        rt.importFile(filepath, rt.name("noPrompt"), using=rt.ObjImp)
        selections = [
            node for node in rt.rootNode.Children
            if node not in nodes_before
        ]
        if not selections:
            raise LoadError(f"Importing OBJ '{filepath}' added no nodes.")

        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
        for selection in selections:
            selection.name = f"{namespace}:{selection.name}"
        container = containerise(
            name, selections, context,
            namespace, loader=self.__class__.__name__)
        # OBJ has no hierarchy; parent the parts to the container so the
        # product can be transformed as a whole.
        for selection in selections:
            selection.parent = container
        return container

    def update(self, container, context):
        from pymxs import runtime as rt

        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node_name = container["instance_node"]
        node = rt.getNodeByName(node_name)
        if not node or not rt.isValidNode(node):
            raise LoadError(f"Container node '{node_name}' not found.")
        namespace, _ = get_namespace(node_name)
        node_list = get_previous_loaded_object(node)
        previous_objects = [
            obj for obj in node_list if rt.isValidNode(obj)
        ]
        transform_data = object_transform_set(previous_objects)

        nodes_before = set(rt.rootNode.Children)
        imported = rt.importFile(path, rt.name("noPrompt"), using=rt.ObjImp)
        selections = [
            child for child in rt.rootNode.Children
            if child not in nodes_before
        ]
        if not imported:
            for selection in selections:
                if rt.isValidNode(selection):
                    rt.Delete(selection)
            raise LoadError(f"3ds Max failed to import OBJ '{path}'.")
        if not selections:
            raise LoadError(f"Importing OBJ '{path}' added no root-level nodes.")

        for prev_obj in previous_objects:
            if rt.isValidNode(prev_obj):
                rt.Delete(prev_obj)

        for selection in selections:
            selection.name = f"{namespace}:{selection.name}"
            # keep every part under the container, see 'load'
            selection.parent = node
            object_transform_restore(selection, transform_data)
        update_custom_attribute_data(node, selections)

        lib.imprint(container["instance_node"], {
            "representation": repre_entity["id"],
            "project_name": context["project"]["name"]
        })

    def switch(self, container, context):
        self.update(container, context)

    def remove(self, container):
        from pymxs import runtime as rt
        node = rt.GetNodeByName(container["instance_node"])
        remove_container_data(node)
