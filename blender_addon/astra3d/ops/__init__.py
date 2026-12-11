from __future__ import annotations

from . import agent, common, export, generate, models, scene, validate

_MODULES = (agent, export, generate, models, scene, validate)


def register() -> None:
    for module in _MODULES:
        module.register()


def unregister() -> None:
    for module in reversed(_MODULES):
        module.unregister()
