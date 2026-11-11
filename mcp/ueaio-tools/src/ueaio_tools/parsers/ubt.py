"""Parse UnrealBuildTool / MSVC / UHT output into structured errors."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..envelope import error

# D:\P\Source\M\X.cpp(42): error C2065: 'Foo': undeclared identifier
# D:\P\Source\M\X.cpp(42,7): warning C4996: ...
_MSVC = re.compile(
    r"^\s*(?P<file>[^\s()][^()]*?)\((?P<line>\d+)(?:,\d+)?\)\s*:\s*"
    r"(?P<sev>fatal error|error|warning)\s+(?P<code>[A-Z]+\d+)\s*:\s*(?P<msg>.*)$"
)
# Errors without a line number, from the linker or the compiler driver:
# Module.obj : error LNK2019: unresolved external symbol ...
# LINK : fatal error LNK1181: cannot open input file ...
# c1xx: fatal error C1083: Cannot open source file: '...': No such file or directory
_TOOL = re.compile(
    r"^\s*(?P<file>(?:[A-Za-z]:)?[^:]+?)\s*:\s*(?P<sev>fatal error|error|warning)\s+(?P<code>[A-Z]+\d+)\s*:\s*(?P<msg>.*)$"
)
# D:\P\Source\M\Public\X.h(12): Error: Unrecognized type 'FBar' - type must be a UCLASS, USTRUCT, UENUM, or global delegate.
_UHT = re.compile(r"^\s*(?P<file>[^\s()][^()]*?)\((?P<line>\d+)\)\s*:\s*(?P<sev>Error|Warning):\s*(?P<msg>.*)$")
_RESULT = re.compile(r"^Result:\s*(?P<result>Succeeded|Failed|Cancelled)", re.IGNORECASE)
_UBT_ERROR = re.compile(r"^\s*(?:ERROR|Error):\s*(?P<msg>.+)$")
_LIVE_CODING = re.compile(r"Unable to build while Live Coding is active", re.IGNORECASE)


@dataclass
class BuildParse:
    result: str | None = None
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: int = 0


def parse(text: str) -> BuildParse:
    out = BuildParse()
    seen: set[tuple] = set()

    def add(file: str | None, line: int | None, code: str, msg: str) -> None:
        key = (file and file.lower(), line, code, msg.strip())
        if key not in seen:
            seen.add(key)
            out.errors.append(error(file, line, code, msg))

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line:
            continue
        if m := _RESULT.match(line):
            out.result = m["result"].capitalize()
            continue
        if _LIVE_CODING.search(line):
            add(None, None, "LIVE_CODING", line.strip() + " Close the editor (or disable Live Coding) and build again.")
            continue
        if m := _MSVC.match(line):
            if m["sev"] == "warning":
                out.warnings += 1
            else:
                add(m["file"].strip(), int(m["line"]), m["code"], m["msg"])
            continue
        if m := _TOOL.match(line):
            if m["sev"] == "warning":
                out.warnings += 1
            else:
                add(m["file"].strip(), None, m["code"], m["msg"])
            continue
        if m := _UHT.match(line):
            if m["sev"] == "Warning":
                out.warnings += 1
            else:
                add(m["file"].strip(), int(m["line"]), "UHT", m["msg"])
            continue
        if m := _UBT_ERROR.match(line):
            add(None, None, "UBT", m["msg"])
    return out
