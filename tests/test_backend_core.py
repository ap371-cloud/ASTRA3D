from __future__ import annotations

import json
from pathlib import Path

from astra3d.agent import operations as ops
from astra3d.agent.interpreter import parse
from astra3d.agent.planner import build_plan
from astra3d.agent.scene import resolve_target
from astra3d.config import Settings
from astra3d.models.base import AdapterStatus, BaseAdapter, ModelSpec

REPO = Path(__file__).resolve().parents[1]
EMPTY_SCENE = {"objects": [], "active": None, "selected": []}


def _blueprint_names(plan: dict) -> list[str]:
    return [
        step["params"]["blueprint"]
        for step in plan["steps"]
        if step["op"] == "build_blueprint"
    ]


def test_op_schema_is_complete():
    for name, spec in ops.OP_SCHEMA.items():
        assert spec["executor"] in {"blender", "backend"}, name
        assert spec["risk"] in {"low", "medium", "high"}, name
        assert isinstance(spec["required"], list), name
        assert isinstance(spec["params"], dict), name
        for required in spec["required"]:
            assert required in spec["params"], f"{name}.{required} has no type entry"


def test_op_schema_covers_every_planner_emit():
    sources = (REPO / "backend" / "astra3d" / "agent" / "planner.py").read_text(encoding="utf-8")
    emitted = set()
    for line in sources.splitlines():
        line = line.strip()
        if line.startswith("_step(") or "_step(" in line:
            start = line.find('_step("')
            if start != -1:
                rest = line[start + len('_step("'):]
                emitted.add(rest.split('"', 1)[0])
    unknown = emitted - set(ops.OP_SCHEMA)
    assert not unknown, f"planner emits unregistered ops: {sorted(unknown)}"


def test_model_registry_json_is_well_formed():
    data = json.loads((REPO / "model_registry" / "registry.json").read_text(encoding="utf-8"))
    assert data["schema"] == 1
    models = {item["id"]: item for item in data["models"]}
    assert {"triposr", "u2net"} <= set(models)
    for model in models.values():
        for key in ("id", "name", "tasks", "summary", "code_license", "weights_license", "install"):
            assert key in model, f"{model.get('id')} missing {key}"
        assert model["install"].get("type") in {"hf_snapshot", "http_file"}, model["id"]


def test_parser_reads_temple_prompt():
    intent = parse("build a small ruined stone temple with columns and stairs, foggy mood")
    blueprints = [entity["blueprint"] for entity in intent.entities]
    assert "temple" in blueprints
    assert "stairs" in blueprints
    assert "ruined" in intent.style
    assert "fog" in intent.lighting
    assert intent.action == "create"


def test_temple_plan_is_executable_and_uses_registered_ops():
    plan = build_plan(parse("build a small ruined stone temple with columns and stairs"), EMPTY_SCENE)
    assert plan["steps"]
    assert plan["schema_problems"] == []
    assert plan["executable"] is True
    assert "temple" in _blueprint_names(plan)
    for step in plan["steps"]:
        assert ops.validate_step(step) == [], step


def test_character_plan_rigs_then_animates():
    plan = build_plan(parse("create a knight character with rig and idle animation"), EMPTY_SCENE)
    names = [step["op"] for step in plan["steps"]]
    assert "build_blueprint" in names
    assert "rig_humanoid" in names
    assert "apply_animation" in names
    assert names.index("rig_humanoid") < names.index("apply_animation")
    assert "humanoid" in _blueprint_names(plan)


def test_destructive_plan_requires_confirmation():
    scene = {"objects": [{"name": "Rock", "type": "MESH"}], "active": "Rock", "selected": ["Rock"]}
    plan = build_plan(parse("delete the rock"), scene)
    assert [step["op"] for step in plan["steps"]] == ["delete_object"]
    assert plan["requires_confirmation"] is True


def test_resolve_target_reports_ambiguity():
    scene = {
        "objects": [
            {"name": "Long Sword", "type": "MESH"},
            {"name": "Short Sword", "type": "MESH"},
        ],
        "active": None,
        "selected": [],
    }
    result = resolve_target("sword", scene)
    assert result["ambiguous"] is True
    assert set(result["candidates"]) == {"Long Sword", "Short Sword"}

    scene["active"] = "Short Sword"
    assert resolve_target("sword", scene)["name"] == "Short Sword"


def test_unknown_prompt_does_not_fake_an_asset():
    plan = build_plan(parse("make it look nicer"), EMPTY_SCENE)
    assert plan["steps"] == []
    assert plan["executable"] is False


def test_openapi_schema_builds():
    from astra3d.api.app import app

    paths = app.openapi()["paths"]
    assert "/api/jobs" in paths
    assert "/api/config" in paths


def test_snapshot_install_needs_completion_marker(tmp_path):
    spec = ModelSpec(
        id="snap",
        name="Snap",
        vendor="test",
        tasks=["text_to_image"],
        dependencies=[],
        install={"type": "hf_snapshot", "repo_id": "someone/snap", "files": []},
    )
    model_dir = tmp_path / "weights" / "snap"
    model_dir.mkdir(parents=True)
    (model_dir / "model_index.json").write_text("{}", encoding="utf-8")

    adapter = _StubAdapter(spec, Settings(home=tmp_path))
    assert adapter.status() is AdapterStatus.PARTIAL

    adapter.install_marker_path.write_text("{}", encoding="utf-8")
    assert adapter.status() is AdapterStatus.INSTALLED_NOT_VERIFIED


class _StubAdapter(BaseAdapter):
    """Concrete adapter with no inference, used only to exercise install state."""

    def load(self, ctx):
        self.loaded = True

    def infer(self, request, ctx):
        raise NotImplementedError

    def verify(self, ctx):
        return {"vertex_count": 3, "face_count": 1}


def _stub(tmp_path: Path) -> _StubAdapter:
    spec = ModelSpec(
        id="stub",
        name="Stub",
        vendor="test",
        tasks=["image_to_3d"],
        dependencies=[],
        install={"type": "http_file", "target": "weights.bin", "expect_bytes": 4},
    )
    (tmp_path / "weights").mkdir()
    (tmp_path / "weights" / "stub").mkdir()
    (tmp_path / "weights" / "stub" / "weights.bin").write_bytes(b"abcd")
    return _StubAdapter(spec, Settings(home=tmp_path))


def test_verify_stamp_promotes_status_and_dies_with_weights(tmp_path):
    adapter = _stub(tmp_path)
    assert adapter.status() is AdapterStatus.INSTALLED_NOT_VERIFIED

    adapter.mark_verified({"verified_at": 123.0, "vertex_count": 3})
    assert adapter.status() is AdapterStatus.INSTALLED
    assert adapter.describe()["verified_at"] == 123.0

    # a re-download that changes the file invalidates the old stamp
    (tmp_path / "weights" / "stub" / "weights.bin").write_bytes(b"abcdefgh")
    assert adapter.status() is AdapterStatus.PARTIAL
    assert adapter.verification_record() is None

    (tmp_path / "weights" / "stub" / "weights.bin").write_bytes(b"wxyz")
    assert adapter.status() is AdapterStatus.INSTALLED_NOT_VERIFIED

