"""Task planner: intent + scene snapshot -> validated operation steps.

Rules of the house:
  * every step targets an explicit object name, never "whatever is selected",
  * nothing destructive is scheduled without ``requires_confirmation``,
  * anything the interpreter could not express becomes a note or a question,
    never a silent no-op.
"""

from __future__ import annotations

import uuid

from . import operations
from .interpreter import Intent
from .scene import object_by_name, resolve_target

LAYOUT_GAP = 1.6
ATTACHMENTS = {"armor", "helmet", "cape"}
ENVIRONMENT = {"temple", "pillar", "statue", "stairs", "wall", "tower", "rock", "tree"}


def _step(op: str, label: str, **params) -> dict:
    return {"op": op, "label": label, "params": params, "risk": operations.OP_SCHEMA[op]["risk"]}


def _unique(base: str, existing: set[str]) -> str:
    name = base
    index = 2
    while name.lower() in {e.lower() for e in existing}:
        name = f"{base}_{index}"
        index += 1
    existing.add(name)
    return name


def _nearest_entity(material_span: list[int], entities: list[dict]) -> dict | None:
    if not entities:
        return None
    if material_span == [0, 0]:
        return entities[0]

    def distance(entity: dict) -> int:
        span = entity.get("span") or [0, 0]
        if span[0] >= material_span[1]:
            return span[0] - material_span[1]
        if material_span[0] >= span[1]:
            return material_span[0] - span[1]
        return 0

    return min(entities, key=distance)


def _proportion_scale(dimensions: list[float], kind: str, factor: float) -> list[float]:
    dims = list(dimensions or [1.0, 1.0, 1.0])
    scale = [1.0, 1.0, 1.0]
    if kind == "thin":
        axis = dims.index(min(dims))
    elif kind == "thick":
        axis = dims.index(min(dims))
    elif kind == "long":
        axis = dims.index(max(dims))
    elif kind == "tall":
        axis = 2
    elif kind == "wide":
        axis = 0 if dims[0] >= dims[1] else 1
    else:
        return [factor, factor, factor]
    scale[axis] = factor
    return [round(value, 4) for value in scale]


def _materials_note(intent: Intent) -> list[str]:
    return [f"{hit['phrase']}: {hit['reason']}" for hit in intent.unsupported]


def _lighting_steps(intent: Intent, steps: list[dict], own_light: bool) -> None:
    mood = None
    if "cinematic" in intent.lighting:
        mood = "cinematic"
    elif "sunset" in intent.lighting:
        mood = "sunset"
    elif "night" in intent.lighting:
        mood = "night"
    elif intent.lighting:
        mood = "cinematic"
    elif "cinematic" in intent.style:
        mood = "cinematic"

    if mood:
        steps.append(_step("setup_lighting", f"lighting: {mood}", mood=mood))
    if "fog" in intent.lighting or "atmosphere" in intent.lighting:
        steps.append(_step("add_fog", "atmospheric fog", density=0.35 if mood else 0.2))
    if mood and not own_light:
        steps.append(
            _step("add_camera", "camera framing", name="ASTRA3D_Camera", location=[4.2, -4.8, 2.6], look_at=[0, 0, 0.8], lens=50)
        )


CLOTHING_NOUNS = {"clothing", "clothes", "outfit", "body", "skin", "tunic", "straps", "boots", "gloves"}


def _material_owner(hit: dict, created: list[dict]) -> list[str]:
    qualifier = (hit.get("qualifier") or "").strip(". ,")
    if qualifier in CLOTHING_NOUNS:
        humanoid = next((c for c in created if c["blueprint"] == "humanoid"), None)
        if humanoid:
            return [humanoid["name"]]

    entity = _nearest_entity(hit["span"], [c["entity"] for c in created])
    if entity is None:
        return []
    matched = [c["name"] for c in created if c["entity"] is entity]
    return matched or [c["name"] for c in created]


