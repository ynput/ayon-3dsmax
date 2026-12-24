import os

from ayon_core.pipeline import load
from ayon_max.api import lib
from ayon_max.api.lib import unique_namespace
from ayon_max.api.pipeline import (
    containerise,
    get_previous_loaded_object,
    update_custom_attribute_data,
    remove_container_data,
)


class TyCacheLoader(load.LoaderPlugin):
    """TyCache Loader."""

    label = "Load TyCache"
    product_base_types = {"tycache"}
    product_types = product_base_types
    representations = {"*"}
    extensions = {"tyc"}
    order = -8
    icon = "code-fork"
    color = "green"

    def load(self, context, name=None, namespace=None, data=None):
        """Load tyCache."""
        from pymxs import runtime as rt

        filepath = os.path.normpath(self.filepath_from_context(context))
        obj = rt.tyCache()
        obj.filename = filepath

        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
        obj.name = f"{namespace}:{obj.name}"

        return containerise(
            name, [obj], context,
            namespace, loader=self.__class__.__name__,
        )

    def update(self, container, context):
        """Update the container."""
        from pymxs import runtime as rt

        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node = rt.GetNodeByName(container["instance_node"])
        node_list = get_previous_loaded_object(node)
        update_custom_attribute_data(node, node_list)
        for tyc in node_list:
            tyc.filename = path

        lib.imprint(container["instance_node"], {
            "representation": repre_entity["id"],
            "project_name": context["project"]["name"],
        })

    def switch(self, container, context):
        self.update(container, context)

    def remove(self, container):
        """Remove the container."""
        from pymxs import runtime as rt

        node = rt.GetNodeByName(container["instance_node"])
        remove_container_data(node)
        rt.Delete(node)


class TySplineCacheLoader(TyCacheLoader):
    """TyCache(Spline) Loader."""

    label = "Load TySpline Cache"
    product_base_types = {"tyspline"}
    product_types = product_base_types

    def load(self, context, name=None, namespace=None, data=None):
        from pymxs import runtime as rt

        filepath = os.path.normpath(self.filepath_from_context(context))
        obj = rt.tyCache()
        obj.filename = filepath
        ty_spline_cache_modifier = rt.tySplineCache()
        rt.addModifier(obj, ty_spline_cache_modifier)

        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
        obj.name = f"{namespace}:{obj.name}"

        return containerise(
            name, [obj], context,
            namespace, loader=self.__class__.__name__,
        )


class PointCloudLoader(TyCacheLoader):
    """Point Cloud Loader."""

    product_base_types = {"*"}
    product_types = product_base_types
    label = "Load Point Cloud"
    extensions = {"prt"}
    postfix = "param"

    def remove(self, container):
        """Remove the container without deleting the node."""
        from pymxs import runtime as rt

        node = rt.GetNodeByName(container["instance_node"])
        remove_container_data(node)
