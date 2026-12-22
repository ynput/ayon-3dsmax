import os
from qtpy import QtWidgets, QtCore
from ayon_core.lib.attribute_definitions import EnumDef
from ayon_core.ui.components import (
    AYButton,
    AYComboBox,
    AYContainer,
    AYHBoxLayout,
    AYLabel,
    AYVBoxLayout,
)
from ayon_core.ui.style_types import get_ayon_style
from ayon_max.api import lib
from ayon_max.api.lib import (
    unique_namespace,
    get_namespace,
    object_transform_set,
    object_transform_restore,
    is_headless,
)
from ayon_max.api.pipeline import (
    containerise, get_previous_loaded_object,
    update_custom_attribute_data,
    remove_container_data
)
from ayon_core.pipeline import load


class MaterialDupOptionsWindow(QtWidgets.QDialog):
    """The pop-up dialog allows users to choose material
    duplicate options for importing Max objects when updating
    or switching assets.
    """
    def closeEvent(self, event):
        if self.material_option is None:
            self.material_option = "promptMtlDups"
        super().closeEvent(event)

    def __init__(self, material_options):
        super().__init__()
        self.setWindowTitle("Material Duplicate Options")
        self.setStyle(get_ayon_style())

        self.material_option = None
        self.material_options = material_options

        self.widgets = {
            "label": AYLabel(
                "Select material duplicate options before loading the "
                "max scene."),
            "material_options": AYComboBox(
                items=[{"text": value} for value in material_options.values()],
                placeholder="Select a material duplicate option...",
            ),
            "warning": AYLabel("No material options selected!"),
            "ok_button": AYButton("Ok", variant=AYButton.Variants.Filled),
            "cancel_button": AYButton("Cancel"),
        }
        self.widgets["ok_button"].setDefault(True)
        self.widgets["warning"].setVisible(False)
        for index, key in enumerate(material_options.keys()):
            self.widgets["material_options"].setItemData(
                index, key, QtCore.Qt.UserRole
            )
        self.widgets["material_options"].setCurrentIndex(-1)
        # Build buttons.
        buttons_layout = AYHBoxLayout()
        buttons_layout.addStretch(1)
        buttons_layout.addWidget(self.widgets["ok_button"])
        buttons_layout.addWidget(self.widgets["cancel_button"])
        # Build layout.
        outer_layout = AYVBoxLayout(self, margin=0, spacing=0)
        container = AYContainer(
            self,
            layout=AYContainer.Layout.VBox,
            variant=AYContainer.Variants.Default,
            layout_margin=10,
            layout_spacing=8,
        )
        outer_layout.addWidget(container)
        container.add_widget(self.widgets["label"])
        container.add_widget(self.widgets["material_options"])
        container.add_widget(self.widgets["warning"])
        container.add_layout(buttons_layout)

        self.widgets["ok_button"].clicked.connect(self.on_ok_pressed)
        self.widgets["cancel_button"].clicked.connect(self.on_cancel_pressed)
        self.widgets["material_options"].currentIndexChanged.connect(
            self.on_material_options_changed)

    def on_material_options_changed(self, index):
        if index < 0:
            self.material_option = None
            return
        self.material_option = self.widgets["material_options"].itemData(
            index, QtCore.Qt.UserRole
        )
        self.widgets["warning"].setVisible(False)

    def on_ok_pressed(self):
        if self.material_option is None:
            self.widgets["warning"].setVisible(True)
            return
        self.accept()

    def on_cancel_pressed(self):
        self.reject()

    def reject(self):
        # Cancel, closing the window and Esc fall back to the default
        # duplicate option.
        self.material_option = "promptMtlDups"
        super().reject()

class MaxSceneLoader(load.LoaderPlugin):
    """Max Scene Loader."""

    product_base_types = {
        "camera",
        "maxScene",
        "model",
    }
    product_types = product_base_types
    representations = {"*"}
    extensions = {"max"}
    label = "Load Max Scene"
    order = -8
    icon = "code-fork"
    color = "green"
    mtl_dup_default = "promptMtlDups"
    mtl_dup_enum_dict = {
        "promptMtlDups": "Prompt on Duplicate Materials",
        "useMergedMtlDups": "Use Incoming Material",
        "useSceneMtlDups": "Use Scene Material",
        "renameMtlDups": "Merge and Rename Incoming Material"
        }

    @classmethod
    def get_options(cls, contexts):
        return [
            EnumDef("mtldup",
                    items=cls.mtl_dup_enum_dict,
                    default=cls.mtl_dup_default,
                    label="Material Duplicate Options")
        ]

    def load(self, context, name=None, namespace=None, options=None):
        from pymxs import runtime as rt
        mat_dup_options = options.get("mtldup", self.mtl_dup_default)
        path = self.filepath_from_context(context)
        path = os.path.normpath(path)
        # import the max scene by using "merge file"
        path = path.replace('\\', '/')
        rt.MergeMaxFile(path, rt.Name(mat_dup_options),
                        quiet=True, includeFullGroup=True)
        max_objects = rt.getLastMergedNodes()
        max_object_names = [obj.name for obj in max_objects]
        # implement the OP/AYON custom attributes before load
        max_container = []
        folder_name = context["folder"]["name"]
        namespace = unique_namespace(
            name + "_",
            prefix=f"{folder_name}_",
            suffix="_",
        )
        for max_obj, obj_name in zip(max_objects, max_object_names):
            max_obj.name = f"{namespace}:{obj_name}"
            max_container.append(max_obj)
        return containerise(
            name, max_container, context,
            namespace, loader=self.__class__.__name__)

    def update(self, container, context):
        from pymxs import runtime as rt

        repre_entity = context["representation"]
        path = os.path.normpath(self.filepath_from_context(context))
        node_name = container["instance_node"]
        node = rt.getNodeByName(node_name)
        namespace, _ = get_namespace(node_name)
        # delete the old container with attribute
        # delete old duplicate
        # use the modifier AYON Data to delete the data
        node_list = get_previous_loaded_object(node)
        rt.select(node_list)
        prev_max_objects = rt.GetCurrentSelection()
        transform_data = object_transform_set(prev_max_objects)
        for prev_max_obj in prev_max_objects:
            if rt.isValidNode(prev_max_obj):  # noqa
                rt.Delete(prev_max_obj)
        material_option = self.mtl_dup_default
        if not is_headless():
            window = MaterialDupOptionsWindow(self.mtl_dup_enum_dict)
            if window.exec_() == QtWidgets.QDialog.Accepted:
                material_option = window.material_option
        rt.MergeMaxFile(path, rt.Name(material_option), quiet=True)

        current_max_objects = rt.getLastMergedNodes()

        current_max_object_names = [obj.name for obj
                                    in current_max_objects]

        max_objects = []
        for max_obj, obj_name in zip(current_max_objects,
                                     current_max_object_names):
            max_obj.name = f"{namespace}:{obj_name}"
            max_objects.append(max_obj)
            object_transform_restore(max_obj, transform_data)

        update_custom_attribute_data(node, max_objects)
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
