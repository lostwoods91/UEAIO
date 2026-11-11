"""Parse Unreal editor/game logs: errors, warnings and LogPython output."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..envelope import error

# [2026.11.11-16.30.12:345][  0]LogPython: Error: Traceback (most recent call last):
# LogTemp: Warning: something
_LINE = re.compile(
    r"^(?:\[[^\]]*\]\[\s*\d+\])?(?P<cat>[A-Za-z][\w]*):\s*"
    r"(?:(?P<verb>Fatal|Error|Warning|Display|Log|Verbose|VeryVerbose): ?)?(?P<msg>.*)$"
)
# Printed by the pythonscript commandlet right before the user's script runs; everything
# LogPython printed before it is engine start-up chatter.
_SCRIPT_START = re.compile(r"LogPythonScriptCommandlet: Display: Running Python script")
_CRITICAL = re.compile(r"(Ensure condition failed|Assertion failed|Fatal error)", re.IGNORECASE)

# Errors the engine logs on every headless run that say nothing about the project.
_NOISE: tuple[re.Pattern[str], ...] = ()


@dataclass
class LogParse:
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: int = 0
    python_output: list[str] = field(default_factory=list)
    python_errors: list[str] = field(default_factory=list)


def parse(text: str) -> LogParse:
    out = LogParse()
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or any(p.search(line) for p in _NOISE):
            continue
        if _SCRIPT_START.search(line):
            out.python_output.clear()
            continue
        m = _LINE.match(line)
        if not m:
            if _CRITICAL.search(line):
                out.errors.append(error(None, None, "CRITICAL", line))
            continue
        cat, verb, msg = m["cat"], m["verb"], m["msg"]
        if cat == "LogPython":
            msg = msg.rstrip()
            if verb in ("Error", "Fatal"):
                out.python_errors.append(msg)
            elif verb in (None, "Log"):  # print() output; "Display" is engine chatter
                out.python_output.append(msg)
            elif verb == "Warning":
                out.warnings += 1
            continue
        if verb in ("Error", "Fatal") or _CRITICAL.search(msg):
            out.errors.append(error(None, None, cat, msg))
        elif verb == "Warning":
            out.warnings += 1
    if out.python_errors:
        out.errors.insert(0, error(None, None, "LogPython", "\n".join(out.python_errors[-30:])))
    return out


def find(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None
