import json
from pydantic import validator

from ayon_server.settings import BaseSettingsModel, SettingsField
from ayon_server.exceptions import BadRequestException


class CollectFramesFixModel(BaseSettingsModel):
    enabled: bool = SettingsField(title="Enabled")
    rewrite_version: bool = SettingsField(title="Rewrite Version")


class CollectRenderModel(BaseSettingsModel):
    sync_workfile_version: bool = SettingsField(
        title="Sync render version with workfile"
    )
    sync_current_workfile_name: bool = SettingsField(
        title="Sync current workfile name to instance data"
    )


class ValidateAttributesModel(BaseSettingsModel):
    enabled: bool = SettingsField(title="ValidateAttributes")
    attributes: str = SettingsField(
        "{}", title="Attributes", widget="textarea")

    @validator("attributes")
    def validate_json(cls, value):
        if not value.strip():
            return "{}"
        try:
            converted_value = json.loads(value)
            success = isinstance(converted_value, dict)
        except json.JSONDecodeError:
            success = False

        if not success:
            raise BadRequestException(
                "The attibutes can't be parsed as json object"
            )
        return value


class ValidateCameraAttributesModel(BaseSettingsModel):
    enabled: bool = SettingsField(title="Enabled")
    optional: bool = SettingsField(title="Optional")
    active: bool = SettingsField(title="Active")
    fov: float = SettingsField(0.0, title="Focal Length")
    nearrange: float = SettingsField(0.0, title="Near Range")
    farrange: float = SettingsField(0.0, title="Far Range")
    nearclip: float = SettingsField(0.0, title="Near Clip")
    farclip: float = SettingsField(0.0, title="Far Clip")


class FamilyMappingItemModel(BaseSettingsModel):
    families: list[str] = SettingsField(
        default_factory=list,
        title="Families"
    )
    plugins: list[str] = SettingsField(
        default_factory=list,
        title="Plugins"
    )


class ValidateModelNameModel(BaseSettingsModel):
    enabled: bool = SettingsField(title="Enabled")
    optional: bool = SettingsField(title="Optional")
    active: bool = SettingsField(title="Active")
    regex: str = SettingsField(
        "(.*)_(?P<subset>.*)_(GEO)",
        title="Validation regex",
        description=(
            "Regex for validating model name. You can use named "
            " capturing groups:(?P<asset>.*) for Asset name"
        )
    )


class ValidateLoadedPluginModel(BaseSettingsModel):
    enabled: bool = SettingsField(title="Enabled")
    optional: bool = SettingsField(title="Optional")
    family_plugins_mapping: list[FamilyMappingItemModel] = SettingsField(
        default_factory=list,
        title="Family Plugins Mapping"
    )


class ValidateTyVDBFrameRangeModel(BaseSettingsModel):
    enabled: bool = SettingsField(
        title="Enabled",
        description=(
            "Validate that the frame range of TyFlow VDB products matches "
            "the frame range of the folder."
        )
    )


class BasicValidateModel(BaseSettingsModel):
    enabled: bool = SettingsField(title="Enabled")
    optional: bool = SettingsField(title="Optional")
    active: bool = SettingsField(title="Active")


