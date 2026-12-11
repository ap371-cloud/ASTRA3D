from __future__ import annotations

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

# Filled by ops/models.py after asking the backend what is installed. Kept at
# module level because PropertyGroup instances reject arbitrary attributes.
_MODEL_ITEMS: list[tuple[str, str, str]] = []


def set_model_items(items: list[tuple[str, str, str]]) -> None:
    global _MODEL_ITEMS
    _MODEL_ITEMS = items


def model_items() -> list[tuple[str, str, str]]:
    return list(_MODEL_ITEMS)


def _model_items(self, context):
    if not _MODEL_ITEMS:
        return [("NONE", "No models loaded", "Open Models and press Refresh")]
    return _MODEL_ITEMS


def _quality_items(self, context):
    return [
        ("FAST", "Fast (128³)", "Rough silhouette, lowest VRAM", 0),
        ("BALANCED", "Balanced (256³)", "Default TripoSR resolution", 1),
        ("DETAIL", "Detail (320³)", "Slower, ~5 GB VRAM — 6 GB card may struggle", 2),
    ]


QUALITY_ITEMS = [
    ("FAST", "Fast (128³)", "Rough silhouette, lowest VRAM", 0),
    ("BALANCED", "Balanced (256³)", "Default TripoSR resolution", 1),
    ("DETAIL", "Detail (320³)", "Slower, ~5 GB VRAM — 6 GB card may struggle", 2),
]


class ASTRA3DJobItem(PropertyGroup):
    job_id: StringProperty()
    kind: StringProperty()
    state: StringProperty()
    progress: IntProperty()
    message: StringProperty()


class ASTRA3DProps(PropertyGroup):
    prompt: StringProperty(
        name="Prompt",
        description="Describe what to create or change",
        default="",
    )
    image_path: StringProperty(name="Reference Image", subtype="FILE_PATH")
    use_image_only: BoolProperty(
        name="Image → 3D only",
        default=False,
        description="Skip the agent and run image-to-3D directly",
    )
    quality: EnumProperty(name="Quality", items=QUALITY_ITEMS, default="BALANCED")
    model_id: EnumProperty(name="Model", items=_model_items)
    resolution: IntProperty(name="MC resolution", default=256, min=96, max=384)
    target_max_dim: FloatProperty(
        name="Target size (m)", default=1.6, min=0.05, max=50.0,
        description="Longest axis of the imported asset in metres",
    )
    texture_size: IntProperty(name="Texture", default=2048, min=512, max=4096)

    status: StringProperty(default="idle")
    progress: IntProperty(default=0, min=0, max=100)
    active_job: StringProperty()
    busy: BoolProperty(default=False)
    backend_status: StringProperty(default="unknown")

    last_plan: StringProperty(default="")
    plan_json: StringProperty(default="")
    plan_summary: StringProperty(default="")
    plan_notes: StringProperty(default="")
    plan_ready: BoolProperty(default=False)
    plan_risk: BoolProperty(default=False)
    undo_steps: IntProperty(default=0)

    last_report: StringProperty(default="")
    report_json: StringProperty(default="")
    hardware_text: StringProperty(default="")
    log_text: StringProperty(default="")
    show_logs: BoolProperty(name="Show backend log", default=False)
    selected_history: IntProperty(default=-1)

    history: CollectionProperty(type=ASTRA3DJobItem)

    export_format: EnumProperty(
        name="Format",
        items=[
            ("GLB", "GLB", "Binary glTF, keeps materials + animation", 0),
            ("GLTF", "glTF", "Separate .gltf + .bin", 1),
            ("OBJ", "OBJ", "Geometry + material file, no animation", 2),
            ("FBX", "FBX", "DCC interchange incl. rigs", 3),
            ("STL", "STL", "Print geometry only", 4),
            ("PLY", "PLY", "Scan/point geometry", 5),
            ("BLEND", "BLEND", "Blender scene file", 6),
        ],
        default="GLB",
    )
    export_after_generate: BoolProperty(name="Export after generation", default=False)

    auto_validate: BoolProperty(name="Validate after each run", default=True)


classes = (ASTRA3DJobItem, ASTRA3DProps)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.astra3d = PointerProperty(type=ASTRA3DProps)


def unregister() -> None:
    if hasattr(bpy.types.Scene, "astra3d"):
        del bpy.types.Scene.astra3d
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
