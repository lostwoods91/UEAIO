"""release_check / approve_release (docs/05, docs/06 `package-release`): is a package ready to release, and
keeping the one the human approved.

- release_check: pure Python, no engine. Reads the profile's `release` section, the project's Default*.ini
  and the manifests package() writes, and lists PASS / WARN / FAIL items: the release config and the test
  config are packaged from the current commit with nothing changed since, the version is set, the start map
  is the game default map, every release map is cooked, cooked maps outside the release are known, cook
  warnings and size are within limits, and the play-through tests (`release.playthroughTests`: tests that
  play from the start map through real input) passed in a packaged run with a renderer on the test package
  from the current commit. The other run-time checks (the rest of the packaged tests, launch tests) are the
  build-integration agent's tool calls; the checklist template brings both together.
- approve_release: the orchestrator's last step after the human said yes at the `package-release`
  checkpoint. Re-runs release_check, copies the release package to Saved/UEAIO/Releases/<version>-<platform>-
  <config>/ with release.json, and writes the human's words into the request report and the checklist.
  It never tags, pushes, uploads or deletes anything.
"""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .. import envelope, ini
from ..parsers import automation
from ..profile import Profile
from . import package as pkg

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
MAPS_SETTINGS = "/Script/EngineSettings.GameMapsSettings"
PACKAGING_SETTINGS = "/Script/UnrealEd.ProjectPackagingSettings"


def releases_dir(profile: Profile) -> Path:
    return profile.root / "Saved" / "UEAIO" / "Releases"


def _item(items: list[dict[str, Any]], check: str, status: str, detail: str) -> None:
    items.append({"check": check, "status": status, "detail": detail})


def _same_map(a: str, b: str) -> bool:
    return ini.map_package(a).lower() == ini.map_package(b).lower()


def _check_package(profile: Profile, items: list[dict[str, Any]], platform: str, config: str, role: str,
                   head: str | None, dirty: list[str], limits: dict[str, Any]) -> dict[str, Any] | None:
    folder = pkg.package_dir(profile, platform, config)
    manifest = pkg.read_manifest(folder)
    label = f"{role} package ({platform} {config})"
    if manifest is None:
        _item(items, label, FAIL, f"no package with a manifest in {profile.rel(folder)}; run package(config={config})")
        return None
    exe = folder / manifest.get("exe", "")
    if not exe.is_file():
        _item(items, label, FAIL, f"the manifest names {manifest.get('exe')}, which is missing")
        return None
    if manifest.get("commit") != head:
        _item(items, label, FAIL, f"packaged from {str(manifest.get('commit'))[:10]}, the project is at {str(head)[:10]}: "
                                  "package again")
    elif manifest.get("dirty"):
        _item(items, label, FAIL, f"packaged with uncommitted changes ({', '.join(manifest['dirty'][:5])}): commit, "
                                  "then package again")
    elif dirty:
        _item(items, label, FAIL, "changed since packaging (see working tree)")
    else:
        _item(items, label, PASS, f"{profile.rel(exe)}, commit {str(head)[:10]}, {manifest.get('size_mb')} MB, "
                                  f"packaged {manifest.get('packaged_at')}")
    warnings = int(manifest.get("cook_warnings") or 0)
    allowed = int(limits.get("maxCookWarnings", 0))
    lines = manifest.get("cook_warning_lines") or []
    _item(items, f"cook warnings ({config})", PASS if warnings <= allowed else FAIL,
          f"{warnings} (allowed {allowed})" + (": " + " | ".join(lines[:5]) if lines else ""))
    max_mb = limits.get("maxSizeMB")
    if max_mb and role == "release":
        size = manifest.get("size_mb") or 0
        _item(items, f"size ({config})", PASS if size <= max_mb else FAIL, f"{size} MB (limit {max_mb} MB)")
    return manifest | {"build_path": profile.rel(exe), "folder": profile.rel(folder)}


def _matches(name: str, wanted: str) -> bool:
    """A play-through entry is a full test name, or a prefix ending with '.' for a group of tests."""
    return name.startswith(wanted) if wanted.endswith(".") else name == wanted


