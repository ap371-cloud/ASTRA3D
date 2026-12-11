"""ASTRA3D AI STUDIO — Blender add-on entry point.

Works both as a legacy add-on (``bl_info``) and as a Blender 4.2+/5.x extension
(``blender_manifest.toml``). Nothing is imported eagerly beyond light modules so
opening Blender never pays for the HTTP client or logging setup.
"""

bl_info = {
    "name": "ASTRA3D AI Studio",
    "author": "ASTRA3D",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > ASTRA3D",
    "description": "Local AI 3D studio: image-to-3D, agent-driven Blender automation, PBR materials, rigging",
    "warning": "Requires the ASTRA3D local backend (127.0.0.1:8765)",
    "category": "3D View",
}

import importlib
import sys

_SUBMODULES = (
    "preferences",
    "client",
    "props",
    "core.snapshot",
    "core.materials",
    "core.builders",
    "core.rigging",
    "core.animation",
    "core.validation",
    "core.exporters",
    "core.registry",
    "ops.common",
    "ops.generate",
    "ops.agent",
    "ops.scene",
    "ops.models",
    "ops.validate",
    "ops.export",
    "panels",
)


def _reload_submodules() -> None:
    package = __name__
    for name in _SUBMODULES:
        full = f"{package}.{name}"
        if full in sys.modules:
            importlib.reload(sys.modules[full])


# Registration order, dependencies first. Kept as a list so a half-finished
# register (one module raising) can still be unwound exactly as far as it got.
_registered: list[str] = []


def _modules() -> dict:
    from . import core, ops, panels, preferences, props

    return {
        "preferences": preferences,
        "props": props,
        "core": core,
        "ops": ops,
        "panels": panels,
    }


def register() -> None:
    modules = _modules()
    for label in ("preferences", "props", "core", "ops", "panels"):
        modules[label].register()
        _registered.append(label)


def unregister() -> None:
    modules = _modules()
    while _registered:
        modules[_registered.pop()].unregister()


if __name__ == "__main__":
    _reload_submodules()
    register()
