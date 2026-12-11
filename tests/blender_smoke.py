"""Headless Blender smoke test for the ASTRA3D add-on.

Run:
    "C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe" -b --factory-startup \
        --python tests\\blender_smoke.py

Prints one JSON line prefixed with ASTRA_TEST so CI or a human can read the result.
Exit code is 0 only if every check passed.
"""

from __future__ import annotations

import json
import sys
import tempfile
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
        results.append({"check": name, "ok": False, "error": f"{type(exc).__name__}: {exc}",
                        "trace": traceback.format_exc(limit=3)})
        return None


def main() -> int:
    import astra3d
    from astra3d.core import animation, builders, exporters, registry, rigging, snapshot, validation

    check("import add-on", lambda: astra3d.__name__)
    check("register add-on", lambda: astra3d.register() or "registered")

    check("operators present", lambda: [
        name for name in (
            "astra3d.agent_plan", "astra3d.agent_run", "astra3d.image_to_3d",
            "astra3d.export_selected", "astra3d.validate_scene",
        ) if hasattr(bpy.ops.astra3d, name.split(".")[1])
    ])

    humanoid = check("build humanoid", lambda: registry.execute_step(
        {"op": "build_blueprint",
         "params": {"blueprint": "humanoid", "name": "SmokeHero",
                    "params": {"height": 1.8, "role": "character"}}}
    ))
    humanoid_name = (humanoid or {}).get("result", {}).get("primary")

    if humanoid_name:
        check("material preset", lambda: registry.execute_step(
            {"op": "apply_material_preset", "params": {"target": humanoid_name, "preset": "steel"}}
        ))
        rig = check("rig humanoid", lambda: rigging.rig_humanoid(humanoid_name, style="basic"))
        armature = (rig or {}).get("armature")
        if armature:
            check("animate idle", lambda: animation.apply_animation(armature, "idle", frames=48))
        check("validate humanoid", lambda: validation.validate_object(humanoid_name))

    temple = check("build temple", lambda: registry.execute_step(
        {"op": "build_blueprint", "params": {"blueprint": "temple", "name": "SmokeTemple",
                                             "params": {"ruined": True}, "location": [6.0, 0.0, 0.0]}}
    ))
    temple_name = (temple or {}).get("result", {}).get("primary")
    if temple_name:
        check("repair temple", lambda: registry.execute_step(
            {"op": "mesh_repair", "params": {"target": temple_name}}
        ))
        check("LODs", lambda: registry.execute_step(
            {"op": "make_lod", "params": {"target": temple_name, "levels": [0.5]}}
        ))

    check("scene snapshot", lambda: snapshot.summarize(snapshot.scene_snapshot()))
    check("lighting", lambda: registry.execute_step(
        {"op": "setup_lighting", "params": {"mood": "neutral"}}
    ))
    check("camera", lambda: registry.execute_step(
        {"op": "add_camera", "params": {"name": "SmokeCam", "location": [6.0, -8.0, 4.0],
                                        "look_at": [0.0, 0.0, 1.0], "lens": 50}}
    ))
    check("fog", lambda: registry.execute_step({"op": "add_fog", "params": {"density": 0.01}}))
    check("render settings", lambda: registry.execute_step(
        {"op": "set_render", "params": {"engine": "BLENDER_EEVEE", "samples": 8,
                                        "resolution": [256, 256]}}
    ))

    out_dir = Path(tempfile.mkdtemp(prefix="astra3d_smoke_"))
    for fmt in ("GLB", "GLTF", "OBJ", "FBX", "STL", "PLY", "BLEND"):
        if humanoid_name:
            check(f"export {fmt}", lambda fmt=fmt: exporters.export_asset(humanoid_name, fmt, str(out_dir)))

    check("validate scene", lambda: validation.validate_scene()["summary"])
    check("render preview", lambda: exporters.render_preview(
        str(out_dir / "preview.png"), (256, 256), 4
    ))

    if humanoid_name:
        def reimport_and_size_check():
            info = exporters.import_mesh_file(
                str(out_dir / f"{humanoid_name}.glb"), name="SmokeReimport", target_max_dim=1.4
            )
            longest = max(info["dimensions"])
            if abs(longest - 1.4) > 0.02:
                raise AssertionError(f"target_max_dim ignored: longest axis is {longest}, wanted 1.4")
            return info

        check("reimport GLB", reimport_and_size_check)

    check("unregister add-on", lambda: astra3d.unregister() or "unregistered")

    failures = [item for item in results if not item["ok"]]
    payload = {
        "blender": bpy.app.version_string,
        "checks": len(results),
        "failures": len(failures),
        "failed": [{"check": item["check"], "error": item.get("error")} for item in failures],
        "output_dir": str(out_dir),
        "results": results,
    }
    print("ASTRA_TEST " + json.dumps(payload))
    try:
        Path(__file__).with_name("last_result.json").write_text(
            json.dumps(payload, indent=1), encoding="utf-8"
        )
    except OSError:
        pass
    return 0 if not failures else 1


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        print("ASTRA_TEST " + json.dumps({
            "checks": len(results),
            "failures": len(results) + 1,
            "fatal": traceback.format_exc(),
            "results": results,
        }))
        code = 2
    sys.exit(code)