def _check_playthrough(profile: Profile, items: list[dict[str, Any]], rel: dict[str, Any], test_config: str,
                       head: str | None) -> None:
    check = "play-through"
    wanted = [w.strip() for w in rel.get("playthroughTests") or [] if w.strip()]
    if not wanted:
        _item(items, check, FAIL, "release.playthroughTests is empty: name the packaged functional tests that play "
                                  "the game from the start map through real input (Slate mouse and key events, no "
                                  "test hooks), such as clicking Start and moving the player")
        return
    for run_dir, rec in pkg.packaged_test_runs(profile):
        if rec.get("commit") != head or rec.get("config") != test_config or not rec.get("rendering"):
            continue
        tests = rec.get("tests") or []
        found = {w: [t for t in tests if _matches(str(t.get("name", "")), w)] for w in wanted}
        if not all(found.values()):
            continue
        ran = [t for group in found.values() for t in group]
        bad = [f"{t['name']}: {t.get('state')}" for t in ran if t.get("state") not in automation.PASSING]
        noisy = [f"{t['name']}: {t['warnings']} warning(s)" for t in ran if t.get("warnings")]
        where = profile.rel(run_dir)
        if bad:
            _item(items, check, FAIL, f"{len(bad)} of {len(ran)} failed in {where}: {', '.join(bad[:5])}")
        elif noisy:
            _item(items, check, WARN, f"{len(ran)} passed in {where} with warnings (check none is a skip): "
                                      f"{', '.join(noisy[:5])}")
        else:
            _item(items, check, PASS, f"{len(ran)} passed with a renderer in {where}: "
                                      f"{', '.join(t['name'] for t in ran[:5])}")
        return
    _item(items, check, FAIL, f"no packaged test run with a renderer on the {test_config} package from "
                              f"{str(head)[:10]} includes {', '.join(wanted)}: "
                              f"run_packaged_tests(config={test_config}, rendering=true) with a filter that covers them")


def release_check(profile: Profile, platform: str | None = None) -> dict[str, Any]:
    d = profile.data
    rel = d.get("release") or {}
    platform = platform or d["platforms"][0]
    items: list[dict[str, Any]] = []
    maps = [ini.map_package(m) for m in rel.get("maps") or []]
    config = rel.get("config") or d["buildConfigs"]["iterate"]
    test_config = rel.get("testConfig") or config
    if not maps:
        _item(items, "release maps", FAIL, "the profile's release.maps is empty: list the maps the release ships, "
                                           "start map first")
    for role, cfg in (("release", config), ("test", test_config)):
        if cfg not in d["buildConfigs"]["package"]:
            _item(items, f"{role} config", FAIL, f"{cfg} is not in buildConfigs.package {d['buildConfigs']['package']}")
    if test_config in ("Shipping", "Test"):
        _item(items, "test config", FAIL, f"{test_config} has no automation tests; use Development (or DebugGame)")

    head, dirty = pkg.git_state(profile)
    _item(items, "working tree", FAIL if dirty else PASS,
          f"uncommitted changes under {', '.join(pkg.BUILT_FROM)} or the .uproject: {', '.join(dirty[:8])}"
          + (f" (+{len(dirty) - 8} more)" if len(dirty) > 8 else "") + "; commit before packaging" if dirty
          else f"clean at {str(head)[:10]}")
    packages: dict[str, Any] = {}
    for role, cfg in (("release", config), ("test", test_config)):
        if role == "test" and cfg == config:
            continue
        m = _check_package(profile, items, platform, cfg, role, head, dirty, rel)
        if m:
            packages[cfg] = m

    if test_config not in ("Shipping", "Test"):
        _check_playthrough(profile, items, rel, test_config, head)

    version = pkg.project_version(profile)
    if not version:
        _item(items, "version", FAIL, f"ProjectVersion is not set in Config/DefaultGame.ini [{pkg.GENERAL_SETTINGS}]")
    else:
        stale = [c for c, m in packages.items() if m.get("version") != version]
        _item(items, "version", FAIL if stale else PASS,
              f"{version}" + (f"; packaged as {', '.join(f'{c}={packages[c].get('version')}' for c in stale)}"
                              if stale else ""))

    engine_ini = profile.root / "Config" / "DefaultEngine.ini"
    game_ini = profile.root / "Config" / "DefaultGame.ini"
    default_map = ini.value(engine_ini, MAPS_SETTINGS, "GameDefaultMap")
    if maps:
        ok = bool(default_map) and _same_map(default_map, maps[0])
        _item(items, "start map", PASS if ok else FAIL,
              f"GameDefaultMap is {default_map or 'not set'}" + ("" if ok else f"; release.maps starts with {maps[0]}"))
    cooked = [ini.map_package(ini.struct_path(v)) for v in ini.values(game_ini, PACKAGING_SETTINGS, "MapsToCook")]
    if default_map:
        cooked.append(ini.map_package(default_map))
    missing = [m for m in maps if not any(_same_map(m, c) for c in cooked)]
    if maps:
        _item(items, "release maps cooked", FAIL if missing else PASS,
              f"not in +MapsToCook: {', '.join(missing)}" if missing else ", ".join(maps))
    known = maps + [ini.map_package(m) for m in rel.get("extraCookedMaps") or []]
    extra = sorted({c for c in cooked if not any(_same_map(c, k) for k in known)})
    _item(items, "other cooked maps", WARN if extra else PASS,
          f"cooked but not in release.maps or release.extraCookedMaps: {', '.join(extra)}" if extra
          else "only release maps and listed extra maps")

    fails = [i for i in items if i["status"] == FAIL]
    warns = [i for i in items if i["status"] == WARN]
    summary = (f"Release {version or '(no version)'} {platform} {config}: "
               + (f"{len(fails)} check(s) failed" if fails else "ready") + (f", {len(warns)} warning(s)" if warns else ""))
    release_pkg = packages.get(config)
    return envelope.make(
        envelope.FAILED if fails else envelope.OK, summary,
        errors=[envelope.error(None, None, "RELEASE_CHECK", f"{i['check']}: {i['detail']}") for i in fails],
        warnings_count=len(warns), items=items, version=version, commit=head, platform=platform,
        config=config, test_config=test_config, maps=maps,
        build_path=release_pkg["build_path"] if release_pkg else None,
        test_build_path=packages[test_config]["build_path"] if test_config in packages else None,
        checklist=f"{d['paths']['reports'].strip('/')}/release/{version}.md" if version else None)


