"""Agent operators: plan, execute, roll back.

Planning needs the backend; execution is local. Every step is re-validated here
against the add-on's own op table, and a failed step asks the backend for a
recovery plan before giving up.
"""

from __future__ import annotations

import json

import bpy
from bpy.props import BoolProperty
from bpy.types import Operator

from .. import preferences
from ..client import BackendError
from ..core import registry, validation
from ..core.snapshot import scene_snapshot
from .common import backend_up, client_of, log, props_of, refresh_history, set_status


def _valid_step(step: dict) -> str | None:
    if not isinstance(step, dict):
        return "step is not an object"
    op = step.get("op")
    if op not in registry.HANDLERS:
        return f"add-on has no handler for '{op}'"
    if not isinstance(step.get("params") or {}, dict):
        return f"{op}: params must be an object"
    return None


def _execute_plan(context, plan: dict) -> dict:
    props = props_of(context)
    steps = plan.get("steps") or []
    results: list[dict] = []
    failed: dict | None = None
    client = client_of(context)
    props.undo_steps = 0

    log(f"executing plan {plan.get('plan_id', '?')}: {plan.get('summary', '')}")

    for index, step in enumerate(steps, start=1):
        problem = _valid_step(step)
        if problem:
            failed = {"step": step, "error": problem}
            log(f"step {index} rejected locally: {problem}")
            break

        label = step.get("label") or step.get("op")
        try:
            outcome = registry.execute_step(step, label)
            results.append(outcome)
            props.undo_steps += 1
            warnings = outcome.get("warnings") or []
            log(f"[{index}/{len(steps)}] {label}" + (f" — {'; '.join(warnings)}" if warnings else ""))
            continue
        except Exception as exc:  # a handler can raise anything; the plan must not die silently
            log(f"[{index}/{len(steps)}] FAILED {step.get('op')}: {exc}")

        try:
            recovery = client.recover(step, str(exc), scene_snapshot(), attempt=index)
        except BackendError as recovery_error:
            log(f"recovery request failed: {recovery_error}")
            recovery = None

        replacement = (recovery or {}).get("steps") or []
        fixed = False
        for alternative in replacement:
            problem = _valid_step(alternative)
            if problem:
                log(f"recovery step rejected: {problem}")
                continue
            try:
                outcome = registry.execute_step(alternative, alternative.get("label"))
                results.append(outcome)
                props.undo_steps += 1
                log(f"recovery: {alternative.get('label') or alternative.get('op')} ok")
                fixed = True
            except Exception as inner:
                log(f"recovery step failed: {inner}")
        if not fixed:
            failed = {"step": step, "error": str(exc)}
            break

    report = None
    if props.auto_validate and failed is None and results:
        try:
            report = validation.validate_scene()
            props.report_json = json.dumps(report)
            props.last_report = report["summary"]
            log(f"validation: {report['summary']}")
        except Exception as exc:
            log(f"validation could not run: {exc}")

    props.plan_ready = False
    props.plan_risk = False
    if failed is None:
        summary = f"{len(results)}/{len(steps)} steps executed, no failures"
        set_status("plan done", 100, context)
    else:
        summary = (
            f"{len(results)}/{len(steps)} steps executed, stopped at "
            f"'{failed['step'].get('op')}': {failed['error'][:160]}"
        )
        set_status("plan failed", 0, context)
    props.last_plan = summary
    log(summary)

    refresh_history(context)
    return {
        "ok": failed is None,
        "summary": summary,
        "steps_total": len(steps),
        "steps_done": len(results),
        "failed": failed,
        "results": results,
        "validation": report,
    }


def _plan(context, prompt: str) -> dict:
    props = props_of(context)
    ok, message = backend_up(context)
    if not ok:
        raise RuntimeError(message)

    client = client_of(context)
    set_status("planning", 10, context)
    snapshot = scene_snapshot()
    plan = client.plan(prompt, snapshot)

    try:
        parity = registry.schema_parity(client.schema())
        if not parity["in_sync"]:
            log(f"schema drift: {parity}")
    except BackendError:
        pass

    props.plan_json = json.dumps(plan)
    props.plan_summary = plan.get("summary", "")
    notes = list(plan.get("notes") or [])
    for question in plan.get("questions") or []:
        notes.append(f"QUESTION: {question.get('text')}")
    for unsupported in plan.get("unsupported") or []:
        notes.append(f"NOT SUPPORTED: {unsupported.get('phrase')} — {unsupported.get('reason')}")
    props.plan_notes = "\n".join(notes)[:4000]
    props.plan_ready = bool(plan.get("executable"))
    props.plan_risk = bool(plan.get("requires_confirmation"))
    props.last_plan = plan.get("summary", "")
    set_status("plan ready" if props.plan_ready else "plan blocked", 20, context)

    log(f"plan: {plan.get('summary', '')}")
    for note in notes:
        log(f"  {note}")
    for problem in plan.get("schema_problems") or []:
        log(f"  SCHEMA: {problem}")
    return plan


class ASTRA3D_OT_agent_plan(Operator):
    bl_idname = "astra3d.agent_plan"
    bl_label = "Plan with Agent"
    bl_description = "Turn the prompt into a validated operation plan (no scene changes)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = props_of(context)
        prompt = (props.prompt or "").strip()
        if len(prompt) < 3:
            self.report({"ERROR"}, "Type a prompt first")
            return {"CANCELLED"}
        try:
            plan = _plan(context, prompt)
        except (RuntimeError, BackendError) as exc:
            log(f"planning failed: {exc}")
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}

        if plan.get("questions"):
            self.report({"WARNING"}, "Plan has questions; check the plan panel")
        elif not plan.get("executable"):
            self.report({"WARNING"}, "Plan is not executable; see the log")
        else:
            self.report({"INFO"}, plan.get("summary", "plan ready"))
        return {"FINISHED"}


