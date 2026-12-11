"""Deterministic prompt interpreter.

No LLM is bundled: a 6 GB laptop GPU cannot host a useful instruction-following
model next to TripoSR, and shipping a fake "AI brain" would be the exact thing
this project is supposed to avoid. This parser covers the vocabulary the product
documents, reports what it did not understand, and can be swapped for a local
OpenAI-compatible endpoint through ``ASTRA3D_LLM_URL`` (see ``llm.py``).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import lexicon as lx

ACTION_CREATE = "create"
ACTION_MODIFY = "modify"
ACTION_REMOVE = "remove"
ACTION_DUPLICATE = "duplicate"
ACTION_VALIDATE = "validate"
ACTION_EXPORT = "export"
ACTION_RENDER = "render"
ACTION_ANIMATE = "animate"

UNSUPPORTED = {
    "face": "facial sculpting/retargeting needs a dedicated face model; not implemented",
    "facial": "facial sculpting/retargeting needs a dedicated face model; not implemented",
    "expression": "facial expressions need shape keys from a face model; not implemented",
    "hair": "hair strands/grooming are not generated; only a solid hair cap is possible",
    "engrav": "engraved symbols are not generated as real geometry; material ageing is applied instead",
    "symbol": "symbol/runes are not generated as real geometry; material ageing is applied instead",
    "photoreal": "photoreal fidelity is bounded by the image-to-3D model, not by prompt wording",
    "retopolog": "automatic retopology is not implemented; decimation and quad remesh are",
    "multi-view": "multi-view fusion is not implemented; one reference image is used",
    "multiview": "multi-view fusion is not implemented; one reference image is used",
    "simulat": "cloth/hair simulation is not implemented",
}


@dataclass
class Intent:
    action: str
    prompt: str
    entities: list[dict] = field(default_factory=list)
    materials: list[dict] = field(default_factory=list)
    proportions: list[dict] = field(default_factory=list)
    animation: str | None = None
    rig: bool = False
    lighting: list[str] = field(default_factory=list)
    style: list[str] = field(default_factory=list)
    scale_hint: float | None = None
    target_hint: str | None = None
    wants_texture: bool = False
    unsupported: list[dict] = field(default_factory=list)
    matched_terms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _normalize(prompt: str) -> str:
    text = prompt.lower().replace("colour", "color").replace("armour", "armor")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9\-']+", text)


def _has_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", text) is not None


def _detect_action(text: str, words: list[str]) -> str:
    def any_in(bag: set[str]) -> bool:
        return any(_has_phrase(text, term) for term in bag)

    if any_in(lx.VERBS_REMOVE):
        return ACTION_REMOVE
    if any_in(lx.VERBS_VALIDATE):
        return ACTION_VALIDATE
    if any_in(lx.VERBS_EXPORT):
        return ACTION_EXPORT
    if any_in(lx.VERBS_RENDER):
        return ACTION_RENDER

    proportion_hit = any(_has_phrase(text, word) for word in lx.PROPORTION_WORDS)
    refers_to_existing = any(_has_phrase(text, word) for word in ("the ", "this ", "that ", "selected", "existing"))

    if "another version" in text or "variant" in text or "variation" in text:
        return ACTION_DUPLICATE
    if any_in(lx.VERBS_DUPLICATE) and not any_in(lx.VERBS_CREATE - {"add"}):
        return ACTION_DUPLICATE

    if proportion_hit and refers_to_existing:
        return ACTION_MODIFY
    if any_in(lx.VERBS_MODIFY):
        return ACTION_MODIFY
    if any_in(lx.VERBS_ANIMATE) and refers_to_existing:
        return ACTION_ANIMATE
    if any_in(lx.VERBS_CREATE):
        return ACTION_CREATE
    if proportion_hit:
        return ACTION_MODIFY
    if any_in(lx.VERBS_MATERIAL) and refers_to_existing:
        return ACTION_MODIFY
    return ACTION_MODIFY if refers_to_existing else ACTION_CREATE


def _detect_entities(text: str) -> list[dict]:
    found: list[tuple[int, int, dict]] = []
    taken: list[tuple[int, int]] = []

    for phrase in sorted(lx.BLUEPRINTS, key=len, reverse=True):
        for match in re.finditer(rf"(?<![a-z]){re.escape(phrase)}s?(?![a-z])", text):
            start, end = match.span()
            if any(start < t_end and end > t_start for t_start, t_end in taken):
                continue
            spec = lx.BLUEPRINTS[phrase]
            count = 1

            before = text[max(0, start - 24):start].strip().split()
            if before:
                last = before[-1]
                if last.isdigit():
                    count = max(1, min(24, int(last)))
                elif last in lx.NUMBER_WORDS:
                    count = lx.NUMBER_WORDS[last]
            plural = match.group(0).endswith("s") and phrase not in ("stairs", "steps")
            if plural and count == 1:
                count = 2

            taken.append((start, end))
            found.append(
                (
                    start,
                    end,
                    {
                        "phrase": phrase,
                        "blueprint": spec["blueprint"],
                        "params": dict(spec["params"]),
                        "count": count,
                        "span": [start, end],
                    },
                )
            )

    found.sort(key=lambda row: row[0])
    # the same blueprint twice in one sentence is one entity
    deduped: list[dict] = []
    seen: set[str] = set()
    for _, _, entity in found:
        key = entity["blueprint"]
        if key in seen and entity["blueprint"] != "primitive":
            continue
        seen.add(key)
        deduped.append(entity)
    return deduped


def _detect_materials(text: str) -> list[dict]:
    """Every material mention keeps its character span so the planner can bind
    "silver armor ... leather clothing" to the right object instead of the first."""
    hits: list[dict] = []
    for phrase in sorted(lx.MATERIAL_PRESETS, key=len, reverse=True):
        for match in re.finditer(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", text):
            if any(match.start() < h["span"][1] and match.end() > h["span"][0] for h in hits):
                continue
            tail = text[match.end():match.end() + 24].strip().split()
            hits.append(
                {
                    "phrase": phrase,
                    "preset": lx.MATERIAL_PRESETS[phrase],
                    "span": [match.start(), match.end()],
                    "qualifier": tail[0] if tail else "",
                }
            )
    hits.sort(key=lambda h: h["span"][0])

    global_tweaks: dict = {}
    for word, effect in lx.MATERIAL_QUALITY_WORDS.items():
        if _has_phrase(text, word):
            global_tweaks.update(effect)
            for hit in hits:
                hit.setdefault("tweaks", {}).update(effect)

    if hits:
        return hits

    color = None
    for word, rgb in lx.COLORS.items():
        if _has_phrase(text, word):
            color = list(rgb)
            break
    if color is not None or global_tweaks:
        return [{"phrase": "", "preset": None, "span": [0, 0], "tweaks": global_tweaks, "color": color}]
    return []


def _detect_proportions(text: str) -> list[dict]:
    hits = []
    for word, (kind, factor) in lx.PROPORTION_WORDS.items():
        if _has_phrase(text, word):
            hits.append({"word": word, "kind": kind, "factor": factor})
    return hits


def _detect_unsupported(text: str) -> list[dict]:
    out = []
    for stem, reason in UNSUPPORTED.items():
        if stem in text:
            out.append({"phrase": stem, "reason": reason})
    return out


def _target_hint(text: str, entities: list[dict]) -> str | None:
    """Pull the noun phrase the user pointed at ("the blade", "armor", ...)."""
    match = re.search(r"\b(?:the|this|that|selected|my)\s+([a-z0-9\-]+(?:\s+[a-z0-9\-]+)?)", text)
    if match:
        candidate = match.group(1)
        for entity in entities:
            if entity["phrase"] in candidate:
                return entity["phrase"]
        return candidate
    for word in lx.PART_WORDS:
        if _has_phrase(text, word):
            return word
    if entities:
        return entities[0]["phrase"]
    return None


def parse(prompt: str) -> Intent:
    text = _normalize(prompt)
    words = _words(text)
    action = _detect_action(text, words)
    entities = _detect_entities(text)

    materials = _detect_materials(text)
    proportions = _detect_proportions(text)
    animation = None
    for word, clip in lx.ANIMATIONS.items():
        if _has_phrase(text, word):
            animation = clip
            break

    lighting = sorted({mood for phrase, mood in lx.LIGHTING_WORDS.items() if _has_phrase(text, phrase)})
    style = sorted({word for word in lx.STYLE_WORDS if _has_phrase(text, word)})

    scale_hint = None
    for word, factor in lx.SIZE_WORDS.items():
        if _has_phrase(text, word):
            scale_hint = factor
            break

    rig = any(_has_phrase(text, word) for word in lx.RIG_WORDS)
    wants_texture = any(_has_phrase(text, word) for word in lx.TEXTURE_WORDS)

    if animation and action in (ACTION_CREATE, ACTION_MODIFY):
        if not rig and action == ACTION_CREATE:
            rig = True  # an animated character needs a rig first

    return Intent(
        action=action if action != ACTION_ANIMATE else ACTION_MODIFY,
        prompt=prompt,
        entities=entities,
        materials=materials,
        proportions=proportions,
        animation=animation,
        rig=rig,
        lighting=lighting,
        style=style,
        scale_hint=scale_hint,
        target_hint=_target_hint(text, entities),
        wants_texture=wants_texture,
        unsupported=_detect_unsupported(text),
        matched_terms=[e["phrase"] for e in entities]
        + [m["preset"] for m in materials if m.get("preset")]
        + ([animation] if animation else []),
    )
