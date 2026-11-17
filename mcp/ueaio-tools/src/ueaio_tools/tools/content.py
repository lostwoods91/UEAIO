"""Content tools (docs/05): query_assets, validate_assets, capture_screenshot, and warm-editor admin.

The editor-side work is done by scripts in editor_scripts/, run warm (query, validate) or in a cold
rendering editor (screenshots). Each script reads a payload JSON and writes its result JSON to a file.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .. import envelope, lock, runner, warm
from ..profile import Profile
from .python import default_mode, run_script

SCRIPTS = Path(__file__).resolve().parents[1] / "editor_scripts"
BLANK_STDDEV = 2.0          # grey-level spread below this = a flat image (black, white, one colour)
DEFAULT_TOLERANCE = 2.0     # mean absolute difference per channel (0-255) allowed against the baseline


def _run_editor_script(profile: Profile, name: str, payload: dict[str, Any], *, mode: str,
                       rendering: bool = False, uproject: Path | None = None
                       ) -> tuple[dict[str, Any], dict[str, Any] | None, Path]:
    run_dir = runner.new_run_dir(profile.reports_dir, name)
    payload = {**payload, "result_path": str(run_dir / "result.json")}
    payload_path = run_dir / "payload.json"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    env = run_script(profile, SCRIPTS / f"{name}.py", [payload_path.as_posix()], mode, rendering, uproject)
    result_path = Path(payload["result_path"])
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else None
    return env, result, run_dir


def _script_failed(env: dict[str, Any], what: str) -> dict[str, Any]:
    env = dict(env)
    env["status"] = envelope.FAILED
    env["summary"] = f"{what} failed: {env.get('summary', '')}"
    return env


def _content_roots(profile: Profile) -> tuple[list[str], list[str]]:
    content = profile.data["content"]
    return list(content["roots"]), list(content["readOnlyRoots"])


# ---------------------------------------------------------------------------------------- query

def query_assets(profile: Profile, path: str | None = None, class_name: str | None = None,
                 tags: dict[str, str] | None = None, dependencies: bool = False, limit: int = 200) -> dict[str, Any]:
    roots, _ = _content_roots(profile)
    payload = {"paths": [path] if path else roots, "class": class_name, "tags": tags or {},
               "dependencies": dependencies, "limit": limit}
    env, result, _ = _run_editor_script(profile, "query_assets", payload, mode=default_mode(profile, False))
    if result is None:
        return _script_failed(env, "query_assets")
    shown = len(result["assets"])
    summary = f"{result['total']} asset(s) match" + (f" (first {shown} shown)" if shown < result["total"] else "")
    return envelope.make(envelope.OK, summary, duration_s=env.get("duration_s"), total=result["total"],
                         assets=result["assets"])


# ------------------------------------------------------------------------------------- validate

def validate_assets(profile: Profile, paths: list[str] | None = None, limit: int = 1000) -> dict[str, Any]:
    roots, read_only = _content_roots(profile)
    payload = {"paths": paths or roots, "exclude": [] if paths else read_only, "limit": limit}
    env, result, run_dir = _run_editor_script(profile, "validate_assets", payload, mode=default_mode(profile, False))
    if result is None:
        return _script_failed(env, "validate_assets")
    errors = [envelope.error(a["path"], None, a["class"], m) for a in result["assets"] for m in a["errors"]]
    invalid = [a for a in result["assets"] if a["errors"] or a["result"] == "INVALID"]
    for a in invalid:
        if not a["errors"]:
            errors.append(envelope.error(a["path"], None, a["class"], "Invalid (no message from the validators)"))
    warnings = sum(len(a["warnings"]) for a in result["assets"])
    (run_dir / "validation.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    ok = not invalid
    summary = (f"Validation passed: {result['checked']} asset(s) checked" if ok
               else f"Validation failed: {len(invalid)} of {result['checked']} asset(s) invalid")
    if warnings:
        summary += f", {warnings} warning(s)"
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors, warnings_count=warnings,
                         artifacts=[profile.rel(run_dir / "validation.json")], duration_s=env.get("duration_s"),
                         checked=result["checked"], skipped=result["skipped"],
                         warnings=[{"path": a["path"], "messages": a["warnings"]} for a in result["assets"] if a["warnings"]] or None)


# ----------------------------------------------------------------------------------- screenshots

def image_stats(path: Path) -> dict[str, Any]:
    from PIL import Image, ImageStat
    with Image.open(path) as img:
        grey = img.convert("L")
        stat = ImageStat.Stat(grey)
        return {"width": img.width, "height": img.height, "mean": round(stat.mean[0], 2),
                "stddev": round(stat.stddev[0], 2)}


def image_difference(a: Path, b: Path) -> float | None:
    """Mean absolute difference per channel (0-255); None if the sizes differ."""
    from PIL import Image, ImageChops, ImageStat
    with Image.open(a) as ia, Image.open(b) as ib:
        if ia.size != ib.size:
            return None
        diff = ImageChops.difference(ia.convert("RGB"), ib.convert("RGB"))
        return round(sum(ImageStat.Stat(diff).mean) / 3, 3)


def check_images(images: list[Path], expected_size: tuple[int, int], baseline_dir: Path | None,
                 tolerance: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Per-image checks: exists, size, not blank, within tolerance of the baseline. Returns (rows, errors)."""
    rows, errors = [], []
    for img in images:
        row: dict[str, Any] = {"image": img.name}
        if not img.is_file():
            errors.append(envelope.error(img.name, None, "MISSING", "Screenshot was not written"))
            rows.append(row)
            continue
        stats = image_stats(img)
        row.update(stats)
        if (stats["width"], stats["height"]) != tuple(expected_size):
            errors.append(envelope.error(img.name, None, "SIZE", f"{stats['width']}x{stats['height']}, expected "
                                         f"{expected_size[0]}x{expected_size[1]}"))
        if stats["stddev"] < BLANK_STDDEV:
            errors.append(envelope.error(img.name, None, "BLANK", f"Image is flat (grey mean {stats['mean']}, "
                                         f"spread {stats['stddev']}): unlit, empty or not rendered"))
        if baseline_dir is not None:
            base = baseline_dir / img.name
            if base.is_file():
                diff = image_difference(img, base)
                row["baseline_diff"] = diff
                if diff is None or diff > tolerance:
                    errors.append(envelope.error(img.name, None, "BASELINE",
                                                 f"Differs from baseline {base.name}: {diff if diff is not None else 'size mismatch'} "
                                                 f"(tolerance {tolerance})"))
            else:
                row["baseline_diff"] = "no baseline"
        rows.append(row)
    return rows, errors


