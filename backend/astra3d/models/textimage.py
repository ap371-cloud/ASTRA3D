"""Local text-to-image (diffusers) adapter.

Used only as the prompt -> image front end of the text-to-3D chain. It never
touches the network at runtime: weights are downloaded by the Model Manager into
``<home>/weights/<id>`` and loaded from disk.
"""

from __future__ import annotations

import time
from pathlib import Path

from ..jobs.types import JobContext
from .base import Artifact, BaseAdapter, ModelSpec


class DiffusersTextImageAdapter(BaseAdapter):
    task = "text_to_image"

    def __init__(self, spec: ModelSpec, settings, runtime):
        super().__init__(spec, settings)
        self.runtime = runtime
        self._pipe = None
        self._device = "cpu"

    def load(self, ctx) -> None:
        if self.loaded:
            return
        device = self.runtime.prepare(self, self.spec.vram_mb, ctx)

        import torch  # noqa: PLC0415
        from diffusers import StableDiffusionPipeline  # noqa: PLC0415

        dtype = torch.float16 if device.startswith("cuda") else torch.float32
        started = time.time()
        common = dict(
            torch_dtype=dtype,
            safety_checker=None,
            requires_safety_checker=False,
            local_files_only=True,
        )
        try:
            # the registry installs the fp16 shards only, so ask for them first
            pipe = StableDiffusionPipeline.from_pretrained(
                str(self.model_dir), variant="fp16", **common
            )
        except (OSError, ValueError):
            # a snapshot with un-suffixed weights (the full fp32 files) still works
            pipe = StableDiffusionPipeline.from_pretrained(str(self.model_dir), **common)
        pipe.set_progress_bar_config(disable=True)
        pipe.to(device)
        if device.startswith("cuda"):
            pipe.enable_attention_slicing()
            pipe.enable_vae_slicing()

        self._pipe = pipe
        self._device = device
        self.loaded = True
        self.load_seconds = round(time.time() - started, 2)
        self.runtime.mark_loaded(self)
        ctx.log(f"{self.spec.name} loaded on {device} in {self.load_seconds}s")

    def unload(self) -> None:
        self._pipe = None
        self.loaded = False

    def generate(
        self,
        prompt: str,
        out_path: Path,
        negative_prompt: str = "text, watermark, multiple objects, cropped, blurry",
        steps: int = 28,
        guidance: float = 7.0,
        seed: int = 0,
        size: int = 512,
        ctx: JobContext | None = None,
    ) -> tuple[Path, dict]:
        if self._pipe is None:
            raise RuntimeError("adapter not loaded")

        import torch  # noqa: PLC0415

        generator = torch.Generator(device=self._device).manual_seed(int(seed))
        started = time.time()
        with torch.inference_mode():
            image = self._pipe(
                prompt=prompt,
                negative_prompt=negative_prompt or None,
                num_inference_steps=int(steps),
                guidance_scale=float(guidance),
                width=size,
                height=size,
                generator=generator,
            ).images[0]

        out_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(out_path)
        meta = {
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "steps": steps,
            "guidance": guidance,
            "seed": seed,
            "size": size,
            "seconds": round(time.time() - started, 2),
            "model": self.spec.id,
        }
        return out_path, meta

    def infer(self, request: dict, ctx) -> Artifact:
        self.load(ctx)
        out_dir = self.settings.generated_dir / ctx.id
        out_path = out_dir / "prompt.png"
        path, meta = self.generate(
            request["prompt"],
            out_path,
            negative_prompt=request.get("negative_prompt", ""),
            steps=int(request.get("steps", 28)),
            guidance=float(request.get("guidance", 7.0)),
            seed=int(request.get("seed", 0)),
            size=int(request.get("size", 512)),
            ctx=ctx,
        )
        return Artifact(
            mesh_path="",
            model_id=self.spec.id,
            preview_image=str(path),
            metadata=meta,
        )

    def verify(self, ctx) -> dict:
        self.load(ctx)
        out_dir = self.settings.generated_dir / f"verify_{self.spec.id}"
        path, meta = self.generate(
            "a simple ceramic vase on a plain background, studio photo",
            out_dir / "probe.png",
            steps=8,
            size=512,
            ctx=ctx,
        )
        return {"image": str(path), **meta, "note": "8-step probe, not a quality test"}
