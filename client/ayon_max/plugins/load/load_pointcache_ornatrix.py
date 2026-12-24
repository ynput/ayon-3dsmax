import os
from ayon_core.pipeline import load
from ayon_core.pipeline.load import LoadError
from ayon_max.api.pipeline import (
    containerise,
    get_previous_loaded_object,
    update_custom_attribute_data,
    remove_container_data
)

from ayon_max.api.lib import (
    unique_namespace,
    get_namespace,
    object_transform_set,
    object_transform_restore,
    get_plugins
)
from ayon_max.api import lib
from pymxs import runtime as rt


class OxAbcLoader(load.LoaderPlugin):
    """Ornatrix Alembic loader."""

    product_base_types = {"camera", "animation", "pointcache"}
    product_types = product_base_types
    label = "Load Alembic with Ornatrix"
    representations = {"*"}
    extensions = {"abc"}
    order = -10
    icon = "code-fork"
    color = "orange"
    postfix = "param"

    def load(self, context, name=None, namespace=None, data=None):
        plugin_list = get_plugins()
        if "ephere.plugins.autodesk.max.ornatrix.dlo" not in plugin_list:
            raise LoadError("Ornatrix plugin not "
                            "found/installed in Max yet..")

        file_path = os.path.normpath(self.filepath_from_context(context))
        ox_before = {
            obj
            for obj in rt.rootNode.Children
            if str(rt.ClassOf(obj)).startswith("Ox_")
        }

        rt.AlembicImport.ImportToRoot = True
        rt.AlembicImport.CustomAttributes = True
        rt.importFile(
            file_path, rt.name("noPrompt"),
            using=rt.Ornatrix_Alembic_Importer)

        ox_after = {
            obj
            for obj in rt.rootNode.Children
            if str(rt.ClassOf(obj)).startswith("Ox_")
        }
        scene_object = list(ox_after.difference(ox_before))
        if not scene_object:
            raise LoadError(
                "Something failed when loading Ornatrix Alembic."
            )

        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
        abc_container = []
        for abc in scene_object:
            abc.name = f"{namespace}:{abc.name}"
            abc_container.append(abc)

        return containerise(
            name, abc_container, context,
            namespace, loader=self.__class__.__name__
        )

    def update(self, container, context):
        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node_name = container["instance_node"]
        node = rt.getNodeByName(node_name)
        if not node or not rt.isValidNode(node):
            raise LoadError(f"Container node '{node_name}' not found.")
        namespace, name = get_namespace(node_name)
        prev_objects = [
            obj for obj in get_previous_loaded_object(node)
            if rt.isValidNode(obj)
        ]
        transform_data = object_transform_set(prev_objects)

        ox_before = {
            obj
            for obj in rt.rootNode.Children
            if str(rt.ClassOf(obj)).startswith("Ox_")
        }

        rt.AlembicImport.ImportToRoot = True
        rt.AlembicImport.CustomAttributes = True
        rt.importFile(
            path, rt.name("noPrompt"),
            using=rt.Ornatrix_Alembic_Importer)

        ox_after = {
            obj
            for obj in rt.rootNode.Children
            if str(rt.ClassOf(obj)).startswith("Ox_")
        }
        scene_object = list(ox_after.difference(ox_before))
        if not scene_object:
            raise LoadError(
                "Something failed when updating Ornatrix Alembic."
            )

        for prev_obj in prev_objects:
            if rt.isValidNode(prev_obj):
                rt.Delete(prev_obj)

        ox_abc_objects = []
        for abc in scene_object:
            abc.name = f"{namespace}:{abc.name}"
            ox_abc_objects.append(abc)
            object_transform_restore(abc, transform_data)
        update_custom_attribute_data(node, ox_abc_objects)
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
