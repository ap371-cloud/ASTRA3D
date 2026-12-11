"""The operation contract shared by the planner and the Blender executor.

The backend never talks to ``bpy``. It emits steps described here, the add-on
validates the same schema before touching the scene, and the add-on exposes
``/api/agent/schema`` parity so a version mismatch is caught instead of ignored.

Every op is either implemented in the add-on (`executor: blender`) or is a
request for a backend generation job (`executor: backend`).
"""

from __future__ import annotations

BLUEPRINTS = [
    "humanoid",
    "sword",
    "dagger",
    "shield",
    "helmet",
    "armor",
    "cape",
    "temple",
    "pillar",
    "statue",
    "stairs",
    "rock",
    "tree",
    "crate",
    "barrel",
    "table",
    "chair",
    "wall",
    "tower",
    "primitive",
]

MATERIAL_PRESETS = [
    "silver", "steel", "gold", "brass", "bronze", "copper", "leather", "wood",
    "stone", "fabric", "skin", "glass", "ceramic", "carbon_fiber", "obsidian",
    "ice", "lava", "energy",
]

ANIMATION_CLIPS = ["idle", "walk", "run", "jump", "wave"]

MODIFIERS = ["BEVEL", "SUBSURF", "DECIMATE", "SOLIDIFY", "MIRROR", "REMESH", "SMOOTH", "WELD"]

