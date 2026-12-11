"""Import/export glue. Every exporter is called on a real selection and the
result is verified on disk before it is reported as written.
"""

from __future__ import annotations

import time
from pathlib import Path

import bpy

from .utils import collection, deselect_all, exports_dir, find_object, link, unique_name, world_bounds

FORMATS = ("GLB", "GLTF", "OBJ", "FBX", "STL", "PLY", "BLEND")

_IMPORT_OPS = {
    ".glb": lambda path: bpy.ops.import_scene.gltf(filepath=path),
    ".gltf": lambda path: bpy.ops.import_scene.gltf(filepath=path),
    ".obj": lambda path: bpy.ops.wm.obj_import(filepath=path),
    ".fbx": lambda path: bpy.ops.import_scene.fbx(filepath=path),
    ".stl": lambda path: bpy.ops.wm.stl_import(filepath=path),
    ".ply": lambda path: bpy.ops.wm.ply_import(filepath=path),
}


def _select_for_export(obj: bpy.types.Object) -> list[bpy.types.Object]:
    """A mesh exports with its armature, an armature exports with its meshes."""
    targets = [obj]
    if obj.type == "ARMATURE":
        targets += [child for child in obj.children if child.type == "MESH"]
    elif obj.type == "MESH" and obj.parent and obj.parent.type == "ARMATURE":
        for sibling in obj.parent.children:
            if sibling.type == "MESH" and sibling not in targets:
                targets.append(sibling)
        targets.append(obj.parent)

    deselect_all()
    for target in targets:
        target.hide_set(False)
        target.hide_viewport = False
        target.select_set(True)
    bpy.context.view_layer.objects.active = obj
    return targets


def _attempt(label: str, func, attempts: list[dict]) -> None:
    error = None
    for params in attempts:
        try:
            func(**params)
            return
        except (TypeError, RuntimeError) as exc:
            error = exc
        except Exception as exc:  # exporter add-ons raise their own types
            error = exc
    raise RuntimeError(f"{label} export failed: {error}")


_COMPANION_SUFFIXES = {
    "GLB": {".glb"},
    "GLTF": {".gltf", ".bin", ".png", ".jpg", ".jpeg", ".webp", ".ktx2"},
    "OBJ": {".obj", ".mtl", ".png", ".jpg", ".jpeg", ".webp"},
    "FBX": {".fbx"},
    "STL": {".stl"},
    "PLY": {".ply"},
    "BLEND": {".blend"},
}


def _files_for(path: Path, fmt: str) -> list[str]:
    """Only this export's own files. Exporting GLB then OBJ into one folder must
    not make the OBJ run claim the stale .glb as its output."""
    if not path.parent.is_dir():
        return []
    allowed = _COMPANION_SUFFIXES.get(fmt, {path.suffix.lower()})
    stem = path.stem
    found = []
    for candidate in path.parent.iterdir():
        if not candidate.is_file() or candidate.suffix.lower() not in allowed:
            continue
        if candidate.stem == stem or candidate.name.startswith(stem + "_"):
            found.append(str(candidate))
    return sorted(found)


def export_asset(target: str | bpy.types.Object, fmt: str = "GLB", directory: str | None = None) -> dict:
    fmt = (fmt or "GLB").upper()
    if fmt not in FORMATS:
        raise ValueError(f"unsupported format '{fmt}' (have: {', '.join(FORMATS)})")

    obj = find_object(target) if isinstance(target, str) else target
    if obj is None:
        raise ValueError(f"object '{target}' not found")

    out_dir = Path(directory) if directory else exports_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    extension = ".blend" if fmt == "BLEND" else f".{fmt.lower()}"
    path = out_dir / f"{obj.name}{extension}"

    selected = _select_for_export(obj)
    before = time.time()

    if fmt in {"GLB", "GLTF"}:
        gltf_format = "GLB" if fmt == "GLB" else "GLTF_SEPARATE"
        attempts = [
            {
                "filepath": str(path),
                "export_format": gltf_format,
                "use_selection": True,
                "export_apply": True,
                "export_yup": True,
                "export_animations": True,
                "export_materials": "EXPORT",
            },
            {"filepath": str(path), "export_format": gltf_format, "use_selection": True},
            {"filepath": str(path), "export_format": gltf_format},
        ]
        _attempt(fmt, bpy.ops.export_scene.gltf, attempts)
    elif fmt == "OBJ":
        attempts = [
            {"filepath": str(path), "export_selected_objects": True, "apply_modifiers": True,
             "export_uv": True, "export_normals": True, "export_materials": True},
            {"filepath": str(path), "export_selected_objects": True},
            {"filepath": str(path)},
        ]
        _attempt(fmt, bpy.ops.wm.obj_export, attempts)
    elif fmt == "FBX":
        attempts = [
            {"filepath": str(path), "use_selection": True, "apply_scale_options": "FBX_SCALE_ALL",
             "add_leaf_bones": False, "bake_anim": True},
            {"filepath": str(path), "use_selection": True},
            {"filepath": str(path)},
        ]
        _attempt(fmt, bpy.ops.export_scene.fbx, attempts)
    elif fmt == "STL":
        attempts = [
            {"filepath": str(path), "export_selected_objects": True, "apply_modifiers": True},
            {"filepath": str(path), "export_selected_objects": True},
            {"filepath": str(path)},
        ]
        _attempt(fmt, bpy.ops.wm.stl_export, attempts)
    elif fmt == "PLY":
        attempts = [
            {"filepath": str(path), "export_selected_objects": True, "apply_modifiers": True},
            {"filepath": str(path), "export_selected_objects": True},
            {"filepath": str(path)},
        ]
        _attempt(fmt, bpy.ops.wm.ply_export, attempts)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True, compress=True)

    files = _files_for(path, fmt)
    if not files:
        raise RuntimeError(f"{fmt} export reported success but no file was written to {out_dir}")

    sizes = {str(Path(name)): Path(name).stat().st_size for name in files}
    return {
        "format": fmt,
        "path": str(path),
        "files": files,
        "sizes": sizes,
        "bytes": sum(sizes.values()),
        "objects": [item.name for item in selected],
        "seconds": round(time.time() - before, 2),
    }


