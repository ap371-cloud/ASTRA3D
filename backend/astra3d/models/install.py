"""Weight/dependency acquisition.

Download rules:
  * only the hosts listed in the registry are contacted,
  * every byte is written to a ``.part`` file first and renamed on success,
  * Content-Length is compared against the registry manifest when known.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from ..jobs.types import JobCancelled

CHUNK = 1 << 20
USER_AGENT = "ASTRA3D/0.1 (+local)"


def _download(
    url: str, target: Path, ctx, label: str, expect_bytes: int | None = None, attempts: int = 8
) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")

    if expect_bytes and part.is_file() and part.stat().st_size == int(expect_bytes):
        part.replace(target)
        ctx.log(f"{label}: already complete ({expect_bytes} bytes), reused the .part file")
        return target

    # Hugging Face and GitHub both drop long-lived connections; a short file is
    # not a finished file. Each pass resumes from whatever the .part holds.
    for attempt in range(1, attempts + 1):
        resume_at = part.stat().st_size if part.is_file() else 0
        headers = {"User-Agent": USER_AGENT}
        if resume_at:
            headers["Range"] = f"bytes={resume_at}-"
        request = urllib.request.Request(url, headers=headers)

        try:
            response = urllib.request.urlopen(request, timeout=120)
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and resume_at:
                break  # range past the end: the local bytes are all there is
            if exc.code in (401, 403):
                raise RuntimeError(
                    f"{label}: download refused ({exc.code}). This weight file may require "
                    "accepting a licence on the host site; download it manually and place it in "
                    f"{target.parent}"
                ) from exc
            raise

        remaining = int(response.headers.get("Content-Length") or 0)
        total = remaining + (resume_at if response.status == 206 else 0)
        mode = "ab" if resume_at and response.status == 206 else "wb"
        if mode == "wb":
            resume_at = 0

        written = 0
        with part.open(mode) as fh:
            while True:
                ctx.check_cancelled()
                block = response.read(CHUNK)
                if not block:
                    break
                fh.write(block)
                written += len(block)
                if total:
                    pct = int((resume_at + written) * 100 / total)
                    ctx.progress(min(99, pct), f"{label}: {pct}% of {total / 2**20:.0f} MB")

        got = part.stat().st_size
        if total and got < total:
            ctx.log(f"{label}: connection closed at {got}/{total} bytes, resuming (try {attempt})")
            continue
        break

    size = part.stat().st_size if part.is_file() else 0
    if expect_bytes and size != int(expect_bytes):
        raise RuntimeError(
            f"{label}: size mismatch, got {size} bytes, registry expects {expect_bytes}. "
            f"The .part file was kept; resubmit the install to resume it."
        )
    if not size:
        raise RuntimeError(f"{label}: server sent no data")
    part.replace(target)
    return target


def _hf_url(repo_id: str, filename: str) -> str:
    return f"https://huggingface.co/{repo_id}/resolve/main/{filename}"


def download_hf_files(repo_id: str, names: list[str], target_dir: Path, ctx, expect: dict) -> list[Path]:
    out = []
    for name in names:
        destination = target_dir / name
        if destination.is_file() and destination.stat().st_size > 0:
            ctx.log(f"{name} already present")
            out.append(destination)
            continue
        ctx.progress(5, f"downloading {name}")
        out.append(
            _download(_hf_url(repo_id, name), destination, ctx, name, expect.get(name))
        )
    return out


def _hf_snapshot(repo_id: str, target_dir: Path, ctx, allow_patterns: list[str] | None) -> Path:
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise RuntimeError(
            "huggingface_hub is required for this model: pip install huggingface_hub"
        ) from exc

    target_dir.mkdir(parents=True, exist_ok=True)
    ctx.log(f"fetching {repo_id}")
    path = snapshot_download(
        repo_id=repo_id,
        local_dir=str(target_dir),
        allow_patterns=allow_patterns or None,
        resume_download=True,
        max_workers=4,
        tqdm_class=None,
    )
    ctx.progress(90, f"{repo_id} snapshot ready")
    return Path(path)


def fetch_git_zip(repo: str, branch: str, target_dir: Path, ctx, strip_prefix: str) -> Path:
    """Vendored source without requiring git on PATH."""
    owner_repo = repo.rstrip("/").split("github.com/", 1)[-1]
    url = f"https://codeload.github.com/{owner_repo}/zip/refs/heads/{branch}"
    archive = target_dir.with_suffix(".zip")
    ctx.progress(5, f"downloading source {owner_repo}")
    _download(url, archive, ctx, f"{owner_repo}.zip")

    staging = target_dir.parent / (target_dir.name + "_staging")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(staging)

    extracted = staging / strip_prefix
    if not extracted.is_dir():
        candidates = [p for p in staging.iterdir() if p.is_dir()]
        if len(candidates) != 1:
            raise RuntimeError(f"unexpected archive layout in {archive}")
        extracted = candidates[0]

    if target_dir.exists():
        shutil.rmtree(target_dir)
    shutil.move(str(extracted), str(target_dir))
    shutil.rmtree(staging, ignore_errors=True)
    archive.unlink(missing_ok=True)
    ctx.progress(90, f"source vendored to {target_dir}")
    return target_dir


def run_install(adapter, ctx) -> dict:
    spec = adapter.spec
    install = spec.install or {}
    kind = install.get("type")
    settings = adapter.settings

    if settings.offline:
        raise RuntimeError(
            "offline mode is on; model installation needs one-time network access. "
            "Set ASTRA3D_OFFLINE=0 (or offline=false in config.json) for the install run."
        )

    free_gb = shutil.disk_usage(settings.home).free / 2**30
    needed_gb = spec.storage_mb / 1024 * 1.5
    if free_gb < needed_gb:
        raise RuntimeError(
            f"not enough disk: {free_gb:.1f} GB free, {needed_gb:.1f} GB needed for {spec.name}"
        )

    adapter.model_dir.mkdir(parents=True, exist_ok=True)
    adapter.install_marker_path.unlink(missing_ok=True)

    if kind == "hf_snapshot" and install.get("files"):
        files = download_hf_files(
            install["repo_id"], install["files"], adapter.model_dir, ctx, install.get("expect_bytes", {})
        )
        result = {"downloaded": [str(p) for p in files]}
    elif kind == "hf_snapshot":
        path = _hf_snapshot(
            install["repo_id"], adapter.model_dir, ctx, install.get("allow_patterns")
        )
        result = {"snapshot": str(path)}
    elif kind == "http_file":
        target = adapter.model_dir / install["target"]
        if target.is_file() and target.stat().st_size > 0:
            result = {"downloaded": [str(target)], "skipped": True}
        else:
            _download(
                install["url"], target, ctx, install["target"], install.get("expect_bytes")
            )
            result = {"downloaded": [str(target)]}
    else:
        raise RuntimeError(f"unknown install type for {spec.id}: {kind}")

    for item in install.get("prerequisite_hf", []):
        ctx.progress(95, f"fetching {item['repo_id']}/{item['filename']}")
        try:
            from huggingface_hub import hf_hub_download
        except ImportError as exc:
            raise RuntimeError(
                "huggingface_hub is required to stage this model's auxiliary files"
            ) from exc
        cached = hf_hub_download(repo_id=item["repo_id"], filename=item["filename"])
        result.setdefault("prerequisite_files", []).append(cached)

    missing = adapter.missing_dependencies()
    adapter.install_marker_path.write_text(
        json.dumps({"installed_at": time.time(), "install": kind}), encoding="utf-8"
    )
    ctx.progress(100, "install finished")
    result["status"] = adapter.status().value
    result["missing_dependencies"] = missing
    if missing:
        result["next_step"] = (
            "pip install " + " ".join(missing) + "  (inside the ASTRA3D backend venv)"
        )
    return result


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()
