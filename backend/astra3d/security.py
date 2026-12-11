from __future__ import annotations

import re
from pathlib import Path

ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
MAX_IMAGE_BYTES = 32 * 1024 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(name: str, fallback: str = "upload") -> str:
    stem = Path(name or fallback).name
    cleaned = _SAFE_NAME.sub("_", stem).strip("._-")
    if not cleaned:
        cleaned = fallback
    return cleaned[:96]


def validate_image_path(raw: str | Path) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("image path must be absolute")
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if path.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
        raise ValueError(f"unsupported image type '{path.suffix}'; allowed: {sorted(ALLOWED_IMAGE_SUFFIXES)}")
    size = path.stat().st_size
    if size == 0:
        raise ValueError("image file is empty")
    if size > MAX_IMAGE_BYTES:
        raise ValueError(f"image is {size / 2**20:.1f} MB, limit is {MAX_IMAGE_BYTES / 2**20:.0f} MB")
    return path


def ensure_inside(root: Path, candidate: Path) -> Path:
    root = root.resolve()
    candidate = candidate.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{candidate} is outside the allowed directory {root}") from exc
    return candidate
