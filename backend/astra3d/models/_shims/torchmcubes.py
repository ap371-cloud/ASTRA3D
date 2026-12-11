"""Drop-in replacement for the ``torchmcubes`` package.

TripoSR only imports ``marching_cubes``. Building torchmcubes needs MSVC + CUDA
headers, which we refuse to require on a user machine, so we back the same call
with PyMCubes' prebuilt wheels.

Contract used by tsr/models/isosurface.py:
    verts, faces = marching_cubes(volume: (D,H,W) float tensor, isovalue)
    verts -> (N,3) float32, faces -> (M,3) int64
Index order matches PyMCubes' numpy C-order walk, which is what torchmcubes does.
"""

from __future__ import annotations

import numpy as np
import torch


def marching_cubes(volume, isovalue: float = 0.0, *, return_as_torch: bool = True):
    try:
        import mcubes
    except ImportError as exc:  # pragma: no cover - install guard
        raise ImportError(
            "ASTRA3D's torchmcubes shim needs `pymcubes`. Run: pip install pymcubes"
        ) from exc

    if isinstance(volume, torch.Tensor):
        grid = volume.detach().to("cpu", torch.float32).numpy()
    else:
        grid = np.ascontiguousarray(volume, dtype=np.float32)

    verts, faces = mcubes.marching_cubes(grid, float(isovalue))
    if not return_as_torch:
        return verts, faces
    return (
        torch.from_numpy(np.ascontiguousarray(verts, dtype=np.float32)),
        torch.from_numpy(np.ascontiguousarray(faces, dtype=np.int64)),
    )


def grid_interp(volume: torch.Tensor, points: torch.Tensor):
    """Only present so that `import torchmcubes; torchmcubes.grid_interp` resolves."""
    raise NotImplementedError("ASTRA3D shim implements marching_cubes only")
