# -*- coding: utf-8 -*-
"""Pipeline tools for AYON 3ds max integration."""
import os
import logging
from operator import attrgetter

import json
from typing import Generator, List

from ayon_core.host import (
    ContextChangeData,
    ContextChangeReason,
    HostBase,
    ILoadHost,
    IPublishHost,
    IWorkfileHost,
)

from ayon_core.lib import (
    register_event_callback,
    emit_event,
)
import pyblish.api
from ayon_core.pipeline import (
    register_creator_plugin_path,
    register_loader_plugin_path,
    register_inventory_action_path,
    register_workfile_build_plugin_path,
    AVALON_CONTAINER_ID,
    AYON_CONTAINER_ID,
    get_current_project_name
)
# TODO: Import directly once 'package.py' requires an ayon-core version
#   with task in-use notification (ynput/ayon-core#2160). Until then the
#   addon also works with older ayon-core versions.
try:
    from ayon_core.host import ITaskInUseHost
    from ayon_core.pipeline.workfile.task_usage import (
        install_task_usage_tracker,
    )
    HAS_TASK_IN_USE = True
except ImportError:
    class ITaskInUseHost:
        """Interface is not available in older ayon-core versions."""

    HAS_TASK_IN_USE = False

from ayon_max.api.menu import AYONMenu
from ayon_core.settings import get_project_settings
from ayon_max.api import lib
from ayon_max.api.plugin import MS_CUSTOM_ATTRIB
from ayon_max import MAX_HOST_DIR


try:
    from pymxs import runtime as rt

except ImportError:
    rt = None


log = logging.getLogger("ayon_max")

PLUGINS_DIR = os.path.join(MAX_HOST_DIR, "plugins")
PUBLISH_PATH = os.path.join(PLUGINS_DIR, "publish")
LOAD_PATH = os.path.join(PLUGINS_DIR, "load")
CREATE_PATH = os.path.join(PLUGINS_DIR, "create")
INVENTORY_PATH = os.path.join(PLUGINS_DIR, "inventory")
WORKFILE_BUILD_PATH = os.path.join(PLUGINS_DIR, "workfile_build")


