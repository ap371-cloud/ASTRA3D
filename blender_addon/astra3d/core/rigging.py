"""Humanoid armature.

Bones follow the proportions used by ``builders.build_humanoid`` and the vertex
groups that builder writes, so weights already line up 1:1 and we do not need
bone-heat on a mesh that was assembled from separate primitives. Meshes without
those groups fall back to Blender's automatic weights and say so in the report.
"""

from __future__ import annotations

import bpy
from mathutils import Vector

from .utils import collection, find_object, link, unique_name

BONE_NAMES = (
    "root", "hips", "spine", "chest", "neck", "head",
    "shoulder.L", "upper_arm.L", "forearm.L", "hand.L",
    "shoulder.R", "upper_arm.R", "forearm.R", "hand.R",
    "thigh.L", "shin.L", "foot.L",
    "thigh.R", "shin.R", "foot.R",
)

DEFORM_BONES = tuple(name for name in BONE_NAMES if name != "root")


def _layout(height: float) -> list[tuple[str, tuple, tuple, str | None, bool]]:
    H = height
    bones = [
        ("root", (0, 0, 0.0), (0, 0, 0.07 * H), None, False),
        ("hips", (0, 0, 0.48 * H), (0, 0, 0.60 * H), "root", False),
        ("spine", (0, 0, 0.60 * H), (0, 0, 0.70 * H), "hips", True),
        ("chest", (0, 0, 0.70 * H), (0, 0, 0.83 * H), "spine", True),
        ("neck", (0, 0, 0.83 * H), (0, 0, 0.885 * H), "chest", True),
        ("head", (0, 0, 0.885 * H), (0, 0, 1.01 * H), "neck", True),
    ]
    for side, sign in (("L", 1.0), ("R", -1.0)):
        bones += [
            (f"shoulder.{side}", (sign * 0.025 * H, 0, 0.805 * H), (sign * 0.115 * H, 0, 0.815 * H), "chest", False),
            (f"upper_arm.{side}", (sign * 0.115 * H, 0, 0.815 * H), (sign * 0.155 * H, 0, 0.655 * H), f"shoulder.{side}", True),
            (f"forearm.{side}", (sign * 0.155 * H, 0, 0.655 * H), (sign * 0.175 * H, 0, 0.505 * H), f"upper_arm.{side}", True),
            (f"hand.{side}", (sign * 0.175 * H, 0, 0.505 * H), (sign * 0.175 * H, 0, 0.425 * H), f"forearm.{side}", True),
            (f"thigh.{side}", (sign * 0.055 * H, 0, 0.48 * H), (sign * 0.058 * H, 0, 0.275 * H), "hips", False),
            (f"shin.{side}", (sign * 0.058 * H, 0, 0.275 * H), (sign * 0.058 * H, 0, 0.05 * H), f"thigh.{side}", True),
            (f"foot.{side}", (sign * 0.058 * H, 0, 0.05 * H), (sign * 0.058 * H, 0.09 * H, 0.02 * H), f"shin.{side}", True),
        ]
    return bones


def find_armature(obj: bpy.types.Object | None) -> bpy.types.Object | None:
    """Accepts either the armature or a mesh driven by one."""
    if obj is None:
        return None
    if obj.type == "ARMATURE":
        return obj
    for modifier in obj.modifiers:
        if modifier.type == "ARMATURE" and modifier.object:
            return modifier.object
    if obj.parent and obj.parent.type == "ARMATURE":
        return obj.parent
    return None


def _mesh_height(mesh_obj: bpy.types.Object) -> float:
    declared = mesh_obj.get("astra3d_height")
    if declared:
        return float(declared)
    scale_z = abs(mesh_obj.matrix_world.to_scale().z) or 1.0
    return max(0.4, mesh_obj.dimensions.z / scale_z)