def _create_plan(intent: Intent, scene: dict, existing: set[str]) -> dict:
    steps: list[dict] = []
    notes = _materials_note(intent)
    questions: list[dict] = []
    created: list[dict] = []

    scene_objects = scene.get("objects", [])
    scene_humanoid = next(
        (obj for obj in scene_objects if obj.get("type") == "MESH" and ("rig" in (obj.get("name", "").lower()) or obj.get("armature"))),
        None,
    )

    humanoid_entity = next((e for e in intent.entities if e["blueprint"] == "humanoid"), None)
    cursor_x = 0.0
    if scene_humanoid:
        cursor_x = 2.5

    for entity in intent.entities:
        blueprint = entity["blueprint"]
        base_name = entity["phrase"].replace(" ", "_").title().replace("_", "")
        params = dict(entity.get("params") or {})

        if blueprint in ATTACHMENTS:
            host = humanoid_entity["phrase"] if humanoid_entity else None
            host_name = None
            if host:
                host_name = next((c["name"] for c in created if c["blueprint"] == "humanoid"), None)
            if not host_name and scene_humanoid:
                host_name = scene_humanoid["name"]
            if not host_name:
                notes.append(f"{entity['phrase']}: no character in the scene to attach it to, building it standalone")
            name = _unique(base_name, existing)
            params["role"] = params.get("role", blueprint)
            step = _step("build_blueprint", f"{blueprint} → {host_name or 'standalone'}", blueprint=blueprint, name=name, params=params)
            if host_name:
                step["params"]["attach_to"] = host_name
            steps.append(step)
            created.append({"name": name, "blueprint": blueprint, "entity": entity})
            continue

        if blueprint == "humanoid":
            params.setdefault("role", "character")
            if intent.scale_hint:
                params["height"] = round(1.8 * intent.scale_hint, 2)
            if intent.animation:
                params["rigged"] = True
            name = _unique(base_name, existing)
            steps.append(
                _step("build_blueprint", f"{blueprint}: {entity['phrase']}", blueprint=blueprint, name=name, params=params, location=[0.0, 0.0, 0.0])
            )
            created.append({"name": name, "blueprint": blueprint, "entity": entity})
            continue

        if blueprint in ENVIRONMENT:
            name = _unique(base_name, existing)
            params.setdefault("ruined", "ruined" in intent.style or "ancient" in intent.style)
            steps.append(
                _step("build_blueprint", f"{blueprint}: {entity['phrase']}", blueprint=blueprint, name=name, params=params, location=[0.0, 0.0, 0.0])
            )
            created.append({"name": name, "blueprint": blueprint, "entity": entity})
            continue

        count = int(entity.get("count", 1))
        for index in range(count):
            name = _unique(base_name if count == 1 else f"{base_name}_{index + 1}", existing)
            cursor_x += LAYOUT_GAP if created else 0.0
            params.setdefault("role", blueprint)
            scale = intent.scale_hint or 1.0
            params["scale"] = round(scale, 3)
            steps.append(
                _step(
                    "build_blueprint",
                    f"{blueprint}: {entity['phrase']}" + (f" ({index + 1}/{count})" if count > 1 else ""),
                    blueprint=blueprint,
                    name=name,
                    params=params,
                    location=[cursor_x, 0.0, 0.0],
                )
            )
            created.append({"name": name, "blueprint": blueprint, "entity": entity})

    if not created:
        questions.append({"text": "I could not tell what to build from that prompt.", "candidates": list(operations.BLUEPRINTS)})
        return {"steps": steps, "notes": notes, "questions": questions, "created": created}

    # ---- materials bound to the nearest object mention
    for hit in intent.materials:
        targets = _material_owner(hit, created)
        if not targets or not hit.get("preset"):
            continue
        for target in targets:
            steps.append(
                _step(
                    "apply_material_preset",
                    f"material {hit['preset']} → {target}",
                    target=target,
                    preset=hit["preset"],
                    tweaks={**(hit.get("tweaks") or {}), **({"tint": hit.get("color")} if hit.get("color") else {})},
                )
            )

    # ---- rig + animation
    animatable = next((c for c in created if c["blueprint"] == "humanoid"), None) or (created[0] if len(created) == 1 else None)
    if intent.rig or intent.animation:
        if animatable is None:
            questions.append({"text": "Which object should be rigged?", "candidates": [c["name"] for c in created]})
        else:
            if intent.rig or intent.animation:
                steps.append(_step("rig_humanoid", f"rig {animatable['name']}", target=animatable["name"], style="basic"))
            if intent.animation:
                steps.append(
                    _step(
                        "apply_animation",
                        f"{intent.animation} animation → {animatable['name']}",
                        target=animatable["name"],
                        clip=intent.animation,
                        frames=96 if intent.animation == "idle" else 32,
                    )
                )

    # ---- texture stage for AI-generated or explicitly requested meshes
    if intent.wants_texture:
        steps.append(
            _step("uv_unwrap", f"UV unwrap {created[0]['name']}", target=created[0]["name"], method="smart", angle_limit=66.0)
        )
        steps.append(
            _step("bake_vertex_colors", f"bake vertex colours → texture on {created[0]['name']}", target=created[0]["name"], size=2048)
        )

    _lighting_steps(intent, steps, own_light=False)
    steps.append(_step("validate_scene", "validate scene"))
    return {"steps": steps, "notes": notes, "questions": questions, "created": created}