class MaxHost(
    HostBase, IWorkfileHost, ILoadHost, IPublishHost, ITaskInUseHost
):

    name = "max"
    menu = None
    supports_new_workfile = True

    def __init__(self):
        super(MaxHost, self).__init__()
        self._op_events = {}
        self._has_been_setup = False
        self._node_event_callback = None
        self._event_callbacks = []

    def get_app_information(self):
        from ayon_core.host import ApplicationInformation

        (
            _rel_number,
            _api_version,
            _rel_rev_number,

            _major_version,
            _update_version,
            _hotfix_number,
            _build_number,

            year_version,
            product_version,
        ) = rt.maxVersion()
        version = f"{year_version}{product_version}"
        return ApplicationInformation(
            app_name="3ds Max",
            app_version=version,
        )

    def install(self):
        _disable_dirty_notification_monitor()

        pyblish.api.register_host("max")

        pyblish.api.register_plugin_path(PUBLISH_PATH)
        register_loader_plugin_path(LOAD_PATH)
        register_creator_plugin_path(CREATE_PATH)
        register_inventory_action_path(INVENTORY_PATH)
        register_workfile_build_plugin_path(WORKFILE_BUILD_PATH)

        _set_project()
        _set_autobackup_dir()

        self._register_ayon_callbacks()
        self._has_been_setup = True
        self._register_callbacks()
        if HAS_TASK_IN_USE and not lib.is_headless():
            install_task_usage_tracker(self)

    def uninstall(self):
        self._deregister_ayon_callbacks()
        if lib.is_headless():
            return
        rt.callbacks.removeScripts(id=rt.name("AyonCallbacks"))
        self._node_event_callback = None

    def _register_ayon_callbacks(self):
        """Register the AYON event callbacks of the host."""
        self._deregister_ayon_callbacks()
        self._event_callbacks = [
            register_event_callback("init", on_init),
            register_event_callback("new", on_new),
            register_event_callback("workfile.open.before", on_before_open),
            register_event_callback("workfile.open.after", on_after_open),
            register_event_callback("save", on_save),
            register_event_callback("before.save", before_save),
            register_event_callback("taskChanged", self.on_task_changed),
        ]

    def _deregister_ayon_callbacks(self):
        """Deregister the AYON event callbacks of the host."""
        for callback in self._event_callbacks:
            callback.deregister()
        self._event_callbacks = []

    def workfile_has_unsaved_changes(self):
        return rt.getSaveRequired()

    def get_workfile_extensions(self):
        return [".max"]

    def save_workfile(self, dst_path=None):
        rt.saveMaxFile(dst_path)
        return dst_path

    def open_workfile(self, filepath):
        rt.checkForSave()
        rt.loadMaxFile(filepath)
        return filepath

    def create_new_workfile(self, new_workfile_context):
        rt.resetMaxFile(rt.Name("noPrompt"))
        _set_project()
        _on_scene_new()

    def get_current_workfile(self):
        if not rt.maxFileName or not rt.maxFilePath:
            return ""
        return os.path.normpath(
            os.path.join(rt.maxFilePath, rt.maxFileName)
        )

    def get_containers(self):
        return ls()

    def _register_callbacks(self):
        if lib.is_headless():
            log.debug("Headless mode, skipping callback registration.")
            return
        ayon_id = rt.name("AyonCallbacks")
        rt.callbacks.removeScripts(id=ayon_id)
        rt.callbacks.addScript(
            rt.Name('welcomeScreenDone'),
            self.on_init,
            id=ayon_id
        )
        rt.callbacks.addScript(
            rt.Name('systemPostNew'),
            _on_scene_new,
            id=ayon_id
        )
        rt.callbacks.addScript(
            rt.Name('filePostSave'),
            self.emit_save_events,
            id=ayon_id
        )
        rt.callbacks.addScript(
            rt.Name('filePreOpen'),
            _on_scene_before_file_open,
            id=ayon_id
        )
        rt.callbacks.addScript(
            rt.Name('filePostOpen'),
            self.emit_open_event,
            id=ayon_id
        )
        if lib.get_max_version() < 2026:
            rt.callbacks.addScript(
                rt.Name('postWorkspaceChange'),
                self._deferred_menu_creation,
                id=ayon_id)
        if self._node_event_callback is None:
            self._node_event_callback = (
                rt.NodeEventCallback(
                    nameChanged=lib.update_modifier_node_names
                )
            )

    def on_init(self):
        if not self.menu:
            self._deferred_menu_creation()
        emit_event("init")

    def _deferred_menu_creation(self):
        self.log.info("Building menu ...")
        self.menu = AYONMenu()

    @staticmethod
    def create_context_node():
        """Helper for creating context holding node."""

        root_scene = rt.rootScene

        create_attr_script = ("""
attributes "AYONContext"
(
    parameters main rollout:params
    (
        context type: #string
    )

    rollout params "AYON Parameters"
    (
        editText editTextContext "Context" type: #string
    )
)
        """)

        attr = rt.execute(create_attr_script)
        rt.custAttributes.add(root_scene, attr)

        return root_scene.AYONContext.context

    def update_context_data(self, data, changes):
        try:
            _ = rt.rootScene.AYONContext.context
        except AttributeError:
            # context node doesn't exists
            self.create_context_node()

        rt.rootScene.AYONContext.context = json.dumps(data)

    def get_context_data(self):
        try:
            context = rt.rootScene.AYONContext.context
        except AttributeError:
            # context node doesn't exists
            context = self.create_context_node()
        if not context:
            context = "{}"
        return json.loads(context)

    def _after_context_change(self, context_change_data: ContextChangeData):
        """Offer to match the scene to the new context when saving into it.

        Args:
            context_change_data (ContextChangeData): Object with information
                about context change.
        """
        super()._after_context_change(context_change_data)
        if lib.is_headless():
            return

        if context_change_data.reason == ContextChangeReason.workfile_save:
            lib.prompt_reset_context()

    def on_task_changed(self):
        if lib.is_headless():
            return

        self._update_menu_context_label()

    def _update_menu_context_label(self):
        ayon_menu = self.menu
        if ayon_menu is None or ayon_menu.menu is None:
            return

        actions = ayon_menu.menu.actions()
        if not actions:
            return

        context_action = actions[0]
        context_label = lib.get_context_label()
        context_action.setText(f"{context_label}")

    def _is_current_scene(self, filepath):
        """Return whether the filepath points to the current scene.

        Args:
            filepath (str): Filepath to check.

        Returns:
            bool: Is the filepath the current scene path.
        """
        current_file = self.get_current_workfile()
        if not current_file:
            return False
        return (
            os.path.normcase(os.path.normpath(filepath))
            == os.path.normcase(os.path.normpath(current_file))
        )

    def emit_save_events(self) -> None:
        """Emit save and after.save events for the current scene."""
        saved_file = _get_callback_filepath()
        if saved_file is not None and not self._is_current_scene(saved_file):
            # Ignore saves of other files, e.g. Edit > Hold, Save Selected
            # or autobackup, so listeners only hear about workfile saves.
            log.debug("Ignoring Max save of non-scene file: %s", saved_file)
            return

        current_file = self.get_current_workfile()
        filename = current_file or saved_file
        data = {"filename": filename} if filename else None
        emit_event("save", data)
        emit_event("after.save", data)

    def emit_open_event(self) -> None:
        """Emit the open event with the opened scene path."""
        current_file = self.get_current_workfile()
        data = {"filename": current_file} if current_file else None
        emit_event("open", data)


