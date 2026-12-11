from __future__ import annotations

import os
from pathlib import Path

import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import AddonPreferences


def default_home() -> Path:
    override = os.environ.get("ASTRA3D_HOME")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "ASTRA3D"
    return Path.home() / ".astra3d"


class ASTRA3DPreferences(AddonPreferences):
    bl_idname = __package__

    backend_url: StringProperty(
        name="Backend URL",
        default="http://127.0.0.1:8765",
        description="Local ASTRA3D backend (never exposed to the network)",
    )
    auto_start_backend: BoolProperty(
        name="Auto-start backend",
        default=True,
        description="Launch the local Python backend when Blender connects and it is not running",
    )
    python_exe: StringProperty(
        name="Backend Python",
        subtype="FILE_PATH",
        description="Interpreter of the backend venv (leave empty to auto-detect)",
    )
    project_dir: StringProperty(
        name="ASTRA3D Project Directory",
        subtype="DIR_PATH",
        description="Folder holding backend/ and model_registry/ (auto-detected)",
    )
    offline: BoolProperty(
        name="Offline mode",
        default=True,
        description="Refuse any backend network access except model installation",
    )
    request_timeout: IntProperty(name="Request timeout (s)", default=30, min=5, max=600)
    texture_size: IntProperty(name="Default texture size", default=2048, min=512, max=4096)
    auto_validate: BoolProperty(name="Validate results automatically", default=True)
    confirm_destructive: BoolProperty(name="Confirm destructive agent steps", default=True)
    last_status: StringProperty(default="")

    def guess_project_dir(self) -> Path | None:
        if self.project_dir and Path(self.project_dir).is_dir():
            return Path(self.project_dir)
        candidates = (
            Path(__file__).resolve().parents[2],
            Path.cwd(),
        )
        for candidate in candidates:
            if (candidate / "backend" / "astra3d").is_dir():
                return candidate
        return None

    def guess_python(self) -> Path | None:
        if self.python_exe and Path(self.python_exe).is_file():
            return Path(self.python_exe)
        venv = default_home() / "venv" / "Scripts" / "python.exe"
        return venv if venv.is_file() else None

    def draw(self, context) -> None:
        layout = self.layout
        col = layout.column()

        box = col.box()
        box.label(text="Backend", icon="NETWORK_DRIVE")
        box.prop(self, "backend_url")
        row = box.row()
        row.prop(self, "auto_start_backend")
        row.prop(self, "offline")
        box.prop(self, "python_exe")
        box.prop(self, "project_dir")
        box.prop(self, "request_timeout")

        project = self.guess_project_dir()
        python = self.guess_python()
        stat = box.column(align=True)
        stat.label(text=f"project: {project or 'not found'}", icon="CHECKMARK" if project else "ERROR")
        stat.label(text=f"interpreter: {python or 'not found'}", icon="CHECKMARK" if python else "ERROR")

        box = col.box()
        box.label(text="Behaviour", icon="PREFERENCES")
        box.prop(self, "texture_size")
        box.prop(self, "auto_validate")
        box.prop(self, "confirm_destructive")
        if self.last_status:
            box.label(text=self.last_status[:120], icon="INFO")


classes = (ASTRA3DPreferences,)


def get_prefs(context=None) -> ASTRA3DPreferences:
    context = context or bpy.context
    addon = context.preferences.addons.get(__package__)
    if addon is None:
        raise RuntimeError("ASTRA3D add-on is not enabled")
    return addon.preferences


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
