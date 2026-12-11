"""Target resolution against a live scene snapshot.

The agent never guesses silently: if the prompt says "the blade" and three
objects could be a blade, it returns ``ambiguous`` and the UI asks.
"""

from __future__ import annotations

import re

_GENERIC = {"object", "mesh", "thing", "it", "this", "that", "model", "asset"}


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def _score(query_tokens: list[str], obj: dict) -> tuple[int, str]:
    name_tokens = _tokens(obj.get("name", ""))
    type_tokens = _tokens(obj.get("type", ""))
    material_tokens = []
    for mat in obj.get("materials", []) or []:
        material_tokens.extend(_tokens(mat))

    name_lower = " ".join(name_tokens)
    best = 0
    how = ""

    if not query_tokens:
        return 0, ""

    query = " ".join(query_tokens)
    if query == name_lower:
        best, how = 100, "exact name"
    elif query and query in name_lower:
        best, how = 85, "name contains"
    elif any(tok in name_tokens for tok in query_tokens if len(tok) > 2):
        best, how = 70, "name token"
    elif any(tok in type_tokens for tok in query_tokens if len(tok) > 2):
        best, how = 45, "object type"
    elif any(tok in material_tokens for tok in query_tokens if len(tok) > 2):
        best, how = 35, "material name"
    return best, how


def resolve_target(hint: str | None, scene: dict) -> dict:
    objects = scene.get("objects", [])
    active = scene.get("active")
    selected = scene.get("selected", []) or []

    if not objects:
        return {"name": None, "reason": "scene has no objects", "ambiguous": False, "candidates": []}

    query_tokens = [t for t in _tokens(hint or "") if t not in _GENERIC]

    if query_tokens:
        scored = []
        for obj in objects:
            score, how = _score(query_tokens, obj)
            if score:
                scored.append({"name": obj["name"], "score": score, "matched_by": how})

        if scored:
            scored.sort(key=lambda row: row["score"], reverse=True)
            top = scored[0]
            tied = [row for row in scored if row["score"] == top["score"]]
            if len(tied) > 1:
                # an explicit selection breaks the tie, otherwise ask
                for row in tied:
                    if row["name"] == active:
                        return {**row, "reason": "active object among equally likely matches", "ambiguous": False, "candidates": [r["name"] for r in tied]}
                return {
                    "name": None,
                    "reason": f"'{hint}' matches {len(tied)} objects",
                    "ambiguous": True,
                    "candidates": [r["name"] for r in tied],
                }
            return {**top, "reason": top["matched_by"], "ambiguous": False, "candidates": [r["name"] for r in scored]}

    if active:
        return {"name": active, "reason": "active object (no name match)", "ambiguous": False, "candidates": [], "matched_by": "active"}
    if len(selected) == 1:
        return {"name": selected[0], "reason": "single selected object", "ambiguous": False, "candidates": [], "matched_by": "selection"}
    if len(objects) == 1:
        return {"name": objects[0]["name"], "reason": "only object in scene", "ambiguous": False, "candidates": [], "matched_by": "only"}

    return {
        "name": None,
        "reason": f"cannot tell which object '{hint or 'you mean'}' refers to",
        "ambiguous": True,
        "candidates": [obj["name"] for obj in objects[:12]],
    }


def object_by_name(name: str | None, scene: dict) -> dict | None:
    if not name:
        return None
    for obj in scene.get("objects", []):
        if obj.get("name") == name:
            return obj
    return None


def scene_digest(scene: dict) -> str:
    objects = scene.get("objects", [])
    kind_counts: dict[str, int] = {}
    for obj in objects:
        kind_counts[obj.get("type", "?")] = kind_counts.get(obj.get("type", "?"), 0) + 1
    parts = [f"{count}×{kind}" for kind, count in sorted(kind_counts.items())]
    anim = sum(1 for obj in objects if obj.get("has_animation"))
    return (
        f"{len(objects)} objects ({', '.join(parts) or 'none'}), "
        f"{anim} animated, active={scene.get('active') or 'none'}"
    )