def _append(path: Path, text: str) -> None:
    body = path.read_text(encoding="utf-8")
    if not body.endswith("\n"):
        body += "\n"
    path.write_text(body + text, encoding="utf-8", newline="\n")


def approve_release(profile: Profile, version: str, approval: str = "", request: str | None = None,
                    platform: str | None = None) -> dict[str, Any]:
    approval = (approval or "").strip()
    if "package-release" in profile.data.get("humanCheckpoints", []) and not approval:
        return envelope.make(envelope.FAILED, "package-release is a human checkpoint: show the human the release "
                             "checklist, wait for their yes, and pass their words as `approval`.",
                             errors=[envelope.error(None, None, "NO_APPROVAL", "approval is empty")])
    request_path = None
    if request:
        try:
            request_path = profile.resolve_in_project(request)
        except ValueError as exc:
            return envelope.make(envelope.FAILED, str(exc))
        if not request_path.is_file() or not request_path.is_relative_to((profile.reports_dir / "requests").resolve()):
            return envelope.make(envelope.FAILED, f"request must be an existing report under "
                                 f"{profile.rel(profile.reports_dir / 'requests')}/: {request}")
    check = release_check(profile, platform)
    if check["status"] != envelope.OK:
        return envelope.make(envelope.FAILED, f"release_check fails now, nothing approved: {check['summary']}",
                             errors=check["errors"], items=check["items"])
    if version.strip() != check["version"]:
        return envelope.make(envelope.FAILED, f"version {version} doesn't match ProjectVersion {check['version']}",
                             errors=[envelope.error(None, None, "VERSION_MISMATCH", version)])
    platform, config = check["platform"], check["config"]
    source = pkg.package_dir(profile, platform, config)
    dest = releases_dir(profile) / f"{check['version']}-{platform}-{config}"
    if dest.exists():
        return envelope.make(envelope.FAILED, f"{profile.rel(dest)} already exists: a released version is never "
                             "overwritten; raise ProjectVersion for a new release.",
                             errors=[envelope.error(None, None, "RELEASE_EXISTS", profile.rel(dest))])
    shutil.copytree(source, dest)
    checklist = profile.root / check["checklist"] if check["checklist"] else None
    record = {"version": check["version"], "platform": platform, "config": config, "commit": check["commit"],
              "test_config": check["test_config"], "maps": check["maps"], "approval": approval or None,
              "approved_on": date.today().isoformat(),
              "copied_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "request": profile.rel(request_path) if request_path else None,
              "checklist": check["checklist"] if checklist and checklist.is_file() else None,
              "items": check["items"]}
    (dest / "release.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    line = (f"Approved by the human, {date.today().isoformat()}: \"{approval}\"\n\n" if approval else "") + \
           f"Release {check['version']} ({platform} {config}, commit {str(check['commit'])[:10]}) copied to {profile.rel(dest)}\n"
    recorded = []
    for path in (request_path, checklist if checklist and checklist.is_file() else None):
        if path:
            _append(path, f"\n## Release approval\n\n{line}")
            recorded.append(profile.rel(path))
    exe = dest / Path(check["build_path"]).relative_to(profile.rel(source)) if check["build_path"] else None
    return envelope.make(envelope.OK, f"Release {check['version']} approved and copied to {profile.rel(dest)}",
                         artifacts=[profile.rel(dest / "release.json")], release_dir=profile.rel(dest),
                         build_path=profile.rel(exe) if exe else None, commit=check["commit"],
                         approval_recorded_in=recorded or None,
                         note="Nothing was tagged, pushed or uploaded. Commit the request report and checklist "
                              "with `commit` after the human's yes.")
