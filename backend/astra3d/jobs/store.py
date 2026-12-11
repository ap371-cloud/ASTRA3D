from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from .types import Job, JobState

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    state       TEXT NOT NULL,
    progress    INTEGER NOT NULL DEFAULT 0,
    message     TEXT NOT NULL DEFAULT '',
    params      TEXT NOT NULL DEFAULT '{}',
    result      TEXT,
    error       TEXT,
    created_at  REAL NOT NULL,
    started_at  REAL,
    finished_at REAL,
    timings     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);
"""


class JobStore:
    """SQLite-backed history so the panel survives a backend restart."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.commit()

    def upsert(self, job: Job) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (id, kind, state, progress, message, params, result, error,
                                  created_at, started_at, finished_at, timings)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    state=excluded.state, progress=excluded.progress,
                    message=excluded.message, result=excluded.result,
                    error=excluded.error, started_at=excluded.started_at,
                    finished_at=excluded.finished_at, timings=excluded.timings
                """,
                (
                    job.id,
                    job.kind,
                    job.state.value,
                    job.progress,
                    job.message,
                    json.dumps(job.params, default=str),
                    json.dumps(job.result, default=str) if job.result is not None else None,
                    job.error,
                    job.created_at,
                    job.started_at,
                    job.finished_at,
                    json.dumps(job.timings),
                ),
            )
            self._conn.commit()

    def load(self, job_id: str) -> Job | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def recent(self, limit: int = 30) -> list[Job]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def unfinished(self) -> list[Job]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE state NOT IN ('COMPLETED','FAILED','CANCELLED')"
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"],
            kind=row["kind"],
            params=json.loads(row["params"] or "{}"),
            state=JobState(row["state"]),
            progress=row["progress"],
            message=row["message"] or "",
            result=json.loads(row["result"]) if row["result"] else None,
            error=row["error"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            timings=json.loads(row["timings"] or "{}"),
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()