def import_mesh_file(path: str, name: str | None = None, target_max_dim: float = 1.6,
                     collection_name: str = "ASTRA3D_Imports") -> dict:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"mesh file not found: {source}")
    importer = _IMPORT_OPS.get(source.suffix.lower())
    if importer is None:
        raise ValueError(f"no importer for '{source.suffix}' (have: {', '.join(_IMPORT_OPS)})")

    before = set(bpy.context.scene.objects)
    deselect_all()
    importer(str(source))
    imported = [obj for obj in bpy.context.scene.objects if obj not in before]
    if not imported:
        raise RuntimeError(f"{source.name} imported nothing")

    # The glTF importer drops an Icosphere into "glTF_not_exported" and uses it
    # as the bone display shape. It is not part of the asset, and it sits away
    # from the model, so measuring it ruins the scale calculation.
    helpers = [obj for obj in imported if _is_importer_helper(obj, imported)]
    asset = [obj for obj in imported if obj not in helpers]
    if not asset:
        raise RuntimeError(f"{source.name} imported only importer helper objects")

    col = collection(collection_name)
    roots = [obj for obj in asset if obj.parent not in asset]
    for obj in asset:
        link(obj, col)

    meshes = [obj for obj in asset if obj.type == "MESH"]
    low, high = world_bounds(meshes)
    span = max(high[i] - low[i] for i in range(3)) if meshes else 0.0
    factor = 1.0
    if span > 1e-6 and target_max_dim > 0:
        factor = float(target_max_dim) / span
        for root in roots:
            root.scale = [value * factor for value in root.scale]
        bpy.context.view_layer.update()

    low, high = world_bounds(meshes)
    if meshes and abs(low[2]) > 1e-6:
        for root in roots:
            root.location.z -= low[2]
        bpy.context.view_layer.update()

    primary = max(meshes, key=lambda item: len(item.data.vertices)) if meshes else roots[0]
    if name:
        primary.name = unique_name(name)

    for obj in asset:
        obj["astra3d_source"] = str(source)
        obj["astra3d_imported"] = True

    primary_low, primary_high = world_bounds([primary])
    return {
        "objects": [obj.name for obj in asset],
        "primary": primary.name,
        "roots": [obj.name for obj in roots],
        "helpers": [obj.name for obj in helpers],
        "source_span": round(span, 4),
        "scale_factor": round(factor, 5),
        "dimensions": [round(primary_high[i] - primary_low[i], 4) for i in range(3)],
        "source": str(source),
    }


def _is_importer_helper(obj: bpy.types.Object, imported: list) -> bool:
    if any("not_exported" in col.name for col in obj.users_collection):
        return True
    for armature in imported:
        if armature.type != "ARMATURE":
            continue
        if any(bone.custom_shape is obj for bone in armature.pose.bones):
            return True
    return False


def render_preview(filepath: str | None = None, resolution=(1024, 1024), samples: int = 32) -> dict:
    scene = bpy.context.scene
    if scene.camera is None:
        raise RuntimeError("scene has no camera; add one first")

    out = Path(filepath) if filepath else exports_dir() / f"preview_{int(time.time())}.png"
    out.parent.mkdir(parents=True, exist_ok=True)

    _choose_engine(scene, "BLENDER_EEVEE")
    _apply_samples(scene, max(1, int(samples)))
    scene.render.resolution_x = int(resolution[0])
    scene.render.resolution_y = int(resolution[1])
    scene.render.resolution_percentage = 100
    scene.render.filepath = str(out)
    scene.render.image_settings.file_format = "PNG"

    bpy.ops.render.render(write_still=True)
    if not out.is_file():
        raise RuntimeError(f"render finished but {out} does not exist")
    return {"path": str(out), "bytes": out.stat().st_size, "engine": scene.render.engine,
            "resolution": [scene.render.resolution_x, scene.render.resolution_y]}


def _engines(scene) -> list[str]:
    items = bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
    return [item.identifier for item in items]


def _choose_engine(scene, wanted: str) -> str:
    """Assign and verify instead of trusting the static enum: Cycles registers
    its engine dynamically and does not always appear in ``bl_rna`` enum_items,
    yet the assignment still succeeds."""
    alias = {
        "BLENDER_EEVEE_NEXT": ["BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"],
        "BLENDER_EEVEE": ["BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"],
        "CYCLES": ["CYCLES"],
        "BLENDER_WORKBENCH": ["BLENDER_WORKBENCH"],
    }
    previous = scene.render.engine
    for candidate in alias.get(wanted, [wanted]):
        if candidate in _engines(scene):
            scene.render.engine = candidate
            return candidate
        try:
            scene.render.engine = candidate
        except TypeError:
            continue
        if scene.render.engine == candidate:
            return candidate
    if previous:
        try:
            scene.render.engine = previous
        except TypeError:
            pass
    return scene.render.engine


def _apply_samples(scene, samples: int) -> None:
    engine = scene.render.engine
    if engine == "CYCLES" and hasattr(scene, "cycles"):
        scene.cycles.samples = samples
        scene.cycles.use_denoising = True
    elif hasattr(scene, "eevee"):
        scene.eevee.taa_render_samples = max(8, min(512, samples * 2))
