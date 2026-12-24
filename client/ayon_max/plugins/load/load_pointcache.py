# -*- coding: utf-8 -*-
"""Alembic loaders for 3dsmax."""
import os

from ayon_core.pipeline import load
from ayon_core.pipeline.load import LoadError
from ayon_max.api import lib
from ayon_max.api.lib import (
    get_namespace,
    object_transform_restore,
    object_transform_set,
    unique_namespace,
)
from ayon_max.api.pipeline import (
    containerise,
    get_previous_loaded_object,
    remove_container_data,
    update_custom_attribute_data,
)


class AbcLoader(load.LoaderPlugin):
    """3ds Max Alembic Loader."""

    representations = {"*"}
    extensions = {"abc"}
    order = -10
    icon = "code-fork"
    color = "orange"
    product_base_types = {"camera", "animation", "pointcache"}
    product_types = product_base_types
    label = "Load Alembic"
    reset_playback_type = True

    def _import_alembic(self, rt, file_path, name, namespace):
        """Import an Alembic file and return its namespaced hierarchy."""
        abc_before = {
            c
            for c in rt.rootNode.Children
            if rt.classOf(c) == rt.AlembicContainer
        }

        rt.AlembicImport.ImportToRoot = False
        rt.AlembicImport.CustomAttributes = True
        rt.AlembicImport.UVs = True
        rt.AlembicImport.VertexColors = True
        rt.importFile(file_path, rt.name("noPrompt"), using=rt.AlembicImport)

        abc_after = {
            c
            for c in rt.rootNode.Children
            if rt.classOf(c) == rt.AlembicContainer
        }

        # This should yield new AlembicContainer node
        abc_containers = abc_after.difference(abc_before)
        if not abc_containers:
            raise LoadError("Something failed when loading Alembic.")

        abc_container = abc_containers.pop()
        abc_objects = []
        for abc_object in self._list_children(abc_container):
            if (
                self.reset_playback_type
                and rt.isProperty(abc_object, "playbackType")
            ):
                abc_object.playbackType = 0
            abc_object.name = f"{namespace}:{abc_object.name}"
            abc_objects.append(abc_object)

        # Rename the abc container with namespace
        abc_container.name = f"{namespace}:{name}"
        abc_objects.append(abc_container)
        return abc_objects

    def load(self, context, name=None, namespace=None, data=None):
        from pymxs import runtime as rt

        file_path = os.path.normpath(self.filepath_from_context(context))
        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
        abc_objects = self._import_alembic(rt, file_path, name, namespace)

        return containerise(
            name, abc_objects, context,
            namespace, loader=self.__class__.__name__
        )

    def update(self, container, context):
        from pymxs import runtime as rt

        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node_name = container["instance_node"]
        node = rt.GetNodeByName(node_name)
        if not node or not rt.isValidNode(node):
            raise LoadError(f"Container node '{node_name}' not found.")

        namespace, name = get_namespace(node_name)
        prev_objects = [
            obj for obj in get_previous_loaded_object(node)
            if rt.isValidNode(obj)
        ]
        transform_data = object_transform_set(prev_objects)

        updated_objects = self._import_alembic(rt, path, name, namespace)

        for prev_obj in prev_objects:
            if rt.isValidNode(prev_obj):
                rt.Delete(prev_obj)

        for abc_obj in updated_objects:
            object_transform_restore(abc_obj, transform_data)

        update_custom_attribute_data(node, updated_objects)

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

    @classmethod
    def _list_children(cls, node):
        children = []
        for child in node.Children:
            children.append(child)
            children.extend(cls._list_children(child))
        return children

    @classmethod
    def get_container_children(cls, parent, type_name):
        from pymxs import runtime as rt

        filtered = []
        for child in cls._list_children(parent):
            class_type = str(rt.classOf(child.baseObject))
            if class_type == type_name:
                filtered.append(child)
        return filtered


class ModelAbcLoader(AbcLoader):
    """Loading model with the Alembic loader."""

    product_base_types = {"model"}
    product_types = product_base_types
    label = "Load Model with Alembic"
    reset_playback_type = False