def _get_callback_filepath():
    """Get the filepath from the current 3ds Max callback notification.

    Returns:
        Union[str, None]: Filepath when the notification carries one.
    """
    try:
        notification = rt.callbacks.notificationParam()
    except Exception:  # noqa: BLE001
        log.warning(
            "Could not read Max callback notification parameter",
            exc_info=True
        )
        return None
    if isinstance(notification, str):
        return notification
    return None


def _on_scene_new(*args):
    emit_event("new")


def _on_scene_before_file_open(*args):
    emit_event("before.file.open")


def parse_container(container):
    """Return the container node's full container data.

    Args:
        container (str): A container node name.

    Returns:
        dict: The container schema data for this container node.

    """
    data = lib.read(container)

    # Backwards compatibility pre-schemas for containers
    data["schema"] = data.get("schema", "ayon:container-3.0")

    # Append transient data
    data["objectName"] = container.Name
    return data


def ls() -> Generator[dict, None, None]:
    """Get all AYON containers."""
    containers = get_containers()
    for container in sorted(containers, key=attrgetter("name")):
        yield parse_container(container)


def get_containers() -> List:
    """Get all container nodes in the scene.

    Returns:
        list : list of container nodes in the scene
    """
    return [
        obj for obj in rt.objects
        if rt.getUserProp(obj, "id") in {
            AYON_CONTAINER_ID, AVALON_CONTAINER_ID
        }
    ]


def on_init() -> None:
    """Callback for initialization event."""
    if lib.is_headless():
        return

    if not os.path.exists(rt.ColorPipelineMgr.OCIOConfigPath):
        lib.reset_colorspace()
    last_workfile = os.getenv("AYON_LAST_WORKFILE")
    if (
        os.getenv("AVALON_OPEN_LAST_WORKFILE") != "1"
        or not last_workfile
        or not os.path.exists(last_workfile)
    ):
        from .workfile_template_builder import trigger_on_app_launch
        trigger_on_app_launch()

        lib.set_context_settings()


def on_new() -> None:
    """Callback for new scene event."""
    if lib.is_headless():
        return
    from .workfile_template_builder import trigger_on_new_file
    trigger_on_new_file()
    lib.set_context_settings()


def on_save():
    log.info("Saving workfile.")


def on_open():
    log.info("Opening workfile.")


