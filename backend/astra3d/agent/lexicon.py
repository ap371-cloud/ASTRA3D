"""Keyword lexicons for the deterministic prompt interpreter.

This is deliberately data, not magic: every mapping here is something the planner
knows how to build. Anything the user asks for that is not in here lands in
``unresolved`` and gets reported honestly instead of silently ignored.
"""

from __future__ import annotations

# ---------------------------------------------------------------- blueprints
# multi-word keys are matched first by the interpreter
BLUEPRINTS = {
    "ancient temple": {"blueprint": "temple", "params": {"ruined": True}},
    "ruined temple": {"blueprint": "temple", "params": {"ruined": True}},
    "temple": {"blueprint": "temple", "params": {}},
    "pillar": {"blueprint": "pillar", "params": {}},
    "column": {"blueprint": "pillar", "params": {}},
    "statue": {"blueprint": "statue", "params": {}},
    "staircase": {"blueprint": "stairs", "params": {}},
    "stairs": {"blueprint": "stairs", "params": {}},
    "steps": {"blueprint": "stairs", "params": {}},
    "warrior": {"blueprint": "humanoid", "params": {"role": "warrior"}},
    "knight": {"blueprint": "humanoid", "params": {"role": "knight"}},
    "character": {"blueprint": "humanoid", "params": {"role": "character"}},
    "human": {"blueprint": "humanoid", "params": {"role": "human"}},
    "person": {"blueprint": "humanoid", "params": {"role": "human"}},
    "creature": {"blueprint": "humanoid", "params": {"role": "creature"}},
    "sword": {"blueprint": "sword", "params": {}},
    "blade": {"blueprint": "sword", "params": {}},
    "dagger": {"blueprint": "dagger", "params": {}},
    "shield": {"blueprint": "shield", "params": {}},
    "helmet": {"blueprint": "helmet", "params": {}},
    "armor": {"blueprint": "armor", "params": {}},
    "armour": {"blueprint": "armor", "params": {}},
    "cape": {"blueprint": "cape", "params": {}},
    "cloak": {"blueprint": "cape", "params": {}},
    "chair": {"blueprint": "chair", "params": {}},
    "table": {"blueprint": "table", "params": {}},
    "crate": {"blueprint": "crate", "params": {}},
    "barrel": {"blueprint": "barrel", "params": {}},
    "tree": {"blueprint": "tree", "params": {}},
    "rock": {"blueprint": "rock", "params": {}},
    "boulder": {"blueprint": "rock", "params": {}},
    "wall": {"blueprint": "wall", "params": {}},
    "tower": {"blueprint": "tower", "params": {}},
    "cube": {"blueprint": "primitive", "params": {"kind": "cube"}},
    "sphere": {"blueprint": "primitive", "params": {"kind": "sphere"}},
    "cylinder": {"blueprint": "primitive", "params": {"kind": "cylinder"}},
    "cone": {"blueprint": "primitive", "params": {"kind": "cone"}},
    "torus": {"blueprint": "primitive", "params": {"kind": "torus"}},
    "plane": {"blueprint": "primitive", "params": {"kind": "plane"}},
}

# ---------------------------------------------------------------- materials
MATERIAL_PRESETS = {
    "silver": "silver",
    "chrome": "silver",
    "steel": "steel",
    "iron": "steel",
    "gold": "gold",
    "brass": "brass",
    "bronze": "bronze",
    "copper": "copper",
    "leather": "leather",
    "wood": "wood",
    "oak": "wood",
    "stone": "stone",
    "marble": "stone",
    "granite": "stone",
    "fabric": "fabric",
    "cloth": "fabric",
    "silk": "fabric",
    "skin": "skin",
    "glass": "glass",
    "ceramic": "ceramic",
    "carbon fiber": "carbon_fiber",
    "obsidian": "obsidian",
    "ice": "ice",
    "lava": "lava",
    "energy": "energy",
}

MATERIAL_QUALITY_WORDS = {
    "polished": {"roughness": 0.15, "metallic_boost": 0.0},
    "shiny": {"roughness": 0.2},
    "matte": {"roughness": 0.75},
    "rough": {"roughness": 0.8},
    "worn": {"roughness": 0.6, "noise": 0.25},
    "weathered": {"roughness": 0.65, "noise": 0.3},
    "rusted": {"roughness": 0.7, "noise": 0.4, "tint": (0.32, 0.16, 0.07)},
    "engraved": {"engraved": True},
    "scratched": {"scratches": True},
    "ancient": {"aged": True},
    "realistic": {},
}

