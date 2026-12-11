"""U^2-Net background matting weights.

rembg can pull ``u2net.onnx`` on first use, but that download is invisible to the
model manager and breaks the "explicit, offline-safe install" rule. Owning the
file here means the install step is size-checked and works with ASTRA3D_OFFLINE=1.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
from PIL import Image

from .base import Artifact, BaseAdapter


class U2NetAdapter(BaseAdapter):
    """Segmentation stage, not a job kind: it runs inside image_to_3D."""

    @property
    def model_dir(self) -> Path:
        return self.settings.models_dir / "u2net"

    def _point_rembg_at_model(self) -> Path:
        os.environ["U2NET_HOME"] = str(self.model_dir)
        return self.model_dir / "u2net.onnx"

    def load(self, ctx) -> None:
        if self.loaded:
            return
        weights = self._point_rembg_at_model()
        if not weights.is_file():
            raise RuntimeError(
                f"{weights} is missing. Install the 'u2net' model from the Model Manager "
                "(one-time 176 MB download) before running image-to-3D."
            )
        import onnxruntime  # noqa: F401,PLC0415 - fail here, not in the middle of a job

        self.loaded = True

    def infer(self, request: dict, ctx) -> Artifact:
        raise RuntimeError(
            "u2net is a segmentation stage inside image_to_3D, not a standalone job"
        )

    def verify(self, ctx) -> dict:
        self.load(ctx)
        ctx.progress(25, "verify: running u2net on a synthetic image")
        import rembg  # noqa: PLC0415

        probe_path = self.settings.generated_dir / f"verify_u2net_{int(time.time())}.png"
        probe_path.parent.mkdir(parents=True, exist_ok=True)
        _write_probe(probe_path)

        started = time.time()
        session = rembg.new_session("u2net")
        with Image.open(probe_path) as probe:
            cut = rembg.remove(probe.convert("RGB"), session=session)
        seconds = round(time.time() - started, 2)

        alpha = np.array(cut.convert("RGBA"))[..., 3]
        height, width = alpha.shape
        centre = int(alpha[height // 2, width // 2])
        corners = [int(alpha[2, 2]), int(alpha[2, width - 3]),
                   int(alpha[height - 3, 2]), int(alpha[height - 3, width - 3])]
        if centre < 128:
            raise RuntimeError(
                f"matting did not keep the subject: centre alpha is {centre}/255 "
                f"({probe_path})"
            )
        if max(corners) > 128:
            raise RuntimeError(f"matting did not remove the background: corner alphas {corners}")

        return {
            "heavy_flag": False,
            "seconds": seconds,
            "image": str(probe_path),
            "centre_alpha": centre,
            "corner_alpha": corners,
            "cutout": {
                "size": [width, height],
                "transparent_fraction": round(float((alpha < 16).mean()), 4),
            },
            "note": (
                "synthetic disc on a flat background: confirms the ONNX session loads and "
                "the mask separates subject from background. Not a quality benchmark."
            ),
        }


def _write_probe(path: Path) -> None:
    """A shaded disc on a light background — trivial for any matting model."""
    size = 320
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    centre = (size - 1) / 2
    radius = size * 0.28
    distance = np.sqrt((xx - centre) ** 2 + (yy - centre) ** 2)
    inside = distance < radius
    shade = np.clip(1.0 - distance / radius, 0.0, 1.0) ** 0.7
    image = np.full((size, size, 3), 232.0, dtype=np.float32)
    for channel, tint in enumerate((0.30, 0.55, 0.85)):
        image[..., channel] = np.where(inside, 90.0 + 140.0 * shade * tint, image[..., channel])
    Image.fromarray(image.astype(np.uint8)).save(path)
