from __future__ import annotations

import importlib.util
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from ..config import Settings

# pip distribution name -> importable module name
IMPORT_NAMES = {
    "pillow": "PIL",
    "Pillow": "PIL",
    "pymcubes": "mcubes",
    "PyMCubes": "mcubes",
    "opencv-python-headless": "cv2",
    "opencv-python": "cv2",
    "huggingface-hub": "huggingface_hub",
    "imageio-ffmpeg": "imageio_ffmpeg",
}


class AdapterStatus(str, Enum):
    INSTALLED = "INSTALLED"
    INSTALLED_NOT_VERIFIED = "INSTALLED_NOT_VERIFIED"
    PARTIAL = "PARTIAL"
    NOT_INSTALLED = "NOT_INSTALLED"
    DEPENDENCIES_MISSING = "DEPENDENCIES_MISSING"
    HARDWARE_INCOMPATIBLE = "HARDWARE_INCOMPATIBLE"


@dataclass
class ModelSpec:
    id: str
    name: str
    vendor: str
    tasks: list[str]
    summary: str = ""
    repo: str = ""
    weights_source: str = ""
    code_license: str = ""
    weights_license: str = ""
    commercial_use: str = ""
    dependencies: list[str] = field(default_factory=list)
    optional_dependencies: list[str] = field(default_factory=list)
    python_requirement: str = ""
    vram_mb: int = 0
    ram_gb: float = 0
    storage_mb: int = 0
    inputs: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    install: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict) -> "ModelSpec":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})


@dataclass
class Artifact:
    """Structured result of an inference run, validated before it reaches Blender."""

    mesh_path: str
    model_id: str
    vertex_count: int = 0
    face_count: int = 0
    bbox: list[float] = field(default_factory=list)
    uv_mapping: bool = False
    textures: list[str] = field(default_factory=list)
    preview_image: str | None = None
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mesh_path": self.mesh_path,
            "model_id": self.model_id,
            "vertex_count": self.vertex_count,
            "face_count": self.face_count,
            "bbox": self.bbox,
            "uv_mapping": self.uv_mapping,
            "textures": self.textures,
            "preview_image": self.preview_image,
            "metadata": self.metadata,
        }


