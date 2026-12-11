"""Validation operators. They store the full report as JSON on the scene so the
panel can show it again later without re-running the checks.
"""

from __future__ import annotations

import json

import bpy
from bpy.types import Operator

from ..core import validation
from .common import log, set_status


def _store(context, report: dict) -> None:
    props = context.scene.astra3d
    props.report_json = json.dumps(report)
    props.last_report = report.get("summary", "")
    for check in report.get("checks") or []:
        if check["status"] in {"FAIL", "WARN"}:
            log(f"  {check['status']}: {check['detail']}")


class ASTRA3D_OT_validate_selected(Operator):
    bl_idname = "astra3d.validate_selected"
    bl_label = "Validate Object"
    bl_description = "Run geometry, material, UV and rig checks on the active object"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return context.view_layer.objects.active is not None

    def execute(self, context):
        obj = context.view_layer.objects.active
        try:
            report = validation.validate_object(obj)
        except Exception as exc:
            log(f"validation failed: {exc}")
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        _store(context, report)
        log(report["summary"])
        set_status("validated", 100, context)
        self.report({"INFO" if report["ok"] else "WARNING"}, report["summary"][:200])
        return {"FINISHED"}


class ASTRA3D_OT_validate_scene(Operator):
    bl_idname = "astra3d.validate_scene"
    bl_label = "Validate Scene"
    bl_description = "Validate every mesh plus cameras, lights and export readiness"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            report = validation.validate_scene()
        except Exception as exc:
            log(f"scene validation failed: {exc}")
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        _store(context, report)
        log(report["summary"])
        set_status("scene validated", 100, context)
        self.report({"INFO" if report["ok"] else "WARNING"}, report["summary"][:200])
        return {"FINISHED"}


classes = (ASTRA3D_OT_validate_selected, ASTRA3D_OT_validate_scene)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
