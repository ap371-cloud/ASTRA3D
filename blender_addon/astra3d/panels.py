"""Sidebar UI. Panels only call operators; no scene logic lives here.
"""

from __future__ import annotations

import json

import bpy
from bpy.types import Panel

from .ops.common import draw_report


def _props(context):
    return context.scene.astra3d


class _Base:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "ASTRA3D"


class ASTRA3D_PT_main(_Base, Panel):
    bl_label = "ASTRA3D AI Studio"
    bl_idname = "ASTRA3D_PT_main"

    def draw(self, context):
        layout = self.layout
        props = _props(context)

        box = layout.box()
        row = box.row(align=True)
        icon = "CHECKMARK" if props.backend_status == "online" else "ERROR"
        row.label(text=f"Backend: {props.backend_status}", icon=icon)
        row.operator("astra3d.check_backend", text="", icon="FILE_REFRESH")
        if props.backend_status != "online":
            box.operator("astra3d.start_backend", icon="PLAY")

        box = layout.box()
        box.label(text="Agent", icon="OUTLINER_OB_ARMATURE")
        box.prop(props, "prompt", text="")
        row = box.row(align=True)
        row.operator("astra3d.agent_plan", icon="SCRIPTPLUGINS")
        row.operator("astra3d.agent_run", text="Run Agent", icon="PLAY")
        if props.plan_summary:
            box.label(text=props.plan_summary[:90], icon="INFO")
        if props.plan_notes:
            col = box.column(align=True)
            for line in props.plan_notes.splitlines()[:5]:
                col.label(text=line[:88], icon="DOT")
        if props.plan_risk:
            box.label(text="Contains destructive steps", icon="ERROR")
        row = box.row(align=True)
        row.enabled = bool(props.plan_json) and props.plan_ready
        row.operator("astra3d.agent_execute", icon="CHECKMARK")
        row = box.row()
        row.enabled = props.undo_steps > 0
        row.operator("astra3d.agent_rollback", icon="LOOP_BACK")

        box = layout.box()
        box.label(text="AI Generation (local)", icon="IMAGE_DATA")
        box.prop(props, "image_path", text="")
        row = box.row(align=True)
        row.prop(props, "quality", text="")
        row.prop(props, "resolution", text="")
        row = box.row(align=True)
        row.operator("astra3d.image_to_3d", icon="MESH_MONKEY")
        row.operator("astra3d.text_to_3d", icon="TEXT")
        if props.busy or props.progress:
            box.progress(factor=props.progress / 100.0, type="BAR", text=props.status[:60])
        if props.busy:
            box.operator("astra3d.cancel_job", icon="CANCEL")
        box.operator("astra3d.import_artifact", icon="IMPORT")


class ASTRA3D_PT_create(_Base, Panel):
    bl_label = "Create & Edit"
    bl_parent_id = "ASTRA3D_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        props = _props(context)

        col = layout.column(align=True)
        col.label(text="Procedural (not AI)", icon="MESH_DATA")
        col.operator("astra3d.add_character", icon="OUTLINER_OB_ARMATURE")
        row = col.row(align=True)
        for kind, icon in (
            ("cube", "CUBE"), ("sphere", "SPHERE"), ("cylinder", "MESH_CYLINDER"),
            ("cone", "CONE"), ("torus", "MESH_TORUS"), ("plane", "MESH_PLANE"),
        ):
            op = row.operator("astra3d.add_primitive", text="", icon=icon)
            op.kind = kind

        col = layout.column(align=True)
        col.label(text="Materials", icon="MATERIAL")
        col.operator_menu_enum("astra3d.apply_material", "preset", text="Apply PBR Preset")

        col = layout.column(align=True)
        col.label(text="Rig & Animation", icon="ARMATURE_DATA")
        row = col.row(align=True)
        op = row.operator("astra3d.rig_selected", text="Rig FK")
        op.style = "basic"
        op = row.operator("astra3d.rig_selected", text="Rig + IK")
        op.style = "ik"
        col.operator_menu_enum("astra3d.animate_selected", "clip", text="Animate")

        col = layout.column(align=True)
        col.label(text="Scene", icon="SCENE_DATA")
        col.operator_menu_enum("astra3d.setup_lighting", "mood", text="Lighting")
        row = col.row(align=True)
        row.operator("astra3d.add_camera", icon="CAMERA_DATA")
        row.operator("astra3d.add_fog", icon="VOLUME_DATA")
        row = col.row(align=True)
        row.operator("astra3d.repair_selected", icon="TOOL_SETTINGS")
        row.operator("astra3d.make_lod", icon="MOD_DECIM")


