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
        """Import an Alembic file and return its root and descendants."""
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
            if (
                self.reset_playback_type
                and rt.isProperty(abc_object, "playbackType")
            ):
                abc_object.playbackType = 0
            abc_object.name = f"{namespace}:{abc_object.name}"
            abc_descendants.append(abc_object)

        # Rename the abc container with namespace
        abc_container.name = f"{namespace}:{name}"
        return abc_container, abc_descendants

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
        if (
            hasattr(node, "transform")
            and hasattr(node.transform, "controller")
            and str(rt.classOf(node.transform.controller)).startswith(
                "Alembic"
            )
        ):
            return True
        return False

    @staticmethod
    def _relative_path(node, root, namespace):
        """Return node path relative to root with namespace stripped."""
        prefix = f"{namespace}:" if namespace else ""
        parts = []
        current = node
        while current is not None and current != root:
            node_name = current.name
            if prefix and node_name.startswith(prefix):
                node_name = node_name[len(prefix):]
            parts.append(node_name)
            current = getattr(current, "parent", None)
        parts.reverse()
        return tuple(parts)

    @classmethod
    def _collect_existing_alembic_nodes(cls, rt, tracked, existing_roots):
        """Collect tracked nodes plus untracked legacy Alembic descendants."""
        tracked_set = set(tracked)
        collected = []
        seen = set()
        for obj in tracked:
            if rt.isValidNode(obj) and obj not in seen:
                seen.add(obj)
                collected.append(obj)
        for root in existing_roots:
            for child in cls._list_children(root):
                if child in seen or not rt.isValidNode(child):
                    continue
                if child in tracked_set or cls._is_alembic_node(rt, child):
                    seen.add(child)
                    collected.append(child)
        return collected

    @staticmethod
    def _update_node_source(rt, node, path):
        """Update Alembic source path on node and/or its transform."""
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
        abc_container, abc_descendants = self._import_alembic(
            rt, file_path, name, namespace
        )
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

        namespace, name = get_namespace(node_name)
        tracked = [
            obj for obj in get_previous_loaded_object(node)
            if rt.isValidNode(obj)
        ]
        existing_roots = [
            obj for obj in tracked
            if rt.ClassOf(obj) == rt.AlembicContainer
        ]
        existing_nodes = self._collect_existing_alembic_nodes(
            rt, tracked, existing_roots
        )

        # Import before modifying or deleting existing scene nodes.
        new_root, new_descendants = self._import_alembic(
            rt, path, name, namespace
        )

        if not existing_roots:
            # Fallback when the previous AlembicContainer was deleted.
            transform_data = object_transform_set(existing_nodes)
            for prev_obj in reversed(existing_nodes):
                if rt.isValidNode(prev_obj):
                    rt.Delete(prev_obj)

            updated_objects = [new_root, *new_descendants]
            for abc_obj in updated_objects:
                object_transform_restore(abc_obj, transform_data)
        else:
            existing_root = existing_roots[0]
            self._update_node_source(rt, existing_root, path)

            tracked_set = set(tracked)
            existing_descendants = [
                child
                for child in self._list_children(existing_root)
                if (
                    rt.isValidNode(child)
                    and (
                        child in tracked_set
                        or self._is_alembic_node(rt, child)
                    )
                )
            ]
            existing_by_relpath = {}
            for existing_child in existing_descendants:
                rel_path = self._relative_path(
                    existing_child, existing_root, namespace
                )
                existing_by_relpath.setdefault(rel_path, []).append(
                    existing_child
                )

            kept_nodes = [existing_root]
            matched_existing = {existing_root}
            reconciled_by_relpath = {(): existing_root}
            unused_new = [new_root]

            new_relpaths = [
                self._relative_path(child, new_root, namespace)
                for child in new_descendants
            ]
            for new_node, rel_path in zip(new_descendants, new_relpaths):
                new_type = str(rt.classOf(new_node.baseObject))
                existing_node = None
                for candidate in existing_by_relpath.get(rel_path, ()):
                    if (
                        candidate not in matched_existing
                        and rt.isValidNode(candidate)
                        and str(rt.classOf(candidate.baseObject)) == new_type
                    ):
                        existing_node = candidate
                        break

                if existing_node is not None:
                    self._update_node_source(rt, existing_node, path)
                    existing_node.name = new_node.name
                    if (
                        self.reset_playback_type
                        and rt.isProperty(existing_node, "playbackType")
                    ):
                        existing_node.playbackType = 0
                    matched_existing.add(existing_node)
                    kept_nodes.append(existing_node)
                    reconciled_by_relpath[rel_path] = existing_node
                    unused_new.append(new_node)
                else:
                    parent = reconciled_by_relpath.get(
                        rel_path[:-1], existing_root
                    )
                    new_node.parent = parent
                    kept_nodes.append(new_node)
                    reconciled_by_relpath[rel_path] = new_node

            for old_node in reversed(existing_nodes):
                if old_node not in matched_existing and rt.isValidNode(
                    old_node
                ):
                    rt.Delete(old_node)

            for temp_node in reversed(unused_new):
                if rt.isValidNode(temp_node):
                    rt.Delete(temp_node)

            updated_objects = kept_nodes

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
