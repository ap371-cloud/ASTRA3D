"""Single-owner access to the GPU.

6 GB of VRAM cannot hold two generative models, so every adapter load goes
through this runtime: it frees whatever else is resident, checks the budget, and
cleanup is explicit instead of hoping the GC notices.
"""

from __future__ import annotations

import gc
import logging
from typing import TYPE_CHECKING

from ..config import Settings
from ..hardware.monitor import vram_free_mb

if TYPE_CHECKING:  # pragma: no cover
    from ..models.base import BaseAdapter

log = logging.getLogger(__name__)


class VramBudgetExceeded(RuntimeError):
    pass


class InferenceRuntime:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._torch = None
        self._loaded: dict[str, "BaseAdapter"] = {}

    # ------------------------------------------------------------------
    def torch(self):
        if self._torch is None:
            import torch  # noqa: PLC0415 - deliberately lazy

            self._torch = torch
        return self._torch

    def device(self) -> str:
        if self.settings.gpu_device.startswith("cuda"):
            try:
                if self.torch().cuda.is_available():
                    return self.settings.gpu_device
            except Exception as exc:  # noqa: BLE001
                log.warning("CUDA probe failed (%s), falling back to CPU", exc)
        return "cpu"

    def cuda_ready(self) -> bool:
        try:
            return self.torch().cuda.is_available()
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------------
    def prepare(self, adapter: "BaseAdapter", required_mb: int, ctx) -> str:
        device = self.device()
        if device.startswith("cuda"):
            free = vram_free_mb()
            if free is not None and free < required_mb:
                ctx.log(
                    f"{free} MB VRAM free, {adapter.spec.id} wants ~{required_mb} MB; "
                    "unloading other models first"
                )
            self.unload_except(adapter.spec.id)
            free = vram_free_mb()
            if free is not None and free < required_mb * 0.7:
                raise VramBudgetExceeded(
                    f"only {free} MB VRAM free, {adapter.spec.id} needs roughly {required_mb} MB. "
                    "Close GPU-heavy apps (browser hardware acceleration, games, Blender viewport "
                    "with heavy scenes) or lower the resolution set in Settings."
                )
        else:
            ctx.log("running on CPU — expect minutes, not seconds")
        return device

    def mark_loaded(self, adapter: "BaseAdapter") -> None:
        self._loaded[adapter.spec.id] = adapter
        keep = max(1, self.settings.keep_models_loaded)
        while len(self._loaded) > keep:
            oldest = next(iter(self._loaded))
            if oldest == adapter.spec.id:
                break
            self.unload(oldest)

    def unload(self, adapter_id: str) -> None:
        adapter = self._loaded.pop(adapter_id, None)
        if adapter is None:
            return
        try:
            adapter.unload()
        except Exception as exc:  # noqa: BLE001
            log.warning("unload of %s raised: %s", adapter_id, exc)
        self.cleanup()
        log.info("unloaded model %s", adapter_id)

    def unload_except(self, adapter_id: str) -> None:
        for other in list(self._loaded):
            if other != adapter_id:
                self.unload(other)

    def unload_all(self) -> None:
        for adapter_id in list(self._loaded):
            self.unload(adapter_id)

    def cleanup(self) -> None:
        gc.collect()
        torch = self._torch
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()

    def snapshot(self) -> dict:
        free = vram_free_mb()
        return {
            "device": self.device(),
            "vram_free_mb": free,
            "budget_mb": self.settings.vram_budget_mb,
            "loaded_models": sorted(self._loaded),
        }
