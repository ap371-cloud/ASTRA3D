"""Blender side of the Studio hand-off: import a generated mesh and frame it.

    blender --python studio/open_in_blender.py -- "<mesh.glb>"

Blender 5.x opens with the mesh selected, shaded, and centred in the viewport so
the result is visible the moment the window appears.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

import bpy


def clear_default_cube() -> None:
    for obj in list(bpy.data.objects):
        if obj.type == "MESH" and obj.name in {"Cube", "Cube.001"}:
            bpy.data.objects.remove(obj, do_unlink=True)


def frame_viewport() -> None:
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            space = area.spaces.active
            space.shading.type = "MATERIAL"
            space.overlay.show_floor = True
            for region in area.regions:
                if region.type == "WINDOW":
                    with bpy.context.temp_override(window=window, area=area, region=region):
                        bpy.ops.view3d.view_selected(use_all_regions=False)


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if not argv:
        raise SystemExit("usage: -- <mesh.glb>")
    source = Path(argv[0])
    if not source.is_file():
        raise SystemExit(f"mesh not found: {source}")

    clear_default_cube()
    bpy.ops.import_scene.gltf(filepath=str(source))
    imported = [obj for obj in bpy.context.selected_objects if obj.type == "MESH"]
    if not imported:
        raise SystemExit("glTF import produced no mesh")

    mesh = imported[0]
    bpy.context.view_layer.objects.active = mesh
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    mesh.select_set(True)

    dimensions = tuple(round(value, 4) for value in mesh.dimensions)
    frame_viewport()
    print(
        "ASTRA_IMPORT "
        + json.dumps({
            "mesh": mesh.name,
            "source": str(source),
            "verts": len(mesh.data.vertices),
            "faces": len(mesh.data.polygons),
            "dimensions": dimensions,
            "materials": [slot.material.name for slot in mesh.material_slots if slot.material],
        })
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        print("ASTRA_IMPORT " + json.dumps({"fatal": traceback.format_exc(limit=4)}))
        sys.exit(1)
