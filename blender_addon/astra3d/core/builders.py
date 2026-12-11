"""Procedural blueprint builders.

These are *deliberate* procedural assets, not AI output, and they are reported as
such. They exist so the agent can assemble editable scenes and so every later
stage (materials, rigging, animation, LOD) has real geometry to work on.

All bmesh primitives are appended into one mesh with named vertex groups, so a
built character is immediately riggable and each limb stays selectable.
"""

from __future__ import annotations

import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector

from .materials import assign_material, build_material
from .utils import collection, link, unique_name

_FACE_TYPES = {"MESH"}


def _mat(location=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)) -> Matrix:
    return (
        Matrix.Translation(Vector(location))
        @ Matrix.Rotation(rotation[2], 4, "Z")
        @ Matrix.Rotation(rotation[1], 4, "Y")
        @ Matrix.Rotation(rotation[0], 4, "X")
        @ Matrix.Diagonal(Vector(scale).to_4d())
    )


class MeshBuilder:
    def __init__(self) -> None:
        self.bm = bmesh.new()
        self.parts: list[tuple[str, int, int]] = []

    # ------------------------------------------------------------ primitives
    def _add(self, name: str, verts, matrix: Matrix):
        bmesh.ops.transform(self.bm, matrix=matrix, verts=verts)
        start = len(self.bm.verts) - len(verts)
        self.parts.append((name, start, len(self.bm.verts)))
        return verts

    def sphere(self, name, radius=1.0, location=(0, 0, 0), scale=(1, 1, 1), rotation=(0, 0, 0), segments=24, rings=14):
        result = bmesh.ops.create_uvsphere(
            self.bm, u_segments=segments, v_segments=rings, radius=radius
        )
        return self._add(name, result["verts"], _mat(location, rotation, scale))

    def cylinder(self, name, radius=0.5, depth=1.0, radius_top=None, location=(0, 0, 0), rotation=(0, 0, 0), scale=(1, 1, 1), segments=24):
        top = radius if radius_top is None else radius_top
        result = bmesh.ops.create_cone(
            self.bm,
            cap_ends=True,
            cap_tris=False,
            segments=segments,
            radius1=radius,
            radius2=top,
            depth=depth,
        )
        return self._add(name, result["verts"], _mat(location, rotation, scale))

    def box(self, name, size=(1, 1, 1), location=(0, 0, 0), rotation=(0, 0, 0)):
        result = bmesh.ops.create_cube(self.bm, size=1.0)
        return self._add(name, result["verts"], _mat(location, rotation, size))

    def cone(self, name, radius1=0.5, radius2=0.0, depth=1.0, location=(0, 0, 0), rotation=(0, 0, 0), segments=24):
        result = bmesh.ops.create_cone(
            self.bm,
            cap_ends=True,
            cap_tris=True,
            segments=segments,
            radius1=radius1,
            radius2=radius2,
            depth=depth,
        )
        return self._add(name, result["verts"], _mat(location, rotation))

    def torus(self, name, major=1.0, minor=0.2, location=(0, 0, 0), rotation=(0, 0, 0), segments=32, minor_segments=12):
        ring_verts = []
        for i in range(segments):
            theta = 2 * math.pi * i / segments
            for j in range(minor_segments):
                phi = 2 * math.pi * j / minor_segments
                x = (major + minor * math.cos(phi)) * math.cos(theta)
                y = (major + minor * math.cos(phi)) * math.sin(theta)
                z = minor * math.sin(phi)
                ring_verts.append(self.bm.verts.new((x, y, z)))
        self.bm.verts.ensure_lookup_table()
        start_index = len(self.bm.verts) - len(ring_verts)
        faces = []
        for i in range(segments):
            for j in range(minor_segments):
                a = start_index + i * minor_segments + j
                b = start_index + i * minor_segments + (j + 1) % minor_segments
                c = start_index + ((i + 1) % segments) * minor_segments + (j + 1) % minor_segments
                d = start_index + ((i + 1) % segments) * minor_segments + j
                faces.append(self.bm.faces.new((self.bm.verts[a], self.bm.verts[b], self.bm.verts[c], self.bm.verts[d])))
        for vert in ring_verts:
            vert.co = _mat(location, rotation) @ vert.co
        self.parts.append((name, start_index, len(self.bm.verts)))
        return ring_verts

    def limb(self, name, start, end, radius_start, radius_end, segments=12):
        start_v, end_v = Vector(start), Vector(end)
        direction = end_v - start_v
        length = direction.length
        if length < 1e-6:
            raise ValueError(f"limb '{name}' has zero length")
        midpoint = (start_v + end_v) / 2
        quat = direction.to_track_quat("Z", "Y")
        result = bmesh.ops.create_cone(
            self.bm,
            cap_ends=True,
            cap_tris=False,
            segments=segments,
            radius1=radius_start,
            radius2=radius_end,
            depth=length,
        )
        matrix = Matrix.Translation(midpoint) @ quat.to_matrix().to_4x4()
        return self._add(name, result["verts"], matrix)

    # ------------------------------------------------------------ finish
    def finish(self, name: str, part_materials: dict[str, str], base_material: str = "stone",
               collection_name: str = "ASTRA3D", smooth: bool = True, subsurf: int = 0,
               bevel: float = 0.0) -> bpy.types.Object:
        bm = self.bm
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.verts.index_update()
        bm.faces.index_update()

        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()

        obj = bpy.data.objects.new(unique_name(name), mesh)
        link(obj, collection(collection_name))

        for part_name, start, end in self.parts:
            group = obj.vertex_groups.new(name=part_name)
            group.add(list(range(start, end)), 1.0, "REPLACE")

        # material slots from part->preset map
        presets = []
        for part_name, _, _ in self.parts:
            preset = part_materials.get(part_name, base_material)
            if preset not in presets:
                presets.append(preset)
        for preset in presets:
            mesh.materials.append(build_material(preset, name=f"ASTRA3D_{preset}"))
        preset_index = {preset: index for index, preset in enumerate(presets)}

        vertex_part = {}
        for part_name, start, end in self.parts:
            for index in range(start, end):
                vertex_part[index] = part_name

        for poly in mesh.polygons:
            part_name = vertex_part.get(poly.vertices[0], self.parts[0][0] if self.parts else "")
            preset = part_materials.get(part_name, base_material)
            poly.material_index = preset_index.get(preset, 0)
            poly.use_smooth = smooth

        if bevel > 0:
            modifier = obj.modifiers.new("ASTRA3D_Bevel", "BEVEL")
            modifier.width = bevel
            modifier.segments = 2
            modifier.limit_method = "ANGLE"
        if subsurf > 0:
            modifier = obj.modifiers.new("ASTRA3D_Subsurf", "SUBSURF")
            modifier.levels = subsurf
            modifier.render_levels = subsurf

        return obj


