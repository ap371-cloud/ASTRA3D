"""Operation registry: the only place the agent can change the scene.

The backend sends validated steps; this module re-checks the op name against its
own table, pushes an undo entry, runs one handler and returns a factual result.
Unknown ops raise instead of being skipped — a silent no-op would make the agent
lie about what it did.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector

from . import animation, builders, exporters, materials, rigging, validation
from .utils import (
    activate,
    collection,
    deselect_all,
    ensure_object_mode,
    exports_dir,
    find_object,
    link,
    principled_of,
    require_object,
    snap_to_floor,
    unique_name,
)

WARN = "warnings"


def push_undo(label: str) -> None:
    try:
        bpy.ops.ed.undo_push(message=f"ASTRA3D: {label}")
    except RuntimeError:
        pass  # background mode has no undo stack


def _mode_object() -> None:
    ensure_object_mode()


def _new_material(preset: str, tweaks: dict | None) -> bpy.types.Material:
    base = f"ASTRA3D_{preset}"
    name = base if base not in bpy.data.materials else f"{base}_{len(bpy.data.materials):03d}"
    return materials.build_material(preset, tweaks, name=name)


def _mesh_targets(obj: bpy.types.Object) -> list[bpy.types.Object]:
    """A blueprint is often an empty root over many parts, so "repair the
    temple" has to mean its geometry, not the empty."""
    if obj.type == "MESH":
        return [obj]
    found: list[bpy.types.Object] = []
    stack = list(obj.children)
    while stack:
        child = stack.pop()
        if child.type == "MESH":
            found.append(child)
        stack.extend(child.children)
    if not found:
        raise ValueError(f"{obj.name} is {obj.type} and owns no mesh geometry")
    return sorted(found, key=lambda item: len(item.data.polygons), reverse=True)


def _primary_mesh(target: str, warnings: list) -> bpy.types.Object:
    """One-mesh ops still accept an assembly root: work on its biggest part."""
    source = require_object(target)
    meshes = _mesh_targets(source)
    if len(meshes) > 1:
        warnings.append(
            f"'{source.name}' holds {len(meshes)} meshes; applied to '{meshes[0].name}' only"
        )
    return meshes[0]


# ------------------------------------------------------------------ builders
def op_build_blueprint(params: dict, warnings: list) -> dict:
    blueprint = params["blueprint"]
    name = params.get("name") or blueprint.title()
    result = builders.build(
        blueprint,
        name,
        params.get("params") or {},
        location=params.get("location"),
        attach_to=params.get("attach_to"),
    )
    if params.get("attach_to"):
        warnings.append(f"parented to '{params['attach_to']}' with transform inheritance")
    for ignored in result.get("ignored_params") or []:
        warnings.append(f"builder ignored unsupported param '{ignored}' for {blueprint}")
    return result


def op_apply_material_preset(params: dict, warnings: list) -> dict:
    source = require_object(params["target"])
    targets = _mesh_targets(source)
    material = _new_material(params["preset"], params.get("tweaks"))
    replaced = 0
    reports = []
    for obj in targets:
        replaced += materials.assign_material(obj, material, all_slots=True)
        reports.append(materials.material_report(obj))
    if len(targets) == 1:
        return {"object": targets[0].name, "preset": params["preset"], "material": material.name,
                "slots_replaced": replaced, "report": reports[0]}
    return {"object": source.name, "objects": [obj.name for obj in targets],
            "preset": params["preset"], "material": material.name,
            "slots_replaced": replaced, "reports": reports}


