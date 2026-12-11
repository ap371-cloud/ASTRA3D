from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_configured = False


def configure(log_dir: Path, level: str = "INFO") -> Path:
    """Attach one rotating file handler + stdout. Idempotent."""
    global _configured
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "backend.log"

    if _configured:
        return log_path

    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s | %(message)s", datefmt="%H:%M:%S"
    )

    file_handler = RotatingFileHandler(
        log_path, maxBytes=8 * 1024 * 1024, backupCount=4, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(fmt)
    root.addHandler(stream)

    # uvicorn's access log is pure noise for a localhost-only service
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("huggingface_hub").setLevel(logging.WARNING)

    _configured = True
    return log_path


def tail(log_dir: Path, lines: int = 200) -> list[str]:
    log_path = log_dir / "backend.log"
    if not log_path.is_file():
        return []
    with log_path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        block = min(size, lines * 400)
        fh.seek(size - block)
        chunk = fh.read().decode("utf-8", errors="replace")
    return chunk.splitlines()[-lines:]