class ASTRA3D_OT_agent_execute(Operator):
    bl_idname = "astra3d.agent_execute"
    bl_label = "Execute Plan"
    bl_description = "Run the stored plan in the scene (undo is one click away)"
    bl_options = {"REGISTER", "UNDO"}

    confirm: BoolProperty(
        name="I understand this deletes or merges geometry",
        default=False,
        description="Required when the plan contains destructive steps",
    )

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and bool(props.plan_json)

    def invoke(self, context, event):
        props = props_of(context)
        prefs = preferences.get_prefs(context)
        if props.plan_risk and prefs.confirm_destructive and not self.confirm:
            return context.window_manager.invoke_props_dialog(self, width=460)
        return self.execute(context)

    def draw(self, context):
        layout = self.layout
        props = props_of(context)
        layout.label(text="This plan contains destructive steps:", icon="ERROR")
        layout.label(text=props.plan_summary[:90])
        layout.prop(self, "confirm")

    def execute(self, context):
        props = props_of(context)
        if props.plan_risk and self.confirm is False:
            prefs = preferences.get_prefs(context)
            if prefs.confirm_destructive:
                self.report({"ERROR"}, "Destructive plan needs confirmation")
                return {"CANCELLED"}
        try:
            plan = json.loads(props.plan_json)
        except json.JSONDecodeError as exc:
            self.report({"ERROR"}, f"stored plan is corrupt: {exc}")
            return {"CANCELLED"}

        outcome = _execute_plan(context, plan)
        if outcome["ok"]:
            self.report({"INFO"}, outcome["summary"])
            return {"FINISHED"}
        self.report({"ERROR"}, outcome["summary"][:200])
        return {"CANCELLED"}


class ASTRA3D_OT_agent_run(Operator):
    bl_idname = "astra3d.agent_run"
    bl_label = "Run Agent"
    bl_description = "Plan and execute in one action; destructive plans ask first"
    bl_options = {"REGISTER", "UNDO"}

    confirm: BoolProperty(name="I understand", default=False)

    def invoke(self, context, event):
        props = props_of(context)
        prompt = (props.prompt or "").strip()
        if len(prompt) < 3:
            self.report({"ERROR"}, "Type a prompt first")
            return {"CANCELLED"}
        try:
            plan = _plan(context, prompt)
        except (RuntimeError, BackendError) as exc:
            log(f"planning failed: {exc}")
            self.report({"ERROR"}, str(exc)[:200])
            return {"CANCELLED"}

        if not plan.get("executable"):
            self.report({"WARNING"}, plan.get("summary", "plan blocked"))
            return {"CANCELLED"}

        prefs = preferences.get_prefs(context)
        if plan.get("requires_confirmation") and prefs.confirm_destructive:
            return context.window_manager.invoke_props_dialog(self, width=460)
        return self.execute(context)

    def draw(self, context):
        props = props_of(context)
        layout = self.layout
        layout.label(text="This plan contains destructive steps:", icon="ERROR")
        layout.label(text=props.plan_summary[:90])
        layout.prop(self, "confirm")

    def execute(self, context):
        props = props_of(context)
        prefs = preferences.get_prefs(context)
        if props.plan_risk and prefs.confirm_destructive and not self.confirm:
            self.report({"ERROR"}, "Confirm the destructive steps first")
            return {"CANCELLED"}
        try:
            plan = json.loads(props.plan_json)
        except json.JSONDecodeError as exc:
            self.report({"ERROR"}, f"stored plan is corrupt: {exc}")
            return {"CANCELLED"}

        outcome = _execute_plan(context, plan)
        if outcome["ok"]:
            self.report({"INFO"}, outcome["summary"])
            return {"FINISHED"}
        self.report({"ERROR"}, outcome["summary"][:200])
        return {"CANCELLED"}


class ASTRA3D_OT_agent_rollback(Operator):
    bl_idname = "astra3d.agent_rollback"
    bl_label = "Undo Plan"
    bl_description = "Undo the steps the last plan executed"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and props.undo_steps > 0

    def execute(self, context):
        props = props_of(context)
        steps = min(int(props.undo_steps), 64)
        undone = 0
        for _ in range(steps):
            try:
                bpy.ops.ed.undo()
                undone += 1
            except RuntimeError as exc:
                log(f"undo stopped after {undone}: {exc}")
                break
        props.undo_steps = 0
        props.plan_ready = False
        set_status("rolled back", 0, context)
        log(f"rolled back {undone} step(s)")
        self.report({"INFO"}, f"undid {undone} step(s)")
        return {"FINISHED"}


class ASTRA3D_OT_save_report(Operator):
    bl_idname = "astra3d.save_report"
    bl_label = "Save Report"
    bl_description = "Write the last validation report next to the exports"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        props = props_of(context)
        return props is not None and bool(props.report_json)

    def execute(self, context):
        from ..core.utils import exports_dir

        props = props_of(context)
        path = exports_dir() / "validation_report.json"
        path.write_text(props.report_json, encoding="utf-8")
        log(f"report saved: {path}")
        self.report({"INFO"}, f"report saved to {path}")
        return {"FINISHED"}


classes = (
    ASTRA3D_OT_agent_plan,
    ASTRA3D_OT_agent_execute,
    ASTRA3D_OT_agent_run,
    ASTRA3D_OT_agent_rollback,
    ASTRA3D_OT_save_report,
)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
