"""Geometry inspection and non-destructive repair (trimesh).

Topology-changing operations that need real artist controls (decimate, remesh,
retopo, boolean) run inside Blender through the add-on's operation registry —
trimesh has no quality decimator without pulling open3d/fast_simplification.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import trimesh

from ..validation.report import Report

log = logging.getLogger(__name__)


def load(path: Path | str) -> trimesh.Trimesh:
    loaded = trimesh.load(str(path), force="mesh", process=False)
    if isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)]
        if not geoms:
            raise ValueError(f"no triangle geometry in {path}")
        loaded = trimesh.util.concatenate(geoms)
    return loaded


def inspect(path: Path | str) -> dict:
    mesh = load(path)
    edges = mesh.edges_sorted
    counts = np.unique(edges, axis=0, return_counts=True)[1]
    nonmanifold = int((counts > 2).sum())
    degenerate = int((mesh.area_faces <= 1e-12).sum())
    components = len(mesh.split(only_watertight=False))

    return {
        "path": str(path),
        "vertex_count": int(mesh.vertices.shape[0]),
        "face_count": int(mesh.faces.shape[0]),
        "bbox_min": [round(float(v), 4) for v in mesh.bounds[0]],
        "bbox_max": [round(float(v), 4) for v in mesh.bounds[1]],
        "extents": [round(float(v), 4) for v in mesh.extents],
        "volume": round(float(abs(mesh.volume)), 6) if mesh.is_volume else 0.0,
        "area": round(float(mesh.area), 6),
        "is_watertight": bool(mesh.is_watertight),
        "is_volume": bool(mesh.is_volume),
        "has_vertex_colors": bool("vertex_colors" in mesh.visual.kind or mesh.visual.kind == "vertex"),
        "visual_kind": mesh.visual.kind,
        "nonmanifold_edges": nonmanifold,
        "degenerate_faces": degenerate,
        "connected_components": components,
        "euler_number": int(mesh.euler_number),
        "uv_present": bool(getattr(mesh.visual, "uv", None) is not None),
    }


def validate(path: Path | str, report: Report | None = None) -> Report:
    report = report or Report(subject=Path(path).name)
    try:
        stats = inspect(path)
    except Exception as exc:  # noqa: BLE001
        report.add("load", False, f"cannot read mesh: {exc}")
        return report

    report.add("mesh_non_empty", stats["face_count"] > 0 and stats["vertex_count"] > 0,
               f"{stats['vertex_count']} verts / {stats['face_count']} faces",
               value=stats["face_count"])
    report.add("has_faces", stats["face_count"] >= 4, f"{stats['face_count']} faces")
    report.add(
        "plausible_scale",
        0.001 < max(stats["extents"]) < 1000,
        f"extents {stats['extents']}",
        severity="warning",
    )
    report.add(
        "no_degenerate_faces",
        stats["degenerate_faces"] == 0,
        f"{stats['degenerate_faces']} zero-area faces",
        severity="warning",
        value=stats["degenerate_faces"],
    )
    report.add(
        "manifold_edges",
        stats["nonmanifold_edges"] == 0,
        f"{stats['nonmanifold_edges']} edges shared by >2 faces",
        severity="warning",
        value=stats["nonmanifold_edges"],
    )
    report.add(
        "single_component",
        stats["connected_components"] <= 1,
        f"{stats['connected_components']} disconnected pieces",
        severity="warning",
        value=stats["connected_components"],
    )
    tight = stats["is_watertight"]
    report.add(
        "watertight",
        tight,
        "closed surface" if tight else "mesh has holes; repairable for printing, not necessarily a defect for rendering",
        severity="warning",
    )
    return report


def repair(src: Path | str, dst: Path | str, merge_threshold: float = 1e-5) -> dict:
    """Merge doubles, drop degenerate faces, fix winding/normals, close holes."""
    mesh = load(src)
    before = inspect(src)

    mesh.merge_vertices(merge_tex=True, merge_norm=True, digits_vertex=int(round(-np.log10(merge_threshold))))
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    mesh.fix_normals(multibody=True)
    trimesh.repair.fill_holes(mesh)
    mesh.fix_normals(multibody=True)

    out_path = Path(dst)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(out_path)

    after = inspect(out_path)
    return {
        "output": str(out_path),
        "before": {
            "faces": before["face_count"],
            "vertices": before["vertex_count"],
            "nonmanifold_edges": before["nonmanifold_edges"],
            "degenerate_faces": before["degenerate_faces"],
        },
        "after": {
            "faces": after["face_count"],
            "vertices": after["vertex_count"],
            "nonmanifold_edges": after["nonmanifold_edges"],
            "degenerate_faces": after["degenerate_faces"],
            "watertight": after["is_watertight"],
        },
        "changed": before["face_count"] != after["face_count"]
        or before["vertex_count"] != after["vertex_count"],
    }


def to_obj(src: Path | str, dst: Path | str) -> str:
    mesh = load(src)
    mesh.export(dst)
    return str(dst)


def components(path: Path | str) -> list[dict]:
    mesh = load(path)
    parts = mesh.split(only_watertight=False)
    out = []
    for index, part in enumerate(parts):
        out.append(
            {
                "index": index,
                "faces": int(part.faces.shape[0]),
                "vertices": int(part.vertices.shape[0]),
                "volume": round(float(abs(part.volume)), 6) if part.is_volume else 0.0,
                "extents": [round(float(v), 4) for v in part.extents],
            }
        )
    out.sort(key=lambda row: row["faces"], reverse=True)
    return out


def normalize_scale(path: Path | str, dst: Path | str, target_max_dim: float = 1.0) -> dict:
    """Uniformly rescale so the longest axis equals target_max_dim (metres in Blender)."""
    mesh = load(path)
    longest = float(max(mesh.extents))
    if longest <= 0:
        raise ValueError("mesh has zero extent")
    scale = target_max_dim / longest
    mesh.apply_scale(scale)
    mesh.apply_translation(-mesh.bounds.mean(axis=0))
    out_path = Path(dst)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(out_path)
    return {"output": str(out_path), "scale_applied": round(scale, 6), "extents": [round(float(v), 4) for v in mesh.extents]}