def baseline_dir_for(profile: Profile, spec_file: Path) -> Path:
    return profile.state_dir("specs") / "screenshots" / "baselines" / spec_file.stem


def capture_screenshot(profile: Profile, spec_path: str, update_baseline: bool = False,
                       tolerance: float = DEFAULT_TOLERANCE) -> dict[str, Any]:
    try:
        spec_file = profile.resolve_in_project(spec_path)
    except ValueError as exc:
        return envelope.make(envelope.FAILED, str(exc))
    if not spec_file.is_file():
        return envelope.make(envelope.FAILED, f"Screenshot spec not found: {spec_path}")
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    if not spec.get("map") or not spec.get("bookmarks"):
        return envelope.make(envelope.FAILED, "The spec needs 'map' and at least one bookmark "
                             "({name, location: [x,y,z], rotation: [pitch,yaw,roll]}).")
    out_dir = runner.new_run_dir(profile.reports_dir, "screenshots")
    env, result, _ = _run_editor_script(profile, "capture_screenshot", {"spec": spec, "out_dir": str(out_dir)},
                                        mode="editor", rendering=True)
    if result is None:
        return _script_failed(env, "capture_screenshot")
    images = [Path(p) for p in result["images"]]
    baselines = baseline_dir_for(profile, spec_file)
    size = tuple(spec.get("resolution", [1280, 720]))
    rows, errors = check_images(images, size, None if update_baseline else baselines, tolerance)
    if update_baseline and not errors:
        baselines.mkdir(parents=True, exist_ok=True)
        for img in images:
            shutil.copyfile(img, baselines / img.name)
    ok = not errors
    summary = f"{len(images)} screenshot(s) " + ("passed the checks" if ok else f"with {len(errors)} problem(s)")
    if update_baseline and ok:
        summary += f"; baselines updated in {profile.rel(baselines)}"
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors,
                         artifacts=[profile.rel(p) for p in images], duration_s=env.get("duration_s"),
                         images=rows, log_path=env.get("log_path"))


# ----------------------------------------------------------------------------------- editor admin

def editor_status(profile: Profile) -> dict[str, Any]:
    holder = lock.read(profile)
    info = warm.status(profile)
    lock_info = None
    if holder:
        lock_info = {**holder, "stale": lock.is_stale(profile, holder), "describe": lock.describe(holder)}
    running = "running" if info["running"] else "not running"
    held = f"lock held by {lock.describe(holder)}" if holder else "lock free"
    return envelope.make(envelope.OK, f"Warm editor {running}; {held}", editor=info, lock=lock_info)


def editor_restart(profile: Profile) -> dict[str, Any]:
    was_running = warm.stop(profile)
    released = lock.release(profile)
    return envelope.make(envelope.OK, "Warm editor stopped" if was_running else "No warm editor was running",
                         lock_released=released,
                         hint="The next warm call starts a fresh editor.")


def release_editor_lock(profile: Profile, task_id: str) -> dict[str, Any]:
    if lock.release(profile, task_id):
        return envelope.make(envelope.OK, f"Editor lock released by {task_id}")
    holder = lock.read(profile)
    if holder is None:
        return envelope.make(envelope.OK, "The editor lock was already free")
    return envelope.make(envelope.FAILED, f"{task_id} doesn't hold the lock; it's held by {lock.describe(holder)}")
