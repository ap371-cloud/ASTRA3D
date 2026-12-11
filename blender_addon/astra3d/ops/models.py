"""Model manager + backend lifecycle operators."""

from __future__ import annotations

import bpy
from bpy.types import Operator

from .. import props as props_module
from ..client import BackendError
from .common import backend_up, client_of, log, props_of, refresh_history, set_status

_READY = {"INSTALLED"}


def _items_from(models: list[dict]) -> list[tuple[str, str, str]]:
    items = []
    for model in models:
        model_id = model.get("id")
        if not model_id:
            continue
        status = model.get("status", "UNKNOWN")
        name = model.get("name", model_id)
        state = "verified" if model.get("verified") else status.replace("_", " ").lower()
        label = f"{name} — {state}"
        description = model.get("status_detail") or model.get("summary", "")
        items.append((model_id, label[:64], description[:200]))
    return items


def refresh_models(context=None) -> int:
    context = context or bpy.context
    props = props_of(context)
    try:
        models = client_of(context).models()
    except BackendError as exc:
        log(f"model refresh failed: {exc}")
        return 0

    items = _items_from(models)
    props_module.set_model_items(items)
    if items:
        current = props.model_id if props else ""
        if current not in {item[0] for item in items}:
            props.model_id = items[0][0]

    if props is not None:
        ready = [m["id"] for m in models if m.get("status") in _READY]
        props.backend_status = "online"
        log(f"models: {len(models)} known, {len(ready)} installed ({', '.join(ready) or 'none'})")
        for model in models:
            if model.get("status") not in _READY:
                log(f"  {model.get('id')}: {model.get('status')} — {model.get('status_detail', '')[:120]}")
    return len(items)


def _start_job(context, response: dict, label: str) -> bool:
    props = props_of(context)
    job_id = response.get("id")
    if not job_id:
        log(f"{label}: backend returned no job id")
        return False
    props.active_job = job_id
    props.busy = True
    props.progress = 0
    set_status(f"queued: {label}", 0, context)
    log(f"queued {label} as job {job_id}")

    from .generate import _start_timer

    _start_timer()
    return True


class ASTRA3D_OT_check_backend(Operator):
    bl_idname = "astra3d.check_backend"
    bl_label = "Check Backend"
    bl_description = "Ping the local backend and print its GPU/VRAM report"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = props_of(context)
        ok, message = backend_up(context, autostart=False)
        if not ok:
            props.backend_status = "offline"
            log(f"backend: {message}")
            self.report({"ERROR"}, message)
            return {"CANCELLED"}

        try:
            health = client_of(context).health()
        except BackendError as exc:
            props.backend_status = "offline"
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}

        props.backend_status = "online"
        gpu = health.get("gpu") or {}
        text = (
            f"backend {health.get('version', '?')} online | "
            f"GPU {gpu.get('name') or 'none'} {gpu.get('vram_free_mb', '?')} MB free | "
            f"{health.get('hardware', '')}"
        )
        props.hardware_text = text[:400]
        log(text)
        self.report({"INFO"}, "backend online")
        return {"FINISHED"}


class ASTRA3D_OT_start_backend(Operator):
    bl_idname = "astra3d.start_backend"
    bl_label = "Start Backend"
    bl_description = "Launch the local Python backend in the background"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = props_of(context)
        ok, message = backend_up(context, autostart=True)
        log(f"start backend: {message}")
        if not ok:
            self.report({"ERROR"}, message[:200])
            return {"CANCELLED"}
        props.backend_status = "online"
        refresh_models(context)
        self.report({"INFO"}, message)
        return {"FINISHED"}


class ASTRA3D_OT_refresh_models(Operator):
    bl_idname = "astra3d.refresh_models"
    bl_label = "Refresh Models"
    bl_description = "Ask the backend which models are installed"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if not backend_up(context)[0]:
            self.report({"ERROR"}, "backend offline")
            return {"CANCELLED"}
        count = refresh_models(context)
        self.report({"INFO"}, f"{count} model(s) known")
        return {"FINISHED"}


class ASTRA3D_OT_install_model(Operator):
    bl_idname = "astra3d.install_model"
    bl_label = "Install Weights"
    bl_description = "Download the selected model's weights once (needs internet)"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and bool(props.model_id) and not props.busy

    def invoke(self, context, event):
        props = props_of(context)
        return context.window_manager.invoke_confirm(
            self, event, message=f"Download weights for '{props.model_id}'? This is the only network step."
        )

    def execute(self, context):
        props = props_of(context)
        try:
            response = client_of(context).install_model(props.model_id)
        except BackendError as exc:
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        if _start_job(context, response, f"install {props.model_id}"):
            self.report({"INFO"}, "install job queued")
            return {"FINISHED"}
        return {"CANCELLED"}


class ASTRA3D_OT_verify_model(Operator):
    bl_idname = "astra3d.verify_model"
    bl_label = "Verify Model"
    bl_description = "Run one real inference to prove the model works on this GPU"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and bool(props.model_id) and not props.busy

    def execute(self, context):
        props = props_of(context)
        try:
            response = client_of(context).verify_model(props.model_id)
        except BackendError as exc:
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        if _start_job(context, response, f"verify {props.model_id}"):
            self.report({"INFO"}, "verify job queued (runs real inference)")
            return {"FINISHED"}
        return {"CANCELLED"}


class ASTRA3D_OT_unload_models(Operator):
    bl_idname = "astra3d.unload_models"
    bl_label = "Unload Models"
    bl_description = "Free VRAM/RAM held by loaded models"
    bl_options = {"REGISTER"}

    def execute(self, context):
        client = client_of(context)
        try:
            client.post("/api/runtime/unload")
        except BackendError as exc:
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}
        log("models unloaded")
        self.report({"INFO"}, "models unloaded")
        return {"FINISHED"}


class ASTRA3D_OT_refresh_hardware(Operator):
    bl_idname = "astra3d.refresh_hardware"
    bl_label = "Hardware"
    bl_description = "Read GPU, VRAM and RAM from the backend"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = props_of(context)
        if not backend_up(context)[0]:
            self.report({"ERROR"}, "backend offline")
            return {"CANCELLED"}
        try:
            data = client_of(context).hardware()
        except BackendError as exc:
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}

        gpu = data.get("gpu") or {}
        torch_info = gpu.get("torch") or {}
        props.hardware_text = (
            f"GPU {gpu.get('name') or 'none'} | "
            f"VRAM {gpu.get('vram_total_mb', '?')} MB total, {gpu.get('vram_free_mb', '?')} MB free | "
            f"RAM {data.get('ram_available_gb', '?')}/{data.get('ram_total_gb', '?')} GB free | "
            f"torch {torch_info.get('version') or 'not installed'}"
        )[:500]
        log(props.hardware_text)
        return {"FINISHED"}


class ASTRA3D_OT_refresh_history(Operator):
    bl_idname = "astra3d.refresh_history"
    bl_label = "Refresh History"
    bl_description = "Reload recent jobs from the backend"
    bl_options = {"REGISTER"}

    def execute(self, context):
        count = refresh_history(context)
        self.report({"INFO"}, f"{count} job(s)")
        return {"FINISHED"}


classes = (
    ASTRA3D_OT_check_backend,
    ASTRA3D_OT_start_backend,
    ASTRA3D_OT_refresh_models,
    ASTRA3D_OT_install_model,
    ASTRA3D_OT_verify_model,
    ASTRA3D_OT_unload_models,
    ASTRA3D_OT_refresh_hardware,
    ASTRA3D_OT_refresh_history,
)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