# param spec: name -> (python type name, constraints dict)
OP_SCHEMA: dict[str, dict] = {
    "build_blueprint": {
        "executor": "blender",
        "risk": "low",
        "required": ["blueprint"],
        "params": {
            "blueprint": ("str", {"enum": BLUEPRINTS}),
            "name": ("str", {"max_len": 60}),
            "params": ("dict", {}),
            "attach_to": ("str", {}),
            "location": ("list", {"len": 3}),
        },
    },
    "generate_asset": {
        "executor": "backend",
        "risk": "medium",
        "required": ["task"],
        "params": {
            "task": ("str", {"enum": ["image_to_3d", "text_to_3d"]}),
            "image_path": ("str", {}),
            "prompt": ("str", {}),
            "name": ("str", {"max_len": 60}),
            "model_id": ("str", {}),
            "resolution": ("int", {"min": 96, "max": 384}),
        },
    },
    "apply_material_preset": {
        "executor": "blender",
        "risk": "low",
        "required": ["target", "preset"],
        "params": {
            "target": ("str", {}),
            "preset": ("str", {"enum": MATERIAL_PRESETS}),
            "tweaks": ("dict", {}),
        },
    },
    "transform_object": {
        "executor": "blender",
        "risk": "low",
        "required": ["target"],
        "params": {
            "target": ("str", {}),
            "scale": ("list", {"len": 3}),
            "translate": ("list", {"len": 3}),
            "rotate_deg": ("list", {"len": 3}),
        },
    },
    "set_dimensions": {
        "executor": "blender",
        "risk": "low",
        "required": ["target", "dimensions"],
        "params": {"target": ("str", {}), "dimensions": ("list", {"len": 3})},
    },
    "snap_to_floor": {"executor": "blender", "risk": "low", "required": ["target"], "params": {"target": ("str", {})}},
    "duplicate_object": {
        "executor": "blender",
        "risk": "low",
        "required": ["target"],
        "params": {"target": ("str", {}), "name": ("str", {}), "offset": ("list", {"len": 3})},
    },
    "delete_object": {"executor": "blender", "risk": "high", "required": ["target"], "params": {"target": ("str", {})}},
    "rename_object": {
        "executor": "blender",
        "risk": "low",
        "required": ["target", "name"],
        "params": {"target": ("str", {}), "name": ("str", {"max_len": 60})},
    },
    "join_objects": {
        "executor": "blender",
        "risk": "medium",
        "required": ["targets"],
        "params": {"targets": ("list", {"min_len": 2}), "name": ("str", {})},
    },
    "add_modifier": {
        "executor": "blender",
        "risk": "low",
        "required": ["target", "modifier"],
        "params": {"target": ("str", {}), "modifier": ("str", {"enum": MODIFIERS}), "params": ("dict", {})},
    },
    "apply_modifier": {
        "executor": "blender",
        "risk": "medium",
        "required": ["target", "modifier"],
        "params": {"target": ("str", {}), "modifier": ("str", {})},
    },
    "uv_unwrap": {
        "executor": "blender",
        "risk": "low",
        "required": ["target"],
        "params": {
            "target": ("str", {}),
            "method": ("str", {"enum": ["smart", "cube", "sphere", "cylinder"]}),
            "angle_limit": ("float", {"min": 1, "max": 89}),
            "margin": ("float", {"min": 0, "max": 0.2}),
        },
    },
    "bake_vertex_colors": {
        "executor": "blender",
        "risk": "medium",
        "required": ["target"],
        "params": {
            "target": ("str", {}),
            "size": ("int", {"enum": [512, 1024, 2048, 4096]}),
            "uv_method": ("str", {"enum": ["smart", "cube", "sphere", "cylinder"]}),
        },
    },
    "rig_humanoid": {
        "executor": "blender",
        "risk": "medium",
        "required": ["target"],
        "params": {"target": ("str", {}), "style": ("str", {"enum": ["basic", "ik"]})},
    },
    "apply_animation": {
        "executor": "blender",
        "risk": "low",
        "required": ["target", "clip"],
        "params": {
            "target": ("str", {}),
            "clip": ("str", {"enum": ANIMATION_CLIPS}),
            "frames": ("int", {"min": 12, "max": 480}),
            "strength": ("float", {"min": 0.1, "max": 2.0}),
        },
    },
    "add_light": {
        "executor": "blender",
        "risk": "low",
        "required": ["light_type"],
        "params": {
            "light_type": ("str", {"enum": ["AREA", "SUN", "POINT", "SPOT"]}),
            "name": ("str", {}),
            "energy": ("float", {"min": 0, "max": 100000}),
            "color": ("list", {"len": 3}),
            "location": ("list", {"len": 3}),
        },
    },
    "add_camera": {
        "executor": "blender",
        "risk": "low",
        "required": [],
        "params": {
            "name": ("str", {}),
            "location": ("list", {"len": 3}),
            "look_at": ("list", {"len": 3}),
            "lens": ("float", {"min": 8, "max": 300}),
        },
    },
    "setup_lighting": {
        "executor": "blender",
        "risk": "low",
        "required": [],
        "params": {"mood": ("str", {"enum": ["cinematic", "studio", "sunset", "night", "neutral"]})},
    },
    "add_fog": {
        "executor": "blender",
        "risk": "low",
        "required": [],
        "params": {"density": ("float", {"min": 0.0, "max": 1.0})},
    },
    "set_render": {
        "executor": "blender",
        "risk": "low",
        "required": [],
        "params": {
            "engine": ("str", {"enum": ["BLENDER_EEVEE_NEXT", "CYCLES", "BLENDER_WORKBENCH"]}),
            "samples": ("int", {"min": 1, "max": 4096}),
            "resolution": ("list", {"len": 2}),
        },
    },
    "add_collection": {"executor": "blender", "risk": "low", "required": ["name"], "params": {"name": ("str", {"max_len": 60})}},
    "move_to_collection": {
        "executor": "blender",
        "risk": "low",
        "required": ["target", "collection"],
        "params": {"target": ("str", {}), "collection": ("str", {})},
    },
    "boolean_op": {
        "executor": "blender",
        "risk": "high",
        "required": ["target", "operand", "mode"],
        "params": {
            "target": ("str", {}),
            "operand": ("str", {}),
            "mode": ("str", {"enum": ["UNION", "DIFFERENCE", "INTERSECT"]}),
            "apply": ("bool", {}),
        },
    },
    "mesh_repair": {"executor": "blender", "risk": "medium", "required": ["target"], "params": {"target": ("str", {})}},
    "recalc_normals": {"executor": "blender", "risk": "low", "required": ["target"], "params": {"target": ("str", {})}},
    "shade_smooth": {
        "executor": "blender",
        "risk": "low",
        "required": ["target"],
        "params": {"target": ("str", {}), "smooth": ("bool", {})},
    },
    "decimate": {
        "executor": "blender",
        "risk": "medium",
        "required": ["target"],
        "params": {"target": ("str", {}), "ratio": ("float", {"min": 0.02, "max": 1.0})},
    },
    "remesh": {
        "executor": "blender",
        "risk": "medium",
        "required": ["target"],
        "params": {"target": ("str", {}), "voxel_size": ("float", {"min": 0.002, "max": 0.5})},
    },
    "make_lod": {
        "executor": "blender",
        "risk": "low",
        "required": ["target"],
        "params": {"target": ("str", {}), "levels": ("list", {"min_len": 1})},
    },
    "select_object": {"executor": "blender", "risk": "low", "required": ["target"], "params": {"target": ("str", {}), "additive": ("bool", {})}},
    "validate_object": {"executor": "blender", "risk": "low", "required": ["target"], "params": {"target": ("str", {})}},
    "validate_scene": {"executor": "blender", "risk": "low", "required": [], "params": {}},
    "export_asset": {
        "executor": "blender",
        "risk": "low",
        "required": ["target", "format"],
        "params": {
            "target": ("str", {}),
            "format": ("str", {"enum": ["GLB", "GLTF", "OBJ", "FBX", "STL", "PLY", "BLEND"]}),
            "directory": ("str", {}),
        },
    },
    "render_preview": {
        "executor": "blender",
        "risk": "low",
        "required": [],
        "params": {"filepath": ("str", {}), "resolution": ("list", {"len": 2}), "samples": ("int", {"min": 1, "max": 512})},
    },
}

