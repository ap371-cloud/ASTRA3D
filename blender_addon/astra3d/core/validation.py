"""Geometry and scene validation, computed in Blender against the real datablocks.

Every check returns PASS / WARN / FAIL plus the number it measured, so the report
can be trusted instead of being a green tick with no evidence behind it.
"""

from __future__ import annotations

import math

import bmesh
import bpy

from .rigging import find_armature
from .utils import find_object

FAIL = "FAIL"
WARN = "WARN"
PASS = "PASS"
INFO = "INFO"


def _check(name: str, status: str, detail: str, value=None) -> dict:
    entry = {"name": name, "status": status, "detail": detail}
    if value is not None:
        entry["value"] = value
    return entry


def _mesh_checks(obj: bpy.types.Object) -> list[dict]:
    mesh = obj.data
    checks = [_check("geometry", PASS if mesh.vertices and mesh.polygons else FAIL,
                     f"{len(mesh.vertices)} verts, {len(mesh.polygons)} faces", len(mesh.polygons))]

    finite = all(
        math.isfinite(vertex.co.x) and math.isfinite(vertex.co.y) and math.isfinite(vertex.co.z)
        for vertex in mesh.vertices
    )
    checks.append(_check("finite coordinates", PASS if finite else FAIL,
                         "all coordinates are finite" if finite else "NaN or infinite vertex found"))

    bm = bmesh.new()
    bm.from_mesh(mesh)
    try:
        boundary = sum(1 for edge in bm.edges if edge.is_boundary)
        non_manifold = sum(1 for edge in bm.edges if not edge.is_manifold and not edge.is_boundary)
        loose = sum(1 for vertex in bm.verts if not vertex.link_edges)
        degenerate = sum(1 for face in bm.faces if face.calc_area() < 1e-9)
        face_total = max(1, len(bm.faces))
    finally:
        bm.free()

    checks.append(_check(
        "boundary edges", WARN if boundary else PASS,
        f"{boundary} open edge(s) — normal for extracted/AI surfaces, fix with mesh repair"
        if boundary else "closed surface",
        boundary,
    ))
    checks.append(_check(
        "non-manifold edges", WARN if non_manifold else PASS,
        f"{non_manifold} edge(s) shared by more than two faces" if non_manifold else "manifold edges",
        non_manifold,
    ))
    checks.append(_check("loose vertices", WARN if loose else PASS,
                         f"{loose} vertex/vertices not connected to any edge", loose))
    ratio = degenerate / face_total
    checks.append(_check("degenerate faces", WARN if degenerate else PASS,
                         f"{degenerate} face(s) with ~zero area ({ratio:.2%})", degenerate))

    checks.append(_check("materials", PASS if obj.material_slots else WARN,
                         f"{len(obj.material_slots)} material slot(s)"))
    checks.append(_check("uv map", PASS if mesh.uv_layers else WARN,
                         "UV layer present" if mesh.uv_layers else "no UV map: baking and glTF texturing will skip"))

    scale = obj.scale
    applied = all(abs(value - 1.0) < 1e-4 for value in scale)
    checks.append(_check("transform scale", PASS if applied else WARN,
                         "scale is 1.0" if applied else f"scale {tuple(round(v, 3) for v in scale)} not applied",
                         [round(value, 4) for value in scale]))

    dims = [round(value, 4) for value in obj.dimensions]
    checks.append(_check("dimensions", PASS if all(d > 1e-4 for d in dims) else FAIL,
                         f"{dims[0]} x {dims[1]} x {dims[2]} m", dims))

    armature = find_armature(obj)
    if armature is not None:
        bones = {bone.name for bone in armature.data.bones}
        groups = {group.name for group in obj.vertex_groups}
        matched = groups & bones
        checks.append(_check("rig weights", PASS if matched else FAIL,
                             f"{len(matched)} vertex group(s) match bones" if matched
                             else "armature present but no vertex group matches a bone",
                             len(matched)))
        checks.append(_check("rig bones", PASS if len(bones) >= 15 else WARN,
                             f"{len(bones)} bone(s) in {armature.name}"))
        has_modifier = any(mod.type == "ARMATURE" and mod.object == armature for mod in obj.modifiers)
        checks.append(_check("armature modifier", PASS if has_modifier else WARN,
                             "modifier bound" if has_modifier else "armature exists but mesh is not bound to it"))

    if obj.animation_data and obj.animation_data.action:
        action = obj.animation_data.action
        frames = action.frame_range
        checks.append(_check("animation", PASS, f"action '{action.name}' frames {frames[0]:.0f}-{frames[1]:.0f}"))
    return checks


def _object_summary(obj: bpy.types.Object) -> dict:
    mesh = obj.data if obj.type == "MESH" else None
    return {
        "name": obj.name,
        "type": obj.type,
        "verts": len(mesh.vertices) if mesh else 0,
        "faces": len(mesh.polygons) if mesh else 0,
        "materials": len(obj.material_slots),
        "dimensions": [round(value, 4) for value in obj.dimensions],
        "bone_count": len(obj.data.bones) if obj.type == "ARMATURE" else 0,
    }


