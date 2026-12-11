"""Scene operators that do not need the backend: procedural builders, rigging,
animation, lighting, materials and repair.
"""

from __future__ import annotations

import bpy
from bpy.props import EnumProperty, FloatProperty
from bpy.types import Operator

from ..core import registry
from ..core.materials import preset_names
from .common import log, set_status


def _run(operator, context, op: str, params: dict, label: str) -> bool:
    try:
        outcome = registry.execute_step({"op": op, "params": params}, label)
    except Exception as exc:
        log(f"{label} failed: {exc}")
        operator.report({"ERROR"}, str(exc)[:200])
        return False
    for warning in outcome.get("warnings") or []:
        log(f"{label}: {warning}")
    summary = outcome.get("result") or {}
    log(f"{label} ok: {str(summary)[:180]}")
    set_status(label, 100, context)
    return True


def _active_mesh(context) -> bpy.types.Object | None:
    obj = context.view_layer.objects.active
    return obj if obj is not None else None


class ASTRA3D_OT_add_character(Operator):
    bl_idname = "astra3d.add_character"
    bl_label = "Add Character"
    bl_description = "Procedural humanoid with named limbs (not AI output)"
    bl_options = {"REGISTER", "UNDO"}

    height: FloatProperty(name="Height (m)", default=1.8, min=0.4, max=3.5)

    def execute(self, context):
        ok = _run(self, context, "build_blueprint",
                  {"blueprint": "humanoid", "name": "Character", "params": {"height": self.height, "role": "character"}},
                  "build humanoid")
        if ok:
            self.report({"INFO"}, "humanoid built (procedural)")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_add_primitive(Operator):
    bl_idname = "astra3d.add_primitive"
    bl_label = "Add Primitive"
    bl_description = "Procedural primitive with ASTRA3D materials"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(
        name="Kind",
        items=[(name, name.title(), "") for name in ("cube", "sphere", "cylinder", "cone", "torus", "plane")],
        default="cube",
    )
    size: FloatProperty(name="Size (m)", default=1.0, min=0.02, max=20.0)

    def execute(self, context):
        ok = _run(self, context, "build_blueprint",
                  {"blueprint": "primitive", "name": self.kind.title(),
                   "params": {"kind": self.kind, "size": self.size}},
                  f"add {self.kind}")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_apply_material(Operator):
    bl_idname = "astra3d.apply_material"
    bl_label = "Apply Material"
    bl_description = "Apply a procedural PBR preset to the active object"
    bl_options = {"REGISTER", "UNDO"}

    preset: EnumProperty(
        name="Preset",
        items=[(name, name.replace("_", " ").title(), "") for name in preset_names()],
        default="steel",
    )

    @classmethod
    def poll(cls, context):
        obj = _active_mesh(context)
        return obj is not None and obj.type in {"MESH", "CURVE", "SURFACE"}

    def execute(self, context):
        obj = _active_mesh(context)
        ok = _run(self, context, "apply_material_preset",
                  {"target": obj.name, "preset": self.preset}, f"material {self.preset}")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_rig_selected(Operator):
    bl_idname = "astra3d.rig_selected"
    bl_label = "Rig Humanoid"
    bl_description = "Build a 20-bone armature and bind the active mesh"
    bl_options = {"REGISTER", "UNDO"}

    style: EnumProperty(
        name="Style",
        items=[("basic", "FK basic", "Direct bone hierarchy"), ("ik", "FK + IK legs", "Adds foot IK controls")],
        default="basic",
    )

    @classmethod
    def poll(cls, context):
        obj = _active_mesh(context)
        return obj is not None and obj.type in {"MESH", "ARMATURE"}

    def execute(self, context):
        obj = _active_mesh(context)
        ok = _run(self, context, "rig_humanoid", {"target": obj.name, "style": self.style},
                  f"rig {obj.name}")
        if ok:
            self.report({"INFO"}, f"rigged {obj.name} ({self.style})")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_animate_selected(Operator):
    bl_idname = "astra3d.animate_selected"
    bl_label = "Animate"
    bl_description = "Keyframe a procedural clip on the active rig"
    bl_options = {"REGISTER", "UNDO"}

    clip: EnumProperty(
        name="Clip",
        items=[(name, name.title(), "") for name in ("idle", "walk", "run", "jump", "wave")],
        default="idle",
    )
    frames: bpy.props.IntProperty(name="Frames", default=0, min=0, max=480,
                                  description="0 uses the clip default")
    strength: FloatProperty(name="Strength", default=1.0, min=0.1, max=2.0)

    @classmethod
    def poll(cls, context):
        obj = _active_mesh(context)
        return obj is not None and obj.type in {"MESH", "ARMATURE"}

    def execute(self, context):
        obj = _active_mesh(context)
        params = {"target": obj.name, "clip": self.clip, "strength": self.strength}
        if self.frames:
            params["frames"] = self.frames
        ok = _run(self, context, "apply_animation", params, f"{self.clip} on {obj.name}")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_setup_lighting(Operator):
    bl_idname = "astra3d.setup_lighting"
    bl_label = "Lighting"
    bl_description = "Replace ASTRA3D lights with a lighting rig"
    bl_options = {"REGISTER", "UNDO"}

    mood: EnumProperty(
        name="Mood",
        items=[(name, name.title(), "") for name in ("cinematic", "studio", "sunset", "night", "neutral")],
        default="cinematic",
    )

    def execute(self, context):
        ok = _run(self, context, "setup_lighting", {"mood": self.mood}, f"lighting {self.mood}")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_add_camera(Operator):
    bl_idname = "astra3d.add_camera"
    bl_label = "Add Camera"
    bl_description = "Create a framed camera and make it the scene camera"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        ok = _run(self, context, "add_camera",
                  {"name": "ASTRA3D_Camera", "location": [4.2, -4.8, 2.6],
                   "look_at": [0.0, 0.0, 0.9], "lens": 50}, "add camera")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_add_fog(Operator):
    bl_idname = "astra3d.add_fog"
    bl_label = "Add Fog"
    bl_description = "Enclosing volume so renders have atmosphere"
    bl_options = {"REGISTER", "UNDO"}

    density: FloatProperty(name="Density", default=0.02, min=0.001, max=0.2)

    def execute(self, context):
        ok = _run(self, context, "add_fog", {"density": self.density}, "add fog")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_repair_selected(Operator):
    bl_idname = "astra3d.repair_selected"
    bl_label = "Repair Mesh"
    bl_description = "Merge doubles, drop loose geometry, fill holes, fix normals"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = _active_mesh(context)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        obj = _active_mesh(context)
        ok = _run(self, context, "mesh_repair", {"target": obj.name}, f"repair {obj.name}")
        return {"FINISHED"} if ok else {"CANCELLED"}


class ASTRA3D_OT_make_lod(Operator):
    bl_idname = "astra3d.make_lod"
    bl_label = "Make LODs"
    bl_description = "Duplicate the active mesh at 50% and 25% of the face count"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = _active_mesh(context)
        return obj is not None and obj.type == "MESH"

    def execute(self, context):
        obj = _active_mesh(context)
        ok = _run(self, context, "make_lod", {"target": obj.name, "levels": [0.5, 0.25]},
                  f"LODs for {obj.name}")
        return {"FINISHED"} if ok else {"CANCELLED"}


classes = (
    ASTRA3D_OT_add_character,
    ASTRA3D_OT_add_primitive,
    ASTRA3D_OT_apply_material,
    ASTRA3D_OT_rig_selected,
    ASTRA3D_OT_animate_selected,
    ASTRA3D_OT_setup_lighting,
    ASTRA3D_OT_add_camera,
    ASTRA3D_OT_add_fog,
    ASTRA3D_OT_repair_selected,
    ASTRA3D_OT_make_lod,
)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