def _modify_plan(intent: Intent, scene: dict) -> dict:
    steps: list[dict] = []
    notes = _materials_note(intent)
    questions: list[dict] = []

    resolved = resolve_target(intent.target_hint, scene)
    if resolved.get("ambiguous"):
        questions.append(
            {
                "text": f"{resolved['reason']} — which one did you mean?",
                "candidates": resolved.get("candidates", []),
            }
        )
        return {"steps": steps, "notes": notes, "questions": questions, "created": []}

    target = resolved.get("name")
    if not target:
        questions.append({"text": "Which object should I change? Select it and retry.", "candidates": []})
        return {"steps": steps, "notes": notes, "questions": questions, "created": []}

    obj = object_by_name(target, scene) or {}
    dims = obj.get("dimensions") or [1.0, 1.0, 1.0]

    if intent.proportions:
        scale = [1.0, 1.0, 1.0]
        for prop in intent.proportions:
            local = _proportion_scale(dims, prop["kind"], prop["factor"])
            scale = [round(a * b, 4) for a, b in zip(scale, local)]
        steps.append(_step("transform_object", f"resize {target}", target=target, scale=scale))
        notes.append(f"applied {', '.join(p['word'] for p in intent.proportions)} as object scale {scale}")

    for hit in intent.materials:
        if not hit.get("preset"):
            continue
        steps.append(
            _step(
                "apply_material_preset",
                f"material {hit['preset']} → {target}",
                target=target,
                preset=hit["preset"],
                tweaks={**(hit.get("tweaks") or {}), **({"tint": hit.get("color")} if hit.get("color") else {})},
            )
        )

    for entity in intent.entities:
        if entity["blueprint"] in ATTACHMENTS:
            name = _unique(f"{entity['phrase'].replace(' ', '_').title().replace('_', '')}", {o["name"] for o in scene.get("objects", [])})
            steps.append(
                _step(
                    "build_blueprint",
                    f"attach {entity['blueprint']} → {target}",
                    blueprint=entity["blueprint"],
                    name=name,
                    params=dict(entity.get("params") or {}),
                    attach_to=target,
                )
            )

    if intent.animation:
        is_armature = obj.get("type") == "ARMATURE" or bool(obj.get("armature"))
        if not is_armature:
            steps.append(_step("rig_humanoid", f"rig {target} before animating", target=target, style="basic"))
        steps.append(
            _step("apply_animation", f"{intent.animation} → {target}", target=target, clip=intent.animation, frames=96 if intent.animation == "idle" else 32)
        )

    if intent.rig and not intent.animation:
        steps.append(_step("rig_humanoid", f"rig {target}", target=target, style="basic"))

    if intent.lighting:
        _lighting_steps(intent, steps, own_light=True)
    else:
        _lighting_steps(intent, steps, own_light=False)

    if intent.wants_texture:
        steps.append(_step("uv_unwrap", f"UV unwrap {target}", target=target, method="smart", angle_limit=66.0))
        steps.append(_step("bake_vertex_colors", f"bake vertex colours → texture on {target}", target=target, size=2048))

    if not steps and not notes:
        notes.append(
            "I understood the request but none of the supported operations apply. "
            "Supported right now: proportions, PBR materials, parts (armor/helmet/cape), "
            "rigging, animation, lighting, UV/bake, duplicate, delete, validate, export."
        )

    steps.append(_step("validate_object", f"validate {target}", target=target))
    return {"steps": steps, "notes": notes, "questions": questions, "created": []}


def _duplicate_plan(intent: Intent, scene: dict) -> dict:
    resolved = resolve_target(intent.target_hint, scene)
    if resolved.get("ambiguous") or not resolved.get("name"):
        return {
            "steps": [],
            "notes": [],
            "questions": [{"text": resolved.get("reason", "which object?"), "candidates": resolved.get("candidates", [])}],
            "created": [],
        }
    target = resolved["name"]
    name = _unique(f"{target}_variant", {o["name"] for o in scene.get("objects", [])})
    steps = [
        _step("duplicate_object", f"duplicate {target}", target=target, name=name, offset=[1.5, 0.0, 0.0]),
        _step("validate_object", f"validate {name}", target=name),
    ]
    return {"steps": steps, "notes": [], "questions": [], "created": []}


