"""Deep Blender harness: the paths the smoke test cannot reach cheaply.

Covers Cycles texture baking, IK rigging, booleans, and (when the backend is up)
a real agent plan -> execute round trip against 127.0.0.1.

Run:
    "C:\\Program Files\\Blender Foundation\\Blender 5.2\\blender.exe" -b --factory-startup \
        --python tests\\blender_ops_deep.py

Same contract as blender_smoke.py: prints ASTRA_TEST <json>, exit code is the
failure count.
"""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import traceback
from pathlib import Path

import bpy

ADDON_PARENT = Path(__file__).resolve().parents[1] / "blender_addon"
sys.path.insert(0, str(ADDON_PARENT))

BACKEND_URL = os.environ.get("ASTRA3D_BACKEND", "http://127.0.0.1:8765")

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


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def fcurve_count(action) -> int:
    """Blender 4.4+ moved F-curves into action layers and channelbags; keep both."""
    curves = getattr(action, "fcurves", None)
    if curves is not None:
        return len(curves)
    total = 0
    for layer in action.layers:
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                total += len(bag.fcurves)
    return total


def make_painted_sphere(radius: float = 0.8, segments: int = 32) -> str:
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=segments // 2, radius=radius)
    sphere = bpy.context.object
    sphere.name = "BakeBall"
    mesh = sphere.data
    attribute = mesh.color_attributes.new(name="Paint", type="BYTE_COLOR", domain="CORNER")
    for index, loop in enumerate(mesh.loops):
        co = mesh.vertices[loop.vertex_index].co
        attribute.data[index].color = (
            0.5 + 0.5 * co.x / radius,
            0.5 + 0.5 * co.z / radius,
            0.25,
            1.0,
        )
    return sphere.name


def bake_and_inspect(size: int = 256) -> dict:
    from astra3d.core import registry

    name = make_painted_sphere()
    outcome = registry.execute_step(
        {"op": "bake_vertex_colors", "params": {"target": name, "size": size, "uv_method": "smart"}}
    )
    image = bpy.data.images.get(outcome["result"]["image"])
    if image is None:
        raise RuntimeError("bake returned an image name that does not exist")
    pixels = list(image.pixels)
    reds = pixels[0::4]
    greens = pixels[1::4]
    spread = max(max(reds) - min(reds), max(greens) - min(greens))
    if spread < 0.05:
        raise AssertionError(f"baked texture is flat (spread {spread:.4f}); nothing was written")

    disk = Path(outcome["result"]["path"])
    if not disk.is_file() or disk.stat().st_size < 1024:
        raise RuntimeError(f"baked PNG missing or too small: {disk}")

    return {"bake": outcome["result"], "pixel_spread": round(spread, 4),
            "png_bytes": disk.stat().st_size, "image": name}


def glb_has_texture(path: Path) -> dict:
    """Read the JSON chunk of a GLB instead of trusting the exporter."""
    raw = path.read_bytes()
    magic, version, _length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:
        raise AssertionError(f"{path.name} is not a GLB (magic {magic:#x})")
    chunk_length, chunk_type = struct.unpack_from("<II", raw, 12)
    if chunk_type != 0x4E4F534A:
        raise AssertionError("first GLB chunk is not JSON")
    document = json.loads(raw[20:20 + chunk_length].decode("utf-8"))
    images = document.get("images") or []
    materials = document.get("materials") or []
    embedded = [item for item in images if "bufferView" in item]
    if not embedded:
        raise AssertionError(f"GLB has no embedded image (images={len(images)})")
    return {"version": version, "images": len(images), "embedded_images": len(embedded),
            "materials": [item.get("name") for item in materials]}