# --------------------------------------------------------------------- humanoid
BONE_PARTS = (
    "hips", "spine", "chest", "neck", "head",
    "shoulder.L", "upper_arm.L", "forearm.L", "hand.L",
    "shoulder.R", "upper_arm.R", "forearm.R", "hand.R",
    "thigh.L", "shin.L", "foot.L",
    "thigh.R", "shin.R", "foot.R",
)


def build_humanoid(name: str = "Character", height: float = 1.8, role: str = "character",
                   collection_name: str = "ASTRA3D") -> dict:
    H = max(0.4, float(height))
    b = MeshBuilder()

    hip_z = 0.50 * H
    chest_z = 0.74 * H
    shoulder_x = 0.115 * H
    shoulder_z = 0.815 * H
    elbow = (0.155 * H, 0.0, 0.655 * H)
    wrist = (0.175 * H, 0.0, 0.505 * H)
    knee = (0.058 * H, 0.0, 0.275 * H)
    ankle = (0.058 * H, 0.0, 0.05 * H)

    b.sphere("hips", radius=0.088 * H, location=(0, 0, hip_z), scale=(1.0, 0.72, 0.7))
    b.cylinder("spine", radius=0.082 * H, radius_top=0.098 * H, depth=0.16 * H,
               location=(0, 0, 0.615 * H), scale=(1.0, 0.66, 1.0))
    b.cylinder("chest", radius=0.10 * H, radius_top=0.112 * H, depth=0.15 * H,
               location=(0, 0, chest_z), scale=(1.0, 0.68, 1.0))
    b.cylinder("neck", radius=0.024 * H, depth=0.055 * H, location=(0, 0, 0.865 * H), segments=12)
    b.sphere("head", radius=0.072 * H, location=(0, 0.004 * H, 0.935 * H), scale=(0.92, 1.0, 1.16))

    for side, sign in (("L", 1.0), ("R", -1.0)):
        shoulder = (sign * shoulder_x, 0.0, shoulder_z)
        b.sphere(f"shoulder.{side}", radius=0.036 * H, location=shoulder, scale=(1.0, 0.9, 0.9))
        b.limb(f"upper_arm.{side}", shoulder, (sign * elbow[0], 0, elbow[2]), 0.032 * H, 0.026 * H)
        b.limb(f"forearm.{side}", (sign * elbow[0], 0, elbow[2]), (sign * wrist[0], 0, wrist[2]), 0.026 * H, 0.021 * H)
        b.sphere(f"hand.{side}", radius=0.028 * H, location=(sign * wrist[0], 0, wrist[2] - 0.012 * H),
                 scale=(0.8, 0.5, 1.35))

        hip = (sign * 0.055 * H, 0, hip_z - 0.02 * H)
        b.limb(f"thigh.{side}", hip, (sign * knee[0], 0, knee[2]), 0.05 * H, 0.038 * H)
        b.limb(f"shin.{side}", (sign * knee[0], 0, knee[2]), (sign * ankle[0], 0, ankle[2]), 0.036 * H, 0.028 * H)
        b.box(f"foot.{side}", size=(0.05 * H, 0.105 * H, 0.028 * H),
              location=(sign * 0.058 * H, 0.022 * H, 0.018 * H))

    materials = {
        "head": "skin", "neck": "skin",
        "hand.L": "skin", "hand.R": "skin",
        "hips": "fabric", "spine": "fabric", "chest": "fabric",
        "foot.L": "leather", "foot.R": "leather",
    }
    for side in ("L", "R"):
        materials[f"thigh.{side}"] = "fabric"
        materials[f"shin.{side}"] = "fabric"

    obj = b.finish(name, materials, base_material="fabric", collection_name=collection_name,
                   smooth=True, subsurf=1)
    obj["astra3d_blueprint"] = "humanoid"
    obj["astra3d_height"] = H
    return {"objects": [obj.name], "primary": obj.name, "parts": [p[0] for p in b.parts], "role": role}


