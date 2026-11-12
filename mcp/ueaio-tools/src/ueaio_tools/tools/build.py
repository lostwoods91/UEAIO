"""build(): compile a target with Build.bat (UnrealBuildTool)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .. import engine, envelope, lock, runner, warm
from ..parsers import ubt
from ..profile import Profile

BUILD_TIMEOUT_S = 3 * 60 * 60
SOURCE_EXTS = {".cpp", ".h", ".hpp", ".inl", ".c", ".cs"}


def _source_fingerprint(profile: Profile) -> str:
    """Sorted list of source files under Source/ and project plugins. Only names, not contents."""
    roots = [profile.root / "Source", profile.root / "Plugins"]
    files = sorted(
        p.relative_to(profile.root).as_posix()
        for root in roots if root.is_dir()
        for p in root.rglob("*")
        if p.suffix.lower() in SOURCE_EXTS and "Intermediate" not in p.parts and "Binaries" not in p.parts
    )
    return hashlib.sha1("\n".join(files).encode()).hexdigest()


def _files_changed(profile: Profile, target: str) -> tuple[bool, Path, str]:
    """UBT can reuse a stale makefile and miss files added or removed seconds before a build.
    When the set of source files changed since our last build of this target, force a fresh makefile."""
    stamp = profile.root / ".ueaio" / "cache" / f"sources-{target}.sha1"
    current = _source_fingerprint(profile)
    previous = stamp.read_text(encoding="utf-8").strip() if stamp.is_file() else None
    return previous != current, stamp, current


def build(profile: Profile, target: str | None = None, config: str | None = None,
          platform: str | None = None, task_id: str | None = None) -> dict[str, Any]:
    d = profile.data
    target = target or d["targets"]["editor"]
    config = config or d["buildConfigs"]["iterate"]
    platform = platform or d["platforms"][0]

    stopped_warm = False
    if target == d["targets"]["editor"]:
        # The warm editor has the project's editor DLLs loaded, so linking would fail; and a task
        # holding the editor lock may be mid-way through content changes.
        holder = lock.holder_other_than(profile, task_id)
        if holder is not None:
            return envelope.make(envelope.LOCKED, f"LOCKED by {lock.describe(holder)}: the editor target can't be "
                                 "built while another task is changing content.", lock=holder)
        stopped_warm = warm.stop(profile)

    run_dir = runner.new_run_dir(profile.reports_dir, "build")
    cmd = [str(engine.build_bat(profile)), target, platform, config,
           f"-Project={profile.uproject}", "-WaitMutex"]
    changed, stamp, fingerprint = _files_changed(profile, target)
    if changed:
        cmd.append("-NoUBTMakefiles")
    res = runner.run(cmd, run_dir / "build.log", cwd=profile.root, timeout_s=BUILD_TIMEOUT_S)
    text = runner.read_text(res.log_path)
    parsed = ubt.parse(text)
    if res.exit_code == 0:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(fingerprint, encoding="utf-8")
    for e in parsed.errors:
        if e["file"]:
            e["file"] = profile.rel(e["file"])

    what = f"{target} {platform} {config}"
    ok = res.exit_code == 0 and parsed.result in (None, "Succeeded") and not res.timed_out
    if ok:
        summary = f"Build succeeded: {what}"
    elif res.timed_out:
        summary = f"Build timed out after {BUILD_TIMEOUT_S // 60} min: {what}"
    else:
        files = {e["file"] for e in parsed.errors if e["file"]}
        n = len(parsed.errors)
        if n:
            summary = f"Build failed: {what}: {n} error{'s' if n != 1 else ''}"
            if files:
                summary += f" in {len(files)} file{'s' if len(files) != 1 else ''}"
        else:
            summary = f"Build failed: {what} (no errors recognised; see log_tail)"

    return envelope.make(
        envelope.OK if ok else envelope.FAILED,
        summary,
        errors=parsed.errors,
        warnings_count=parsed.warnings,
        artifacts=[profile.rel(res.log_path)],
        duration_s=res.duration_s,
        log_path=profile.rel(res.log_path),
        exit_code=res.exit_code,
        log_tail=None if ok or parsed.errors else runner.tail(text),
        warm_editor_stopped=stopped_warm or None,
    )
