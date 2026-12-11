from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..agent import build_plan, diagnose, scene_digest
from ..agent.llm import interpret as interpret_prompt
from ..agent.llm import llm_available
from ..agent.operations import schema_payload
from ..agent.scene import resolve_target
from ..config import save_settings
from ..hardware.monitor import snapshot, summary_line
from ..logging_setup import tail
from ..runtime import app_state, init_state, shutdown
from ..security import ensure_inside, sanitize_filename, validate_image_path

log = logging.getLogger(__name__)


class JobRequest(BaseModel):
    kind: str
    params: dict = Field(default_factory=dict)


class PlanRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    scene: dict = Field(default_factory=dict)
    use_llm: bool = True


class RecoverRequest(BaseModel):
    step: dict
    error: str
    scene: dict = Field(default_factory=dict)
    attempt: int = 1


class ConfigPatch(BaseModel):
    offline: bool | None = None
    vram_budget_mb: int | None = None
    default_texture_size: int | None = None
    triposr_marching_resolution: int | None = None
    triposr_chunk_size: int | None = None
    keep_models_loaded: int | None = None
    log_level: str | None = None


@asynccontextmanager
async def _lifespan(_: FastAPI):
    init_state()
    try:
        yield
    finally:
        shutdown()


def create_app() -> FastAPI:
    app = FastAPI(
        title="ASTRA3D", version=__version__, docs_url="/docs", redoc_url=None, lifespan=_lifespan
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1", "http://localhost"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ------------------------------------------------------------ health
    @app.get("/health")
    def health() -> dict:
        snap = snapshot(probe_torch=False)
        return {
            "status": "ok",
            "version": __version__,
            "uptime_s": round(time.time() - app_state.started_at, 1) if app_state.started_at else 0,
            "offline": app_state.settings.offline,
            "hardware": summary_line(snap),
            "gpu": snap.gpu,
            "job_kinds": app_state.jobs.kinds,
            "llm_interpreter": llm_available(),
            "data_home": str(app_state.settings.home),
        }

    @app.get("/api/hardware")
    def hardware(full: bool = Query(False, description="also import torch and report CUDA")) -> dict:
        return snapshot(probe_torch=full).to_dict()

    @app.get("/api/runtime")
    def runtime_status() -> dict:
        return {**app_state.runtime.snapshot(), "recent_jobs": [j.to_dict() for j in app_state.jobs.recent(5)]}

    @app.post("/api/runtime/unload")
    def runtime_unload() -> dict:
        app_state.runtime.unload_all()
        return {"status": "unloaded"}

    # ------------------------------------------------------------ models
    @app.get("/api/models")
    def models() -> dict:
        return {"models": app_state.registry.describe_all(), "hardware": snapshot().to_dict()}

    @app.get("/api/models/{model_id}")
    def model_detail(model_id: str) -> dict:
        try:
            return app_state.registry.adapter(model_id).describe()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/models/{model_id}/install")
    def model_install(model_id: str) -> dict:
        try:
            app_state.registry.adapter(model_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        job = app_state.jobs.submit("model_install", {"model_id": model_id})
        return job.to_dict()

    @app.post("/api/models/{model_id}/verify")
    def model_verify(model_id: str) -> dict:
        try:
            app_state.registry.adapter(model_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        job = app_state.jobs.submit("model_verify", {"model_id": model_id})
        return job.to_dict()

    # ------------------------------------------------------------ jobs
    @app.post("/api/jobs")
    def submit_job(request: JobRequest) -> dict:
        params = dict(request.params)
        if "image_path" in params:
            try:
                params["image_path"] = str(validate_image_path(params["image_path"]))
            except (ValueError, FileNotFoundError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            job = app_state.jobs.submit(request.kind, params)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return job.to_dict()

    @app.get("/api/jobs")
    def list_jobs(limit: int = Query(30, ge=1, le=200)) -> dict:
        return {"jobs": [job.to_dict() for job in app_state.jobs.recent(limit)]}

    @app.get("/api/jobs/{job_id}")
    def job_detail(job_id: str) -> dict:
        job = app_state.jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="unknown job")
        return job.to_dict()

    @app.post("/api/jobs/{job_id}/cancel")
    def job_cancel(job_id: str) -> dict:
        if app_state.jobs.get(job_id) is None:
            raise HTTPException(status_code=404, detail="unknown job")
        cancelled = app_state.jobs.cancel(job_id)
        return {"cancelled": cancelled, "job": app_state.jobs.get(job_id).to_dict()}

    @app.get("/api/jobs/{job_id}/artifact")
    def job_artifact(job_id: str, name: str = Query("mesh")) -> FileResponse:
        job = app_state.jobs.get(job_id)
        if job is None or not job.result:
            raise HTTPException(status_code=404, detail="no artifact for that job")
        files = (job.result.get("files") or {})
        raw = files.get(name)
        if not raw:
            raise HTTPException(status_code=404, detail=f"job has no '{name}' artifact")
        try:
            path = ensure_inside(app_state.settings.generated_dir, Path(raw))
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not path.is_file():
            raise HTTPException(status_code=410, detail="artifact file is gone from disk")
        return FileResponse(path, filename=path.name)

    # ------------------------------------------------------------ uploads
    @app.post("/api/uploads")
    async def upload(file: UploadFile = File(...)) -> dict:
        name = sanitize_filename(file.filename or "upload.png")
        suffix = Path(name).suffix.lower() or ".png"
        target_dir = app_state.settings.home / "uploads"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{int(time.time() * 1000)}_{name}"
        if target.suffix.lower() != suffix:
            target = target.with_suffix(suffix)

        payload = await file.read()
        if len(payload) > 32 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="upload larger than 32 MB")
        target.write_bytes(payload)
        try:
            resolved = validate_image_path(target)
        except (ValueError, FileNotFoundError) as exc:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"path": str(resolved), "bytes": len(payload), "name": name}

    # ------------------------------------------------------------ agent
    @app.get("/api/agent/schema")
    def agent_schema() -> dict:
        return schema_payload()

    @app.post("/api/agent/plan")
    def agent_plan(request: PlanRequest) -> dict:
        intent, source = interpret_prompt(request.prompt) if request.use_llm else (None, "parser")
        if intent is None:
            from ..agent.interpreter import parse

            intent = parse(request.prompt)
        plan = build_plan(intent, request.scene or {})
        plan["interpreter"] = source
        plan["scene_digest"] = scene_digest(request.scene or {})
        plan["target"] = resolve_target(intent.target_hint, request.scene or {}) if intent.action != "create" else None
        return plan

    @app.post("/api/agent/recover")
    def agent_recover(request: RecoverRequest) -> dict:
        return diagnose(request.step, request.error, request.scene, request.attempt)

    # ------------------------------------------------------------ misc
    @app.get("/api/logs")
    def logs(lines: int = Query(200, ge=1, le=2000)) -> dict:
        return {"lines": tail(app_state.settings.logs_dir, lines)}

    @app.get("/api/config")
    def get_config() -> dict:
        settings = app_state.settings
        return {
            "offline": settings.offline,
            "host": settings.host,
            "port": settings.port,
            "home": str(settings.home),
            "vram_budget_mb": settings.vram_budget_mb,
            "default_texture_size": settings.default_texture_size,
            "triposr_marching_resolution": settings.triposr_marching_resolution,
            "triposr_chunk_size": settings.triposr_chunk_size,
            "keep_models_loaded": settings.keep_models_loaded,
            "log_level": settings.log_level,
        }

    @app.patch("/api/config")
    def patch_config(patch: ConfigPatch) -> dict:
        settings = app_state.settings
        for field_name, value in patch.model_dump(exclude_none=True).items():
            setattr(settings, field_name, value)
        save_settings(settings)
        log.info("config updated: %s", patch.model_dump(exclude_none=True))
        return {"status": "saved", "config": get_config()}

    @app.exception_handler(Exception)
    async def unhandled(request, exc):  # noqa: ANN001
        log.error("unhandled: %s", exc, exc_info=True)
        return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})

    return app


app = create_app()