# --------------------------------------------------------------------- weapons
def _parent_parts(parts: list[bpy.types.Object], root_name: str, col_name: str = "ASTRA3D") -> bpy.types.Object:
    root = bpy.data.objects.new(unique_name(root_name), None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 0.25
    link(root, collection(col_name))
    for part in parts:
        part.parent = root
    return root


def build_sword(name: str = "Sword", length: float = 1.0, collection_name: str = "ASTRA3D") -> dict:
    scale = max(0.2, float(length))
    parts = []

    b = MeshBuilder()
    b.box("Blade", size=(0.055 * scale, 0.012 * scale, 0.62 * scale), location=(0, 0, 0.40 * scale))
    blade = b.finish(f"{name}_Blade", {"blade": "steel"}, base_material="steel", bevel=0.004)
    # taper the tip: scale the top two verts toward the centre line
    for vert in blade.data.vertices:
        if vert.co.z > 0.6 * scale:
            vert.co.x *= 0.12
            vert.co.y *= 0.4
    parts.append(blade)

    b = MeshBuilder()
    b.box("Guard", size=(0.24 * scale, 0.032 * scale, 0.022 * scale), location=(0, 0, 0.075 * scale))
    b.sphere("GuardTipL", radius=0.022 * scale, location=(0.12 * scale, 0, 0.075 * scale))
    b.sphere("GuardTipR", radius=0.022 * scale, location=(-0.12 * scale, 0, 0.075 * scale))
    parts.append(b.finish(f"{name}_Guard", {}, base_material="silver", bevel=0.003))

    b = MeshBuilder()
    b.cylinder("Grip", radius=0.019 * scale, depth=0.17 * scale, location=(0, 0, -0.03 * scale))
    parts.append(b.finish(f"{name}_Grip", {"Grip": "leather"}, base_material="leather", subsurf=0))

    b = MeshBuilder()
    b.sphere("Pommel", radius=0.03 * scale, location=(0, 0, -0.125 * scale), scale=(1, 1, 0.85))
    parts.append(b.finish(f"{name}_Pommel", {}, base_material="silver"))

    root = _parent_parts(parts, name, collection_name)
    root["astra3d_blueprint"] = "sword"
    return {"objects": [root.name] + [p.name for p in parts], "primary": root.name,
            "parts": [p.name for p in parts]}


def build_dagger(name: str = "Dagger", collection_name: str = "ASTRA3D") -> dict:
    return build_sword(name, length=0.45, collection_name=collection_name)


def build_shield(name: str = "Shield", diameter: float = 0.7, collection_name: str = "ASTRA3D") -> dict:
    b = MeshBuilder()
    b.cylinder("Board", radius=diameter / 2, depth=0.05, location=(0, 0, 0.6), rotation=(math.pi / 2, 0, 0), segments=32)
    b.torus("Rim", major=diameter / 2 * 0.97, minor=0.018, location=(0, a := 0.0, 0.6), rotation=(math.pi / 2, 0, 0))
    b.sphere("Boss", radius=diameter * 0.11, location=(0, -0.035, 0.6), scale=(1, 0.6, 1))
    obj = b.finish(name, {"Rim": "steel", "Boss": "steel", "Board": "wood"}, base_material="wood",
                   bevel=0.008)
    obj["astra3d_blueprint"] = "shield"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Board", "Rim", "Boss"]}


def build_helmet(name: str = "Helmet", height: float = 1.8, collection_name: str = "ASTRA3D") -> dict:
    H = max(0.4, float(height))
    b = MeshBuilder()
    b.sphere("Shell", radius=0.078 * H, location=(0, 0.004 * H, 0.955 * H), scale=(1.0, 1.05, 1.1))
    b.cylinder("Crest", radius=0.006 * H, depth=0.09 * H, location=(0, 0.0, 1.02 * H), rotation=(0, math.pi / 2, 0))
    b.cylinder("Visor", radius=0.082 * H, depth=0.012 * H, location=(0, 0.0, 0.945 * H),
               scale=(1.0, 1.05, 1.0), segments=24)
    obj = b.finish(name, {"Crest": "silver"}, base_material="steel", subsurf=1)
    obj["astra3d_blueprint"] = "helmet"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Shell", "Crest", "Visor"]}


def build_armor(name: str = "Armor", height: float = 1.8, collection_name: str = "ASTRA3D") -> dict:
    H = max(0.4, float(height))
    b = MeshBuilder()
    b.cylinder("Cuirass", radius=0.107 * H, radius_top=0.118 * H, depth=0.24 * H,
               location=(0, 0, 0.71 * H), scale=(1.0, 0.72, 1.0), segments=28)
    b.sphere("PauldronL", radius=0.052 * H, location=(0.125 * H, 0, 0.815 * H), scale=(1.0, 0.9, 0.75))
    b.sphere("PauldronR", radius=0.052 * H, location=(-0.125 * H, 0, 0.815 * H), scale=(1.0, 0.9, 0.75))
    b.box("Belt", size=(0.19 * H, 0.105 * H, 0.032 * H), location=(0, 0, 0.565 * H))
    obj = b.finish(name, {"Belt": "leather", "Cuirass": "steel", "PauldronL": "steel", "PauldronR": "steel"},
                   base_material="steel", subsurf=1)
    solidify = obj.modifiers.new("ASTRA3D_Solidify", "SOLIDIFY")
    solidify.thickness = 0.012 * H
    obj["astra3d_blueprint"] = "armor"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Cuirass", "PauldronL", "PauldronR", "Belt"]}


def build_cape(name: str = "Cape", height: float = 1.8, collection_name: str = "ASTRA3D") -> dict:
    H = max(0.4, float(height))
    b = MeshBuilder()
    # a curved sheet: build a grid, then bend it away from the back
    bm = b.bm
    cols, rows = 12, 18
    grid = []
    width, drop = 0.34 * H, 0.95 * H
    for r in range(rows):
        row = []
        for c in range(cols):
            u = c / (cols - 1) - 0.5
            v = r / (rows - 1)
            y = 0.055 * H + 0.16 * H * (u * u) + 0.05 * H * v
            z = 0.85 * H - v * drop
            row.append(bm.verts.new((u * width, y, z)))
        grid.append(row)
    start = len(bm.verts) - cols * rows
    for r in range(rows - 1):
        for c in range(cols - 1):
            bm.faces.new((grid[r][c], grid[r][c + 1], grid[r + 1][c + 1], grid[r + 1][c]))
    b.parts.append(("Cape", start, len(bm.verts)))
    obj = b.finish(name, {}, base_material="fabric", smooth=True)
    solidify = obj.modifiers.new("ASTRA3D_Solidify", "SOLIDIFY")
    solidify.thickness = 0.006 * H
    obj["astra3d_blueprint"] = "cape"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Cape"]}


# --------------------------------------------------------------------- props
def build_crate(name="Crate", size=0.8, collection_name="ASTRA3D"):
    b = MeshBuilder()
    b.box("Box", size=(size, size, size), location=(0, 0, size / 2))
    plank = size * 0.08
    for offset in (-0.3, 0.3):
        b.box("PlankX", size=(size * 0.98, plank, plank), location=(0, offset * size, size * 0.98))
        b.box("PlankY", size=(plank, size * 0.98, plank), location=(offset * size, 0, size * 0.98))
    obj = b.finish(name, {"PlankX": "wood", "PlankY": "wood"}, base_material="wood", bevel=0.006)
    obj["astra3d_blueprint"] = "crate"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Box"]}


def build_barrel(name="Barrel", size=0.75, collection_name="ASTRA3D"):
    b = MeshBuilder()
    b.sphere("Body", radius=size / 2, location=(0, 0, size / 2), scale=(1, 1, 1.25))
    for z in (size * 0.28, size * 0.5, size * 0.72):
        b.torus("Hoop", major=size * 0.48, minor=size * 0.022, location=(0, 0, z))
    obj = b.finish(name, {"Hoop": "steel"}, base_material="wood", subsurf=1)
    obj["astra3d_blueprint"] = "barrel"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Body", "Hoop"]}


def build_table(name="Table", width=1.2, collection_name="ASTRA3D"):
    b = MeshBuilder()
    height, thickness = 0.75, 0.05
    b.box("Top", size=(width, width * 0.6, thickness), location=(0, 0, height))
    for sx in (-1, 1):
        for sy in (-1, 1):
            b.box("Leg", size=(0.07, 0.07, height - thickness),
                  location=(sx * (width / 2 - 0.08), sy * (width * 0.3 - 0.06), (height - thickness) / 2))
    obj = b.finish(name, {}, base_material="wood", bevel=0.004)
    obj["astra3d_blueprint"] = "table"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Top", "Leg"]}


def build_chair(name="Chair", collection_name="ASTRA3D"):
    b = MeshBuilder()
    b.box("Seat", size=(0.45, 0.45, 0.05), location=(0, 0, 0.45))
    b.box("Back", size=(0.45, 0.05, 0.5), location=(0, -0.2, 0.7))
    for sx in (-1, 1):
        for sy in (-1, 1):
            b.box("Leg", size=(0.05, 0.05, 0.45), location=(sx * 0.18, sy * 0.18, 0.225))
    obj = b.finish(name, {}, base_material="wood", bevel=0.004)
    obj["astra3d_blueprint"] = "chair"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Seat", "Back", "Leg"]}


def build_rock(name="Rock", size=1.2, seed=0, collection_name="ASTRA3D"):
    rng = random.Random(seed or 1)
    b = MeshBuilder()
    verts = b.sphere("Body", radius=size / 2, location=(0, 0, size * 0.32), segments=18, rings=12)
    for vert in verts:
        noise = 1.0 + rng.uniform(-0.22, 0.22)
        vert.co.x *= noise
        vert.co.y *= noise * rng.uniform(0.8, 1.05)
        vert.co.z *= noise * 0.85
    obj = b.finish(name, {}, base_material="stone", smooth=False)
    obj["astra3d_blueprint"] = "rock"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Body"]}


def build_tree(name="Tree", height=4.0, seed=0, collection_name="ASTRA3D"):
    rng = random.Random(seed or 2)
    b = MeshBuilder()
    trunk_h = height * 0.62
    b.cylinder("Trunk", radius=height * 0.045, radius_top=height * 0.028, depth=trunk_h,
               location=(0, 0, trunk_h / 2), segments=12)
    for index in range(4):
        angle = index * math.pi / 2 + rng.uniform(-0.4, 0.4)
        start = (0, 0, trunk_h * (0.6 + 0.1 * index))
        length = height * 0.22
        end = (math.cos(angle) * length, math.sin(angle) * length, trunk_h + length * 0.7)
        b.limb("Branch", start, end, height * 0.02, height * 0.008, segments=8)
    for index in range(3):
        radius = height * (0.22 - index * 0.04)
        b.sphere("Canopy", radius=radius,
                 location=(rng.uniform(-0.2, 0.2) * height, rng.uniform(-0.2, 0.2) * height, trunk_h + radius * 0.55 + index * height * 0.09),
                 scale=(1.1, 1.1, 0.8), segments=16, rings=10)
    obj = b.finish(name, {"Trunk": "wood", "Branch": "wood"}, base_material="fabric", subsurf=1)
    obj.data.materials.clear()
    bark = build_material("wood", name="ASTRA3D_bark")
    leaves = build_material("fabric", {"tint": [0.10, 0.24, 0.09]}, name="ASTRA3D_leaves")
    obj.data.materials.append(bark)
    obj.data.materials.append(leaves)
    for poly in obj.data.polygons:
        part = next((p for p, a, e in b.parts if a <= poly.vertices[0] < e), "")
        poly.material_index = 0 if part in {"Trunk", "Branch"} else 1
    obj["astra3d_blueprint"] = "tree"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Trunk", "Canopy"]}


def build_wall(name="Wall", length=4.0, height=2.4, ruined=False, collection_name="ASTRA3D"):
    b = MeshBuilder()
    thickness = 0.35
    b.box("Wall", size=(length, thickness, height), location=(0, 0, height / 2))
    if ruined:
        b.box("Notch", size=(length * 0.3, thickness * 1.2, height * 0.22),
              location=(length * 0.2, 0, height * 0.95))
        b.box("Notch2", size=(length * 0.18, thickness * 1.2, height * 0.15),
              location=(-length * 0.3, 0, height * 0.9))
    obj = b.finish(name, {}, base_material="stone", bevel=0.01)
    obj["astra3d_blueprint"] = "wall"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Wall"]}


def build_pillar(name="Pillar", height=3.2, ruined=False, seed=0, collection_name="ASTRA3D"):
    rng = random.Random(seed or 3)
    b = MeshBuilder()
    radius = height * 0.075
    b.box("Base", size=(radius * 3.0, radius * 3.0, height * 0.07), location=(0, 0, height * 0.035))
    shaft_h = height * 0.78 if not ruined else height * rng.uniform(0.45, 0.7)
    b.cylinder("Shaft", radius=radius, radius_top=radius * 0.88, depth=shaft_h,
               location=(0, 0, height * 0.07 + shaft_h / 2), segments=20)
    for index in range(8):
        b.cylinder("Flute", radius=radius * 0.1, depth=shaft_h * 0.98,
                   location=(math.cos(index * math.pi / 4) * radius * 0.92,
                             math.sin(index * math.pi / 4) * radius * 0.92,
                             height * 0.07 + shaft_h / 2), segments=6)
    if not ruined:
        b.box("Capital", size=(radius * 3.2, radius * 3.2, height * 0.06),
              location=(0, 0, height * 0.07 + shaft_h + height * 0.03))
    else:
        b.box("Broken", size=(radius * 2.2, radius * 1.4, height * 0.04),
              location=(radius * 0.3, 0, height * 0.07 + shaft_h))
    obj = b.finish(name, {}, base_material="stone", bevel=0.01)
    obj["astra3d_blueprint"] = "pillar"
    obj["astra3d_ruined"] = ruined
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Base", "Shaft", "Capital"]}


def build_stairs(name="Stairs", steps=6, width=2.0, rise=0.18, run=0.3, collection_name="ASTRA3D"):
    b = MeshBuilder()
    for index in range(int(steps)):
        b.box("Step", size=(width, run, rise),
              location=(0, -index * run, rise / 2 + index * rise))
    obj = b.finish(name, {}, base_material="stone", bevel=0.01)
    obj["astra3d_blueprint"] = "stairs"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Step"]}


def build_tower(name="Tower", height=6.0, collection_name="ASTRA3D"):
    b = MeshBuilder()
    radius = height * 0.16
    b.cylinder("Body", radius=radius, radius_top=radius * 0.92, depth=height,
               location=(0, 0, height / 2), segments=24)
    for index in range(8):
        angle = index * math.pi / 4
        b.box("Merlon", size=(radius * 0.35, radius * 0.35, height * 0.06),
              location=(math.cos(angle) * radius * 0.9, math.sin(angle) * radius * 0.9, height * 0.98))
    b.box("Door", size=(radius * 0.5, radius * 0.2, height * 0.22), location=(0, -radius * 0.95, height * 0.11))
    obj = b.finish(name, {"Door": "wood"}, base_material="stone", bevel=0.02)
    obj["astra3d_blueprint"] = "tower"
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Body", "Merlon"]}


def build_temple(name="Temple", ruined=True, collection_name="ASTRA3D"):
    parts = []
    b = MeshBuilder()
    b.box("Floor", size=(9.0, 9.0, 0.35), location=(0, 0, 0.175))
    b.box("Plinth", size=(11.0, 11.0, 0.12), location=(0, 0, 0.06))
    parts.append(b.finish(f"{name}_Floor", {}, base_material="stone", bevel=0.02).name)

    offsets = [(-3.2, -3.2), (3.2, -3.2), (-3.2, 3.2), (3.2, 3.2)]
    for index, (x, y) in enumerate(offsets):
        pillar = build_pillar(f"{name}_Pillar{index + 1}", height=3.4, ruined=ruined and index % 2 == 1,
                              seed=index, collection_name=collection_name)
        obj = bpy.data.objects[pillar["primary"]]
        obj.location = (x, y, 0.35)
        parts.append(pillar["primary"])

    b = MeshBuilder()
    b.box("Lintel", size=(7.4, 0.5, 0.4), location=(0, -3.2, 3.9))
    b.box("LintelBack", size=(7.4, 0.5, 0.4), location=(0, 3.2, 3.9))
    parts.append(b.finish(f"{name}_Lintel", {}, base_material="stone", bevel=0.02).name)

    stairs = build_stairs(f"{name}_Stairs", steps=5, width=3.2, collection_name=collection_name)
    stairs_obj = bpy.data.objects[stairs["primary"]]
    stairs_obj.location = (0, -5.4, 0)
    parts.append(stairs["primary"])

    statue = build_statue(f"{name}_Statue", height=2.2, collection_name=collection_name)
    statue_obj = bpy.data.objects[statue["primary"]]
    statue_obj.location = (3.0, 1.6, 0.35)
    parts.append(statue["primary"])

    root = _parent_parts([bpy.data.objects[p] for p in parts], name, collection_name)
    root["astra3d_blueprint"] = "temple"
    return {"objects": [root.name] + parts, "primary": root.name, "parts": parts}


def build_statue(name="Statue", height=2.2, collection_name="ASTRA3D"):
    body = build_humanoid(name, height=height * 0.82, role="statue", collection_name=collection_name)
    obj = bpy.data.objects[body["primary"]]
    assign_material(obj, build_material("stone", name="ASTRA3D_statue_stone"))
    b = MeshBuilder()
    b.box("Base", size=(height * 0.34, height * 0.34, height * 0.12), location=(0, 0, height * 0.06))
    base = b.finish(f"{name}_Base", {}, base_material="stone", bevel=0.02)
    obj.parent = base
    obj.location = (0, 0, height * 0.12)
    base["astra3d_blueprint"] = "statue"
    return {"objects": [base.name, obj.name], "primary": base.name, "parts": [obj.name]}


def build_primitive(name="Primitive", kind="cube", size=1.0, collection_name="ASTRA3D"):
    b = MeshBuilder()
    if kind == "cube":
        b.box("Body", size=(size, size, size), location=(0, 0, size / 2))
    elif kind == "sphere":
        b.sphere("Body", radius=size / 2, location=(0, 0, size / 2), segments=32, rings=20)
    elif kind == "cylinder":
        b.cylinder("Body", radius=size / 2, depth=size, location=(0, 0, size / 2), segments=32)
    elif kind == "cone":
        b.cone("Body", radius1=size / 2, radius2=0, depth=size, location=(0, 0, size / 2), segments=32)
    elif kind == "torus":
        b.torus("Body", major=size / 2, minor=size * 0.14, location=(0, 0, size / 2))
    elif kind == "plane":
        b.box("Body", size=(size, size, 0.005), location=(0, 0, 0.0))
    else:
        raise ValueError(f"unknown primitive kind '{kind}'")
    obj = b.finish(name, {}, base_material="steel", subsurf=1 if kind == "sphere" else 0)
    obj["astra3d_blueprint"] = "primitive"
    obj["astra3d_primitive"] = kind
    return {"objects": [obj.name], "primary": obj.name, "parts": ["Body"]}


BUILDERS = {
    "humanoid": build_humanoid,
    "sword": build_sword,
    "dagger": build_dagger,
    "shield": build_shield,
    "helmet": build_helmet,
    "armor": build_armor,
    "cape": build_cape,
    "crate": build_crate,
    "barrel": build_barrel,
    "table": build_table,
    "chair": build_chair,
    "rock": build_rock,
    "tree": build_tree,
    "wall": build_wall,
    "pillar": build_pillar,
    "stairs": build_stairs,
    "tower": build_tower,
    "temple": build_temple,
    "statue": build_statue,
    "primitive": build_primitive,
}


def build(blueprint: str, name: str, params: dict | None = None, location=None,
          attach_to: str | None = None, collection_name: str = "ASTRA3D") -> dict:
    import inspect

    params = dict(params or {})
    if blueprint not in BUILDERS:
        raise ValueError(f"unknown blueprint '{blueprint}'")
    if blueprint == "primitive":
        params.setdefault("kind", "cube")

    uniform_scale = float(params.pop("scale", 1.0) or 1.0)
    if "height" in params:
        params["height"] = float(params["height"])
    elif uniform_scale != 1.0 and blueprint == "humanoid":
        params["height"] = 1.8 * uniform_scale

    accepted = set(inspect.signature(BUILDERS[blueprint]).parameters)
    ignored = sorted(key for key in params if key not in accepted)
    params = {key: value for key, value in params.items() if key in accepted}

    result = BUILDERS[blueprint](name=name, **params)
    primary = bpy.data.objects[result["primary"]]

    if uniform_scale != 1.0 and blueprint != "humanoid":
        primary.scale = [value * uniform_scale for value in primary.scale]

    if location:
        primary.location = tuple(float(v) for v in location)

    if ignored:
        result["ignored_params"] = ignored

    if attach_to:
        host = bpy.data.objects.get(attach_to)
        if host is None:
            raise RuntimeError(f"cannot attach to '{attach_to}': object not found")
        host_height = float(host.get("astra3d_height") or host.dimensions.z or 1.8)
        primary.parent = host
        primary.matrix_parent_inverse = host.matrix_world.inverted()
        if blueprint in {"helmet", "armor", "cape"}:
            primary.location = (0, 0, 0)
            if host.matrix_world.to_scale().z not in (0, 1):
                pass
        result["attached_to"] = host.name
        result["host_height"] = host_height

    return result
