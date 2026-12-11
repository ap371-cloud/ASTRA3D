from __future__ import annotations

import time
from pathlib import Path

from .. import geometry
from ..jobs.types import JobContext, JobState
from ..models.base import AdapterStatus
from ..validation.report import Report


def _validate_artifact(artifact, report: Report) -> None:
    path = Path(artifact.mesh_path)
    report.add("artifact_exists", path.is_file(), str(path))
    if not path.is_file():
        return
    size_kb = round(path.stat().st_size / 1024, 1)
    report.add("artifact_non_trivial_size", path.stat().st_size > 20_000, f"{size_kb} kB")
    geometry.validate(path, report)
    report.add(
        "face_budget",
        artifact.face_count <= 400_000,
        f"{artifact.face_count} faces — heavy for interactive editing, decimate to taste",
        severity="warning",
        value=artifact.face_count,
    )


def image_to_3d(ctx: JobContext) -> dict:
    from ..runtime import app_state  # local import avoids a circular import at module load

    params = ctx.params
    image_path = Path(params["image_path"])
    if not image_path.is_file():
        raise FileNotFoundError(f"input image not found: {image_path}")

    ctx.stage(JobState.VALIDATING, "checking input image", 2)
    from PIL import Image

    with Image.open(image_path) as probe:
        width, height = probe.size
        probe.verify()
    if min(width, height) < 128:
        raise ValueError(f"image too small ({width}x{height}); need at least 128 px on the short side")

    registry = app_state.registry
    adapter = registry.select("image_to_3d", params.get("model_id"))
    ctx.stage(JobState.LOADING_MODEL, f"loading {adapter.spec.name}", 5)

    started = time.time()
    artifact = adapter.infer(
        {
            "image_path": str(image_path),
            "resolution": params.get("resolution"),
        },
        ctx,
    )
    infer_seconds = round(time.time() - started, 2)

    ctx.stage(JobState.PROCESSING, "normalising scale and validating geometry", 88)
    target_dim = float(params.get("target_max_dim", 1.6))
    normalized = geometry.normalize_scale(
        artifact.mesh_path,
        str(Path(artifact.mesh_path).with_name("mesh_normalized.glb")),
        target_max_dim=target_dim,
    )
    artifact.mesh_path = normalized["output"]

    report = Report(subject=f"{adapter.spec.id} output")
    _validate_artifact(artifact, report)

    ctx.stage(JobState.VALIDATING_OUTPUT, "validating output", 96)
    if not report.ok:
        raise RuntimeError("generated mesh failed validation: " + report.summary())

    return {
        "artifact": artifact.to_dict(),
        "validation": report.to_dict(),
        "input": {"image": str(image_path), "size": [width, height]},
        "timings": {"inference_s": infer_seconds, "total_s": ctx.job.duration_s},
        "files": {
            "mesh": artifact.mesh_path,
            "preview": artifact.preview_image,
            "input_prepared": artifact.metadata.get("prepared_image"),
        },
    }


def text_to_3d(ctx: JobContext) -> dict:
    from ..runtime import app_state

    params = ctx.params
    prompt = (params.get("prompt") or "").strip()
    if len(prompt) < 4:
        raise ValueError("prompt is too short")

    ctx.stage(JobState.LOADING_MODEL, "loading text-to-image model", 3)
    text_adapter = app_state.registry.select("text_to_image", params.get("image_model_id"))

    work_dir = app_state.settings.generated_dir / ctx.id
    work_dir.mkdir(parents=True, exist_ok=True)

    ctx.stage(JobState.GENERATING, "generating reference image", 10)
    image_path, image_meta = text_adapter.generate(
        prompt,
        work_dir / "prompt.png",
        negative_prompt=params.get("negative_prompt", ""),
        steps=int(params.get("steps", 28)),
        seed=int(params.get("seed", 0)),
        size=int(params.get("size", 512)),
        ctx=ctx,
    )

    ctx.progress(45, "image ready, handing over to reconstruction")
    ctx.params["image_path"] = str(image_path)
    result = image_to_3d(ctx)
    result["text_to_image"] = image_meta
    result["chain"] = (
        "prompt -> local diffusion image -> image-to-3D. This is not a native "
        "text-to-3D model; the mesh inherits the limits of the intermediate image."
    )
    return result


def install_model(ctx: JobContext) -> dict:
    from ..runtime import app_state

    model_id = ctx.params["model_id"]
    adapter = app_state.registry.adapter(model_id)
    ctx.stage(JobState.GENERATING, f"installing {adapter.spec.name}", 1)
    result = adapter.install(ctx)
    result["model_id"] = model_id
    result["status"] = adapter.status().value
    return result


def verify_model(ctx: JobContext) -> dict:
    from ..runtime import app_state

    model_id = ctx.params["model_id"]
    adapter = app_state.registry.adapter(model_id)
    if adapter.status() in (AdapterStatus.NOT_INSTALLED, AdapterStatus.PARTIAL):
        raise RuntimeError(f"{model_id} is not installed: {adapter.status_detail(adapter.status())}")

    ctx.stage(JobState.LOADING_MODEL, f"verifying {adapter.spec.name}", 5)
    report = adapter.verify(ctx)
    report["model_id"] = model_id
    report["verified_at"] = time.time()
    adapter.mark_verified(report)
    report["status"] = adapter.status().value
    ctx.progress(100, "verification passed")
    return report


def repair_mesh(ctx: JobContext) -> dict:
    src = Path(ctx.params["mesh_path"])
    if not src.is_file():
        raise FileNotFoundError(str(src))
    dst = Path(ctx.params.get("output") or src.with_name(f"{src.stem}_repaired{src.suffix}"))
    ctx.stage(JobState.PROCESSING, "repairing mesh", 20)
    stats = geometry.repair(src, dst)
    stats["validation"] = geometry.validate(dst).to_dict()
    return stats


def inspect_mesh(ctx: JobContext) -> dict:
    path = Path(ctx.params["mesh_path"])
    if not path.is_file():
        raise FileNotFoundError(str(path))
    return {
        "stats": geometry.inspect(path),
        "components": geometry.components(path)[:24],
        "validation": geometry.validate(path).to_dict(),
    }


def unload_models(ctx: JobContext) -> dict:
    from ..runtime import app_state

    app_state.runtime.unload_all()
    return {"loaded_models": [], "status": "all models unloaded"}
