"""register_module / enable_plugin: typed edits of the .uproject, the target files and write scopes.

Nobody may edit the .uproject or the profile's writeScopes by hand (hooks); these tools do the
narrow edits that a new module or plugin needs, and only when an accepted ADR covers the change
(the human approved it). The module or plugin code itself is written by the owning agent.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

from .. import envelope
from ..profile import Profile, plugin_root

MODULE_TYPES = ("Runtime", "Editor", "UncookedOnly", "DeveloperTool")
_STATUS = re.compile(r"^\s*-?\s*\**Status:?\**:?\s*([A-Za-z]+)", re.IGNORECASE | re.MULTILINE)


def _init_script() -> ModuleType:
    path = plugin_root() / "skills" / "init" / "scripts" / "ueaio_init.py"
    spec = importlib.util.spec_from_file_location("ueaio_init", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def accepted_adr(profile: Profile, adr: str) -> tuple[Path | None, str | None]:
    """(path, None) if the ADR exists and is accepted, else (path or None, problem)."""
    if not re.fullmatch(r"ADR-\d+", adr or "", re.IGNORECASE):
        return None, f"'{adr}' is not an ADR id (ADR-nnnn)."
    folder = profile.state_dir("adr")
    match = next((f for f in sorted(folder.glob("*.md")) if f.stem.upper() == adr.upper()
                  or f.stem.upper().startswith(adr.upper() + "-")), None) if folder.is_dir() else None
    if match is None:
        return None, f"{adr} doesn't exist in {profile.rel(folder)}."
    m = _STATUS.search(match.read_text(encoding="utf-8", errors="replace"))
    status = m.group(1).lower() if m else "unknown"
    if status != "accepted":
        return match, f"{adr} is {status}; the human must accept it first."
    return match, None


def _add_scope(profile: Profile, owner: str, pattern: str) -> bool:
    raw = json.loads(profile.path.read_text(encoding="utf-8-sig"))
    scopes = raw.setdefault("writeScopes", {}).setdefault(owner, [])
    if pattern in scopes:
        return False
    scopes.append(pattern)
    profile.path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    return True


def register_module(profile: Profile, name: str, module_type: str, adr: str,
                    owner: str = "gameplay-cpp") -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
        return envelope.make(envelope.FAILED, f"Invalid module name: {name!r}")
    if module_type not in MODULE_TYPES:
        return envelope.make(envelope.FAILED, f"type must be one of {', '.join(MODULE_TYPES)}")
    adr_path, problem = accepted_adr(profile, adr)
    if problem:
        return envelope.make(envelope.FAILED, f"Refused: {problem}")
    init = _init_script()
    changes: list[str] = []
    if init.add_uproject_module(profile.uproject, name, module_type):
        changes.append(f"{profile.rel(profile.uproject)}: module {name} ({module_type})")
    targets = profile.data["targets"]
    wanted = [targets["editor"]] + ([targets["game"]] if module_type == "Runtime" and targets.get("game") else [])
    if module_type == "Runtime" and targets.get("server"):
        wanted.append(targets["server"])
    warnings = []
    for target in wanted:
        target_file = profile.root / "Source" / f"{target}.Target.cs"
        status = init.add_target_module(target_file, name)
        if status == "updated":
            changes.append(f"{profile.rel(target_file)}: ExtraModuleNames += {name}")
        elif status != "present":
            warnings.append(status)
    if _add_scope(profile, owner, f"Source/{name}/**"):
        changes.append(f"{profile.rel(profile.path)}: writeScopes.{owner} += Source/{name}/**")
    summary = f"Module {name} registered under {adr}" if changes else f"Module {name} was already registered"
    return envelope.make(envelope.OK, summary, changes=changes, warning="; ".join(warnings) or None,
                         hint=f"Create Source/{name}/{name}.Build.cs and the module's .h/.cpp, then build().")


def enable_plugin(profile: Profile, name: str, adr: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
        return envelope.make(envelope.FAILED, f"Invalid plugin name: {name!r}")
    _, problem = accepted_adr(profile, adr)
    if problem:
        return envelope.make(envelope.FAILED, f"Refused: {problem}")
    enabled = _init_script().enable_plugins(profile.root, [name])
    if not enabled:
        return envelope.make(envelope.OK, f"Plugin {name} was already enabled")
    return envelope.make(envelope.OK, f"Plugin {name} enabled under {adr}", changes=[f"{profile.rel(profile.uproject)}: plugin {name}"],
                         hint="Add the plugin's modules to the Build.cs that uses them, then build().")
