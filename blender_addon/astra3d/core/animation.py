"""Procedural animation clips for humanoid rigs.

These are keyframed pose-bone curves generated in code — no mocap, no learned
motion. They are deliberately labelled procedural in the UI and in the report.
"""

from __future__ import annotations

import math

import bpy

from .rigging import find_armature
from .utils import find_object

CLIP_FRAMES = {"idle": 96, "walk": 32, "run": 24, "jump": 36, "wave": 48}
KEY_COUNT = 12


def _reset_pose(armature: bpy.types.Object) -> None:
    for pose_bone in armature.pose.bones:
        pose_bone.rotation_mode = "XYZ"
        pose_bone.rotation_euler = (0.0, 0.0, 0.0)
        pose_bone.location = (0.0, 0.0, 0.0)
        pose_bone.scale = (1.0, 1.0, 1.0)


def _curve_idle(t: float, a: float) -> dict:
    breath = math.sin(2 * math.pi * t)
    sway = math.sin(2 * math.pi * t + 0.7)
    return {
        "chest": (0.030 * a * breath, 0.0, 0.012 * a * sway),
        "spine": (0.016 * a * breath, 0.0, 0.0),
        "neck": (-0.010 * a * breath, 0.0, 0.0),
        "head": (0.018 * a * breath, 0.0, 0.07 * a * sway),
        "upper_arm.L": (0.05 * a + 0.02 * a * breath, 0.0, 0.04 * a),
        "upper_arm.R": (0.05 * a + 0.02 * a * breath, 0.0, -0.04 * a),
        "forearm.L": (0.02 * a * breath, 0.0, 0.0),
        "forearm.R": (0.02 * a * breath, 0.0, 0.0),
        "hips": (0.0, 0.0, 0.010 * a * sway),
        "root": (0.0, 0.0, 0.0, 0.006 * a * breath),
    }


def _curve_walk(t: float, a: float) -> dict:
    phase = math.sin(2 * math.pi * t)
    double = math.sin(4 * math.pi * t)
    knee_l = max(0.0, -phase)
    knee_r = max(0.0, phase)
    return {
        "thigh.L": (0.55 * a * phase, 0.0, 0.0),
        "thigh.R": (-0.55 * a * phase, 0.0, 0.0),
        "shin.L": (-0.85 * a * knee_l, 0.0, 0.0),
        "shin.R": (-0.85 * a * knee_r, 0.0, 0.0),
        "foot.L": (0.20 * a * phase, 0.0, 0.0),
        "foot.R": (-0.20 * a * phase, 0.0, 0.0),
        "upper_arm.L": (-0.38 * a * phase, 0.0, 0.06 * a),
        "upper_arm.R": (0.38 * a * phase, 0.0, -0.06 * a),
        "forearm.L": (0.18 * a * max(0.0, phase), 0.0, 0.0),
        "forearm.R": (0.18 * a * max(0.0, -phase), 0.0, 0.0),
        "spine": (0.05 * a, 0.0, 0.05 * a * phase),
        "chest": (0.0, 0.0, -0.04 * a * phase),
        "head": (0.0, 0.0, 0.03 * a * phase),
        "root": (0.0, 0.0, 0.0, 0.02 * a * abs(double)),
    }


def _curve_run(t: float, a: float) -> dict:
    walk = _curve_walk(t, a * 1.45)
    walk["spine"] = (0.20 * a, 0.0, 0.07 * a * math.sin(2 * math.pi * t))
    walk["chest"] = (0.10 * a, 0.0, -0.06 * a * math.sin(2 * math.pi * t))
    walk["root"] = (0.0, 0.0, 0.0, 0.045 * a * abs(math.sin(4 * math.pi * t)))
    return walk