COLORS = {
    "dark": (0.06, 0.06, 0.07),
    "black": (0.02, 0.02, 0.02),
    "white": (0.92, 0.92, 0.9),
    "grey": (0.4, 0.4, 0.4),
    "gray": (0.4, 0.4, 0.4),
    "red": (0.45, 0.05, 0.05),
    "crimson": (0.5, 0.03, 0.08),
    "blue": (0.06, 0.15, 0.5),
    "green": (0.07, 0.3, 0.1),
    "purple": (0.25, 0.06, 0.4),
    "golden": (0.85, 0.62, 0.2),
    "brown": (0.25, 0.15, 0.08),
    "cyan": (0.05, 0.7, 0.8),
    "orange": (0.75, 0.35, 0.05),
}

# ---------------------------------------------------------------- modifiers
PROPORTION_WORDS = {
    "thinner": ("thin", 0.72),
    "slimmer": ("thin", 0.8),
    "fatter": ("thick", 1.3),
    "thicker": ("thick", 1.25),
    "longer": ("long", 1.3),
    "shorter": ("long", 0.75),
    "taller": ("tall", 1.25),
    "smaller": ("uniform", 0.8),
    "bigger": ("uniform", 1.25),
    "larger": ("uniform", 1.3),
    "wider": ("wide", 1.25),
    "narrower": ("wide", 0.78),
}

SIZE_WORDS = {"small": 0.6, "tiny": 0.35, "large": 1.6, "huge": 2.2, "massive": 2.8, "giant": 3.2}

ANIMATIONS = {
    "idle": "idle",
    "breathing": "idle",
    "stand": "idle",
    "walk": "walk",
    "walking": "walk",
    "run": "run",
    "running": "run",
    "jump": "jump",
    "jumping": "jump",
    "wave": "wave",
    "waving": "wave",
}

STYLE_WORDS = {"realistic", "stylized", "low poly", "lowpoly", "cartoon", "fantasy", "sci-fi", "scifi", "ancient", "ruined", "cinematic"}

LIGHTING_WORDS = {
    "cinematic lighting": "cinematic",
    "cinematic": "cinematic",
    "fog": "fog",
    "foggy": "fog",
    "atmospheric": "atmosphere",
    "moody": "atmosphere",
    "sunset": "sunset",
    "golden hour": "sunset",
    "night": "night",
    "dark": "night",
    "studio": "studio",
}

TEXTURE_WORDS = {
    "texture": True,
    "textures": True,
    "uv": True,
    "pbr": True,
    "bake": True,
}

RIG_WORDS = {"rig", "rigged", "rigging", "skinned", "skeleton", "armature", "pose"}

VERBS_CREATE = {"create", "make", "build", "generate", "add", "spawn", "model", "give"}
VERBS_MODIFY = {"change", "modify", "adjust", "fix", "improve", "refine", "update", "edit"}
VERBS_REMOVE = {"remove", "delete", "erase", "drop"}
VERBS_DUPLICATE = {"duplicate", "copy", "clone", "another version", "variant", "variation"}
VERBS_MATERIAL = {"texture", "material", "color", "colour", "paint"}
VERBS_ANIMATE = {"animate", "animation", "loop"}
VERBS_VALIDATE = {"validate", "check", "inspect", "verify", "diagnose"}
VERBS_EXPORT = {"export", "save", "glb", "gltf", "obj", "fbx", "stl"}
VERBS_RENDER = {"render", "preview", "turntable"}

# targets that exist only as a sub-part of a built object
PART_WORDS = {
    "blade": "blade",
    "hilt": "hilt",
    "handle": "hilt",
    "guard": "guard",
    "cape": "cape",
    "helmet": "helmet",
    "armor": "armor",
    "armour": "armor",
    "head": "head",
    "torso": "torso",
    "arm": "arm",
    "leg": "leg",
    "sword": "sword",
    "shield": "shield",
}

NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "a few": 3,
    "several": 4, "many": 6, "dozen": 12,
}