def _score(checks: list[dict]) -> int:
    score = 100
    for check in checks:
        if check["status"] == FAIL:
            score -= 25
        elif check["status"] == WARN:
            score -= 4
    return max(0, score)


def validate_object(target: str | bpy.types.Object) -> dict:
    obj = find_object(target) if isinstance(target, str) else target
    if obj is None:
        raise ValueError(f"object '{target}' not found")

    checks: list[dict] = []
    if obj.type == "MESH":
        checks = _mesh_checks(obj)
    elif obj.type == "ARMATURE":
        bones = list(obj.data.bones)
        checks.append(_check("bones", PASS if bones else FAIL, f"{len(bones)} bone(s)"))
        if bones:
            bad = [bone.name for bone in bones if (bone.tail_local - bone.head_local).length < 1e-5]
            checks.append(_check("bone lengths", FAIL if bad else PASS,
                                 f"zero-length bones: {bad}" if bad else "all bones have length"))
        weighted = [child for child in obj.children if any(m.type == "ARMATURE" and m.object == obj for m in child.modifiers)]
        checks.append(_check("skinned meshes", PASS if weighted else WARN,
                             f"{len(weighted)} mesh(es) bound" if weighted else "no mesh bound to this armature"))
        if obj.animation_data and obj.animation_data.action:
            action = obj.animation_data.action
            checks.append(_check("animation", PASS, f"action '{action.name}'"))
    elif obj.type in {"LIGHT", "CAMERA"}:
        checks.append(_check("object", PASS, f"{obj.type} with no mesh checks"))
    else:
        checks.append(_check("object", WARN, f"{obj.type} objects are not validated"))

    failures = [check for check in checks if check["status"] == FAIL]
    return {
        "subject": obj.name,
        "type": obj.type,
        "ok": not failures,
        "score": _score(checks),
        "checks": checks,
        "summary": f"{obj.name}: {len(checks)} checks, {len(failures)} failure(s), score {_score(checks)}/100",
        "objects": [_object_summary(obj)],
    }


def validate_scene() -> dict:
    scene = bpy.context.scene
    objects = list(scene.objects)
    checks: list[dict] = []
    reports: list[dict] = []
    failures = 0

    total_tris = 0
    unnamed = []
    for obj in objects:
        if obj.type == "MESH":
            obj.data.calc_loop_triangles()
            total_tris += len(obj.data.loop_triangles)
            report = validate_object(obj)
            reports.append(report)
            if not report["ok"]:
                failures += 1
            if obj.name.startswith("Mesh") or obj.name.startswith("Object"):
                unnamed.append(obj.name)

    cameras = [obj for obj in objects if obj.type == "CAMERA"]
    lights = [obj for obj in objects if obj.type == "LIGHT"]
    rigs = [obj for obj in objects if obj.type == "ARMATURE"]

    checks.append(_check("mesh count", PASS if reports else WARN,
                         f"{len(reports)} mesh(es), {total_tris} triangles", total_tris))
    checks.append(_check("camera", PASS if cameras else WARN,
                         f"{len(cameras)} camera(s), scene camera "
                         f"{'set' if scene.camera else 'not set'}"))
    checks.append(_check("lights", PASS if lights else WARN, f"{len(lights)} light(s)"))
    checks.append(_check("rigs", INFO, f"{len(rigs)} armature(s)"))
    checks.append(_check("default names", WARN if unnamed else PASS,
                         f"{len(unnamed)} object(s) still use default names" if unnamed else "names are descriptive"))
    checks.append(_check("render engine", INFO, f"{scene.render.engine} at "
                         f"{scene.render.resolution_x}x{scene.render.resolution_y}"))

    orphan_meshes = [mesh.name for mesh in bpy.data.meshes if mesh.users == 0]
    checks.append(_check("orphan data", WARN if orphan_meshes else PASS,
                         f"{len(orphan_meshes)} unused mesh datablock(s)" if orphan_meshes else "no orphan meshes"))

    for obj in objects:
        if obj.type == "MESH" and not obj.data.uv_layers and obj.material_slots:
            checks.append(_check(f"uv: {obj.name}", WARN, "has materials but no UV map"))
        if obj.type == "MESH" and len(obj.data.vertices) > 250_000:
            checks.append(_check(f"density: {obj.name}", WARN,
                                 f"{len(obj.data.vertices)} verts — decimate before export"))

    score = _score(checks)
    return {
        "subject": "scene",
        "type": "SCENE",
        "ok": not any(check["status"] == FAIL for check in checks) and failures == 0,
        "score": score,
        "checks": checks,
        "reports": reports,
        "summary": (
            f"scene: {len(objects)} objects, {len(reports)} meshes, {total_tris} tris, "
            f"{failures} mesh failure(s), score {score}/100"
        ),
        "objects": [_object_summary(obj) for obj in objects],
    }
