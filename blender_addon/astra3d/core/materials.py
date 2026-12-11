"""PBR material library and shader-graph construction.

Every preset builds a real node tree: Principled BSDF driven by procedural
Variation → colour/roughness, plus a bump chain for surface detail. No textures
are fabricated — where a preset needs imagery it says so instead of pointing at a
missing file.
"""

from __future__ import annotations

import bpy

from .utils import principled_of, set_input

# base colour, metallic, roughness, ior, transmission, coat, emission, noise scale, bump
PRESETS: dict[str, dict] = {
    "silver": dict(color=(0.972, 0.960, 0.915), metallic=1.0, roughness=0.08, noise=3.0, bump=0.015),
    "steel": dict(color=(0.560, 0.570, 0.580), metallic=1.0, roughness=0.28, noise=5.0, bump=0.02),
    "gold": dict(color=(1.000, 0.766, 0.336), metallic=1.0, roughness=0.15, noise=3.5, bump=0.02),
    "brass": dict(color=(0.950, 0.780, 0.420), metallic=1.0, roughness=0.25, noise=6.0, bump=0.02),
    "bronze": dict(color=(0.710, 0.430, 0.220), metallic=1.0, roughness=0.32, noise=7.0, bump=0.03),
    "copper": dict(color=(0.950, 0.640, 0.540), metallic=1.0, roughness=0.22, noise=5.0, bump=0.02),
    "leather": dict(color=(0.180, 0.100, 0.060), metallic=0.0, roughness=0.65, noise=14.0, bump=0.12),
    "wood": dict(color=(0.280, 0.170, 0.090), metallic=0.0, roughness=0.55, noise=7.0, bump=0.08),
    "stone": dict(color=(0.320, 0.320, 0.310), metallic=0.0, roughness=0.82, noise=9.0, bump=0.25),
    "fabric": dict(color=(0.300, 0.120, 0.120), metallic=0.0, roughness=0.90, noise=60.0, bump=0.05),
    "skin": dict(color=(0.560, 0.380, 0.300), metallic=0.0, roughness=0.46, noise=25.0, bump=0.02, subsurface=0.12),
    "glass": dict(color=(0.950, 0.970, 0.980), metallic=0.0, roughness=0.03, ior=1.52, transmission=1.0, noise=1.0, bump=0.0),
    "ceramic": dict(color=(0.860, 0.850, 0.820), metallic=0.0, roughness=0.18, coat=0.45, noise=4.0, bump=0.01),
    "carbon_fiber": dict(color=(0.040, 0.040, 0.050), metallic=0.35, roughness=0.35, noise=90.0, bump=0.03),
    "obsidian": dict(color=(0.015, 0.015, 0.020), metallic=0.1, roughness=0.12, coat=0.6, noise=6.0, bump=0.02),
    "ice": dict(color=(0.750, 0.880, 0.950), metallic=0.0, roughness=0.10, ior=1.31, transmission=0.85, noise=8.0, bump=0.03),
    "lava": dict(color=(0.900, 0.250, 0.020), metallic=0.0, roughness=0.72, noise=18.0, bump=0.2, emission=(1.0, 0.25, 0.02), emission_strength=4.0),
    "energy": dict(color=(0.050, 0.700, 0.900), metallic=0.0, roughness=0.2, noise=2.0, bump=0.0, emission=(0.05, 0.8, 1.0), emission_strength=8.0),
}


def _scale_color(color: tuple[float, float, float], factor: float) -> tuple[float, float, float, float]:
    return (
        min(1.0, color[0] * factor),
        min(1.0, color[1] * factor),
        min(1.0, color[2] * factor),
        1.0,
    )