class BaseAdapter(ABC):
    """One adapter per model. All heavy imports stay inside load()/infer()."""

    def __init__(self, spec: ModelSpec, settings: Settings, runtime=None):
        self.spec = spec
        self.settings = settings
        self.runtime = runtime
        self.loaded = False

    # --- installation --------------------------------------------------
    @property
    def model_dir(self) -> Path:
        return self.settings.models_dir / self.spec.id

    def weight_files(self) -> list[Path]:
        install = self.spec.install or {}
        if install.get("type") == "hf_snapshot":
            names = install.get("files") or []
            return [self.model_dir / name for name in names]
        if install.get("type") == "http_file":
            return [self.model_dir / install["target"]]
        return []

    def weight_files_present(self) -> bool:
        files = self.weight_files()
        if not files:
            return self.model_dir.is_dir() and any(
                path.name != self.verify_stamp_path.name for path in self.model_dir.iterdir()
            )
        return all(path.is_file() and path.stat().st_size > 0 for path in files)

    def missing_dependencies(self) -> list[str]:
        return [dep for dep in self.spec.dependencies if importlib.util.find_spec(IMPORT_NAMES.get(dep, dep)) is None]

    def status(self) -> AdapterStatus:
        if self.missing_dependencies():
            return AdapterStatus.DEPENDENCIES_MISSING
        if not self.weight_files_present():
            return AdapterStatus.NOT_INSTALLED
        if not self.install_verified():
            return AdapterStatus.PARTIAL
        if self.verification_record() is None:
            return AdapterStatus.INSTALLED_NOT_VERIFIED
        return AdapterStatus.INSTALLED

    @property
    def verify_stamp_path(self) -> Path:
        return self.model_dir / ".verify.json"

    @property
    def install_marker_path(self) -> Path:
        return self.model_dir / ".install_complete.json"

    def weight_fingerprint(self) -> dict[str, list[int]]:
        # size alone would re-match a re-download that happens to end up the same length
        return {
            path.name: [path.stat().st_size, path.stat().st_mtime_ns]
            for path in self.weight_files()
            if path.is_file()
        }

    def verification_record(self) -> dict | None:
        """Last successful verify run, as long as the weights haven't changed since."""
        stamp = self.verify_stamp_path
        if not stamp.is_file():
            return None
        try:
            record = json.loads(stamp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if record.get("weights") != self.weight_fingerprint():
            return None
        return record

    def mark_verified(self, report: dict) -> None:
        record = {
            "verified_at": report.get("verified_at"),
            "weights": self.weight_fingerprint(),
            "summary": {
                key: report[key]
                for key in ("vertex_count", "face_count", "seconds", "centre_alpha")
                if key in report
            },
        }
        self.verify_stamp_path.write_text(json.dumps(record, indent=2), encoding="utf-8")

    def install_verified(self) -> bool:
        install = self.spec.install or {}
        expected = install.get("expect_bytes")
        if not expected:
            # Snapshot installs carry no per-file manifest, so a directory with
            # half the shards in it looks "present". The marker is only written
            # after the whole snapshot lands.
            if install.get("type") == "hf_snapshot" and not install.get("files"):
                return self.install_marker_path.is_file()
            return True
        # hf_snapshot maps file name -> bytes, http_file stores a single int
        if isinstance(expected, dict):
            pairs = list(expected.items())
        elif install.get("target"):
            pairs = [(install["target"], expected)]
        else:
            return True
        return all(
            (self.model_dir / name).is_file()
            and (self.model_dir / name).stat().st_size == int(size)
            for name, size in pairs
        )

    def install(self, ctx) -> dict:
        from .install import run_install

        return run_install(self, ctx)

    def describe(self) -> dict:
        status = self.status()
        record = self.verification_record()
        return {
            **{
                "id": self.spec.id,
                "name": self.spec.name,
                "vendor": self.spec.vendor,
                "tasks": self.spec.tasks,
                "summary": self.spec.summary,
                "repo": self.spec.repo,
                "weights_source": self.spec.weights_source,
                "code_license": self.spec.code_license,
                "weights_license": self.spec.weights_license,
                "commercial_use": self.spec.commercial_use,
                "dependencies": self.spec.dependencies,
                "python_requirement": self.spec.python_requirement,
                "vram_mb": self.spec.vram_mb,
                "ram_gb": self.spec.ram_gb,
                "storage_mb": self.spec.storage_mb,
                "inputs": self.spec.inputs,
                "outputs": self.spec.outputs,
                "limitations": self.spec.limitations,
                "model_dir": str(self.model_dir),
            },
            "status": status.value,
            "status_detail": self.status_detail(status),
            "verified": record is not None,
            "verified_at": record.get("verified_at") if record else None,
            "missing_dependencies": self.missing_dependencies(),
            "weights_present": self.weight_files_present(),
            "loaded": self.loaded,
        }

    def status_detail(self, status: AdapterStatus) -> str:
        if status is AdapterStatus.DEPENDENCIES_MISSING:
            return "missing python packages: " + ", ".join(self.missing_dependencies())
        if status is AdapterStatus.NOT_INSTALLED:
            return f"weights not downloaded into {self.model_dir}"
        if status is AdapterStatus.PARTIAL:
            return "installation incomplete or weight sizes do not match the manifest"
        if status is AdapterStatus.INSTALLED_NOT_VERIFIED:
            return "weights present; run 'verify' to load it once and confirm real inference"
        return "ready"

    # --- lifecycle -----------------------------------------------------
    @abstractmethod
    def load(self, ctx) -> None: ...

    @abstractmethod
    def infer(self, request: dict, ctx) -> Artifact: ...

    def unload(self) -> None:
        self.loaded = False

    @abstractmethod
    def verify(self, ctx) -> dict:
        """Generate from a bundled synthetic input and report real numbers."""
