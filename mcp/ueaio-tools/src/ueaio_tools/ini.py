"""Read values from Unreal config files (Config/Default*.ini).

Unreal ini files repeat keys (`+MapsToCook=...` once per map) and use `+`/`-`/`.`/`!` prefixes, which
configparser rejects, so this is a small line reader. It only reads the project's own Default*.ini;
platform and engine layers are not merged.
"""

from __future__ import annotations

import re
from pathlib import Path

_SECTION = re.compile(r"^\s*\[(?P<name>[^\]]+)\]\s*$")
_FILEPATH = re.compile(r'(?:FilePath|Path)\s*=\s*"(?P<path>[^"]*)"')


def values(path: Path, section: str, key: str) -> list[str]:
    """Every value of `key` in `section`, in file order: `Key=v` replaces, `+Key=v` appends, `-Key=v` removes."""
    if not path.is_file():
        return []
    out: list[str] = []
    current = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        if m := _SECTION.match(line):
            current = m["name"].strip()
            continue
        if current != section or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        op = name[0] if name[:1] in "+-.!" else ""
        if name.lstrip("+-.!") != key:
            continue
        if op == "-":
            out = [v for v in out if v != value]
        elif op == "!":
            out = []
        elif op in ("+", "."):
            out.append(value)
        else:
            out = [value]
    return out


def value(path: Path, section: str, key: str) -> str | None:
    found = values(path, section, key)
    return found[-1] if found else None


def struct_path(text: str) -> str:
    """`(FilePath="/Game/Maps/L_X")` -> `/Game/Maps/L_X`; plain text is returned stripped."""
    m = _FILEPATH.search(text)
    return (m["path"] if m else text).strip()


def map_package(map: str) -> str:
    """'/Game/Maps/L_X.L_X' -> '/Game/Maps/L_X' (case kept)."""
    return map.strip().split(".")[0]
