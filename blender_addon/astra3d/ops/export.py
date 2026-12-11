"""Export + preview render operators."""

from __future__ import annotations

from pathlib import Path

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy.types import Operator

from ..core import exporters
from ..core.utils import exports_dir
from .common import log, set_status


class ASTRA3D_OT_export_selected(Operator):
    bl_idname = "astra3d.export_selected"
    bl_label = "Export Selected"
    bl_description = "Export the active object (plus its rig) and verify the file on disk"
    bl_options = {"REGISTER"}

    format: EnumProperty(
        name="Format",
        items=[(name, name, "") for name in exporters.FORMATS],
        default="GLB",
    )
    directory: StringProperty(name="Folder", subtype="DIR_PATH", default="")

    @classmethod
    def poll(cls, context):
        return context.view_layer.objects.active is not None

    def execute(self, context):
        obj = context.view_layer.objects.active
        try:
            result = exporters.export_asset(obj, self.format, self.directory or None)
        except Exception as exc:
            log(f"export failed: {exc}")
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        log(f"exported {obj.name} as {result['format']}: {result['path']} "
            f"({result['bytes']} bytes, {result['seconds']}s)")
        set_status(f"exported {result['format']}", 100, context)
        self.report({"INFO"}, f"{result['format']} written: {Path(result['path']).name}")
        return {"FINISHED"}


class ASTRA3D_OT_render_preview(Operator):
    bl_idname = "astra3d.render_preview"
    bl_label = "Render Preview"
    bl_description = "Render the current camera to PNG in the exports folder"
    bl_options = {"REGISTER"}

    resolution: IntProperty(name="Resolution", default=1024, min=128, max=4096)
    samples: IntProperty(name="Samples", default=32, min=1, max=512)

    def execute(self, context):
        try:
            result = exporters.render_preview(
                None, (self.resolution, self.resolution), self.samples
            )
        except Exception as exc:
            log(f"render failed: {exc}")
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        log(f"preview rendered: {result['path']} ({result['engine']})")
        self.report({"INFO"}, f"rendered {Path(result['path']).name}")
        return {"FINISHED"}


class ASTRA3D_OT_open_exports(Operator):
    bl_idname = "astra3d.open_exports"
    bl_label = "Open Exports Folder"
    bl_description = "Show where ASTRA3D writes meshes, textures, previews and reports"
    bl_options = {"REGISTER"}

    def execute(self, context):
        path = exports_dir()
        bpy.ops.wm.path_open(filepath=str(path))
        self.report({"INFO"}, str(path))
        return {"FINISHED"}


classes = (ASTRA3D_OT_export_selected, ASTRA3D_OT_render_preview, ASTRA3D_OT_open_exports)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