def _remove_plan(intent: Intent, scene: dict) -> dict:
    resolved = resolve_target(intent.target_hint, scene)
    if resolved.get("ambiguous") or not resolved.get("name"):
        return {
            "steps": [],
            "notes": [],
            "questions": [{"text": resolved.get("reason", "which object should be deleted?"), "candidates": resolved.get("candidates", [])}],
            "created": [],
        }
    return {
        "steps": [_step("delete_object", f"delete {resolved['name']}", target=resolved["name"])],
        "notes": [],
        "questions": [],
        "created": [],
    }


def _validate_plan(intent: Intent, scene: dict) -> dict:
    resolved = resolve_target(intent.target_hint, scene)
    if resolved.get("name") and not resolved.get("ambiguous"):
        steps = [_step("validate_object", f"validate {resolved['name']}", target=resolved["name"])]
    else:
        steps = [_step("validate_scene", "validate whole scene")]
    return {"steps": steps, "notes": [], "questions": [], "created": []}


def _export_plan(intent: Intent, scene: dict) -> dict:
    resolved = resolve_target(intent.target_hint, scene)
    if not resolved.get("name"):
        return {
            "steps": [],
            "notes": [],
            "questions": [{"text": "Which object should be exported?", "candidates": resolved.get("candidates", [])}],
            "created": [],
        }
    prompt = intent.prompt.lower()
    fmt = next((f for f in ("glb", "gltf", "obj", "fbx", "stl", "ply", "blend") if f in prompt), "glb")
    steps = [_step("export_asset", f"export {resolved['name']} as {fmt.upper()}", target=resolved["name"], format=fmt.upper())]
    return {"steps": steps, "notes": ["FBX in Blender 5.x needs the bundled FBX I/O; if it is disabled the export will fail loudly."], "questions": [], "created": []}


def _render_plan(intent: Intent, scene: dict) -> dict:
    steps = []
    if not scene.get("cameras"):
        steps.append(_step("add_camera", "camera for preview", name="ASTRA3D_Camera", location=[4.2, -4.8, 2.6], look_at=[0, 0, 0.8], lens=50))
    steps.append(_step("render_preview", "render preview", resolution=[1024, 1024], samples=32))
    return {"steps": steps, "notes": [], "questions": [], "created": []}


def build_plan(intent: Intent, scene: dict) -> dict:
    scene = scene or {}
    existing = {obj.get("name", "") for obj in scene.get("objects", [])}

    if intent.action == "create":
        body = _create_plan(intent, scene, existing)
    elif intent.action == "modify":
        body = _modify_plan(intent, scene)
    elif intent.action == "duplicate":
        body = _duplicate_plan(intent, scene)
    elif intent.action == "remove":
        body = _remove_plan(intent, scene)
    elif intent.action == "validate":
        body = _validate_plan(intent, scene)
    elif intent.action == "export":
        body = _export_plan(intent, scene)
    elif intent.action == "render":
        body = _render_plan(intent, scene)
    else:
        body = {"steps": [], "notes": [f"unsupported action '{intent.action}'"], "questions": [], "created": []}

    steps = body["steps"]
    problems: list[str] = []
    for step in steps:
        problems.extend(operations.validate_step(step))

    summary_parts = [f"{len(steps)} step(s) for '{intent.prompt.strip()[:80]}'"]
    if body["questions"]:
        summary_parts.append(f"{len(body['questions'])} question(s) pending")
    if problems:
        summary_parts.append(f"{len(problems)} schema problem(s) — plan not executable")

    return {
        "plan_id": uuid.uuid4().hex[:12],
        "action": intent.action,
        "prompt": intent.prompt,
        "summary": "; ".join(summary_parts),
        "steps": steps,
        "notes": body["notes"],
        "questions": body["questions"],
        "unsupported": intent.unsupported,
        "requires_confirmation": any(step["op"] in operations.DESTRUCTIVE for step in steps),
        "schema_problems": problems,
        "executable": not problems and not body["questions"],
        "intent": intent.to_dict(),
    }
