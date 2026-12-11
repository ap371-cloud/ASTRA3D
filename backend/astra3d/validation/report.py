from __future__ import annotations

from dataclasses import dataclass, field

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    severity: str = SEVERITY_ERROR
    value: object | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "severity": self.severity,
            "value": self.value,
        }


@dataclass
class Report:
    subject: str
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str = "", severity: str = SEVERITY_ERROR, value=None) -> None:
        self.checks.append(Check(name, ok, detail, severity, value))

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks if c.severity == SEVERITY_ERROR)

    @property
    def errors(self) -> list[Check]:
        return [c for c in self.checks if not c.ok and c.severity == SEVERITY_ERROR]

    @property
    def warnings(self) -> list[Check]:
        return [c for c in self.checks if not c.ok and c.severity == SEVERITY_WARNING]

    def to_dict(self) -> dict:
        return {
            "subject": self.subject,
            "ok": self.ok,
            "checks": [c.to_dict() for c in self.checks],
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
        }

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return f"{self.subject}: all {len(self.checks)} checks passed"
        if self.ok:
            return (
                f"{self.subject}: passed with {len(self.warnings)} warning(s): "
                + "; ".join(c.detail or c.name for c in self.warnings)
            )
        return f"{self.subject}: FAILED — " + "; ".join(c.detail or c.name for c in self.errors)
