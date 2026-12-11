"""Generation operators: submit a backend job, then poll it from a Blender timer.

Nothing here runs inference inside Blender. The backend owns the GPU and the job
queue; this module only starts jobs, reports progress and imports the result.
"""

from __future__ import annotations

import json
from pathlib import Path

import bpy
from bpy.props import StringProperty
from bpy.types import Operator

from ..client import BackendError
from ..core import exporters, registry, validation
from ..core.utils import sanitize_name
from .common import backend_up, client_of, log, props_of, refresh_history, set_status

POLL_INTERVAL = 1.5
_TIMER_ON = False
_QUALITY_RESOLUTION = {"FAST": 128, "BALANCED": 256, "DETAIL": 320}
_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


def _poll():
    global _TIMER_ON
    try:
        context = bpy.context
        props = props_of(context)
        if props is None or not props.active_job:
            _TIMER_ON = False
            return None
        client = client_of(context)
        job = client.job(props.active_job)
    except Exception as exc:  # timer must never raise into Blender
        log(f"job poll stopped: {exc}")
        _TIMER_ON = False
        return None

    state = job.get("state", "?")
    props.progress = int(job.get("progress") or 0)
    props.status = f"{state.lower()}: {(job.get('message') or '')[:80]}"

    if state not in _TERMINAL:
        return POLL_INTERVAL

    props.busy = False
    props.active_job = ""
    _TIMER_ON = False

    if state == "COMPLETED":
        _handle_success(context, job)
    else:
        error = job.get("error") or job.get("message") or "unknown error"
        log(f"job {job.get('id')} {state.lower()}: {error}")
        set_status(f"{state.lower()}: {error}"[:160], 0, context)

    refresh_history(context)
    return None


def _start_timer() -> None:
    global _TIMER_ON
    if _TIMER_ON:
        return
    _TIMER_ON = True
    bpy.app.timers.register(_poll, first_interval=0.5)


def _handle_success(context, job: dict) -> None:
    props = props_of(context)
    kind = job.get("kind")
    result = job.get("result") or {}
    log(f"job {job.get('id')} completed in {job.get('duration_s')}s")

    if kind not in {"image_to_3d", "text_to_3d"}:
        set_status(f"{kind} completed", 100, context)
        if kind in {"model_install", "model_verify"}:
            from .models import refresh_models

            refresh_models(context)
        return

    files = result.get("files") or {}
    mesh_path = files.get("mesh")
    if not mesh_path or not Path(mesh_path).is_file():
        log(f"job completed but the mesh file is missing: {mesh_path}")
        set_status("completed without a mesh file", 0, context)
        return

    params = job.get("params") or {}
    name = params.get("name") or sanitize_name(
        params.get("prompt") or Path(mesh_path).stem, fallback="ASTRA3D_Generated"
    )
    try:
        imported = exporters.import_mesh_file(mesh_path, name=name, target_max_dim=props.target_max_dim)
    except Exception as exc:
        log(f"import failed: {exc}")
        set_status(f"import failed: {exc}"[:160], 0, context)
        return

    log(f"imported {imported['primary']} ({imported['dimensions']} m, "
        f"scale x{imported['scale_factor']})")
    props.progress = 100
    set_status(f"imported {imported['primary']}", 100, context)

    if props.auto_validate:
        try:
            report = validation.validate_object(imported["primary"])
            props.report_json = json.dumps(report)
            props.last_report = report["summary"]
            log(f"validation: {report['summary']}")
        except Exception as exc:
            log(f"validation failed: {exc}")

    if props.export_after_generate:
        try:
            exported = registry.execute_step(
                {"op": "export_asset", "params": {"target": imported["primary"],
                                                  "format": props.export_format}},
                f"export {imported['primary']} as {props.export_format}",
            )
            log(f"exported: {exported['result'].get('path')}")
        except Exception as exc:
            log(f"export failed: {exc}")

    preview = files.get("preview")
    if preview:
        log(f"preview image: {preview}")


def _submit(context, kind: str, params: dict, label: str) -> bool:
    props = props_of(context)
    if props.busy:
        log("a job is already running; wait or cancel it")
        return False

    ok, message = backend_up(context)
    if not ok:
        log(f"{label}: {message}")
        return False

    client = client_of(context)
    try:
        job = client.submit_job(kind, params)
    except BackendError as exc:
        log(f"{label}: {exc}")
        return False

    props.active_job = job.get("id", "")
    props.busy = True
    props.progress = 0
    set_status(f"queued: {label}", 0, context)
    log(f"queued {kind} job {props.active_job}")
    _start_timer()
    return True