def main() -> int:
    import astra3d
    from astra3d.core import animation, exporters, registry, rigging, snapshot, validation

    check("import add-on", lambda: astra3d.__name__)
    check("register add-on", lambda: astra3d.register() or "registered")

    reset_scene()
    baked = check("bake vertex colours", bake_and_inspect)
    checked_png = Path((baked or {}).get("bake", {}).get("path") or "missing.png")
    if baked:
        check("baked png on disk", lambda: {"exists": checked_png.is_file(),
                                           "bytes": checked_png.stat().st_size})

        out_dir = Path(tempfile.mkdtemp(prefix="astra3d_deep_"))

        def baked_export():
            exported = exporters.export_asset("BakeBall", "GLB", str(out_dir))
            return {**exported, "glb": glb_has_texture(Path(exported["path"]))}

        check("baked GLB carries texture", baked_export)

    reset_scene()
    hero = check("build hero", lambda: registry.execute_step(
        {"op": "build_blueprint",
         "params": {"blueprint": "humanoid", "name": "IkHero", "params": {"height": 1.75}}}
    ))
    hero_name = (hero or {}).get("result", {}).get("primary")

    if hero_name:
        ik = check("rig with IK", lambda: rigging.rig_humanoid(hero_name, style="ik"))
        if ik and ik.get("ik_constraints", 0) < 1:
            results.append({"check": "IK constraints actually created", "ok": False,
                            "error": f"rig reported {ik.get('ik_constraints')} IK constraints"})
        else:
            results.append({"check": "IK constraints actually created", "ok": True,
                            "value": (ik or {}).get("ik_constraints")})

        def walk_clip():
            armature = (ik or {}).get("armature")
            if not armature:
                raise RuntimeError("no armature from the IK rig")
            clip = animation.apply_animation(armature, "walk", frames=32)
            action = bpy.data.actions.get(clip["action"])
            if action is None:
                raise RuntimeError(f"action {clip['action']} not found after keying")
            curves = fcurve_count(action)
            if curves < 1:
                raise AssertionError("walk action has no F-curves")
            return {**clip, "fcurves": curves}

        check("walk clip keyed", walk_clip)
        check("validate IK hero", lambda: validation.validate_object(hero_name)["summary"])

    reset_scene()
    check("boolean cube minus sphere", boolean_probe)

    def agent_roundtrip():
        from astra3d.client import BackendClient, BackendError

        client = BackendClient(BACKEND_URL, timeout=60)
        try:
            client.health()
        except BackendError as exc:
            return {"skipped": f"backend not reachable at {BACKEND_URL}: {exc}"}

        schema = client.schema()
        parity = registry.schema_parity(schema)
        plan = client.plan("build a small ruined stone temple with columns and stairs",
                           snapshot.scene_snapshot())
        steps = plan.get("steps") or []
        if not steps:
            raise AssertionError(f"planner returned no steps: {plan}")

        ran = []
        for step in steps:
            outcome = registry.execute_step(step)
            ran.append({"op": outcome["op"], "ok": outcome["ok"],
                        "warnings": outcome["warnings"], "seconds": outcome["seconds"]})
        failed = [item for item in ran if not item["ok"]]
        if failed:
            raise AssertionError(f"{len(failed)} planned step(s) failed: {failed}")
        return {"parity": parity, "steps": ran, "notes": plan.get("notes"),
                "scene": snapshot.summarize(snapshot.scene_snapshot())}

    check("agent plan -> execute", agent_roundtrip)

    check("unregister add-on", lambda: astra3d.unregister() or "unregistered")

    failures = [item for item in results if not item["ok"]]
    payload = {
        "blender": bpy.app.version_string,
        "checks": len(results),
        "failures": len(failures),
        "skipped": [item["check"] for item in results
                    if item["ok"] and isinstance(item.get("value"), dict) and "skipped" in item["value"]],
        "failed": [{"check": item["check"], "error": item.get("error")} for item in failures],
        "results": results,
    }
    print("ASTRA_TEST " + json.dumps(payload))
    try:
        Path(__file__).with_name("last_deep_result.json").write_text(
            json.dumps(payload, indent=1), encoding="utf-8"
        )
    except OSError:
        pass
    return 0 if not failures else 1


def boolean_probe() -> dict:
    from astra3d.core import registry, validation

    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0, 0, 0))
    cube = bpy.context.object
    cube.name = "BoolCube"
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.2, location=(0, 0, 1.0))
    sphere = bpy.context.object
    sphere.name = "BoolSphere"

    outcome = registry.execute_step(
        {"op": "boolean_op", "params": {"target": cube.name, "operand": sphere.name,
                                        "mode": "DIFFERENCE", "apply": True}}
    )
    result = outcome["result"]
    if result["faces_after"] <= 0:
        raise AssertionError("boolean left no faces")
    if result["faces_after"] == result["faces_before"]:
        raise AssertionError("boolean did not change the face count")
    report = validation.validate_object(cube.name)
    if report["score"] < 60:
        raise AssertionError(f"boolean result validates poorly: {report['summary']}")
    return {"boolean": result, "validation": report["summary"]}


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
