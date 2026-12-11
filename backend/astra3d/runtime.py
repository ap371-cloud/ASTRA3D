from __future__ import annotations

import logging
import time
from pathlib import Path

from .config import Settings, load_settings
from .inference.runtime import InferenceRuntime
from .jobs.handlers import (
    image_to_3d,
    inspect_mesh,
    install_model,
    repair_mesh,
    text_to_3d,
    unload_models,
    verify_model,
)
from .jobs.queue import JobManager
from .jobs.store import JobStore
from .logging_setup import configure
from .models.registry import ModelRegistry

log = logging.getLogger(__name__)


class AppStateProxy:
    """Filled by init_state(); importers can always do ``from .runtime import app_state``."""

    settings: Settings
    store: JobStore
    jobs: JobManager
    registry: ModelRegistry
    runtime: InferenceRuntime
    started_at: float = 0.0


app_state = AppStateProxy()


def init_state(reload: bool = False) -> AppStateProxy:
    settings = load_settings(reload=reload)
    configure(settings.logs_dir, settings.log_level)

    store = JobStore(settings.db_path)
    runtime = InferenceRuntime(settings)
    registry = ModelRegistry(settings, runtime)
    jobs = JobManager(store, max_workers=1)

    jobs.register("image_to_3d", image_to_3d)
    jobs.register("text_to_3d", text_to_3d)
    jobs.register("model_install", install_model)
    jobs.register("model_verify", verify_model)
    jobs.register("mesh_repair", repair_mesh)
    jobs.register("mesh_inspect", inspect_mesh)
    jobs.register("unload_models", unload_models)

    app_state.settings = settings
    app_state.store = store
    app_state.jobs = jobs
    app_state.registry = registry
    app_state.runtime = runtime
    app_state.started_at = time.time()

    log.info(
        "ASTRA3D backend ready | home=%s | offline=%s | registry=%d models",
        settings.home,
        settings.offline,
        len(registry.all()),
    )
    return app_state


def shutdown() -> None:
    try:
        app_state.runtime.unload_all()
        app_state.jobs.shutdown()
        app_state.store.close()
    except Exception as exc:  # noqa: BLE001 - shutdown must not raise
        log.warning("shutdown issue: %s", exc)


def generated_root() -> Path:
    return app_state.settings.generated_dir