class ASTRA3D_OT_image_to_3d(Operator):
    bl_idname = "astra3d.image_to_3d"
    bl_label = "Image → 3D"
    bl_description = "Run the local image-to-3D model on the reference image"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and not props.busy

    def execute(self, context):
        props = props_of(context)
        if not props.image_path:
            self.report({"ERROR"}, "Pick a reference image first")
            return {"CANCELLED"}
        image = Path(bpy.path.abspath(props.image_path))
        if not image.is_file():
            self.report({"ERROR"}, f"image not found: {image}")
            return {"CANCELLED"}

        model_id = props.model_id if props.model_id not in {"", "NONE"} else None
        params = {
            "image_path": str(image),
            "model_id": model_id,
            "resolution": _QUALITY_RESOLUTION.get(props.quality, props.resolution),
            "target_max_dim": props.target_max_dim,
            "name": sanitize_name(image.stem, fallback="ASTRA3D_Generated"),
        }
        if _submit(context, "image_to_3d", params, f"image → 3D ({image.name})"):
            self.report({"INFO"}, "image-to-3D job queued")
            return {"FINISHED"}
        self.report({"ERROR"}, "could not queue the job; see the ASTRA3D log")
        return {"CANCELLED"}


class ASTRA3D_OT_text_to_3d(Operator):
    bl_idname = "astra3d.text_to_3d"
    bl_label = "Text → 3D"
    bl_description = "Diffusion image from the prompt, then image-to-3D (needs both models installed)"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and not props.busy

    def execute(self, context):
        props = props_of(context)
        prompt = (props.prompt or "").strip()
        if len(prompt) < 4:
            self.report({"ERROR"}, "Type a prompt first")
            return {"CANCELLED"}

        params = {
            "prompt": prompt,
            "resolution": _QUALITY_RESOLUTION.get(props.quality, props.resolution),
            "target_max_dim": props.target_max_dim,
            "name": sanitize_name(prompt[:40], fallback="ASTRA3D_Generated"),
        }
        if _submit(context, "text_to_3d", params, "text → 3D"):
            self.report({"INFO"}, "text-to-3D job queued (two models run in sequence)")
            return {"FINISHED"}
        self.report({"ERROR"}, "could not queue the job; see the ASTRA3D log")
        return {"CANCELLED"}


class ASTRA3D_OT_cancel_job(Operator):
    bl_idname = "astra3d.cancel_job"
    bl_label = "Cancel Job"
    bl_description = "Ask the backend to cancel the running job"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and bool(props.active_job)

    def execute(self, context):
        props = props_of(context)
        try:
            response = client_of(context).cancel_job(props.active_job)
        except BackendError as exc:
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        log(f"cancel requested: {response.get('cancelled')}")
        set_status("cancelling", props.progress, context)
        self.report({"INFO"}, "cancel requested")
        return {"FINISHED"}


class ASTRA3D_OT_import_artifact(Operator):
    bl_idname = "astra3d.import_artifact"
    bl_label = "Import Mesh File"
    bl_description = "Import a GLB/OBJ/FBX/STL/PLY produced earlier and normalise its size"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        props = props_of(context)
        try:
            result = exporters.import_mesh_file(self.filepath, target_max_dim=props.target_max_dim)
        except Exception as exc:
            self.report({"ERROR"}, str(exc)[:200])
            log(f"import failed: {exc}")
            return {"CANCELLED"}
        log(f"imported {result['primary']} from {Path(self.filepath).name}")
        if props.auto_validate:
            report = validation.validate_object(result["primary"])
            props.report_json = json.dumps(report)
            props.last_report = report["summary"]
        self.report({"INFO"}, f"imported {result['primary']}")
        return {"FINISHED"}


classes = (
    ASTRA3D_OT_image_to_3d,
    ASTRA3D_OT_text_to_3d,
    ASTRA3D_OT_cancel_job,
    ASTRA3D_OT_import_artifact,
)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    global _TIMER_ON
    if _TIMER_ON:
        try:
            bpy.app.timers.unregister(_poll)
        except ValueError:
            pass
        _TIMER_ON = False
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
