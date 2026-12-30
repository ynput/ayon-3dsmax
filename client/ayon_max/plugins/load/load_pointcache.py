# -*- coding: utf-8 -*-
"""Alembic loaders for 3dsmax."""
import os

from ayon_core.pipeline import load
from ayon_core.pipeline.load import LoadError
from ayon_max.api import lib
from ayon_max.api.lib import get_all_children, unique_namespace
from ayon_max.api.pipeline import (
    containerise,
    get_previous_loaded_object,
    remove_container_data,
    update_custom_attribute_data,
)
try:
    from pymxs import runtime as rt

except ImportError:
    rt = None


class AbcLoader(load.LoaderPlugin):
    """3ds Max Alembic Loader."""

    representations = {"*"}
    extensions = {"abc"}
    order = -10
    icon = "code-fork"
    color = "orange"
    product_base_types = {"camera", "animation", "pointcache", "model"}
    product_types = product_base_types
    label = "Load Alembic"

    @staticmethod
    def _iter_alembic_targets(nodes):
        """Yield nodes and controllers that read from an Alembic file."""
        for node in nodes:
            for target in (node, getattr(node, "controller", None)):
                if target is not None and rt.isProperty(target, "source"):
                    yield target

    @classmethod
    def _get_alembic_descendants(cls, parent):
        """Return Alembic nodes below parent, excluding other caches."""
        nodes = []
        for child in parent.Children:
            if not rt.isValidNode(child):
                continue
            if rt.classOf(child) == rt.AlembicContainer:
                continue
            controller = getattr(child, "controller", None)
            is_alembic = (
                str(rt.classOf(child.baseObject)).startswith("Alembic")
                or (
                    controller is not None
                    and str(rt.classOf(controller)).startswith("Alembic")
                )
            )
            if is_alembic:
                nodes.append(child)
            nodes.extend(cls._get_alembic_descendants(child))
        return nodes

    def load(self, context, name=None, namespace=None, data=None):
        file_path = os.path.normpath(self.filepath_from_context(context))
        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )

        abc_before = {
            c
            for c in rt.rootNode.Children
            if rt.classOf(c) == rt.AlembicContainer
        }

        rt.AlembicImport.ImportToRoot = False
        # The importer overwrites the scene frame range when enabled
        rt.AlembicImport.FitTimeRange = False
        # The importer overwrites the scene frame range when enabled
        rt.AlembicImport.FitTimeRange = False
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
        abc_descendants = get_all_children(abc_container)
        for target in self._iter_alembic_targets(abc_descendants):
            if rt.isProperty(target, "playbackType"):
                target.playbackType = 0
        for abc_object in abc_descendants:
            abc_object.name = f"{namespace}:{abc_object.name}"

        # Rename the abc container with namespace
        abc_container.name = f"{namespace}:{name}"
        abc_objects = [abc_container, *abc_descendants]

        return containerise(
            name, abc_objects, context,
            namespace, loader=self.__class__.__name__
        )

    def update(self, container, context):
        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node_name = container["instance_node"]
        node = rt.GetNodeByName(node_name)
        if not node or not rt.isValidNode(node):
            raise LoadError(f"Container node '{node_name}' not found.")

        members = [
            obj for obj in get_previous_loaded_object(node)
            if rt.isValidNode(obj)
        ]
        # Containers loaded with older versions of the addon only track the
        # first level of the hierarchy
        tracked = set(members)
        for obj in tracked:
            if rt.classOf(obj) == rt.AlembicContainer:
                members.extend(
                    child for child in self._get_alembic_descendants(obj)
                    if child not in tracked
                )

        for target in self._iter_alembic_targets(members):
            target.source = path

        update_custom_attribute_data(node, members)

        lib.imprint(container["instance_node"], {
            "representation": repre_entity["id"],
            "project_name": context["project"]["name"]
        })

    def switch(self, container, context):
        self.update(container, context)

    def remove(self, container):
        node = rt.GetNodeByName(container["instance_node"])
        remove_container_data(node)


class ModelAbcLoader(AbcLoader):
    """Backwards-compatibility shim for existing scenes.
    Would be removed in future versions of the addon.
    """

    product_base_types = set()
    product_types = product_base_types
