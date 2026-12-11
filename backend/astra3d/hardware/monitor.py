"""Hardware probing. Uses nvidia-smi and psutil so we never import torch just to
answer "how much VRAM is free" — torch is a 3 s import and Blender polls this."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import psutil


def _nvidia_smi() -> dict:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"available": False, "reason": "nvidia-smi not on PATH"}

    query = "name,memory.total,memory.used,memory.free,driver_version,temperature.gpu,utilization.gpu"
    try:
        raw = subprocess.run(
            [exe, f"--query-gpu={query}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError) as exc:
        return {"available": False, "reason": f"nvidia-smi failed: {exc}"}

    if not raw:
        return {"available": False, "reason": "nvidia-smi returned nothing"}

    parts = [p.strip() for p in raw.splitlines()[0].split(",")]
    if len(parts) < 7:
        return {"available": False, "reason": f"unexpected nvidia-smi output: {raw!r}"}

    def num(value: str) -> int | None:
        try:
            return int(float(value))
        except ValueError:
            return None

    return {
        "available": True,
        "name": parts[0],
        "vram_total_mb": num(parts[1]),
        "vram_used_mb": num(parts[2]),
        "vram_free_mb": num(parts[3]),
        "driver": parts[4],
        "temperature_c": num(parts[5]),
        "utilization_pct": num(parts[6]),
    }


def _torch_report() -> dict:
    """Cheap probe: only imported when the caller asks for it explicitly."""
    try:
        import torch  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001 - any import failure is "no torch"
        return {"installed": False, "detail": f"{type(exc).__name__}: {exc}"}

    report = {
        "installed": True,
        "version": torch.__version__,
        "cuda_built": torch.version.cuda,
        "cuda_available": torch.cuda.is_available(),
        "device_count": torch.cuda.device_count(),
    }
    if torch.cuda.is_available():
        cap = torch.cuda.get_device_capability(0)
        report["device_name"] = torch.cuda.get_device_name(0)
        report["capability"] = f"{cap[0]}.{cap[1]}"
        free_b, total_b = torch.cuda.mem_get_info(0)
        report["vram_free_mb"] = round(free_b / 2**20)
        report["vram_total_mb"] = round(total_b / 2**20)
    return report


@dataclass
class HardwareSnapshot:
    cpu_name: str
    cpu_cores: int
    cpu_threads: int
    ram_total_gb: float
    ram_available_gb: float
    disk_free_gb: float
    python: str
    platform: str
    gpu: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _cpu_name() -> str:
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                capture_output=True,
                text=True,
                timeout=15,
            ).stdout.strip()
            if out:
                return out.splitlines()[0]
        except (subprocess.SubprocessError, OSError):
            pass
    return platform.processor() or platform.machine()


def snapshot(probe_torch: bool = False) -> HardwareSnapshot:
    mem = psutil.virtual_memory()
    home_drive = Path(__file__).resolve().anchor or "C:\\"
    usage = shutil.disk_usage(home_drive)

    snap = HardwareSnapshot(
        cpu_name=_cpu_name(),
        cpu_cores=psutil.cpu_count(logical=False) or 0,
        cpu_threads=psutil.cpu_count(logical=True) or 0,
        ram_total_gb=round(mem.total / 2**30, 1),
        ram_available_gb=round(mem.available / 2**30, 1),
        disk_free_gb=round(usage.free / 2**30, 1),
        python=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        platform=f"{platform.system()} {platform.release()}",
        gpu=_nvidia_smi(),
    )
    if probe_torch:
        snap.gpu["torch"] = _torch_report()
    return snap


def vram_free_mb() -> int | None:
    info = _nvidia_smi()
    return info.get("vram_free_mb") if info.get("available") else None


def summary_line(snap: HardwareSnapshot) -> str:
    gpu = snap.gpu
    gpu_bit = (
        f"{gpu['name']} {gpu.get('vram_free_mb')}/{gpu.get('vram_total_mb')} MB free"
        if gpu.get("available")
        else "no NVIDIA GPU"
    )
    return (
        f"{snap.cpu_name} | {snap.ram_available_gb}/{snap.ram_total_gb} GB RAM | "
        f"{gpu_bit} | {snap.disk_free_gb} GB free"
    )


if __name__ == "__main__":
    print(json.dumps(snapshot(probe_torch=True).to_dict(), indent=2))