def build_material(preset: str, tweaks: dict | None = None, name: str | None = None) -> bpy.types.Material:
    tweaks = tweaks or {}
    if preset not in PRESETS:
        raise ValueError(f"unknown material preset '{preset}'")
    spec = dict(PRESETS[preset])

    if tweaks.get("tint"):
        spec["color"] = tuple(tweaks["tint"])[:3]
    if "roughness" in tweaks:
        spec["roughness"] = float(tweaks["roughness"])
    if "metallic_boost" in tweaks:
        spec["metallic"] = min(1.0, spec.get("metallic", 0.0) + float(tweaks["metallic_boost"]))
    if tweaks.get("aged"):
        spec["roughness"] = min(0.95, spec["roughness"] + 0.22)
        spec["bump"] = spec.get("bump", 0.05) * 1.6
    if tweaks.get("noise"):
        spec["noise"] = float(tweaks["noise"]) * 10.0
    if tweaks.get("scratches"):
        spec["noise"] = max(40.0, spec.get("noise", 5.0) * 4)
        spec["bump"] = spec.get("bump", 0.02) * 1.4

    material = bpy.data.materials.new(name=name or f"ASTRA3D_{preset}")
    material.use_nodes = True
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.clear()

    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (620, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (320, 0)
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

    set_input(bsdf, "Base Color", (*spec["color"], 1.0))
    set_input(bsdf, "Metallic", spec.get("metallic", 0.0))
    set_input(bsdf, "Roughness", spec.get("roughness", 0.5))
    if spec.get("ior"):
        set_input(bsdf, "IOR", spec["ior"])
    if spec.get("transmission"):
        set_input(bsdf, "Transmission Weight", spec["transmission"])
        set_input(bsdf, "Transmission", spec["transmission"])
    if spec.get("coat"):
        set_input(bsdf, "Coat Weight", spec["coat"])
    if spec.get("subsurface"):
        set_input(bsdf, "Subsurface Weight", spec["subsurface"])
    if spec.get("emission"):
        set_input(bsdf, "Emission Color", (*spec["emission"], 1.0))
        set_input(bsdf, "Emission Strength", spec.get("emission_strength", 1.0))

    coords = nodes.new("ShaderNodeTexCoord")
    coords.location = (-780, 0)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.location = (-600, 0)
    links.new(coords.outputs["Object"], mapping.inputs["Vector"])

    noise = nodes.new("ShaderNodeTexNoise")
    noise.location = (-400, 120)
    noise.inputs["Scale"].default_value = spec.get("noise", 6.0)
    noise.inputs["Detail"].default_value = 8.0 if tweaks.get("engraved") or tweaks.get("scratches") else 4.0
    noise.inputs["Roughness"].default_value = 0.6
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])

    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.location = (-120, 160)
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = _scale_color(spec["color"], 0.72)
    ramp.color_ramp.elements[1].position = 0.68
    ramp.color_ramp.elements[1].color = _scale_color(spec["color"], 1.12)
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    rough_ramp = nodes.new("ShaderNodeValToRGB")
    rough_ramp.location = (-120, -110)
    base_rough = spec.get("roughness", 0.5)
    rough_ramp.color_ramp.elements[0].position = 0.3
    rough_ramp.color_ramp.elements[0].color = (max(0.02, base_rough - 0.12),) * 3 + (1.0,)
    rough_ramp.color_ramp.elements[1].position = 0.75
    rough_ramp.color_ramp.elements[1].color = (min(0.98, base_rough + 0.18),) * 3 + (1.0,)
    links.new(noise.outputs["Fac"], rough_ramp.inputs["Fac"])
    links.new(rough_ramp.outputs["Color"], bsdf.inputs["Roughness"])

    bump_strength = spec.get("bump", 0.05)
    if tweaks.get("engraved"):
        voronoi = nodes.new("ShaderNodeTexVoronoi")
        voronoi.location = (-400, -220)
        voronoi.feature = "DISTANCE_TO_EDGE"
        voronoi.inputs["Scale"].default_value = 22.0
        links.new(mapping.outputs["Vector"], voronoi.inputs["Vector"])
        bump = nodes.new("ShaderNodeBump")
        bump.location = (60, -240)
        bump.inputs["Strength"].default_value = 0.35
        bump.inputs["Distance"].default_value = 0.02
        links.new(voronoi.outputs["Distance"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    elif bump_strength > 0:
        bump = nodes.new("ShaderNodeBump")
        bump.location = (60, -240)
        bump.inputs["Strength"].default_value = min(0.9, bump_strength)
        bump.inputs["Distance"].default_value = 0.05
        links.new(noise.outputs["Fac"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    material["astra3d_preset"] = preset
    material["astra3d_tweaks"] = str(tweaks)
    return material


def assign_material(obj: bpy.types.Object, material: bpy.types.Material, all_slots: bool = True) -> int:
    if obj.type not in {"MESH", "CURVE", "SURFACE"}:
        raise TypeError(f"{obj.name} is {obj.type}, materials only apply to mesh-like objects")
    if obj.data.materials is None:
        obj.data.materials.append(material)
        return 1
    if all_slots or len(obj.data.materials) == 0:
        obj.data.materials.clear()
        obj.data.materials.append(material)
        for poly in obj.data.polygons:
            poly.material_index = 0
        return len(obj.data.polygons)
    obj.data.materials[0] = material
    return 1


def material_report(obj: bpy.types.Object) -> dict:
    """Real checks on the shader graph, not just 'a material exists'."""
    result = {"object": obj.name, "slots": 0, "materials": [], "problems": [], "ok": True}
    if not hasattr(obj.data, "materials"):
        result["ok"] = False
        result["problems"].append(f"{obj.type} has no material slots")
        return result

    slots = [slot.material for slot in obj.material_slots if slot.material]
    result["slots"] = len(obj.material_slots)
    if not slots:
        result["ok"] = False
        result["problems"].append("no material assigned")
        return result

    for material in slots:
        entry = {"name": material.name, "nodes": 0, "images": [], "principled": False}
        if not material.use_nodes or material.node_tree is None:
            result["problems"].append(f"{material.name}: nodes disabled")
            result["ok"] = False
            result["materials"].append(entry)
            continue
        entry["nodes"] = len(material.node_tree.nodes)
        bsdf = principled_of(material)
        entry["principled"] = bsdf is not None
        if bsdf is None:
            result["problems"].append(f"{material.name}: no Principled BSDF")
            result["ok"] = False
        else:
            linked = [
                socket.name
                for socket in bsdf.inputs
                if socket.is_linked and socket.name in {"Base Color", "Normal", "Roughness", "Metallic"}
            ]
            entry["linked_inputs"] = linked
            if "normal" in [s.lower() for s in linked] and not any(
                node.type == "BUMP" for node in material.node_tree.nodes
            ):
                result["problems"].append(f"{material.name}: Normal is linked without a bump/normal source")

        for node in material.node_tree.nodes:
            if node.type == "TEX_IMAGE":
                image = node.image
                if image is None:
                    result["problems"].append(f"{material.name}: empty image node")
                    result["ok"] = False
                    continue
                filepath = bpy.path.abspath(image.filepath) if image.filepath else ""
                exists = bool(filepath) and __import__("pathlib").Path(filepath).is_file()
                entry["images"].append({"image": image.name, "path": filepath, "exists": exists, "size": list(image.size)})
                if not exists and image.source == "FILE":
                    result["problems"].append(f"{material.name}: texture file missing ({image.filepath})")
                    result["ok"] = False
        result["materials"].append(entry)

    return result


def preset_names() -> list[str]:
    return sorted(PRESETS)