class PublishersModel(BaseSettingsModel):
    CollectFramesFixDefMax: CollectFramesFixModel = SettingsField(
        default_factory=CollectFramesFixModel,
        title="Collect Frames Fix",
        section="Collectors"
    )
    CollectRender: CollectRenderModel = SettingsField(
        default_factory=CollectRenderModel,
        title="Collect Render"
    )
    ValidateInstanceInContext: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Validate Instance In Context",
        section="Validators"
    )
    ValidateFrameRange: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Validate Frame Range"
    )
    ValidateTyCacheFrameRange: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Validate Frame Range (TyCache)"
    )
    ValidateTyVDBFrameRange: ValidateTyVDBFrameRangeModel = SettingsField(
        default_factory=ValidateTyVDBFrameRangeModel,
        title="Validate Frame Range (TyFlow VDB)",
        description=(
            "Applies to products published from a TyFlow VDB instance "
            "only. The frame range of the TyFlow 'Export VDB' operator is "
            "validated against the folder frame range."
        )
    )
    ValidateAttributes: ValidateAttributesModel = SettingsField(
        default_factory=ValidateAttributesModel,
        title="Validate Attributes"
    )
    ValidateCameraAttributes: ValidateCameraAttributesModel = SettingsField(
        default_factory=ValidateCameraAttributesModel,
        title="Validate Camera Attributes",
        description=(
            "If the value of the camera attributes set to 0, "
            "the system automatically skips checking it"
        )
    )
    ValidateNoAnimation: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Validate No Animation"
    )
    ValidateLoadedPlugin: ValidateLoadedPluginModel = SettingsField(
        default_factory=ValidateLoadedPluginModel,
        title="Validate Loaded Plugin"
    )
    ValidateMeshHasUVs: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Validate Mesh Has UVs"
    )
    ValidateModelName: ValidateModelNameModel = SettingsField(
        default_factory=ValidateModelNameModel,
        title="Validate Model Name"
    )
    ValidateNoActiveViewport: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Validate No Active Viewport"
    )
    ValidateRenderPasses: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Validate Render Passes"
    )
    ExtractModelObj: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Extract OBJ",
        section="Extractors"
    )
    ExtractModelFbx: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Extract FBX"
    )
    ExtractModelUSD: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Extract Geometry (USD)"
    )
    ExtractModel: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Extract Geometry (Alembic)"
    )
    ExtractMaxSceneRaw: BasicValidateModel = SettingsField(
        default_factory=BasicValidateModel,
        title="Extract Max Scene (Raw)"
    )


DEFAULT_PUBLISH_SETTINGS = {
    "CollectFramesFixDefMax": {
        "enabled": False,
        "rewrite_version": False,
    },
    "CollectRender": {
        "sync_workfile_version": False,
        "sync_current_workfile_name": True
    },
    "ValidateInstanceInContext": {
        "enabled": True,
        "optional": True,
        "active": True
    },
    "ValidateFrameRange": {
        "enabled": True,
        "optional": True,
        "active": True
    },
    "ValidateTyCacheFrameRange": {
        "enabled": False,
        "optional": True,
        "active": True
    },
    "ValidateTyVDBFrameRange": {
        "enabled": True,
    },
    "ValidateAttributes": {
        "enabled": False,
        "attributes": "{}"
    },
    "ValidateCameraAttributes": {
        "enabled": True,
        "optional": True,
        "active": False,
        "fov": 45.0,
        "nearrange": 0.0,
        "farrange": 1000.0,
        "nearclip": 1.0,
        "farclip": 1000.0
    },
    "ValidateModelName": {
        "enabled": True,
        "optional": True,
        "active": False,
        "regex": "(.*)_(?P<subset>.*)_(GEO)"
    },
    "ValidateLoadedPlugin": {
        "enabled": False,
        "optional": True,
        "family_plugins_mapping": []
    },
    "ValidateMeshHasUVs": {
        "enabled": True,
        "optional": True,
        "active": False
    },
    "ValidateNoAnimation": {
        "enabled": True,
        "optional": True,
        "active": False,
    },
    "ValidateNoActiveViewport": {
        "enabled": True,
        "optional": False,
        "active": True
    },
    "ValidateRenderPasses": {
        "enabled": True,
        "optional": False,
        "active": True
    },
    "ExtractModelObj": {
        "enabled": True,
        "optional": True,
        "active": False
    },
    "ExtractModelFbx": {
        "enabled": True,
        "optional": True,
        "active": False
    },
    "ExtractModelUSD": {
        "enabled": True,
        "optional": True,
        "active": False
    },
    "ExtractModel": {
        "enabled": True,
        "optional": True,
        "active": True
    },
    "ExtractMaxSceneRaw": {
        "enabled": True,
        "optional": True,
        "active": True
    }
}
