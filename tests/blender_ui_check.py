"""Check the add-on the way a user meets it: panels, operators, backend, render.

Run with a normal Blender profile (no --factory-startup) so the installed copy is
the one under test:

    blender -b --python tests/blender_ui_check.py -- "<mesh.glb>" "<out dir>"

Registers nothing itself; if the add-on is missing this fails loudly instead of
silently importing from the repo.
"""

from __future__ import annotations

import json
import shutil
import sys
import time
import traceback
from pathlib import Path

import bpy

PANELS = ["ASTRA3D_PT_main", "ASTRA3D_PT_create", "ASTRA3D_PT_models",
          "ASTRA3D_PT_validate", "ASTRA3D_PT_history"]
OPERATORS = ["image_to_3d", "text_to_3d", "agent_plan", "agent_run", "agent_execute",
             "agent_rollback", "import_artifact", "check_backend", "start_backend",
             "install_model", "verify_model", "unload_models", "validate_selected",
             "validate_scene", "export_selected", "render_preview", "repair_selected",
             "rig_selected", "add_camera", "cancel_job"]

results: list[dict] = []


def check(name, func):
    try:
        value = func()
        results.append({"check": name, "ok": True, "value": value})
        return value
    except Exception as exc:
        results.append({"check": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return None


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    mesh = Path(argv[0]) if argv else None
    out_dir = Path(argv[1]) if len(argv) > 1 else Path.cwd()

    enabled = check(
        "add-on enabled in user prefs",
        lambda: [k for k in bpy.context.preferences.addons.keys() if "astra3d" in k][0],
    )
    module = enabled
    prefs = bpy.context.preferences.addons[module].preferences

    check("panels registered", lambda: [n for n in PANELS if hasattr(bpy.types, n)])
    check("operators registered", lambda: [n for n in OPERATORS if hasattr(bpy.ops.astra3d, n)])
    check(
        "preferences filled in",
        lambda: {
            "backend_url": prefs.backend_url,
            "project_dir": Path(prefs.project_dir).is_dir(),
            "python_exe": Path(prefs.python_exe).is_file(),
            "texture_size": prefs.texture_size,
        },
    )

    def backend():
        import importlib

        client = importlib.import_module(module + ".client").BackendClient(prefs.backend_url, timeout=10)
        health = client.health()
        return {
            "status": health["status"],
            "gpu": (health.get("gpu") or {}).get("name"),
            "vram_free_mb": (health.get("gpu") or {}).get("vram_free_mb"),
            "models": {row["id"]: row["status"] for row in client.models()},
        }

    check("backend health from the sidebar client", backend)

    if mesh and mesh.is_file():
        imported = check(
            "import through the real operator",
            lambda: bpy.ops.astra3d.import_artifact(filepath=str(mesh)) and "imported",
        )
        target = bpy.context.active_object.name if bpy.context.active_object else None
        check("validate selected", lambda: bpy.ops.astra3d.validate_selected() and bpy.context.scene.astra3d.status)
        check("add camera", lambda: bpy.ops.astra3d.add_camera() and bpy.context.scene.camera.name)
        check(
            "setup lighting",
            lambda: bpy.ops.astra3d.setup_lighting(mood="neutral") and "lighting",
        )
        check(
            "render preview",
            lambda: render(out_dir, target),
        )
        check("export selected GLB", lambda: export(out_dir, target))
        check("save scene", lambda: save(out_dir))
        del imported

    failures = [item for item in results if not item["ok"]]
    payload = {"checks": len(results), "failures": len(failures),
               "failed": failures, "results": results}
    print("ASTRA_UI " + json.dumps(payload))
    (Path(__file__).parent / "last_ui_result.json").write_text(
        json.dumps(payload, indent=1), encoding="utf-8"
    )
    return 0 if not failures else 1


def render(out_dir: Path, target: str | None) -> dict:
    started = time.time()
    bpy.ops.astra3d.render_preview(resolution=768, samples=24)
    written = Path(bpy.context.scene.render.filepath)
    if not written.is_file():
        raise RuntimeError(f"operator returned but {written} is missing")
    final = out_dir / "ui_render.png"
    shutil.copyfile(written, final)
    return {"path": str(final), "bytes": final.stat().st_size,
            "seconds": round(time.time() - started, 2),
            "engine": bpy.context.scene.render.engine, "subject": target}


def export(out_dir: Path, target: str | None) -> dict:
    props = bpy.context.scene.astra3d
    props.export_format = "GLB"
    bpy.ops.astra3d.export_selected()
    return {"status": props.status, "subject": target, "out": str(out_dir)}


def save(out_dir: Path) -> dict:
    target = out_dir / "ui_check.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(target))
    return {"path": str(target), "bytes": target.stat().st_size}


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        print("ASTRA_UI " + json.dumps({"fatal": traceback.format_exc(), "results": results}))
        code = 2
    sys.exit(code)
