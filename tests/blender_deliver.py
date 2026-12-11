"""Package a backend artifact for the Desktop: import, UV unwrap, bake, export, save .blend.

    blender -b --factory-startup --python tests/blender_deliver.py -- \
        "<mesh.glb>" "<output dir>" [<label>]

Keeps the add-on's real operators in the loop (import, uv_unwrap,
bake_vertex_colors, export_asset, validation) so the deliverable is produced the
same way a user would produce it from the sidebar.
"""

from __future__ import annotations

import json
import shutil
import sys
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
            {"check": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        )
        return None


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if len(argv) < 2:
        raise SystemExit("usage: -- <mesh.glb> <output dir> [label]")
    source, out_dir = Path(argv[0]), Path(argv[1])
    label = argv[2] if len(argv) > 2 else "asset"
    if not source.is_file():
        raise SystemExit(f"artifact not found: {source}")
    out_dir.mkdir(parents=True, exist_ok=True)

    import astra3d
    from astra3d.core import exporters, registry, validation

    check("register add-on", lambda: astra3d.register() or "registered")
    bpy.ops.wm.read_factory_settings(use_empty=True)

    imported = check(
        "import artifact", lambda: exporters.import_mesh_file(str(source), target_max_dim=1.4)
    )
    name = (imported or {}).get("primary")
    if not name:
        raise SystemExit("import failed; nothing else can run")
    check("validate before bake", lambda: validation.validate_object(name)["summary"])

    started = time.time()

    def unwrap_and_bake():
        unwrapped = registry.execute_step(
            {"op": "uv_unwrap", "params": {"target": name, "method": "smart"}}
        )
        baked = registry.execute_step(
            {"op": "bake_vertex_colors", "params": {"target": name, "size": 1024}}
        )
        texture = Path(baked["result"]["path"])
        if not texture.is_file():
            raise RuntimeError(f"bake reported success but {texture} is missing")
        return {
            "uv": unwrapped["result"],
            "bake": baked["result"],
            "texture_bytes": texture.stat().st_size,
            "seconds": round(time.time() - started, 2),
        }

    baked = check("UV unwrap + bake", unwrap_and_bake)

    def export():
        exported = exporters.export_asset(name, "GLB", str(out_dir))
        part = Path(exported["path"])
        final = out_dir / f"{label}_baked.glb"
        if part != final:
            shutil.move(str(part), str(final))
        return {"path": str(final), "bytes": final.stat().st_size}

    check("export baked GLB", export)
    check("validate after bake", lambda: validation.validate_object(name)["summary"])

    def save_blend():
        target = out_dir / f"{label}.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(target))
        return {"path": str(target), "bytes": target.stat().st_size}

    check("save .blend", save_blend)
    check("unregister add-on", lambda: astra3d.unregister() or "unregistered")

    failures = [item for item in results if not item["ok"]]
    payload = {
        "source": str(source),
        "output": str(out_dir),
        "checks": len(results),
        "failures": len(failures),
        "failed": [item for item in failures],
        "results": results,
    }
    print("ASTRA_DELIVER " + json.dumps(payload))
    (Path(__file__).parent / "last_deliver_result.json").write_text(
        json.dumps(payload, indent=1), encoding="utf-8"
    )
    return 0 if not failures else 1


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        print(
            "ASTRA_DELIVER "
            + json.dumps({"fatal": traceback.format_exc(), "results": results})
        )
        code = 2
    sys.exit(code)