# ---------------------------------------------------------------- transforms
def op_transform_object(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    if params.get("scale"):
        obj.scale = [current * factor for current, factor in zip(obj.scale, params["scale"])]
    if params.get("translate"):
        offset = params["translate"]
        obj.location = [obj.location[i] + offset[i] for i in range(3)]
    if params.get("rotate_deg"):
        rotation = [math.radians(value) for value in params["rotate_deg"]]
        obj.rotation_euler = Euler([obj.rotation_euler[i] + rotation[i] for i in range(3)], "XYZ")
    bpy.context.view_layer.update()
    return {"object": obj.name, "location": [round(v, 4) for v in obj.location],
            "scale": [round(v, 4) for v in obj.scale],
            "dimensions": [round(v, 4) for v in obj.dimensions]}


def op_set_dimensions(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    target = params["dimensions"]
    current = obj.dimensions
    factors = []
    for axis in range(3):
        if target[axis] <= 0:
            factors.append(1.0)
        elif current[axis] < 1e-6:
            warnings.append(f"axis {axis} has zero size; left unchanged")
            factors.append(1.0)
        else:
            factors.append(target[axis] / current[axis])
    obj.scale = [obj.scale[i] * factors[i] for i in range(3)]
    bpy.context.view_layer.update()
    return {"object": obj.name, "factor": [round(v, 4) for v in factors],
            "dimensions": [round(v, 4) for v in obj.dimensions]}


def op_snap_to_floor(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    z = snap_to_floor(obj)
    return {"object": obj.name, "z": z}


def op_duplicate_object(params: dict, warnings: list) -> dict:
    source = require_object(params["target"])
    copy = source.copy()
    copy.data = source.data.copy()
    copy.name = unique_name(params.get("name") or f"{source.name}_copy")
    for col in source.users_collection or [bpy.context.scene.collection]:
        col.objects.link(copy)
    offset = params.get("offset") or [0.0, 0.0, 0.0]
    copy.location = [source.location[i] + offset[i] for i in range(3)]
    for child in source.children:
        child_copy = child.copy()
        child_copy.data = child.data.copy() if hasattr(child.data, "copy") else child.data
        for col in child.users_collection or [bpy.context.scene.collection]:
            col.objects.link(child_copy)
        child_copy.parent = copy
    bpy.context.view_layer.update()
    return {"source": source.name, "name": copy.name,
            "location": [round(v, 4) for v in copy.location]}


def op_delete_object(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    children = [child.name for child in obj.children]
    for child in obj.children:
        world = child.matrix_world.copy()
        child.parent = None
        child.matrix_world = world
    name = obj.name
    bpy.data.objects.remove(obj, do_unlink=True)
    if children:
        warnings.append(f"children unparented in place: {children}")
    return {"deleted": name, "unparented": children}


def op_rename_object(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    old = obj.name
    new = unique_name(params["name"])
    obj.name = new
    if obj.type == "MESH" and obj.data.users == 1:
        obj.data.name = new
    return {"old": old, "name": obj.name}


def op_join_objects(params: dict, warnings: list) -> dict:
    targets = [require_object(name) for name in params["targets"]]
    types = {obj.type for obj in targets}
    if types != {"MESH"}:
        raise ValueError(f"join needs meshes only, got {sorted(types)}")
    deselect_all()
    for obj in targets:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = targets[0]
    bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    if params.get("name"):
        joined.name = unique_name(params["name"])
    return {"name": joined.name, "sources": len(targets),
            "verts": len(joined.data.vertices), "faces": len(joined.data.polygons)}


# ----------------------------------------------------------------- modifiers
def op_add_modifier(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    modifier_type = params["modifier"]
    modifier = obj.modifiers.new(f"ASTRA3D_{modifier_type.title()}", modifier_type)
    applied = []
    for key, value in (params.get("params") or {}).items():
        if hasattr(modifier, key):
            try:
                setattr(modifier, key, value)
                applied.append(key)
            except (TypeError, ValueError) as exc:
                warnings.append(f"could not set {modifier_type}.{key}: {exc}")
        else:
            warnings.append(f"{modifier_type} has no property '{key}'")
    return {"object": obj.name, "modifier": modifier.name, "type": modifier_type,
            "applied_props": applied}


def op_apply_modifier(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    wanted = params["modifier"]
    modifier = obj.modifiers.get(wanted)
    if modifier is None:
        modifier = next((item for item in obj.modifiers if item.type == wanted), None)
    if modifier is None:
        raise ValueError(f"{obj.name} has no modifier named or typed '{wanted}'")
    activate(obj)
    _mode_object()
    before = len(obj.data.vertices)
    bpy.ops.object.modifier_apply(modifier=modifier.name)
    return {"object": obj.name, "modifier": modifier.name,
            "verts_before": before, "verts_after": len(obj.data.vertices)}


def op_decimate(params: dict, warnings: list) -> dict:
    obj = _primary_mesh(params["target"], warnings)
    ratio = float(params.get("ratio", 0.5))
    modifier = obj.modifiers.new("ASTRA3D_Decimate", "DECIMATE")
    modifier.ratio = ratio
    activate(obj)
    _mode_object()
    before = len(obj.data.vertices)
    bpy.ops.object.modifier_apply(modifier=modifier.name)
    return {"object": obj.name, "ratio": ratio, "verts_before": before,
            "verts_after": len(obj.data.vertices)}


def op_remesh(params: dict, warnings: list) -> dict:
    obj = _primary_mesh(params["target"], warnings)
    voxel = float(params.get("voxel_size", 0.02))
    modifier = obj.modifiers.new("ASTRA3D_Remesh", "REMESH")
    modifier.mode = "VOXEL"
    modifier.voxel_size = voxel
    modifier.use_smooth_shade = True
    activate(obj)
    _mode_object()
    before = len(obj.data.vertices)
    bpy.ops.object.modifier_apply(modifier=modifier.name)
    warnings.append("voxel remesh rewrites topology: UVs and vertex colors from the original mesh are lost")
    return {"object": obj.name, "voxel_size": voxel, "verts_before": before,
            "verts_after": len(obj.data.vertices)}


def op_make_lod(params: dict, warnings: list) -> dict:
    source = require_object(params["target"])
    targets = _mesh_targets(source)
    levels = params.get("levels") or [0.5, 0.25]
    lod_col = collection("ASTRA3D_LOD")
    made = []
    for target in targets:
        for index, ratio in enumerate(levels, start=1):
            ratio = max(0.02, min(1.0, float(ratio)))
            copy = target.copy()
            copy.data = target.data.copy()
            copy.name = unique_name(f"{target.name}_LOD{index}")
            copy.data.name = copy.name
            lod_col.objects.link(copy)
            for col in target.users_collection:
                if col.name != lod_col.name and copy.name in col.objects:
                    col.objects.unlink(copy)
            modifier = copy.modifiers.new("ASTRA3D_Decimate", "DECIMATE")
            modifier.ratio = ratio
            deselect_all()
            copy.select_set(True)
            bpy.context.view_layer.objects.active = copy
            bpy.ops.object.modifier_apply(modifier=modifier.name)
            made.append({"name": copy.name, "source": target.name, "ratio": ratio,
                         "faces": len(copy.data.polygons)})
    return {"source": source.name, "objects": [item.name for item in targets], "lods": made}


# --------------------------------------------------------------------- mesh
def _bm_from(obj: bpy.types.Object) -> bmesh.types.BMesh:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    return bm


def op_mesh_repair(params: dict, warnings: list) -> dict:
    source = require_object(params["target"])
    targets = _mesh_targets(source)
    details = [_repair_one(obj) for obj in targets]
    if len(details) == 1:
        return {**details[0], "objects": [item["object"] for item in details]}
    return {
        "objects": [item["object"] for item in details],
        "details": details,
        "holes_filled": sum(item["holes_filled"] for item in details),
        "verts_before": sum(item["verts_before"] for item in details),
        "verts_after": sum(item["verts_after"] for item in details),
    }


def _repair_one(obj: bpy.types.Object) -> dict:
    before = (len(obj.data.vertices), len(obj.data.polygons))
    bm = _bm_from(obj)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-4)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-5, edges=list(bm.edges))
    loose = [vertex for vertex in bm.verts if not vertex.link_edges]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    open_edges = [edge for edge in bm.edges if edge.is_boundary]
    filled = 0
    if open_edges:
        result = bmesh.ops.holes_fill(bm, edges=open_edges, sides=0)
        filled = len(result.get("faces", []))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return {"object": obj.name, "verts_before": before[0], "verts_after": len(obj.data.vertices),
            "faces_before": before[1], "faces_after": len(obj.data.polygons),
            "holes_filled": filled, "open_edges": len(open_edges)}


def op_recalc_normals(params: dict, warnings: list) -> dict:
    obj = _primary_mesh(params["target"], warnings)
    bm = _bm_from(obj)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return {"object": obj.name, "faces": len(obj.data.polygons)}


def op_shade_smooth(params: dict, warnings: list) -> dict:
    obj = _primary_mesh(params["target"], warnings)
    smooth = bool(params.get("smooth", True))
    for polygon in obj.data.polygons:
        polygon.use_smooth = smooth
    obj.data.update()
    return {"object": obj.name, "smooth": smooth, "faces": len(obj.data.polygons)}


def op_uv_unwrap(params: dict, warnings: list) -> dict:
    obj = _primary_mesh(params["target"], warnings)
    activate(obj)
    _mode_object()
    if not obj.data.uv_layers:
        obj.data.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    method = params.get("method", "smart")
    angle = math.radians(float(params.get("angle_limit", 66.0)))
    margin = float(params.get("margin", 0.02))
    if method == "cube":
        bpy.ops.uv.cube_project(cube_size=1.0)
    elif method == "sphere":
        bpy.ops.uv.sphere_project()
    elif method == "cylinder":
        bpy.ops.uv.cylinder_project()
    else:
        bpy.ops.uv.smart_project(angle_limit=angle, island_margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")
    layer = obj.data.uv_layers.active
    coverage = 0.0
    if layer is not None and layer.data:
        xs = [loop.uv[0] for loop in layer.data]
        ys = [loop.uv[1] for loop in layer.data]
        coverage = round((max(xs) - min(xs)) * (max(ys) - min(ys)), 4)
    return {"object": obj.name, "method": method, "uv_layer": layer.name if layer else None,
            "coverage": coverage}


def _ensure_bake_material(obj: bpy.types.Object, warnings: list) -> None:
    """TripoSR meshes carry colour per vertex; bake needs a shader that reads it."""
    attributes = obj.data.color_attributes
    if not attributes:
        return
    attribute = obj.data.color_attributes.active_color or attributes[0]
    material = bpy.data.materials.new(f"ASTRA3D_VertexColor_{obj.name}")
    material.use_nodes = True
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    attribute_node = nodes.new("ShaderNodeVertexColor")
    attribute_node.layer_name = attribute.name
    links.new(attribute_node.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    obj.data.materials.clear()
    obj.data.materials.append(material)
    for polygon in obj.data.polygons:
        polygon.material_index = 0
    warnings.append("vertex colours are now read through a temporary shader before baking")


def op_bake_vertex_colors(params: dict, warnings: list) -> dict:
    obj = _primary_mesh(params["target"], warnings)
    size = int(params.get("size", 2048))
    size = max(512, min(4096, size))

    if not obj.data.uv_layers:
        op_uv_unwrap({"target": obj.name, "method": params.get("uv_method", "smart")}, warnings)

    _ensure_bake_material(obj, warnings)
    if not obj.data.materials:
        warnings.append("mesh has no materials; baking a flat diffuse map")
        material = _new_material("stone", {})
        obj.data.materials.append(material)

    image = bpy.data.images.new(f"ASTRA3D_Bake_{obj.name}", width=size, height=size, alpha=False)

    bake_nodes = []
    for slot in obj.material_slots:
        material = slot.material
        if material is None or material.node_tree is None:
            continue
        node = material.node_tree.nodes.get("ASTRA3D_BakeTarget")
        if node is None:
            node = material.node_tree.nodes.new("ShaderNodeTexImage")
            node.name = "ASTRA3D_BakeTarget"
            node.label = "ASTRA3D bake target"
            node.location = (-1100, -260)
        node.image = image
        node.select = True
        material.node_tree.nodes.active = node
        bake_nodes.append(material.name)

    if not bake_nodes:
        raise RuntimeError("no materials with node trees to bake into")

    scene = bpy.context.scene
    previous_engine = scene.render.engine
    if exporters._choose_engine(scene, "CYCLES") != "CYCLES":
        raise RuntimeError("Cycles is not available; baking needs the Cycles engine")
    scene.cycles.samples = max(1, min(64, scene.cycles.samples))
    scene.render.bake.use_pass_direct = False
    scene.render.bake.use_pass_indirect = False
    scene.render.bake.use_pass_color = True
    scene.render.bake.margin = 8

    activate(obj)
    _mode_object()
    started = time.time()
    bake_pass = {"type": "DIFFUSE", "pass_filter": {"COLOR"}, "margin": 8, "use_clear": True}
    try:
        bpy.ops.object.bake(**bake_pass)
    except RuntimeError:
        # A half-initialised GPU backend is the usual cause; CPU baking always works.
        if scene.cycles.device == "CPU":
            scene.render.engine = previous_engine
            raise
        scene.cycles.device = "CPU"
        bpy.ops.object.bake(**bake_pass)
    scene.render.engine = previous_engine

    for slot in obj.material_slots:
        material = slot.material
        if material is None or material.node_tree is None:
            continue
        node = material.node_tree.nodes.get("ASTRA3D_BakeTarget")
        if node is None:
            continue
        bsdf = principled_of(material)
        if bsdf is not None:
            for link in list(bsdf.inputs["Base Color"].links):
                material.node_tree.links.remove(link)
            material.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
        node.select = False

    out_dir = exports_dir() / "textures"
    out_dir.mkdir(parents=True, exist_ok=True)
    image.filepath_raw = str(out_dir / f"{obj.name}_baked.png")
    image.file_format = "PNG"
    image.save()
    image.pack()

    return {"object": obj.name, "size": [size, size], "image": image.name,
            "path": image.filepath_raw, "materials": bake_nodes,
            "seconds": round(time.time() - started, 2)}


# ------------------------------------------------------------- rig + animate
def op_rig_humanoid(params: dict, warnings: list) -> dict:
    result = rigging.rig_humanoid(params["target"], style=params.get("style", "basic"))
    warnings.extend(result.get("warnings") or [])
    activate(bpy.data.objects[result["armature"]])
    return result


def op_apply_animation(params: dict, warnings: list) -> dict:
    result = animation.apply_animation(
        params["target"],
        params["clip"],
        frames=params.get("frames"),
        strength=float(params.get("strength", 1.0)),
    )
    warnings.extend(result.get("warnings") or [])
    return result


# -------------------------------------------------------------------- scene
def op_add_light(params: dict, warnings: list) -> dict:
    light_type = params.get("light_type", "AREA")
    name = params.get("name") or f"ASTRA3D_{light_type.title()}"
    data = bpy.data.lights.new(unique_name(name), light_type)
    if params.get("energy") is not None:
        data.energy = float(params["energy"])
    if params.get("color"):
        data.color = [max(0.0, min(1.0, float(c))) for c in params["color"][:3]]
    obj = bpy.data.objects.new(data.name, data)
    link(obj, collection("ASTRA3D_Lighting"))
    if params.get("location"):
        obj.location = tuple(params["location"])
    return {"name": obj.name, "type": light_type, "energy": data.energy,
            "location": [round(v, 3) for v in obj.location]}


def op_add_camera(params: dict, warnings: list) -> dict:
    name = params.get("name") or "ASTRA3D_Camera"
    existing = find_object(name)
    if existing is not None and existing.type == "CAMERA":
        obj = existing
    else:
        data = bpy.data.cameras.new(unique_name(name))
        obj = bpy.data.objects.new(data.name, data)
        link(obj, collection("ASTRA3D_Lighting"))

    location = params.get("location") or [4.2, -4.8, 2.6]
    obj.location = tuple(location)
    look_at = params.get("look_at") or [0.0, 0.0, 0.8]
    direction = Vector(look_at) - Vector(location)
    if direction.length > 1e-6:
        obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    if params.get("lens"):
        obj.data.lens = float(params["lens"])
    bpy.context.scene.camera = obj
    return {"name": obj.name, "location": [round(v, 3) for v in obj.location],
            "lens": round(obj.data.lens, 2), "scene_camera": True}


def _clear_lights(prefix: str) -> int:
    removed = 0
    for obj in list(bpy.data.objects):
        if obj.type == "LIGHT" and obj.name.startswith(prefix):
            bpy.data.objects.remove(obj, do_unlink=True)
            removed += 1
    return removed


def op_setup_lighting(params: dict, warnings: list) -> dict:
    mood = params.get("mood", "neutral")
    removed = _clear_lights("ASTRA3D_")
    scene = bpy.context.scene
    world = scene.world or bpy.data.worlds.new("ASTRA3D_World")
    scene.world = world
    world.use_nodes = True
    background = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if background is None:
        background = world.node_tree.nodes.new("ShaderNodeBackground")

    presets = {
        "cinematic": {
            "world": (0.02, 0.025, 0.04, 1.0), "strength": 0.35,
            "lights": [
                ("Key", "AREA", 900.0, (1.0, 0.86, 0.68), (2.6, -3.4, 3.6), 2.2),
                ("Fill", "AREA", 220.0, (0.55, 0.72, 1.0), (-3.6, -2.2, 2.0), 2.5),
                ("Rim", "AREA", 420.0, (0.85, 0.9, 1.0), (0.4, 3.8, 3.0), 1.8),
            ],
        },
        "studio": {
            "world": (0.05, 0.05, 0.05, 1.0), "strength": 0.6,
            "lights": [
                ("Key", "AREA", 700.0, (1.0, 1.0, 1.0), (2.4, -2.8, 3.2), 2.0),
                ("Fill", "AREA", 300.0, (1.0, 1.0, 1.0), (-2.8, -2.0, 2.2), 2.4),
                ("Rim", "AREA", 350.0, (1.0, 1.0, 1.0), (0.0, 3.0, 2.8), 2.0),
            ],
        },
        "sunset": {
            "world": (0.35, 0.16, 0.08, 1.0), "strength": 0.5,
            "lights": [
                ("Sun", "SUN", 4.0, (1.0, 0.48, 0.22), (6.0, -2.0, 2.2), 0.0),
                ("Bounce", "AREA", 180.0, (1.0, 0.6, 0.4), (-2.4, -3.0, 1.2), 2.0),
            ],
        },
        "night": {
            "world": (0.01, 0.012, 0.03, 1.0), "strength": 0.18,
            "lights": [
                ("Moon", "SUN", 0.25, (0.55, 0.68, 1.0), (4.0, 3.0, 6.0), 0.0),
                ("Fill", "AREA", 90.0, (0.35, 0.5, 1.0), (-3.0, -2.4, 1.8), 2.0),
            ],
        },
        "neutral": {
            "world": (0.08, 0.08, 0.08, 1.0), "strength": 0.7,
            "lights": [
                ("Sun", "SUN", 3.0, (1.0, 0.98, 0.94), (4.0, -2.0, 5.0), 0.0),
                ("Fill", "AREA", 260.0, (1.0, 1.0, 1.0), (-3.0, -2.5, 2.0), 2.2),
            ],
        },
    }
    spec = presets.get(mood, presets["neutral"])
    background.inputs["Color"].default_value = spec["world"]
    background.inputs["Strength"].default_value = spec["strength"]

    created = []
    for label, light_type, energy, color, location, size in spec["lights"]:
        data = bpy.data.lights.new(f"ASTRA3D_{label}_{light_type.title()}", light_type)
        data.energy = energy
        data.color = color
        if light_type == "AREA":
            data.shape = "DISK"
            data.size = size
        obj = bpy.data.objects.new(data.name, data)
        link(obj, collection("ASTRA3D_Lighting"))
        obj.location = location
        direction = Vector((0.0, 0.0, 0.9)) - Vector(location)
        if direction.length > 1e-6 and light_type != "SUN":
            obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        created.append(obj.name)

    if removed:
        warnings.append(f"replaced {removed} existing ASTRA3D light(s)")
    return {"mood": mood, "lights": created, "world_strength": spec["strength"]}


def op_add_fog(params: dict, warnings: list) -> dict:
    density = max(0.001, min(0.2, float(params.get("density", 0.2))))
    existing = find_object("ASTRA3D_Fog")
    if existing is not None:
        obj = existing
    else:
        mesh = bpy.data.meshes.new("ASTRA3D_Fog")
        obj = bpy.data.objects.new("ASTRA3D_Fog", mesh)
        link(obj, collection("ASTRA3D_Atmosphere"))
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bm.to_mesh(mesh)
        bm.free()
        obj.scale = (60.0, 60.0, 30.0)
        obj.location = (0.0, 0.0, 12.0)
        obj.display_type = "BOUNDS"
        obj.hide_select = True

    material = bpy.data.materials.get("ASTRA3D_FogVolume")
    if material is None:
        material = bpy.data.materials.new("ASTRA3D_FogVolume")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        output = nodes.new("ShaderNodeOutputMaterial")
        volume = nodes.new("ShaderNodeVolumePrincipled")
        volume.inputs["Color"].default_value = (0.72, 0.78, 0.9, 1.0)
        volume.inputs["Anisotropy"].default_value = 0.35
        material.node_tree.links.new(volume.outputs["Volume"], output.inputs["Volume"])

    volume_node = next((n for n in material.node_tree.nodes if n.type == "PRINCIPLED_VOLUME"), None)
    if volume_node is not None:
        volume_node.inputs["Density"].default_value = density

    obj.data.materials.clear()
    obj.data.materials.append(material)
    warnings.append("fog is a world-enclosing volume; EEVEE shows it only when volumetrics are enabled")
    return {"object": obj.name, "density": density}


def op_set_render(params: dict, warnings: list) -> dict:
    scene = bpy.context.scene
    engine = params.get("engine", "BLENDER_EEVEE")
    actual = exporters._choose_engine(scene, engine)
    if actual != engine:
        warnings.append(f"engine '{engine}' not available in this Blender, using '{actual}'")
    if params.get("samples"):
        exporters._apply_samples(scene, int(params["samples"]))
    if params.get("resolution"):
        scene.render.resolution_x = int(params["resolution"][0])
        scene.render.resolution_y = int(params["resolution"][1])
    return {"engine": actual, "samples": params.get("samples"),
            "resolution": [scene.render.resolution_x, scene.render.resolution_y]}


def op_add_collection(params: dict, warnings: list) -> dict:
    col = collection(params["name"])
    return {"collection": col.name, "objects": len(col.objects)}


def op_move_to_collection(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    col = collection(params["collection"])
    link(obj, col)
    return {"object": obj.name, "collection": col.name}


# --------------------------------------------------------------- destructive
def op_boolean_op(params: dict, warnings: list) -> dict:
    target = require_object(params["target"])
    operand = require_object(params["operand"])
    mode = params.get("mode", "DIFFERENCE")
    modifier = target.modifiers.new("ASTRA3D_Boolean", "BOOLEAN")
    modifier.operation = mode
    modifier.object = operand
    modifier.solver = "EXACT"

    before = len(target.data.polygons)
    if params.get("apply", True):
        activate(target)
        _mode_object()
        bpy.ops.object.modifier_apply(modifier=modifier.name)
        keep_col = collection("ASTRA3D_BooleanSources")
        link(operand, keep_col)
        operand.hide_viewport = True
        operand.hide_set(True)
        warnings.append(f"operand '{operand.name}' hidden in ASTRA3D_BooleanSources so it stays undoable")
    return {"target": target.name, "operand": operand.name, "mode": mode,
            "faces_before": before, "faces_after": len(target.data.polygons),
            "applied": bool(params.get("apply", True))}


# ---------------------------------------------------------------- selection
def op_select_object(params: dict, warnings: list) -> dict:
    obj = require_object(params["target"])
    if not params.get("additive"):
        deselect_all()
    activate(obj, exclusive=False)
    return {"active": obj.name, "selected": [o.name for o in bpy.context.selected_objects]}


# --------------------------------------------------------------- validation
def op_validate_object(params: dict, warnings: list) -> dict:
    return validation.validate_object(params["target"])


def op_validate_scene(params: dict, warnings: list) -> dict:
    return validation.validate_scene()


# ------------------------------------------------------------ render/export
def op_export_asset(params: dict, warnings: list) -> dict:
    return exporters.export_asset(params["target"], params.get("format", "GLB"),
                                  params.get("directory"))


def op_render_preview(params: dict, warnings: list) -> dict:
    return exporters.render_preview(params.get("filepath"), params.get("resolution") or (1024, 1024),
                                    int(params.get("samples", 32)))


def op_generate_asset(params: dict, warnings: list) -> dict:
    raise RuntimeError(
        "generate_asset is a backend job, not a scene operation; "
        "use the Image → 3D / Text → 3D buttons so the job queue stays in charge"
    )


HANDLERS = {
    "build_blueprint": op_build_blueprint,
    "generate_asset": op_generate_asset,
    "apply_material_preset": op_apply_material_preset,
    "transform_object": op_transform_object,
    "set_dimensions": op_set_dimensions,
    "snap_to_floor": op_snap_to_floor,
    "duplicate_object": op_duplicate_object,
    "delete_object": op_delete_object,
    "rename_object": op_rename_object,
    "join_objects": op_join_objects,
    "add_modifier": op_add_modifier,
    "apply_modifier": op_apply_modifier,
    "uv_unwrap": op_uv_unwrap,
    "bake_vertex_colors": op_bake_vertex_colors,
    "rig_humanoid": op_rig_humanoid,
    "apply_animation": op_apply_animation,
    "add_light": op_add_light,
    "add_camera": op_add_camera,
    "setup_lighting": op_setup_lighting,
    "add_fog": op_add_fog,
    "set_render": op_set_render,
    "add_collection": op_add_collection,
    "move_to_collection": op_move_to_collection,
    "boolean_op": op_boolean_op,
    "mesh_repair": op_mesh_repair,
    "recalc_normals": op_recalc_normals,
    "shade_smooth": op_shade_smooth,
    "decimate": op_decimate,
    "remesh": op_remesh,
    "make_lod": op_make_lod,
    "select_object": op_select_object,
    "validate_object": op_validate_object,
    "validate_scene": op_validate_scene,
    "export_asset": op_export_asset,
    "render_preview": op_render_preview,
}

OP_NAMES = tuple(sorted(HANDLERS))


def schema_parity(remote_schema: dict) -> dict:
    remote = {entry.get("op") for entry in remote_schema.get("operations", [])}
    local = set(HANDLERS)
    return {
        "missing_in_addon": sorted(remote - local),
        "missing_in_backend": sorted(local - remote),
        "in_sync": remote == local,
    }


def execute_step(step: dict, label: str | None = None) -> dict:
    op = step.get("op")
    handler = HANDLERS.get(op)
    if handler is None:
        raise KeyError(f"add-on does not implement operation '{op}'")

    params = step.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError(f"{op}: params must be an object")

    text = label or step.get("label") or op
    warnings: list[str] = []
    started = time.time()
    push_undo(text)
    result = handler(params, warnings) or {}
    return {
        "op": op,
        "label": text,
        "ok": True,
        "result": result,
        "warnings": warnings,
        "seconds": round(time.time() - started, 3),
    }