DESTRUCTIVE = {"delete_object", "join_objects", "boolean_op"}


def validate_step(step: dict) -> list[str]:
    """Returns a list of human-readable problems; empty means the step is sane."""
    problems: list[str] = []
    op = step.get("op")
    if not op:
        return ["step has no 'op'"]
    spec = OP_SCHEMA.get(op)
    if spec is None:
        return [f"unknown operation '{op}'"]

    params = step.get("params") or {}
    if not isinstance(params, dict):
        return [f"{op}: params must be an object"]

    for name in spec.get("required", []):
        if name not in params or params[name] in (None, ""):
            problems.append(f"{op}: missing required param '{name}'")

    for name, value in params.items():
        rule = spec["params"].get(name)
        if rule is None:
            problems.append(f"{op}: unknown param '{name}'")
            continue
        type_name, constraints = rule
        if not _type_ok(value, type_name):
            problems.append(f"{op}.{name}: expected {type_name}, got {type(value).__name__}")
            continue
        enum = constraints.get("enum")
        if enum and value not in enum:
            problems.append(f"{op}.{name}: '{value}' not in {enum}")
        if "min" in constraints and isinstance(value, (int, float)) and value < constraints["min"]:
            problems.append(f"{op}.{name}: {value} below minimum {constraints['min']}")
        if "max" in constraints and isinstance(value, (int, float)) and value > constraints["max"]:
            problems.append(f"{op}.{name}: {value} above maximum {constraints['max']}")
        if "len" in constraints and isinstance(value, (list, tuple)) and len(value) != constraints["len"]:
            problems.append(f"{op}.{name}: expected {constraints['len']} values, got {len(value)}")
        if "min_len" in constraints and isinstance(value, (list, tuple)) and len(value) < constraints["min_len"]:
            problems.append(f"{op}.{name}: needs at least {constraints['min_len']} entries")
        if "max_len" in constraints and isinstance(value, str) and len(value) > constraints["max_len"]:
            problems.append(f"{op}.{name}: longer than {constraints['max_len']} characters")
    return problems


def _type_ok(value, type_name: str) -> bool:
    if type_name == "str":
        return isinstance(value, str)
    if type_name == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "bool":
        return isinstance(value, bool)
    if type_name == "list":
        return isinstance(value, (list, tuple))
    if type_name == "dict":
        return isinstance(value, dict)
    return True


def schema_payload() -> dict:
    return {
        "operations": [
            {
                "op": op,
                "executor": spec["executor"],
                "risk": spec["risk"],
                "required": spec.get("required", []),
                "params": {k: {"type": v[0], **v[1]} for k, v in spec["params"].items()},
            }
            for op, spec in OP_SCHEMA.items()
        ],
        "blueprints": BLUEPRINTS,
        "material_presets": MATERIAL_PRESETS,
        "animation_clips": ANIMATION_CLIPS,
    }
