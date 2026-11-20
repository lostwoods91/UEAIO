"""Parse RunUAT BuildCookRun logs: compile errors (via the UBT parser), cook errors, UAT errors."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..envelope import error
from . import ubt

_UAT_ERROR = re.compile(r"^\s*ERROR:\s*(?P<msg>.+)$")
_COOK_ERROR = re.compile(r"^(?:\[[^\]]*\]\[\s*\d+\])?(?P<cat>LogCook|LogSavePackage|LogLinker|LogInit|LogUObjectGlobals)\w*:\s*Error:\s*(?P<msg>.+)$")
_COOK_WARNING = re.compile(r"^(?:\[[^\]]*\]\[\s*\d+\])?Log\w+:\s*Warning:")
_LINE_PREFIX = re.compile(r"^\[[^\]]*\]\[\s*\d+\]")
MAX_WARNING_LINES = 20
_EXIT = re.compile(r"AutomationTool exiting with ExitCode=(?P<code>-?\d+)\s*\((?P<what>[^)]*)\)")
_TIME = re.compile(r"BuildCookRun time:\s*(?P<s>[\d.]+)\s*s")
# UAT repeats the failing step's error in its summary; these are restatements, not new problems.
_RESTATED = re.compile(r"(?i)^(BUILD FAILED|AutomationTool exiting|Cook failed\.)")


@dataclass
class UatParse:
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: int = 0
    warning_lines: list[str] = field(default_factory=list)  # first MAX_WARNING_LINES distinct warnings
    exit_code: int | None = None
    exit_reason: str | None = None
    duration_s: float | None = None
    stage: str | None = None   # build | cook | stage/pak | archive, the last stage that started


_STAGES = (("********** BUILD COMMAND STARTED", "build"), ("********** COOK COMMAND STARTED", "cook"),
           ("********** STAGE COMMAND STARTED", "stage"), ("********** PACKAGE COMMAND STARTED", "pak"),
           ("********** ARCHIVE COMMAND STARTED", "archive"))


def parse(text: str) -> UatParse:
    out = UatParse()
    # The UBT parser also reads "ERROR:" lines; drop the ones that only restate a failure.
    compile_errors = [e for e in ubt.parse(text).errors if not (e["code"] == "UBT" and _RESTATED.match(e["message"]))]
    out.errors.extend(compile_errors)
    seen = {e["message"] for e in compile_errors}
    for raw in text.splitlines():
        line = raw.rstrip()
        for marker, stage in _STAGES:
            if marker in line:
                out.stage = stage
        if m := _EXIT.search(line):
            out.exit_code, out.exit_reason = int(m["code"]), m["what"]
            continue
        if m := _TIME.search(line):
            out.duration_s = float(m["s"])
            continue
        if m := _COOK_ERROR.match(line):
            msg = m["msg"].strip()
            if msg not in seen:
                seen.add(msg)
                out.errors.append(error(None, None, m["cat"], msg))
            continue
        if m := _UAT_ERROR.match(line):
            msg = m["msg"].strip()
            if msg not in seen and not _RESTATED.match(msg):
                seen.add(msg)
                out.errors.append(error(None, None, "UAT", msg))
            continue
        if _COOK_WARNING.match(line):
            out.warnings += 1
            text_only = _LINE_PREFIX.sub("", line).strip()
            if len(out.warning_lines) < MAX_WARNING_LINES and text_only not in out.warning_lines:
                out.warning_lines.append(text_only)
    return out
