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

    @staticmethod
    def _is_alembic_node(rt, node):
        """Return True if a 3ds Max node is driven by Alembic."""
        if rt.isProperty(node, "source"):
            return True
        if rt.classOf(node) == rt.AlembicContainer:
            return True
        if str(rt.classOf(node)).startswith("Alembic"):
            return True
        if (
            hasattr(node, "baseObject")
            and str(rt.classOf(node.baseObject)).startswith("Alembic")
        ):
            return True
        controller = getattr(node, "controller", None)
        if (
            controller is not None
            and (
                rt.isProperty(controller, "source")
                or str(rt.classOf(controller)).startswith("Alembic")
            )
        ):
            return True
        return False

    @staticmethod
    def _get_node_sources(rt, node):
        """Return normalized non-empty Alembic `.source` paths on a node."""
        sources = set()
        if rt.isProperty(node, "source"):
            src = node.source
            if src:
                sources.add(os.path.normcase(os.path.normpath(str(src))))
        controller = getattr(node, "controller", None)
        if controller is not None and rt.isProperty(controller, "source"):
            src = controller.source
            if src:
                sources.add(os.path.normcase(os.path.normpath(str(src))))
        return sources

    @classmethod
    def _collect_existing_alembic_nodes(cls, rt, tracked, existing_roots):
        """Collect tracked nodes plus untracked legacy Alembic descendants.

        Skips independently loaded nested `AlembicContainer` subtrees and
        untracked Alembic nodes belonging to a different `.abc` archive.
        """
        tracked_set = set(tracked)
        known_sources = set()
        collected = []
        seen = set()
        for obj in tracked:
            if rt.isValidNode(obj) and obj not in seen:
                seen.add(obj)
                collected.append(obj)
                known_sources.update(cls._get_node_sources(rt, obj))

        for root in existing_roots:
            stack = list(root.Children)
            while stack:
                child = stack.pop(0)
                if not rt.isValidNode(child):
                    continue
                if (
                    rt.classOf(child) == rt.AlembicContainer
                    and child not in tracked_set
                ):
                    continue
                if child not in seen and cls._is_alembic_node(rt, child):
                    child_sources = cls._get_node_sources(rt, child)
                    if (
                        known_sources
                        and child_sources
                        and child_sources.isdisjoint(known_sources)
                    ):
                        continue
                    seen.add(child)
                    collected.append(child)
                stack = list(child.Children) + stack
        return collected

    @staticmethod
    def _set_playback_type(rt, node):
        """Reset playbackType to 0 on node and/or its controller."""
        if rt.isProperty(node, "playbackType"):
            node.playbackType = 0
        controller = getattr(node, "controller", None)
        if (
            controller is not None
            and rt.isProperty(controller, "playbackType")
        ):
            controller.playbackType = 0

    @staticmethod
    def _update_node_source(rt, node, path):
        """Update Alembic source path on node and/or its controller."""
        if rt.isProperty(node, "source"):
            node.source = path
        controller = getattr(node, "controller", None)
        if controller is not None and rt.isProperty(controller, "source"):
            controller.source = path

    def load(self, context, name=None, namespace=None, data=None):
        from pymxs import runtime as rt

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
        abc_descendants = []
        for abc_object in self._list_children(abc_container):
            if self.reset_playback_type:
                self._set_playback_type(rt, abc_object)
            abc_object.name = f"{namespace}:{abc_object.name}"
            abc_descendants.append(abc_object)

        # Rename the abc container with namespace
        abc_container.name = f"{namespace}:{name}"
        abc_objects = [abc_container, *abc_descendants]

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

        tracked = [
            obj for obj in get_previous_loaded_object(node)
            if rt.isValidNode(obj)
        ]
        existing_roots = [
            obj for obj in tracked
            if rt.classOf(obj) == rt.AlembicContainer
        ]
        updated_objects = self._collect_existing_alembic_nodes(
            rt, tracked, existing_roots
        )

        for obj in updated_objects:
            self._update_node_source(rt, obj, path)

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