def _curve_jump(t: float, a: float) -> dict:
    if t < 0.20:  # crouch
        k = t / 0.20
        return {
            "root": (0.0, 0.0, 0.0, -0.10 * a * k),
            "thigh.L": (0.55 * a * k, 0.0, 0.0), "thigh.R": (0.55 * a * k, 0.0, 0.0),
            "shin.L": (-0.95 * a * k, 0.0, 0.0), "shin.R": (-0.95 * a * k, 0.0, 0.0),
            "spine": (0.18 * a * k, 0.0, 0.0),
            "upper_arm.L": (-0.35 * a * k, 0.0, 0.0), "upper_arm.R": (-0.35 * a * k, 0.0, 0.0),
        }
    if t < 0.45:  # take-off
        k = (t - 0.20) / 0.25
        return {
            "root": (0.0, 0.0, 0.0, (-0.10 + 0.24 * k) * a),
            "thigh.L": (0.55 * a * (1 - k), 0.0, 0.0), "thigh.R": (0.55 * a * (1 - k), 0.0, 0.0),
            "shin.L": (-0.95 * a * (1 - k), 0.0, 0.0), "shin.R": (-0.95 * a * (1 - k), 0.0, 0.0),
            "upper_arm.L": (-1.9 * a * k, 0.0, 0.0), "upper_arm.R": (-1.9 * a * k, 0.0, 0.0),
        }
    if t < 0.72:  # airborne
        k = (t - 0.45) / 0.27
        return {
            "root": (0.0, 0.0, 0.0, (0.14 - 0.06 * k) * a),
            "thigh.L": (-0.30 * a, 0.0, 0.0), "thigh.R": (0.25 * a, 0.0, 0.0),
            "shin.L": (-0.55 * a, 0.0, 0.0), "shin.R": (-0.20 * a, 0.0, 0.0),
            "upper_arm.L": (-1.6 * a, 0.0, 0.0), "upper_arm.R": (-1.6 * a, 0.0, 0.0),
        }
    k = (t - 0.72) / 0.28  # land and recover
    return {
        "root": (0.0, 0.0, 0.0, (0.08 * (1 - k) - 0.05 * math.sin(math.pi * k)) * a),
        "thigh.L": (0.35 * a * (1 - k), 0.0, 0.0), "thigh.R": (0.35 * a * (1 - k), 0.0, 0.0),
        "shin.L": (-0.60 * a * (1 - k), 0.0, 0.0), "shin.R": (-0.60 * a * (1 - k), 0.0, 0.0),
        "spine": (0.20 * a * (1 - k), 0.0, 0.0),
        "upper_arm.L": (-0.9 * a * (1 - k), 0.0, 0.0), "upper_arm.R": (-0.9 * a * (1 - k), 0.0, 0.0),
    }


def _curve_wave(t: float, a: float) -> dict:
    wave = math.sin(2 * math.pi * t * 2.0)
    return {
        "upper_arm.R": (-2.30 * a, 0.0, -0.35 * a),
        "forearm.R": (-0.35 * a, 0.0, 0.45 * a * wave),
        "hand.R": (0.0, 0.0, 0.35 * a * wave),
        "upper_arm.L": (0.08 * a, 0.0, 0.05 * a),
        "chest": (0.0, 0.0, 0.06 * a),
        "head": (0.0, 0.0, -0.10 * a + 0.05 * a * wave),
    }


_CURVES = {"idle": _curve_idle, "walk": _curve_walk, "run": _curve_run, "jump": _curve_jump, "wave": _curve_wave}


def _apply_keys(armature: bpy.types.Object, clip: str, frames: int, strength: float) -> list[str]:
    curve = _CURVES[clip]
    keyed: set[str] = set()
    step = frames / KEY_COUNT
    for index in range(KEY_COUNT + 1):
        t = index / KEY_COUNT
        frame = 1 + index * step
        pose = curve(t, strength)
        for bone_name, values in pose.items():
            pose_bone = armature.pose.bones.get(bone_name)
            if pose_bone is None:
                continue
            rotation = values[:3]
            pose_bone.rotation_mode = "XYZ"
            pose_bone.rotation_euler = rotation
            pose_bone.keyframe_insert("rotation_euler", frame=frame, group=bone_name)
            if len(values) > 3:
                pose_bone.location = (0.0, values[3], 0.0)
                pose_bone.keyframe_insert("location", frame=frame, group=bone_name)
            keyed.add(bone_name)
    return sorted(keyed)


def apply_animation(target: str | bpy.types.Object, clip: str, frames: int | None = None,
                    strength: float = 1.0) -> dict:
    if clip not in _CURVES:
        raise ValueError(f"unknown clip '{clip}' (have: {', '.join(_CURVES)})")

    obj = find_object(target) if isinstance(target, str) else target
    armature = find_armature(obj)
    if armature is None:
        raise ValueError(f"'{getattr(obj, 'name', target)}' has no armature; rig it first")

    frames = int(frames or CLIP_FRAMES[clip])
    frames = max(12, min(480, frames))
    strength = max(0.1, min(2.0, float(strength)))

    _reset_pose(armature)
    armature.animation_data_clear()
    keyed = _apply_keys(armature, clip, frames, strength)

    action = armature.animation_data.action if armature.animation_data else None
    if action is not None:
        action.name = f"ASTRA3D_{clip}_{armature.name}"
        action.use_fake_user = True
        action["astra3d_clip"] = clip
        action["astra3d_procedural"] = True

    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 1 + frames
    scene.frame_set(1)

    warnings = []
    if strength > 1.2:
        warnings.append("strength above 1.2 exaggerates joints and can self-intersect")
    if not keyed:
        warnings.append("no matching bones were keyed; rig naming does not match the humanoid layout")

    return {
        "clip": clip,
        "frames": frames,
        "armature": armature.name,
        "action": action.name if action else None,
        "bones_keyed": keyed,
        "procedural": True,
        "warnings": warnings,
    }
