from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class JobState(str, Enum):
    QUEUED = "QUEUED"
    VALIDATING = "VALIDATING"
    LOADING_MODEL = "LOADING_MODEL"
    GENERATING = "GENERATING"
    PROCESSING = "PROCESSING"
    IMPORTING = "IMPORTING"
    VALIDATING_OUTPUT = "VALIDATING_OUTPUT"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL_STATES = {JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED}


class JobCancelled(RuntimeError):
    pass


@dataclass
class Job:
    id: str
    kind: str
    params: dict = field(default_factory=dict)
    state: JobState = JobState.QUEUED
    progress: int = 0
    message: str = ""
    result: dict | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    timings: dict = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    @property
    def duration_s(self) -> float | None:
        if self.started_at is None:
            return None
        end = self.finished_at or time.time()
        return round(end - self.started_at, 2)

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "kind": self.kind,
            "state": self.state.value,
            "progress": self.progress,
            "message": self.message,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_s": self.duration_s,
            "timings": self.timings,
        }
        return data


class JobContext:
    """Handed to every handler so it can report progress and honour cancellation."""

    def __init__(self, job: Job, cancel_event: threading.Event, on_update: Callable[[Job], None]):
        self.job = job
        self._cancel = cancel_event
        self._on_update = on_update

    @property
    def id(self) -> str:
        return self.job.id

    @property
    def params(self) -> dict:
        return self.job.params

    def stage(self, state: JobState, message: str | None = None, progress: int | None = None) -> None:
        self.check_cancelled()
        self.job.state = state
        if message is not None:
            self.job.message = message
        if progress is not None:
            self.job.progress = max(0, min(100, progress))
        self._on_update(self.job)

    def progress(self, percent: int, message: str | None = None) -> None:
        self.check_cancelled()
        self.job.progress = max(self.job.progress, max(0, min(100, int(percent))))
        if message:
            self.job.message = message
        self._on_update(self.job)

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise JobCancelled("job cancelled by user")

    def log(self, message: str) -> None:
        self.job.message = message
        self._on_update(self.job)


def new_job_id() -> str:
    return f"job_{int(time.time() * 1000):x}_{threading.get_ident() % 0xFFFF:04x}"


def coerce(value: Any) -> Any:
    """JSON round-trip for dataclass-ish payloads."""
    return value
