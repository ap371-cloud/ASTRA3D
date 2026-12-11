"""Install the ASTRA3D add-on into this Blender's user config and connect it.

Run once:

    blender -b --factory-startup --python tests/blender_connect.py

Copies the add-on into the user add-ons folder, enables it, points the
preferences at the project + backend venv, pings /health, lists models and
saves user preferences so it survives the next Blender launch.
"""

from __future__ import annotations

import importlib
import json
import shutil
import sys
import traceback
from pathlib import Path

import addon_utils
import bpy

REPO = Path(__file__).resolve().parents[1]
PROJECT = REPO
PYTHON = Path.home() / "AppData" / "Local" / "ASTRA3D" / "venv" / "Scripts" / "python.exe"

results: list[dict] = []


def step(name, func):
    try:
        value = func()
        results.append({"step": name, "ok": True, "value": value})
        return value
    except Exception as exc:
        results.append({"step": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return None


def install_legacy() -> str:
    target = Path(bpy.utils.user_resource("SCRIPTS", path="addons")) / "astra3d"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(REPO / "blender_addon" / "astra3d", target)
    addon_utils.modules_refresh()
    bpy.ops.preferences.addon_enable(module="astra3d")
    return "astra3d"


def configure(module: str) -> dict:
    prefs = bpy.context.preferences.addons[module].preferences
    prefs.backend_url = "http://127.0.0.1:8765"
    prefs.project_dir = str(PROJECT)
    prefs.python_exe = str(PYTHON)
    prefs.offline = True
    prefs.auto_start_backend = False
    return {
        "module": module,
        "backend_url": prefs.backend_url,
        "project_dir": prefs.project_dir,
        "python_exe": prefs.python_exe,
        "interpreter_found": PYTHON.is_file(),
    }


def client(module: str):
    return importlib.import_module(f"{module}.client").BackendClient(
        "http://127.0.0.1:8765", timeout=10
    )


def ping(module: str) -> dict:
    health = client(module).health()
    return {
        "status": health.get("status"),
        "version": health.get("version"),
        "offline": health.get("offline"),
        "gpu": (health.get("gpu") or {}).get("name"),
        "vram_free_mb": (health.get("gpu") or {}).get("vram_free_mb"),
        "job_kinds": health.get("job_kinds"),
    }


def models(module: str) -> list[dict]:
    return [
        {"id": row["id"], "status": row["status"], "verified": row.get("verified")}
        for row in client(module).models()
    ]


def save_prefs() -> str:
    bpy.ops.wm.save_userpref()
    return str(bpy.utils.user_resource("CONFIG"))


def main() -> int:
    module = step("install legacy add-on", install_legacy)
    if not module:
        print("ASTRA_CONNECT " + json.dumps({"results": results, "failures": len(results)}))
        return 1

    step("configure preferences", lambda: configure(module))
    step("save user preferences", save_prefs)
    step("ping backend", lambda: ping(module))
    step("model list", lambda: models(module))

    failures = [row for row in results if not row["ok"]]
    print(
        "ASTRA_CONNECT "
        + json.dumps({"module": module, "results": results, "failures": len(failures)})
    )
    return 1 if failures else 0


try:
    code = main()
except Exception:
    print("ASTRA_CONNECT " + json.dumps({"fatal": traceback.format_exc(), "results": results}))
    code = 2
sys.exit(code)