class ASTRA3D_PT_models(_Base, Panel):
    bl_label = "Models & Hardware"
    bl_parent_id = "ASTRA3D_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        props = _props(context)

        box = layout.box()
        box.label(text="Installed models", icon="PACKAGE")
        box.prop(props, "model_id", text="")
        row = box.row(align=True)
        row.operator("astra3d.refresh_models", icon="FILE_REFRESH")
        row.operator("astra3d.install_model", text="Install", icon="IMPORT")
        row.operator("astra3d.verify_model", text="Verify", icon="CHECKMARK")
        box.operator("astra3d.unload_models", icon="X")

        box = layout.box()
        box.label(text="Hardware", icon="MEMORY")
        if props.hardware_text:
            for line in props.hardware_text.split("|"):
                box.label(text=line.strip()[:90])
        box.operator("astra3d.refresh_hardware", icon="FILE_REFRESH")


class ASTRA3D_PT_validate(_Base, Panel):
    bl_label = "Validate & Export"
    bl_parent_id = "ASTRA3D_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        props = _props(context)

        row = layout.row(align=True)
        row.operator("astra3d.validate_selected", icon="CHECKMARK")
        row.operator("astra3d.validate_scene", text="Scene", icon="SCENE_DATA")

        report = None
        if props.report_json:
            try:
                report = json.loads(props.report_json)
            except json.JSONDecodeError:
                report = None
        if report:
            box = layout.box()
            draw_report(box, report, limit=6)
            row = box.row()
            row.operator("astra3d.save_report", icon="FILE_TICK")

        box = layout.box()
        box.label(text="Export", icon="EXPORT")
        row = box.row(align=True)
        row.prop(props, "export_format", text="")
        op = row.operator("astra3d.export_selected", text="Export")
        op.format = props.export_format
        box.prop(props, "export_after_generate")
        box.prop(props, "auto_validate")
        row = box.row(align=True)
        row.operator("astra3d.render_preview", icon="RENDER_STILL")
        row.operator("astra3d.open_exports", text="", icon="FILE_FOLDER")


class ASTRA3D_PT_history(_Base, Panel):
    bl_label = "History & Log"
    bl_parent_id = "ASTRA3D_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        props = _props(context)

        row = layout.row()
        row.label(text="Recent jobs", icon="RECOVER_LAST")
        row.operator("astra3d.refresh_history", text="", icon="FILE_REFRESH")
        for item in list(props.history)[:8]:
            box = layout.box()
            box.label(text=f"{item.kind} · {item.state} · {item.progress}%", icon="DOT")
            if item.message:
                box.label(text=item.message[:80])

        box = layout.box()
        row = box.row()
        row.label(text="Session log", icon="TEXT")
        row.prop(props, "show_logs", text="", icon="HIDE_OFF" if props.show_logs else "HIDE_ON")
        if props.show_logs and props.log_text:
            col = box.column(align=True)
            for line in props.log_text.splitlines()[:24]:
                col.label(text=line[:110])
        elif not props.log_text:
            box.label(text="No activity yet")


classes = (
    ASTRA3D_PT_main,
    ASTRA3D_PT_create,
    ASTRA3D_PT_models,
    ASTRA3D_PT_validate,
    ASTRA3D_PT_history,
)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