def containerise(name: str, nodes: list, context,
                 namespace=None, loader=None, suffix="_CON",
                 additional_data: dict=None):
    data = {
        "schema": "ayon:container-3.0",
        "id": AYON_CONTAINER_ID,
        "name": name,
        "namespace": namespace or "",
        "loader": loader,
        "representation": context["representation"]["id"],
        "project_name": context["project"]["name"]
    }
    if additional_data:
        data.update(additional_data)
    if namespace:
        container_name = f"{namespace}:{name}{suffix}"
    else:
        container_name = f"{name}{suffix}"
    container = rt.container(name=container_name)
    import_custom_attribute_data(container, nodes)
    if not lib.imprint(container_name, data):
        raise RuntimeError(f"imprinting of {container_name} failed.")
    return container



def containerise_texture(name: str, context: dict,
                         view_node, sme_view_number,
                         namespace=None, loader=None,
                         suffix="_CON"):
    """Containerise texture nodes

    Args:
        name (str): name of the container
        context (dict): context
        view_node: texture node
        sme_view: target view of slate material editor
        namespace (str, optional): namespace. Defaults to None.
        loader (str, optional): loader. Defaults to None.
        suffix (str, optional): suffix. Defaults to "_CON".

    Returns:
        container: The container object holding the texture node metadata.
    """
    data = {
        "schema": "ayon:container-3.0",
        "id": AYON_CONTAINER_ID,
        "name": name,
        "namespace": namespace or "",
        "loader": loader,
        "representation": context["representation"]["id"],
        "project_name": context["project"]["name"],
        "view_node": view_node,
        "sme_view_number": sme_view_number,
    }
    if namespace:
        container_name = f"{namespace}:{name}{suffix}"
    else:
        container_name = f"{name}{suffix}"
    container = rt.container(name=container_name)
    if not lib.imprint(container_name, data):
        raise RuntimeError(f"imprinting of {container_name} failed.")
    return container


def _set_project():
    project_name = get_current_project_name()
    project_settings = get_project_settings(project_name)
    enable_project_creation = (
        project_settings["max"]["mxp_workspace"]["enabled_project_creation"]
    )
    if not enable_project_creation:
        log.debug("Project creation disabled. Skipping project creation.")
        return

    workdir = os.getenv("AYON_WORKDIR")
    if not workdir:
        log.warning("AYON_WORKDIR is not set. "
                    "Skipping to set the current project folder.")
        return
    os.makedirs(workdir, exist_ok=True)
    rt.pathConfig.setCurrentProjectFolder(workdir)

    mxp_filepath = os.path.join(workdir, "workspace.mxp")
    if os.path.exists(mxp_filepath):
        rt.pathConfig.load(mxp_filepath)
        directory_count = rt.pathConfig.getProjectSubDirectoryCount()
        for count in range(directory_count):
            proj_dir = rt.pathConfig.getProjectSubDirectory(count)
            if proj_dir:
                os.makedirs(proj_dir, exist_ok=True)

    # avoid glitching viewport
    rt.viewport.ResetAllViews()


def _disable_dirty_notification_monitor():
    """Turn off the 'DirtyNotificationEventMonitor' of pymxs."""
    # Workaround for 3ds Max 2027+, fixes
    #   https://github.com/ynput/ayon-3dsmax/issues/213
    # - pymxs registers a 'sys.monitoring' tool with Python callbacks on
    #   every Python function call, in every thread. It makes Python code
    #   much slower and makes Python code in worker threads fail to start.
    import pymxs

    monitor = getattr(pymxs, "_DirtyNotificationEventMonitorInstance", None)
    if monitor is not None:
        monitor.terminate()


def _set_autobackup_dir():
    """Set up autobackup folder to avoid non-existing directory
    """
    autobackup_dir = rt.pathConfig.GetDir(rt.Name("autoback"))
    os.makedirs(autobackup_dir, exist_ok=True)


def on_before_open():
    """Check and set up project before opening workfile
    """
    _set_project()


