"""Read the automation framework's JSON report (-ReportExportPath/index.json)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PASSING = {"Success"}


@dataclass
class TestResult:
    name: str
    state: str
    duration_s: float | None
    errors: list[str] = field(default_factory=list)
    warnings: int = 0

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "state": self.state}
        if self.duration_s is not None:
            d["duration_s"] = round(self.duration_s, 2)
        if self.errors:
            d["errors"] = self.errors[:10]
        if self.warnings:
            d["warnings"] = self.warnings
        return d


@dataclass
class AutomationReport:
    tests: list[TestResult]
    succeeded: int
    failed: int
    not_run: int

    @property
    def total(self) -> int:
        return len(self.tests)


def load(report_dir: Path) -> AutomationReport | None:
    index = report_dir / "index.json"
    if not index.is_file():
        return None
    data = json.loads(index.read_text(encoding="utf-8-sig"))
    return parse(data)


def parse(data: dict[str, Any]) -> AutomationReport:
    tests: list[TestResult] = []
    for t in data.get("tests", []):
        errors: list[str] = []
        warnings = 0
        for entry in t.get("entries", []):
            event = entry.get("event", {})
            kind = event.get("type")
            if kind == "Error":
                where = entry.get("filename")
                line = entry.get("lineNumber")
                loc = f" ({where}:{line})" if where and line and line > 0 else ""
                errors.append(f"{event.get('message', '').strip()}{loc}")
            elif kind == "Warning":
                warnings += 1
        duration = None
        instances = t.get("deviceInstance") or []
        if isinstance(instances, list) and instances and isinstance(instances[0], dict):
            duration = instances[0].get("duration")
        tests.append(TestResult(
            name=t.get("fullTestPath") or t.get("testDisplayName", "?"),
            state=t.get("state", "Unknown"),
            duration_s=duration,
            errors=errors,
            warnings=warnings,
        ))
    failed = sum(1 for t in tests if t.state not in PASSING and t.state != "NotRun")
    return AutomationReport(
        tests=tests,
        succeeded=sum(1 for t in tests if t.state in PASSING),
        failed=failed,
        not_run=sum(1 for t in tests if t.state == "NotRun"),
    )
