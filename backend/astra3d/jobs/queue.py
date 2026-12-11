from __future__ import annotations

import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..hardware.monitor import vram_free_mb
from .store import JobStore
from .types import Job, JobCancelled, JobContext, JobState, new_job_id

log = logging.getLogger(__name__)

Handler = Callable[[JobContext], dict]
HandlerEntry = tuple[str, Handler]  # (kind, handler)


class JobManager:
    """Single-worker queue. One GPU at a time is a hard rule on a 6 GB card:
    two concurrent diffusion/NeRF runs would just OOM both."""

    def __init__(self, store: JobStore, max_workers: int = 1):
        self.store = store
        self._handlers: dict[str, Handler] = {}
        self._running: dict[str, Job] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="astra-job")
        self._requeue_interrupted()

    def register(self, kind: str, handler: Handler) -> None:
        self._handlers[kind] = handler

    @property
    def kinds(self) -> list[str]:
        return sorted(self._handlers)

    def submit(self, kind: str, params: dict) -> Job:
        if kind not in self._handlers:
            raise KeyError(f"unknown job kind: {kind}")
        job = Job(id=new_job_id(), kind=kind, params=params)
        self.store.upsert(job)
        with self._lock:
            self._cancel_events[job.id] = threading.Event()
        self._pool.submit(self._run, job.id)
        return job

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            event = self._cancel_events.get(job_id)
            job = self._running.get(job_id)
        if event is None:
            stored = self.store.load(job_id)
            if stored and stored.state == JobState.QUEUED:
                self._finish(stored, JobState.CANCELLED, error="cancelled before start")
                return True
            return False
        event.set()
        if job is not None:
            job.message = "cancellation requested"
        return True

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            live = self._running.get(job_id)
        return live or self.store.load(job_id)

    def recent(self, limit: int = 30) -> list[Job]:
        return self.store.recent(limit)

    # ------------------------------------------------------------------
    def _requeue_interrupted(self) -> None:
        for job in self.store.unfinished():
            job.state = JobState.FAILED
            job.error = "backend restarted while job was running"
            job.finished_at = time.time()
            self.store.upsert(job)
            log.warning("marked interrupted job %s as FAILED", job.id)

    def _run(self, job_id: str) -> None:
        job = self.store.load(job_id)
        if job is None:
            return
        with self._lock:
            event = self._cancel_events.setdefault(job_id, threading.Event())
            self._running[job_id] = job

        job.started_at = time.time()
        job.state = JobState.VALIDATING
        job.message = "starting"
        self.store.upsert(job)

        ctx = JobContext(job, event, self._persist)

        try:
            handler = self._handlers[job.kind]
            free = vram_free_mb()
            if free is not None:
                log.info("job %s (%s) starting, %s MB VRAM free", job.id, job.kind, free)
            result = handler(ctx)
            ctx.check_cancelled()
            self._finish(job, JobState.COMPLETED, result=result or {})
        except JobCancelled:
            self._finish(job, JobState.CANCELLED, error="cancelled")
        except Exception as exc:  # noqa: BLE001 - the whole point is to report it
            log.error("job %s failed: %s\n%s", job.id, exc, traceback.format_exc())
            self._finish(job, JobState.FAILED, error=f"{type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                self._running.pop(job_id, None)
                self._cancel_events.pop(job_id, None)

    def _persist(self, job: Job) -> None:
        self.store.upsert(job)

    def _finish(self, job: Job, state: JobState, result: dict | None = None, error: str | None = None) -> None:
        job.state = state
        job.finished_at = time.time()
        job.result = result
        job.error = error
        if state is JobState.COMPLETED:
            job.progress = 100
        self.store.upsert(job)

    def shutdown(self) -> None:
        with self._lock:
            for event in self._cancel_events.values():
                event.set()
        self._pool.shutdown(wait=False, cancel_futures=True)
