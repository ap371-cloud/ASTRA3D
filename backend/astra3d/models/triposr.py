"""TripoSR adapter — real single-image reconstruction, no mock path.

Source: https://github.com/VAST-AI-Research/TripoSR (MIT)
Weights: https://huggingface.co/stabilityai/TripoSR (MIT, 1.67 GB model.ckpt)

The upstream repo is vendored at install time instead of pip-installed because it
ships no wheel; its only compiled dependency (torchmcubes) is replaced by the
PyMCubes shim in ``_shims``.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

from ..jobs.types import JobCancelled
from .base import Artifact, BaseAdapter, ModelSpec
from .install import fetch_git_zip

VENDOR_BRANCH = "main"
VENDOR_REPO = "https://github.com/VAST-AI-Research/TripoSR"


class TripoSRAdapter(BaseAdapter):
    def __init__(self, spec: ModelSpec, settings, runtime):
        super().__init__(spec, settings)
        self.runtime = runtime
        self._model = None
        self._device = "cpu"
        self._rembg_session = None

    # ------------------------------------------------------------------
    @property
    def vendor_dir(self) -> Path:
        return self.settings.vendor_dir / "TripoSR"

    def vendor_present(self) -> bool:
        return (self.vendor_dir / "tsr" / "system.py").is_file()

    def ensure_vendor(self, ctx) -> None:
        if self.vendor_present():
            return
        if self.settings.offline:
            raise RuntimeError(
                f"TripoSR source missing at {self.vendor_dir} and offline mode is on. "
                "Run setup.ps1 once with network access."
            )
        fetch_git_zip(VENDOR_REPO, VENDOR_BRANCH, self.vendor_dir, ctx, "TripoSR-main")

    def _wire_import_path(self) -> None:
        shims = Path(__file__).parent / "_shims"
        if importlib.util.find_spec("torchmcubes") is None:
            sys.path.insert(0, str(shims))
        if str(self.vendor_dir) not in sys.path:
            sys.path.insert(0, str(self.vendor_dir))

    # ------------------------------------------------------------------
    def load(self, ctx) -> None:
        if self.loaded:
            return
        self.ensure_vendor(ctx)
        self._wire_import_path()

        device = self.runtime.prepare(self, self.spec.vram_mb, ctx)
        ctx.stage(ctx.job.state, "loading TripoSR weights", 5)

        import torch  # noqa: PLC0415
        from tsr.system import TSR  # noqa: PLC0415

        started = time.time()
        model = TSR.from_pretrained(
            str(self.model_dir), config_name="config.yaml", weight_name="model.ckpt"
        )
        model.renderer.set_chunk_size(self.settings.triposr_chunk_size)
        model.to(device)
        model.eval()

        self._model = model
        self._device = device
        self.loaded = True
        self.load_seconds = round(time.time() - started, 2)
        self.runtime.mark_loaded(self)
        ctx.log(f"TripoSR loaded on {device} in {self.load_seconds}s")

    def unload(self) -> None:
        self._model = None
        import torch  # noqa: PLC0415

        torch.cuda.empty_cache() if torch.cuda.is_available() else None
        self.loaded = False

    # ------------------------------------------------------------------
    def _rembg(self):
        if self._rembg_session is not None:
            return self._rembg_session
        model_path = self.settings.models_dir / "u2net" / "u2net.onnx"
        os.environ.setdefault("U2NET_HOME", str(self.settings.models_dir / "u2net"))
        try:
            import rembg  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                "rembg is not installed in the backend venv: pip install rembg onnxruntime"
            ) from exc
        if not model_path.is_file() and self.settings.offline:
            raise RuntimeError(
                f"background-removal weights missing ({model_path}) and offline mode is on. "
                "Install the 'u2net' model from the Model Manager once, with network access."
            )
        self._rembg_session = rembg.new_session("u2net")
        return self._rembg_session

    def prepare_image(self, source: Path, work_dir: Path) -> tuple[Image.Image, dict]:
        """Foreground isolation + square framing, the preprocessing TripoSR expects."""
        notes: dict = {}
        image = Image.open(source)
        notes["source_mode"] = image.mode

        has_alpha = image.mode in ("RGBA", "LA") and image.getchannel("A").getextrema()[0] < 255
        if has_alpha:
            rgba = image.convert("RGBA")
            notes["segmentation"] = "input alpha channel"
        else:
            rembg = self._rembg()
            import rembg as rembg_mod  # noqa: PLC0415

            rgba = rembg_mod.remove(image.convert("RGB"), session=rembg)
            notes["segmentation"] = "u2net (rembg)"

        arr = np.array(rgba.convert("RGBA"))
        alpha = arr[..., 3]
        if alpha.max() == 0:
            raise RuntimeError("segmentation produced an empty mask — no foreground found")

        rows = np.where(alpha.max(axis=1) > 8)[0]
        cols = np.where(alpha.max(axis=0) > 8)[0]
        y0, y1 = int(rows.min()), int(rows.max()) + 1
        x0, x1 = int(cols.min()), int(cols.max()) + 1
        cropped = arr[y0:y1, x0:x1]

        side = max(cropped.shape[0], cropped.shape[1])
        pad_y = side - cropped.shape[0]
        pad_x = side - cropped.shape[1]
        squared = np.pad(
            cropped,
            ((pad_y // 2, pad_y - pad_y // 2), (pad_x // 2, pad_x - pad_x // 2), (0, 0)),
            mode="constant",
            constant_values=0,
        )

        ratio = self.settings.triposr_fg_ratio
        framed_side = int(round(side / ratio))
        extra = framed_side - side
        framed = np.pad(
            squared,
            ((extra // 2, extra - extra // 2), (extra // 2, extra - extra // 2), (0, 0)),
            mode="constant",
            constant_values=0,
        )

        rgb = framed[..., :3].astype(np.float32) / 255.0
        a = framed[..., 3:4].astype(np.float32) / 255.0
        composed = rgb * a + (1.0 - a) * 0.5
        prepared = Image.fromarray((composed * 255.0).astype(np.uint8))

        prepared_path = work_dir / "input_prepared.png"
        prepared.save(prepared_path)
        notes["prepared_image"] = str(prepared_path)
        notes["foreground_px"] = [int(x1 - x0), int(y1 - y0)]
        return prepared, notes

    # ------------------------------------------------------------------
    def _extract(self, image: Image.Image, resolution: int, ctx):
        import torch  # noqa: PLC0415

        ctx.progress(35, "running triplane encoder")
        started = time.time()
        with torch.no_grad():
            scene_codes = self._model([image], device=self._device)

        ctx.check_cancelled()
        ctx.progress(60, f"extracting surface at {resolution}^3")
        with torch.no_grad():
            meshes = self._model.extract_mesh(
                scene_codes, True, resolution=resolution, threshold=25.0
            )
        ctx.check_cancelled()
        return meshes[0], scene_codes, round(time.time() - started, 2)

    def _preview(self, scene_codes, work_dir: Path) -> Path | None:
        try:
            import torch  # noqa: PLC0415

            with torch.no_grad():
                frames = self._model.render(scene_codes, n_views=1, return_type="pil")
            path = work_dir / "preview.png"
            frames[0][0].save(path)
            return path
        except Exception:  # noqa: BLE001 - a preview is nice-to-have, never fatal
            return None

    def run(
        self,
        image_path: Path,
        work_dir: Path,
        ctx,
        resolution: int | None = None,
        preview: bool = True,
    ) -> Artifact:
        resolution = resolution or self.settings.triposr_marching_resolution
        work_dir.mkdir(parents=True, exist_ok=True)

        ctx.stage(ctx.job.state, "preparing image", 20)
        image, notes = self.prepare_image(image_path, work_dir)

        mesh, scene_codes, inference_seconds = self._extract(image, resolution, ctx)

        if mesh.vertices.shape[0] == 0 or mesh.faces.shape[0] == 0:
            raise RuntimeError(
                "surface extraction produced an empty mesh — the image may have no "
                "distinguishable object silhouette"
            )

        ctx.progress(75, "exporting mesh")
        glb_path = work_dir / "mesh.glb"
        mesh.export(glb_path)

        preview_path = self._preview(scene_codes, work_dir) if preview else None

        bounds = mesh.bounds.tolist() if mesh.bounds is not None else []
        artifact = Artifact(
            mesh_path=str(glb_path),
            model_id=self.spec.id,
            vertex_count=int(mesh.vertices.shape[0]),
            face_count=int(mesh.faces.shape[0]),
            bbox=[round(v, 4) for row in bounds for v in row],
            uv_mapping=bool(getattr(mesh.visual, "uv", None) is not None),
            textures=[],
            preview_image=str(preview_path) if preview_path else None,
            metadata={
                "inference_seconds": inference_seconds,
                "marching_resolution": resolution,
                "vertex_colors": True,
                "watertight": bool(mesh.is_watertight),
                "euler_number": int(mesh.euler_number),
                **notes,
            },
        )
        ctx.progress(85, "mesh exported")
        return artifact

    # ------------------------------------------------------------------
    def infer(self, request: dict, ctx) -> Artifact:
        image_path = Path(request["image_path"])
        if not image_path.is_file():
            raise FileNotFoundError(f"input image not found: {image_path}")
        if image_path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("input image larger than 32 MB — resize it first")

        self.load(ctx)
        job_dir = self.settings.generated_dir / ctx.id
        return self.run(
            image_path,
            job_dir,
            ctx,
            resolution=request.get("resolution"),
        )

    def verify(self, ctx) -> dict:
        """Real inference on a synthetic sphere. Proves the whole chain runs."""
        self.load(ctx)
        work_dir = self.settings.generated_dir / f"verify_{self.spec.id}_{int(time.time())}"
        work_dir.mkdir(parents=True, exist_ok=True)

        probe = work_dir / "probe.png"
        _write_probe_sphere(probe)
        ctx.progress(30, "verify: running real inference on a synthetic sphere")
        artifact = self.run(probe, work_dir, ctx, resolution=128, preview=False)
        payload = artifact.to_dict()
        payload["heavy_flag"] = True
        payload["note"] = (
            "synthetic sphere probe: confirms weights load, CUDA kernels run and the "
            "exporter writes a non-empty GLB. It is not a quality benchmark."
        )
        return payload


def _write_probe_sphere(path: Path) -> None:
    size = 512
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = (size - 1) / 2
    radius = size * 0.3
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    inside = dist < radius
    shade = np.clip(1.0 - dist / radius, 0, 1) ** 0.6
    img = np.full((size, size, 3), 235, dtype=np.float32)
    for channel, tint in enumerate((0.35, 0.62, 0.95)):
        img[..., channel] = np.where(inside, 120 + 110 * shade * tint, img[..., channel])
    Image.fromarray(img.astype(np.uint8)).save(path)
