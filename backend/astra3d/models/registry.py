from __future__ import annotations

import json
import logging
from pathlib import Path

from ..config import Settings
from ..hardware.monitor import vram_free_mb
from ..inference.runtime import InferenceRuntime
from .base import AdapterStatus, BaseAdapter, ModelSpec
from .textimage import DiffusersTextImageAdapter
from .triposr import TripoSRAdapter
from .u2net import U2NetAdapter

log = logging.getLogger(__name__)

ADAPTER_CLASSES = {
    "triposr": TripoSRAdapter,
    "u2net": U2NetAdapter,
    "sd15-dreamshaper": DiffusersTextImageAdapter,
}


class ModelRegistry:
    def __init__(self, settings: Settings, runtime: InferenceRuntime):
        self.settings = settings
        self.runtime = runtime
        self._specs: dict[str, ModelSpec] = {}
        self._instances: dict[str, BaseAdapter] = {}
        self.reload()

    def reload(self) -> None:
        registry_path: Path = self.settings.registry_file
        if not registry_path.is_file():
            raise FileNotFoundError(f"model registry missing: {registry_path}")
        raw = json.loads(registry_path.read_text(encoding="utf-8"))
        for entry in raw.get("models", []):
            self._specs[entry["id"]] = ModelSpec.from_dict(entry)
        log.info("registry loaded with %d model entries", len(self._specs))

    def adapter(self, model_id: str) -> BaseAdapter:
        if model_id not in self._specs:
            raise KeyError(f"unknown model: {model_id}")
        if model_id not in self._instances:
            cls = ADAPTER_CLASSES.get(model_id)
            if cls is None:
                raise KeyError(f"no adapter implementation registered for {model_id}")
            self._instances[model_id] = cls(self._specs[model_id], self.settings, self.runtime)
        return self._instances[model_id]

    def all(self) -> list[BaseAdapter]:
        out = []
        for model_id in self._specs:
            try:
                out.append(self.adapter(model_id))
            except KeyError as exc:
                log.warning("skipping %s: %s", model_id, exc)
        return out

    def describe_all(self) -> list[dict]:
        free = vram_free_mb()
        rows = []
        for adapter in self.all():
            row = adapter.describe()
            row["fits_freely"] = free is not None and adapter.spec.vram_mb <= free
            rows.append(row)
        return rows

    def usable_for(self, task: str) -> list[BaseAdapter]:
        out = []
        for adapter in self.all():
            if task not in adapter.spec.tasks:
                continue
            if adapter.status() in (AdapterStatus.INSTALLED, AdapterStatus.INSTALLED_NOT_VERIFIED):
                out.append(adapter)
        return out

    def select(self, task: str, preferred: str | None = None) -> BaseAdapter:
        candidates = self.usable_for(task)
        if preferred:
            for adapter in candidates:
                if adapter.spec.id == preferred:
                    return adapter
            raise RuntimeError(
                f"model '{preferred}' is not usable for {task}. Available: "
                + (", ".join(a.spec.id for a in candidates) or "none installed")
            )
        if not candidates:
            raise RuntimeError(
                f"no installed model can do '{task}'. Open the Model Manager and install one "
                "(triposr for image-to-3D)."
            )
        # smallest VRAM footprint first: on a 6 GB card that is the safe default
        candidates.sort(key=lambda a: a.spec.vram_mb)
        return candidates[0]
