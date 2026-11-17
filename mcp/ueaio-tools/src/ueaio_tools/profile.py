"""Discovery, validation and defaults for the target profile (.ueaio/project.json, docs/04)."""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema

PROFILE_DIR = ".ueaio"
PROFILE_FILE = "project.json"


class ProfileError(Exception):
    """The profile is missing or invalid. The message is shown to the agent as-is."""


def plugin_root() -> Path:
    env = os.environ.get("UEAIO_PLUGIN_ROOT")
    if env:
        return Path(env)
    # <plugin>/mcp/ueaio-tools/src/ueaio_tools/profile.py
    return Path(__file__).resolve().parents[4]


def schema_path() -> Path:
    return plugin_root() / "templates" / "profile.schema.json"


def start_dir() -> Path:
    for var in ("UEAIO_PROJECT_DIR", "CLAUDE_PROJECT_DIR"):
        value = os.environ.get(var)
        if value:
            return Path(value)
    return Path.cwd()


def find_profile(start: Path) -> Path | None:
    start = start.resolve()
    for folder in (start, *start.parents):
        candidate = folder / PROFILE_DIR / PROFILE_FILE
        if candidate.is_file():
            return candidate
    return None


def fill_defaults(schema: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of data with schema defaults applied, recursing into nested objects."""
    out = copy.deepcopy(data)
    for key, sub in schema.get("properties", {}).items():
        if key not in out:
            if "default" in sub:
                out[key] = copy.deepcopy(sub["default"])
            elif sub.get("type") == "object" and "properties" in sub:
                out[key] = fill_defaults(sub, {})
        elif isinstance(out[key], dict) and "properties" in sub:
            out[key] = fill_defaults(sub, out[key])
    return out


@dataclass(frozen=True)
class Profile:
    root: Path
    path: Path
    data: dict[str, Any]

    @property
    def name(self) -> str:
        return self.data["name"]

    @property
    def uproject(self) -> Path:
        return self.root / self.data["uproject"]

    @property
    def engine_root(self) -> Path:
        return Path(self.data["engine"]["root"])

    def state_dir(self, key: str) -> Path:
        return self.root / self.data["paths"][key]

    @property
    def reports_dir(self) -> Path:
        return self.state_dir("reports")

    def rel(self, path: Path | str) -> str:
        """Path relative to the project root (forward slashes) when inside it, else absolute."""
        p = Path(path)
        try:
            return p.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()

    def resolve_in_project(self, path: str) -> Path:
        """Resolve a caller-supplied path and refuse anything outside the project root."""
        p = Path(path)
        if not p.is_absolute():
            p = self.root / p
        p = p.resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise ValueError(f"Path is outside the project root: {path}")
        return p

    def summary(self) -> dict[str, Any]:
        d = self.data
        keys = ("name", "uproject", "engine", "modules", "targets", "platforms",
                "buildConfigs", "tests", "paths", "assetLibraries", "humanCheckpoints")
        return {"root": self.root.as_posix(), **{k: d[k] for k in keys}}


def _derive(data: dict[str, Any]) -> None:
    """Defaults that depend on other fields: target names and test filters from the .uproject name."""
    stem = Path(data["uproject"]).stem
    targets = data.setdefault("targets", {})
    targets.setdefault("editor", f"{stem}Editor")
    targets.setdefault("game", stem)
    targets.setdefault("server", None)
    tests = data.setdefault("tests", {})
    tests.setdefault("filter", f"{stem}.")
    tests.setdefault("smokeFilter", f"{stem}.Smoke.")
    tests.setdefault("functionalFilter", f"{stem}.Functional.")


def load(start: Path | None = None) -> Profile:
    start = start or start_dir()
    path = find_profile(start)
    if path is None:
        raise ProfileError(
            f"No {PROFILE_DIR}/{PROFILE_FILE} found in {start} or any parent folder. "
            "Run the ueaio:init skill to onboard this Unreal project."
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ProfileError(f"{path}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc

    schema = json.loads(schema_path().read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    problems = sorted(validator.iter_errors(raw), key=lambda e: [str(p) for p in e.absolute_path])
    if problems:
        lines = [f"- {'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in problems[:10]]
        raise ProfileError(f"{path} does not match the UEAIO profile schema:\n" + "\n".join(lines))

    data = fill_defaults(schema, raw)
    _derive(data)
    root = path.parent.parent
    profile = Profile(root=root, path=path, data=data)
    if not profile.uproject.is_file():
        raise ProfileError(f"{path}: uproject '{data['uproject']}' not found in {root}")
    return profile
