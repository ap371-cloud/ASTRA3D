"""End-to-end: take the backend's real TripoSR GLB and finish it in Blender.

Requires a produced artifact; pass its path as the first argument, e.g.

    blender -b --factory-startup --python tests/blender_produced.py -- \
        "%LOCALAPPDATA%\\ASTRA3D\\generated\\<job>\\mesh_normalized.glb"
"""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import time
import traceback
from pathlib import Path

import bpy

ADDON_PARENT = Path(__file__).resolve().parents[1] / "blender_addon"
sys.path.insert(0, str(ADDON_PARENT))

results: list[dict] = []


def check(name: str, func):
    try:
        value = func()
        results.append({"check": name, "ok": True, "value": value})
        return value
    except Exception as exc:
        results.append(
            {
                "check": name,
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "trace": traceback.format_exc(limit=3),
            }
        )
        return None


def glb_texture_info(path: Path) -> dict:
    raw = path.read_bytes()
    magic, version, _length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:
        raise AssertionError(f"{path.name} is not a GLB")
    chunk_length, chunk_type = struct.unpack_from("<II", raw, 12)
    if chunk_type != 0x4E4F534A:
        raise AssertionError("first GLB chunk is not JSON")
    document = json.loads(raw[20 : 20 + chunk_length].decode("utf-8"))
    images = document.get("images") or []
    embedded = [item for item in images if "bufferView" in item]
    if not embedded:
        raise AssertionError(f"GLB has no embedded image (images={len(images)})")
    return {
        "version": version,
        "images": len(images),
        "embedded_images": len(embedded),
        "materials": [item.get("name") for item in document.get("materials") or []],
    }


def main() -> int:
    if "--" in sys.argv:
        argv = sys.argv[sys.argv.index("--") + 1 :]
    else:
        argv = sys.argv[1:]
    if not argv:
        raise SystemExit("usage: blender ... -- <mesh.glb>")
    source = Path(argv[0])
    if not source.is_file():
        raise SystemExit(f"artifact not found: {source}")

    import astra3d
    from astra3d.core import exporters, registry, validation

    check("import add-on", lambda: astra3d.__name__)
    check("register add-on", lambda: astra3d.register() or "registered")
    bpy.ops.wm.read_factory_settings(use_empty=True)

    imported = check(
        "import backend artifact",
        lambda: exporters.import_mesh_file(str(source), target_max_dim=1.4),
    )
    name = (imported or {}).get("primary")
    if not name:
        raise SystemExit("import failed; nothing else can run")

    check("validate imported mesh", lambda: validation.validate_object(name)["summary"])

    def face_colors():
        mesh = bpy.data.objects[name].data
        colors = mesh.color_attributes
        if not colors:
            raise AssertionError("imported GLB lost its vertex colours")
        return {"attributes": [item.name for item in colors],
                "verts": len(mesh.vertices), "faces": len(mesh.polygons)}

    check("vertex colours survived import", face_colors)

    started = time.time()

    def unwrap_and_bake():
        unwrapped = registry.execute_step(
            {"op": "uv_unwrap", "params": {"target": name, "method": "smart"}}
        )
        baked = registry.execute_step(
            {"op": "bake_vertex_colors", "params": {"target": name, "size": 512}}
        )
        disk = Path(baked["result"]["path"])
        if not disk.is_file():
            raise RuntimeError(f"bake reported success but {disk} is missing")
        return {
            "uv": unwrapped["result"],
            "bake": baked["result"],
            "png_bytes": disk.stat().st_size,
            "seconds": round(time.time() - started, 2),
        }

    baked = check("unwrap + bake real mesh", unwrap_and_bake)

    if baked:
        out_dir = Path(tempfile.mkdtemp(prefix="astra3d_produced_"))

        def export_baked():
            exported = exporters.export_asset(name, "GLB", str(out_dir))
            return {**exported, "glb": glb_texture_info(Path(exported["path"]))}

        check("export baked GLB", export_baked)
        check("validate after bake", lambda: validation.validate_object(name)["summary"])

    check("unregister add-on", lambda: astra3d.unregister() or "unregistered")

    failures = [item for item in results if not item["ok"]]
    payload = {
        "source": str(source),
        "checks": len(results),
        "failures": len(failures),
        "failed": [{"check": item["check"], "error": item.get("error")} for item in failures],
        "results": results,
    }
    print("ASTRA_TEST " + json.dumps(payload))
    try:
        Path(__file__).with_name("last_produced_result.json").write_text(
            json.dumps(payload, indent=1), encoding="utf-8"
        )
    except OSError:
        pass
    return 0 if not failures else 1


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        print(
            "ASTRA_TEST "
            + json.dumps({"checks": len(results), "failures": len(results) + 1,
                          "fatal": traceback.format_exc(), "results": results})
        )
        code = 2
    sys.exit(code)
