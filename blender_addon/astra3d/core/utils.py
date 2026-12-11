from __future__ import annotations

import math
import os
from pathlib import Path

import bpy


def astra3d_home() -> Path:
    override = os.environ.get("ASTRA3D_HOME")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / ".astra3d"
    return base / "ASTRA3D" if local else base


def exports_dir() -> Path:
    path = astra3d_home() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_object_mode() -> None:
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def deselect_all() -> None:
    for obj in bpy.context.view_layer.objects:
        obj.select_set(False)


def activate(obj: bpy.types.Object, exclusive: bool = True) -> None:
    if exclusive:
        deselect_all()
    obj.hide_set(False)
    obj.hide_viewport = False
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def find_object(name: str | None) -> bpy.types.Object | None:
    if not name:
        return None
    obj = bpy.data.objects.get(name)
    if obj is not None:
        return obj
    lowered = name.lower()
    for candidate in bpy.data.objects:
        if candidate.name.lower() == lowered:
            return candidate
    return None


def require_object(name: str) -> bpy.types.Object:
    obj = find_object(name)
    if obj is None:
        raise RuntimeError(f"object '{name}' not found")
    return obj


def collection(name: str = "ASTRA3D", parent: bpy.types.Collection | None = None) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(col)
    return col


def link(obj: bpy.types.Object, col: bpy.types.Collection | None = None) -> bpy.types.Object:
    target = col or collection()
    if obj.name not in target.objects:
        for existing in list(obj.users_collection):
            existing.objects.unlink(obj)
        target.objects.link(obj)
    return obj


def principled_of(material: bpy.types.Material) -> bpy.types.Node | None:
    if not material.use_nodes or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    return None


def set_input(node: bpy.types.Node, name: str, value) -> bool:
    """Blender renames Principled sockets every couple of releases; never crash on it."""
    socket = node.inputs.get(name)
    if socket is None:
        return False
    try:
        socket.default_value = value
        return True
    except (TypeError, ValueError):
        return False


def object_dimensions(obj: bpy.types.Object) -> list[float]:
    return [round(value, 4) for value in obj.dimensions]


def bbox_world(obj: bpy.types.Object) -> tuple[list[float], list[float]]:
    from mathutils import Vector

    corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    zs = [c[2] for c in corners]
    return [min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]


def world_bounds(objects) -> tuple[list[float], list[float]]:
    """Exact world AABB from vertices.

    ``bound_box`` is a local box, so a rotated object measures up to sqrt(2)
    too large once its corners are pushed through ``matrix_world``. Sizing an
    imported asset needs the real extent, not that inflated estimate.
    """
    try:
        import numpy as np
    except ImportError:
        low = [float("inf")] * 3
        high = [float("-inf")] * 3
        for obj in objects:
            if obj.type != "MESH":
                continue
            obj_low, obj_high = bbox_world(obj)
            low = [min(a, b) for a, b in zip(low, obj_low)]
            high = [max(a, b) for a, b in zip(high, obj_high)]
        return low, high

    low = [float("inf")] * 3
    high = [float("-inf")] * 3
    for obj in objects:
        mesh = getattr(obj, "data", None)
        if obj.type != "MESH" or mesh is None or not len(mesh.vertices):
            continue
        flat = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", flat)
        local = flat.reshape(-1, 3).astype(np.float64)
        matrix = np.array(obj.matrix_world, dtype=np.float64)
        world = local @ matrix[:3, :3].T + matrix[:3, 3]
        low = [min(low[i], float(world[:, i].min())) for i in range(3)]
        high = [max(high[i], float(world[:, i].max())) for i in range(3)]
    return low, high


def snap_to_floor(obj: bpy.types.Object) -> float:
    low, _ = bbox_world(obj)
    obj.location.z -= low[2]
    bpy.context.view_layer.update()
    return round(obj.location.z, 4)


def sanitize_name(name: str, fallback: str = "ASTRA3D_Object") -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch in "_-.") else "_" for ch in (name or ""))
    cleaned = cleaned.strip("_")
    return cleaned[:58] or fallback


def unique_name(base: str) -> str:
    base = sanitize_name(base)
    if base not in bpy.data.objects:
        return base
    index = 2
    while f"{base}_{index}" in bpy.data.objects:
        index += 1
    return f"{base}_{index}"