def _build_armature(mesh_obj: bpy.types.Object, style: str) -> bpy.types.Object:
    height = _mesh_height(mesh_obj)
    data = bpy.data.armatures.new(f"{mesh_obj.name}_Armature")
    armature = bpy.data.objects.new(unique_name(f"{mesh_obj.name}_Rig"), data)
    link(armature, mesh_obj.users_collection[0] if mesh_obj.users_collection else collection())

    # Same world transform as the mesh: bones are authored in local space and
    # deformation stays correct for moved/rotated characters.
    armature.matrix_world = mesh_obj.matrix_world.copy()

    bpy.context.view_layer.objects.active = armature
    armature.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = data.edit_bones
    created = {}
    for name, head, tail, parent, connected in _layout(height):
        bone = edit_bones.new(name)
        bone.head = Vector(head)
        bone.tail = Vector(tail)
        bone.roll = 0.0
        created[name] = bone
        if parent:
            bone.parent = created[parent]
            bone.use_connect = connected

    if style == "ik":
        for side, sign in (("L", 1.0), ("R", -1.0)):
            anchor = edit_bones.get(f"foot.{side}")
            control = edit_bones.new(f"ik_foot.{side}")
            control.head = anchor.head.copy()
            control.tail = anchor.head + Vector((0, 0.12 * height, 0))
            control.use_deform = False
            control.parent = created["root"]

    bpy.ops.object.mode_set(mode="OBJECT")
    return armature


def _weights_present(mesh_obj: bpy.types.Object) -> bool:
    groups = {group.name for group in mesh_obj.vertex_groups}
    return any(name in groups for name in DEFORM_BONES)


def _bind(mesh_obj: bpy.types.Object, armature: bpy.types.Object, automatic: bool) -> str:
    world = mesh_obj.matrix_world.copy()
    mesh_obj.parent = armature
    mesh_obj.matrix_parent_inverse = armature.matrix_world.inverted()
    mesh_obj.matrix_world = world

    if automatic:
        bpy.ops.object.select_all(action="DESELECT")
        mesh_obj.select_set(True)
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        return "automatic weights"

    modifier = mesh_obj.modifiers.new("ASTRA3D_Armature", "ARMATURE")
    modifier.object = armature
    modifier.use_vertex_groups = True
    return "existing vertex groups"


def _ik_constraints(armature: bpy.types.Object) -> int:
    count = 0
    for side in ("L", "R"):
        shin = armature.pose.bones.get(f"shin.{side}")
        if shin is None:
            continue
        for existing in list(shin.constraints):
            if existing.type == "IK":
                shin.constraints.remove(existing)
        constraint = shin.constraints.new("IK")
        constraint.target = armature
        constraint.subtarget = f"ik_foot.{side}"
        constraint.chain_count = 2
        count += 1
    return count


def rig_humanoid(target: str | bpy.types.Object, style: str = "basic") -> dict:
    mesh_obj = find_object(target) if isinstance(target, str) else target
    if mesh_obj is None:
        raise ValueError(f"object '{target}' not found")

    if mesh_obj.type == "ARMATURE":
        children = [child for child in mesh_obj.children if child.type == "MESH"]
        if not children:
            raise ValueError(f"armature '{mesh_obj.name}' has no mesh child to rig")
        mesh_obj, existing_rig = children[0], mesh_obj
        automatic = not _weights_present(mesh_obj)
        method = _bind(mesh_obj, existing_rig, automatic)
        armature = existing_rig
    else:
        if mesh_obj.type != "MESH":
            raise ValueError(f"{mesh_obj.name} is {mesh_obj.type}, only meshes can be rigged")
        if mesh_obj.parent and mesh_obj.parent.type == "ARMATURE":
            armature = mesh_obj.parent
            method = "already rigged"
        else:
            automatic = not _weights_present(mesh_obj)
            armature = _build_armature(mesh_obj, style)
            method = _bind(mesh_obj, armature, automatic)

    warnings = []
    if method == "automatic weights":
        warnings.append(
            "mesh has no humanoid vertex groups; Blender automatic weights were used and "
            "may be rough on non-humanoid geometry"
        )

    ik_count = _ik_constraints(armature) if style == "ik" else 0
    if ik_count == 0 and style == "ik":
        warnings.append("IK requested but shin bones were missing; rig is FK only")

    armature.show_in_front = True
    armature["astra3d_rig"] = style
    return {
        "armature": armature.name,
        "mesh": mesh_obj.name,
        "bones": [bone.name for bone in armature.data.bones],
        "bone_count": len(armature.data.bones),
        "method": method,
        "ik_constraints": ik_count,
        "warnings": warnings,
    }


def unrig(target: str | bpy.types.Object) -> dict:
    obj = find_object(target) if isinstance(target, str) else target
    armature = find_armature(obj)
    if armature is None:
        raise ValueError("no armature on target")
    for child in list(armature.children):
        world = child.matrix_world.copy()
        child.parent = None
        child.matrix_world = world
        for modifier in list(child.modifiers):
            if modifier.type == "ARMATURE":
                child.modifiers.remove(modifier)
    name = armature.name
    bpy.data.objects.remove(armature, do_unlink=True)
    return {"removed": name}
