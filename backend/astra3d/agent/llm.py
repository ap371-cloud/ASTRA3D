"""Optional local-LLM interpretation.

If the user runs a local OpenAI-compatible server (llama.cpp ``--server``, Ollama,
LM Studio, vLLM), setting ``ASTRA3D_LLM_URL`` lets ASTRA3D ask it for a JSON
intent instead of the deterministic parser. The response is validated against the
same lexicon/operation schema, so a hallucinated blueprint is rejected rather than
executed, and any failure falls back to the deterministic parser.

Nothing here is required and nothing leaves 127.0.0.1 unless the user points the
URL elsewhere on purpose.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request

from . import lexicon as lx
from .interpreter import Intent, parse

log = logging.getLogger(__name__)

PROMPT = """You convert Blender scene requests into JSON. Reply with JSON only.
Schema:
{"action":"create|modify|remove|duplicate|validate|export|render",
 "entities":[{"blueprint":"%s","name":"%s","count":1}],
 "materials":[{"preset":"%s","target":""}],
 "animation":"%s|null","rig":true|false,
 "proportions":[{"kind":"thin|thick|long|tall|wide|uniform","factor":1.0}],
 "lighting":["cinematic|fog|sunset|night"]}
User request: %s"""


def llm_available() -> bool:
    return bool(os.environ.get("ASTRA3D_LLM_URL"))


def _call_llm(prompt: str) -> dict | None:
    url = os.environ["ASTRA3D_LLM_URL"].rstrip("/")
    model = os.environ.get("ASTRA3D_LLM_MODEL", "local")
    blueprint_list = "|".join(sorted({b["blueprint"] for b in lx.BLUEPRINTS.values()}))
    preset_list = "|".join(sorted(set(lx.MATERIAL_PRESETS.values())))
    clip_list = "|".join(sorted(set(lx.ANIMATIONS.values())))
    body = json.dumps(
        {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": PROMPT % (blueprint_list, "", preset_list, clip_list, prompt),
                }
            ],
            "temperature": 0.1,
            "max_tokens": 512,
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        f"{url}/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            payload = json.loads(response.read().decode("utf-8"))
        text = payload["choices"][0]["message"]["content"].strip()
    except Exception as exc:  # noqa: BLE001 - any failure means "use the parser"
        log.warning("local LLM unavailable (%s); falling back to deterministic parser", exc)
        return None

    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        log.warning("local LLM returned no JSON object")
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        log.warning("local LLM JSON invalid: %s", exc)
        return None


def _sanitize(raw: dict, prompt: str) -> Intent | None:
    allowed_blueprints = {spec["blueprint"] for spec in lx.BLUEPRINTS.values()}
    allowed_presets = set(lx.MATERIAL_PRESETS.values())
    allowed_clips = set(lx.ANIMATIONS.values())

    entities = []
    for entity in raw.get("entities", []) or []:
        blueprint = entity.get("blueprint")
        if blueprint not in allowed_blueprints:
            log.warning("LLM proposed unsupported blueprint %r — dropped", blueprint)
            continue
        entities.append(
            {
                "phrase": entity.get("name") or blueprint,
                "blueprint": blueprint,
                "params": {},
                "count": max(1, int(entity.get("count", 1))),
                "span": [0, 0],
            }
        )

    materials = []
    for hit in raw.get("materials", []) or []:
        preset = hit.get("preset")
        if preset not in allowed_presets:
            continue
        materials.append({"phrase": preset, "preset": preset, "span": [0, 0], "tweaks": {}})

    animation = raw.get("animation")
    if animation not in allowed_clips:
        animation = None

    action = raw.get("action", "create")
    if action not in {"create", "modify", "remove", "duplicate", "validate", "export", "render"}:
        action = "create"

    proportions = []
    for prop in raw.get("proportions", []) or []:
        kind = prop.get("kind")
        if kind not in {"thin", "thick", "long", "tall", "wide", "uniform"}:
            continue
        proportions.append({"word": kind, "kind": kind, "factor": float(prop.get("factor", 1.2))})

    if not entities and action in {"create", "modify"}:
        return None

    base = parse(prompt)
    return Intent(
        action=action,
        prompt=prompt,
        entities=entities or base.entities,
        materials=materials or base.materials,
        proportions=proportions or base.proportions,
        animation=animation or base.animation,
        rig=bool(raw.get("rig")) or base.rig,
        lighting=[m for m in (raw.get("lighting") or []) if m in {"cinematic", "fog", "sunset", "night"}],
        style=base.style,
        scale_hint=base.scale_hint,
        target_hint=base.target_hint,
        wants_texture=base.wants_texture,
        unsupported=base.unsupported,
        matched_terms=base.matched_terms,
    )


def interpret(prompt: str) -> tuple[Intent, str]:
    """Returns (intent, source) where source is 'llm' or 'parser'."""
    if llm_available():
        raw = _call_llm(prompt)
        if raw:
            intent = _sanitize(raw, prompt)
            if intent is not None:
                return intent, "llm"
    return parse(prompt), "parser"
