"""Locations of engine executables, derived from the profile's engine root."""

from __future__ import annotations

from pathlib import Path

from .profile import Profile


class EngineError(Exception):
    pass


def _require(path: Path, what: str) -> Path:
    if not path.is_file():
        raise EngineError(f"{what} not found at {path}. Check engine.root in the profile.")
    return path


def build_bat(profile: Profile) -> Path:
    return _require(profile.engine_root / "Engine/Build/BatchFiles/Build.bat", "Build.bat")


def editor_cmd(profile: Profile) -> Path:
    return _require(profile.engine_root / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe", "UnrealEditor-Cmd.exe")


def run_uat(profile: Profile) -> Path:
    return _require(profile.engine_root / "Engine/Build/BatchFiles/RunUAT.bat", "RunUAT.bat")
