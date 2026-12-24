# -*- coding: utf-8 -*-
"""Alembic loaders for 3dsmax."""
import os

from ayon_core.pipeline import load
from ayon_core.pipeline.load import LoadError
from ayon_max.api import lib
from ayon_max.api.lib import unique_namespace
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

    def load(self, context, name=None, namespace=None, data=None):
        from pymxs import runtime as rt

        file_path = os.path.normpath(self.filepath_from_context(context))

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

        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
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

        return containerise(
            name, abc_objects, context,
            namespace, loader=self.__class__.__name__
        )

    def update(self, container, context):
        from pymxs import runtime as rt

        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node = rt.GetNodeByName(container["instance_node"])
        abc_containers = [
            n
            for n in get_previous_loaded_object(node)
            if rt.isValidNode(n) and rt.ClassOf(n) == rt.AlembicContainer
        ]

        updated_objects = []
        for abc_container in abc_containers:
            for child in self._list_children(abc_container):
                if rt.isProperty(child, "source"):
                    child.source = path
                updated_objects.append(child)
            updated_objects.append(abc_container)

        if updated_objects:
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
