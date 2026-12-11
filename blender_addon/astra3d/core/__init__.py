"""Core scene modules. Nothing here registers Blender classes; operators live in
``ops``. Importing them in ``register`` makes a broken module fail at add-on
enable time instead of the first time a panel button is pressed.
"""

from __future__ import annotations

import importlib

_MODULES = (
    "utils",
    "materials",
    "builders",
    "snapshot",
    "rigging",
    "animation",
    "validation",
    "exporters",
    "registry",
)


def register() -> None:
    for name in _MODULES:
        importlib.import_module(f"{__name__}.{name}")


def unregister() -> None:
    pass
