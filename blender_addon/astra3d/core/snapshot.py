"""Scene snapshot for the agent.

The backend plans against this dict, so it only contains facts the planner can
verify against: names, types, sizes, materials, parts. Nothing here mutates the
scene.
"""

from __future__ import annotations

import bpy

from .utils import bbox_world

MAX_OBJECTS = 250


def _mesh_facts(obj: bpy.types.Object) -> dict:
    mesh = obj.data
    mesh.calc_loop_triangles()
    armature = None
    for modifier in obj.modifiers:
        if modifier.type == "ARMATURE" and modifier.object:
            armature = modifier.object.name
            break
    if armature is None and obj.parent and obj.parent.type == "ARMATURE":
        armature = obj.parent.name

    return {
        "verts": len(mesh.vertices),
        "faces": len(mesh.polygons),
        "tris": len(mesh.loop_triangles),
        "has_uv": bool(mesh.uv_layers),
        "color_attributes": [attr.name for attr in mesh.color_attributes],
        "vertex_groups": [group.name for group in obj.vertex_groups][:48],
        "armature": armature,
    }


def object_entry(obj: bpy.types.Object) -> dict:
    entry = {
        "name": obj.name,
        "type": obj.type,
        "location": [round(value, 4) for value in obj.location],
        "dimensions": [round(value, 4) for value in obj.dimensions],
        "parent": obj.parent.name if obj.parent else None,
        "materials": [slot.material.name for slot in obj.material_slots if slot.material],
        "modifiers": [modifier.type for modifier in obj.modifiers],
        "collections": [col.name for col in obj.users_collection],
        "hidden": obj.hide_viewport,
        "blueprint": obj.get("astra3d_blueprint"),
        "has_animation": bool(obj.animation_data and obj.animation_data.action),
        "animation": obj.animation_data.action.name if obj.animation_data and obj.animation_data.action else None,
    }
    if obj.type == "MESH":
        entry.update(_mesh_facts(obj))
        try:
            entry["bbox"] = bbox_world(obj)
        except Exception:  # a mesh with no verts has no bbox, that is a validation finding
            entry["bbox"] = None
    elif obj.type == "ARMATURE":
        entry["bones"] = [bone.name for bone in obj.data.bones]
        entry["bone_count"] = len(obj.data.bones)
    elif obj.type == "LIGHT":
        entry["light_type"] = obj.data.type
        entry["energy"] = round(obj.data.energy, 2)
    elif obj.type == "CAMERA":
        entry["lens"] = round(obj.data.lens, 2)
    return entry


def scene_snapshot(limit: int = MAX_OBJECTS) -> dict:
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer
    active = view_layer.objects.active

    objects = [object_entry(obj) for obj in scene.objects[:limit]]
    collections = []
    for col in bpy.data.collections:
        if col.name.startswith("ASTRA3D"):
            collections.append({"name": col.name, "objects": [obj.name for obj in col.objects][:60]})

    selected = [obj.name for obj in view_layer.objects if obj.select_get()]
    camera = scene.camera.name if scene.camera else None

    return {
        "objects": objects,
        "active": active.name if active else None,
        "selected": selected,
        "collections": collections,
        "cameras": [obj.name for obj in scene.objects if obj.type == "CAMERA"],
        "lights": [obj.name for obj in scene.objects if obj.type == "LIGHT"],
        "camera": camera,
        "render_engine": scene.render.engine,
        "frame_range": [scene.frame_start, scene.frame_end],
        "unit_scale": round(scene.unit_settings.scale_length, 4),
        "truncated": len(scene.objects) > limit,
        "engine": bpy.app.version_string,
    }


def summarize(snapshot: dict) -> str:
    counts: dict[str, int] = {}
    for obj in snapshot.get("objects", []):
        counts[obj["type"]] = counts.get(obj["type"], 0) + 1
    parts = [f"{count}x{kind}" for kind, count in sorted(counts.items())]
    animated = sum(1 for obj in snapshot.get("objects", []) if obj.get("has_animation"))
    return (
        f"{len(snapshot.get('objects', []))} objects ({', '.join(parts) or 'none'}), "
        f"{animated} animated, active={snapshot.get('active') or 'none'}"
    )
