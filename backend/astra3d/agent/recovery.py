"""Bounded failure recovery.

The executor sends ``{step, error, scene}`` back here after a failed operation.
We return either a fix (extra steps to insert before retrying) or an honest
"cannot recover" with the cause. No retry loop runs more than twice.
"""

from __future__ import annotations

import re

MAX_RETRIES = 2

MISSING_OBJECT = re.compile(r"(object|target).*(not found|missing|does not exist)", re.I)
MEMORY = re.compile(r"(out of memory|CUDA error|CUDA out of memory|allocation .* failed)", re.I)
NO_ARMATURE = re.compile(r"(no armature|armature .* (missing|not found)|modifier .* not found)", re.I)
CONTEXT = re.compile(r"(context is incorrect|poll\(\) failed|incorrect context)", re.I)
EMPTY = re.compile(r"(empty mesh|zero vertices|no geometry|0 faces)", re.I)
COLOR_ATTR = re.compile(r"(no (vertex )?colou?r|colou?r attribute)", re.I)


def diagnose(step: dict, error: str, scene: dict, attempt: int = 1) -> dict:
    op = step.get("op", "?")
    params = step.get("params", {}) or {}
    target = params.get("target") or params.get("name")

    if attempt > MAX_RETRIES:
        return {"recoverable": False, "diagnosis": "retry budget exhausted", "actions": []}

    if MEMORY.search(error):
        return {
            "recoverable": False,
            "diagnosis": "VRAM/RAM exhausted",
            "actions": [
                "Unload other models with POST /api/runtime/unload",
                "Lower the surface resolution in Settings (256 → 192 → 128)",
                "Close browser tabs / Blender viewport renders before retrying",
            ],
            "actions_are_advice": True,
        }

    if MISSING_OBJECT.search(error) and target:
        candidates = [obj["name"] for obj in scene.get("objects", []) if target.lower()[:4] in obj["name"].lower()]
        if candidates:
            fixed = {**step, "params": {**params, "target": candidates[0]}}
            return {
                "recoverable": True,
                "diagnosis": f"'{target}' was renamed; closest live object is '{candidates[0]}'",
                "actions": [fixed],
                "actions_are_advice": False,
            }
        return {
            "recoverable": False,
            "diagnosis": f"'{target}' does not exist in the scene and nothing similar is present",
            "actions": [],
        }

    if op == "apply_animation" and NO_ARMATURE.search(error) and target:
        return {
            "recoverable": True,
            "diagnosis": "animation needs an armature first",
            "actions": [
                {"op": "rig_humanoid", "label": "auto-insert rig", "params": {"target": target, "style": "basic"}, "risk": "medium"},
                step,
            ],
            "actions_are_advice": False,
        }

    if op == "bake_vertex_colors" and COLOR_ATTR.search(error) and target:
        return {
            "recoverable": True,
            "diagnosis": "mesh has no colour attribute to bake; falling back to UV + material only",
            "actions": [
                {"op": "uv_unwrap", "label": "uv only", "params": {"target": target, "method": "smart", "angle_limit": 66.0}, "risk": "low"},
            ],
            "actions_are_advice": False,
        }

    if CONTEXT.search(error) and target:
        return {
            "recoverable": True,
            "diagnosis": "operator context was wrong; selecting the target explicitly and retrying",
            "actions": [
                {"op": "select_object", "label": f"select {target}", "params": {"target": target}, "risk": "low"},
                step,
            ],
            "actions_are_advice": False,
        }

    if EMPTY.search(error):
        return {
            "recoverable": False,
            "diagnosis": "operation produced no geometry; the source mesh is unusable as-is",
            "actions": ["Run mesh_repair or regenerate the asset from a clearer reference image"],
            "actions_are_advice": True,
        }

    if op == "apply_modifier":
        return {
            "recoverable": True,
            "diagnosis": "modifier could not be applied; adding it without applying so it stays editable",
            "actions": [
                {"op": "add_modifier", "label": "add modifier instead", "params": {**params, "modifier": params.get("modifier", "BEVEL")}, "risk": "low"}
            ],
            "actions_are_advice": False,
        }

    return {
        "recoverable": False,
        "diagnosis": f"{op} failed and no safe automatic correction is known",
        "actions": [],
        "hint": "Run the operation manually once to see the full Blender traceback, then report it.",
    }