def on_after_open():
    """Check and set up unit scale after opening workfile if user enabled.
    """
    lib.validate_unit_scale()


def before_save(event):
    """Check and set up project before saving workfile
    """
    max_filename_before: str = rt.maxFileName
    max_filename_after: str = event.get("filename")

    if not max_filename_before:
        # Saving from a new unsaved file, no need to check for changes.
        return

    if not max_filename_after:
        # The event carries no filename, nothing to compare against.
        return

    if max_filename_before != max_filename_after:
        print(f"Detected scene name change from {max_filename_before} to "
              f"{max_filename_after}")
    max_filename_before = os.path.splitext(max_filename_before)[0]
    max_filename_after = os.path.splitext(max_filename_after)[0]
    lib.reset_render_outputs(max_filename_before, max_filename_after)


def load_custom_attribute_data():
    """Re-loading the AYON custom parameter built by the creator

    Returns:
        attribute: re-loading the custom OP attributes set in Maxscript
    """
    return rt.Execute(MS_CUSTOM_ATTRIB)


def import_custom_attribute_data(container: str, selections: list):
    """Importing the AYON custom parameter built by the creator

    Args:
        container (str): target container which adds custom attributes
        selections (list): nodes to be added into
        group in custom attributes
    """
    attrs = load_custom_attribute_data()
    modifier = rt.EmptyModifier()
    rt.addModifier(container, modifier)
    container.modifiers[0].name = "AYON Data"
    rt.custAttributes.add(container.modifiers[0], attrs)
    node_list = []
    sel_list = []
    for i in selections:
        node_ref = rt.NodeTransformMonitor(node=i)
        node_list.append(node_ref)
        sel_list.append(str(i))

    # Setting the property
    rt.setProperty(
        container.modifiers[0].AYONData,
        "all_handles", node_list)
    rt.setProperty(
        container.modifiers[0].AYONData,
        "sel_list", sel_list)


def update_custom_attribute_data(container: str, selections: list):
    """Updating the AYON custom parameter built by the creator

    Args:
        container (str): target container which adds custom attributes
        selections (list): nodes to be added into
        group in custom attributes
    """
    if container.modifiers[0].name in {"OP Data", "AYON Data"}:
        rt.deleteModifier(container, container.modifiers[0])
    import_custom_attribute_data(container, selections)


def get_previous_loaded_object(container: str):
    """Get previous loaded_object through the AYON Data

    Args:
        container (str): the container which stores the AYON Data

    Returns:
        node_list(list): list of nodes which are previously loaded
    """
    node_list = []
    container_modifier = container.modifiers[0]
    ayon_data = lib.get_ayon_data(container_modifier)
    node_transform_monitor_list = rt.getProperty(ayon_data, "all_handles")
    for node_transform_monitor in node_transform_monitor_list:
        node_list.append(node_transform_monitor.node)
    return node_list


def remove_container_data(container_node: str):
    """Function to remove container data after updating, switching or deleting it.

    Args:
        container_node (str): container node
    """
    if not rt.isProperty(container_node, "modifiers"):
        rt.Delete(container_node)
        rt.redrawViews()
        return

    container_node_modifier = container_node.modifiers[0]
    if container_node_modifier.name in {"OP Data", "AYON Data"}:
        ayon_data = lib.get_ayon_data(container_node_modifier)
        all_set_members_names = [
            member.node for member in ayon_data.all_handles
        ]
        if not all_set_members_names:
            rt.deleteModifier(container_node, container_node.modifiers[0])
            rt.Delete(container_node)
            rt.redrawViews()
            return
        # clean up the children of alembic dummy objects
        for current_set_member in all_set_members_names:
            shape_list = [
                members for members in current_set_member
                if rt.ClassOf(members) == rt.AlembicObject
                or rt.isValidNode(members)
            ]
            if shape_list:  # noqa
                rt.Delete(shape_list)
            rt.Delete(current_set_member)
        rt.deleteModifier(container_node, container_node.modifiers[0])

    rt.Delete(container_node)
    rt.redrawViews()
