"""Runtime configuration for the ASTRA3D backend.

Everything mutable (venv, weights, cache, generated assets, sqlite) lives outside
the source tree by default so that OneDrive does not try to sync multi-GB files.
Point ASTRA3D_HOME somewhere else if you want a different data root.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _default_home() -> Path:
    override = os.environ.get("ASTRA3D_HOME")
    if override:
        return Path(override).expanduser()
    local = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    if local:
        return Path(local) / "ASTRA3D"
    return Path.home() / ".astra3d"


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    home: Path = None  # type: ignore[assignment]
    offline: bool = True
    gpu_device: str = "cuda:0"
    # Hard ceiling we allow a single job to occupy; the RTX 3050 has 6 GB and
    # Windows/WDDM keeps ~1 GB for the desktop, so leave headroom.
    vram_budget_mb: int = 4600
    keep_models_loaded: int = 1
    default_texture_size: int = 2048
    triposr_marching_resolution: int = 256
    triposr_chunk_size: int = 8192
    triposr_fg_ratio: float = 0.85
    log_level: str = "INFO"

    def __post_init__(self) -> None:
        self.home = Path(self.home) if self.home else _default_home()
        self.home = self.home.resolve()

    # --- derived paths -------------------------------------------------
    @property
    def models_dir(self) -> Path:
        return self.home / "weights"

    @property
    def vendor_dir(self) -> Path:
        return self.home / "vendor"

    @property
    def generated_dir(self) -> Path:
        return self.home / "generated"

    @property
    def cache_dir(self) -> Path:
        return self.home / "cache"

    @property
    def hf_cache(self) -> Path:
        return self.home / "cache" / "huggingface"

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    @property
    def db_path(self) -> Path:
        return self.home / "astra3d.db"

    @property
    def config_file(self) -> Path:
        return self.home / "config.json"

    @property
    def registry_file(self) -> Path:
        override = os.environ.get("ASTRA3D_REGISTRY")
        if override:
            return Path(override)
        return PROJECT_ROOT / "model_registry" / "registry.json"

    def ensure_dirs(self) -> None:
        for path in (
            self.home,
            self.models_dir,
            self.vendor_dir,
            self.generated_dir,
            self.cache_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


_settings: Settings | None = None


def load_settings(reload: bool = False) -> Settings:
    global _settings
    if _settings is not None and not reload:
        return _settings

    home = _default_home()
    values: dict = {}
    config_path = home / "config.json"
    if config_path.is_file():
        values = json.loads(config_path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Settings)}
        values = {k: v for k, v in values.items() if k in known}

    if os.environ.get("ASTRA3D_OFFLINE") is not None:
        values["offline"] = os.environ["ASTRA3D_OFFLINE"].lower() not in {"0", "false", "no"}
    if os.environ.get("ASTRA3D_HOST"):
        values["host"] = os.environ["ASTRA3D_HOST"]
    if os.environ.get("ASTRA3D_PORT"):
        values["port"] = int(os.environ["ASTRA3D_PORT"])

    settings = Settings(**values)
    settings.ensure_dirs()

    # Hugging Face artefacts (TripoSR's DINOv2 config, diffusers snapshots) must
    # live inside the data root, not in the user profile: one folder to back up,
    # one folder to delete, and no surprise network access in offline mode.
    os.environ.setdefault("HF_HOME", str(settings.hf_cache))
    if settings.offline:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    _settings = settings
    return settings


def save_settings(settings: Settings) -> None:
    settings.ensure_dirs()
    payload = asdict(settings)
    payload["home"] = str(settings.home)
    settings.config_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
