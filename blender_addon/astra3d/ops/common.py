from __future__ import annotations

import time

import bpy

from ..client import BackendClient, BackendError
from ..preferences import get_prefs

LOG_LIMIT = 16000


def client_of(context) -> BackendClient:
    prefs = get_prefs(context)
    return BackendClient(prefs.backend_url, timeout=prefs.request_timeout)


def props_of(context=None):
    context = context or bpy.context
    scene = context.scene
    return scene.astra3d if scene and hasattr(scene, "astra3d") else None


def log(message: str, context=None) -> None:
    props = props_of(context)
    line = f"[{time.strftime('%H:%M:%S')}] {message}"
    print(f"ASTRA3D {line}")
    if props is not None:
        props.log_text = (line + "\n" + props.log_text)[:LOG_LIMIT]


def set_status(status: str, progress: int | None = None, context=None) -> None:
    props = props_of(context)
    if props is None:
        return
    props.status = status[:160]
    if progress is not None:
        props.progress = max(0, min(100, int(progress)))


def backend_up(context, autostart: bool = True) -> tuple[bool, str]:
    props = props_of(context)
    prefs = get_prefs(context)
    client = BackendClient(prefs.backend_url, timeout=prefs.request_timeout)
    try:
        client.health()
        if props is not None:
            props.backend_status = "online"
        return True, "already running"
    except BackendError:
        pass

    if not autostart or not prefs.auto_start_backend:
        if props is not None:
            props.backend_status = "offline"
        return False, "backend is offline and auto-start is disabled"

    ok, message = client.ensure_running(prefs.guess_project_dir(), prefs.guess_python(), prefs.offline)
    if props is not None:
        props.backend_status = "online" if ok else "offline"
    return ok, message


def draw_report(layout, report: dict, limit: int = 8) -> None:
    """Shared report drawing so panels and operators agree on what PASS means."""
    if not report:
        layout.label(text="No validation run yet", icon="INFO")
        return
    icon = "CHECKMARK" if report.get("ok") else "ERROR"
    layout.label(text=report.get("summary", "no summary"), icon=icon)
    checks = report.get("checks") or []
    for check in checks[:limit]:
        status = check.get("status", "?")
        row_icon = {"PASS": "CHECKMARK", "WARN": "ERROR", "FAIL": "CANCEL", "INFO": "INFO"}.get(status, "DOT")
        layout.label(text=f"{status}: {check.get('detail', '')}"[:110], icon=row_icon)
    if len(checks) > limit:
        layout.label(text=f"... {len(checks) - limit} more check(s) in the report JSON")


def refresh_history(context=None) -> int:
    props = props_of(context)
    if props is None:
        return 0
    try:
        jobs = client_of(context or bpy.context).recent_jobs(20)
    except BackendError as exc:
        log(f"history refresh failed: {exc}")
        return 0
    props.history.clear()
    for job in jobs:
        item = props.history.add()
        item.job_id = job.get("id", "")
        item.kind = job.get("kind", "")
        item.state = job.get("state", "")
        item.progress = int(job.get("progress") or 0)
        item.message = (job.get("message") or job.get("error") or "")[:120]
    return len(jobs)
