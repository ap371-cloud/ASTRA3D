"""HTTP client to the local backend. Blocking on purpose: every call runs inside
an operator or a modal timer, never on the UI thread while the viewport draws.
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger("astra3d.client")


class BackendError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, payload: dict | None = None):
        super().__init__(message)
        self.status = status
        self.payload = payload or {}


class BackendClient:
    def __init__(self, base_url: str, timeout: int = 30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._backend_process: subprocess.Popen | None = None

    # ---------------------------------------------------------------- low level
    def request(self, method: str, path: str, payload: dict | None = None, timeout: int | None = None) -> dict:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(body).get("detail", body)
            except json.JSONDecodeError:
                detail = body
            raise BackendError(f"{method} {path} -> {exc.code}: {detail}", exc.code) from exc
        except urllib.error.URLError as exc:
            raise BackendError(f"cannot reach ASTRA3D backend at {self.base_url}: {exc.reason}") from exc

        if not body:
            return {}
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise BackendError(f"backend returned non-JSON from {path}: {body[:200]}") from exc

    def get(self, path: str, **kwargs) -> dict:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, payload: dict | None = None, **kwargs) -> dict:
        return self.request("POST", path, payload, **kwargs)

    def patch(self, path: str, payload: dict) -> dict:
        return self.request("PATCH", path, payload)

    # ---------------------------------------------------------------- domain
    def health(self) -> dict:
        return self.get("/health", timeout=8)

    def is_up(self) -> bool:
        try:
            self.health()
            return True
        except BackendError:
            return False

    def models(self) -> list[dict]:
        return self.get("/api/models").get("models", [])

    def hardware(self) -> dict:
        return self.get("/api/hardware", timeout=45)

    def submit_job(self, kind: str, params: dict) -> dict:
        return self.post("/api/jobs", {"kind": kind, "params": params})

    def job(self, job_id: str) -> dict:
        return self.get(f"/api/jobs/{job_id}")

    def cancel_job(self, job_id: str) -> dict:
        return self.post(f"/api/jobs/{job_id}/cancel")

    def recent_jobs(self, limit: int = 25) -> list[dict]:
        return self.get(f"/api/jobs?limit={limit}").get("jobs", [])

    def plan(self, prompt: str, scene: dict) -> dict:
        return self.post("/api/agent/plan", {"prompt": prompt, "scene": scene}, timeout=120)

    def recover(self, step: dict, error: str, scene: dict, attempt: int) -> dict:
        return self.post("/api/agent/recover", {"step": step, "error": error, "scene": scene, "attempt": attempt})

    def schema(self) -> dict:
        return self.get("/api/agent/schema")

    def install_model(self, model_id: str) -> dict:
        return self.post(f"/api/models/{model_id}/install")

    def verify_model(self, model_id: str) -> dict:
        return self.post(f"/api/models/{model_id}/verify")

    def config(self) -> dict:
        return self.get("/api/config")

    def logs(self, lines: int = 200) -> list[str]:
        return self.get(f"/api/logs?lines={lines}").get("lines", [])

    # ---------------------------------------------------------------- lifecycle
    def ensure_running(self, project_dir: Path | None, python_exe: Path | None, offline: bool) -> tuple[bool, str]:
        if self.is_up():
            return True, "backend already running"

        if project_dir is None or python_exe is None:
            return False, (
                "backend is not reachable and auto-start needs both the project folder "
                "and the backend interpreter set in the add-on preferences"
            )

        backend_dir = project_dir / "backend"
        if not (backend_dir / "astra3d").is_dir():
            return False, f"no backend package under {backend_dir}"

        env = {
            "PYTHONPATH": str(backend_dir),
            "ASTRA3D_OFFLINE": "1" if offline else "0",
            "PYTHONUNBUFFERED": "1",
        }

        creationflags = 0
        if hasattr(subprocess, "DETACHED_PROCESS"):
            creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

        home = Path(env.get("ASTRA3D_HOME") or (project_dir.parent / ".noop"))
        log_dir = (Path(__import__("os").environ.get("LOCALAPPDATA", "")) / "ASTRA3D" / "logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = (log_dir / "backend-launch.log").open("a", encoding="utf-8")

        self._backend_process = subprocess.Popen(
            [str(python_exe), "-m", "astra3d"],
            cwd=str(backend_dir),
            env={**__import__("os").environ, **env},
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
            close_fds=True,
        )

        deadline = time.time() + 40
        while time.time() < deadline:
            time.sleep(1.0)
            if self.is_up():
                return True, "backend started"
        return False, f"backend did not answer within 40 s (see {log_file})"
