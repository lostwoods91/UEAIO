#!/usr/bin/env python3
"""Deterministic file work for the ueaio:init skill. Standard library only.

Commands (all print JSON to stdout):
  detect <project_dir>
  scaffold <project_dir> --engine-root <path> [--engine-version 5.8] [--source-build]
           [--editor-module <Name>] [--test-prefix <Prefix>]
  add-editor-module <project_dir> --name <Name> [--runtime-module <Name>]
  add-editor-extra <project_dir> --name <EditorModule> --extra statetree|validators
  enable-plugins <project_dir>
  refresh-templates <project_dir>

Nothing is ever overwritten (existing files are reported as "skipped"), except by refresh-templates,
which replaces the plugin-owned copies in .ueaio/templates/. scaffold and refresh-templates also keep
a marked UEAIO block in .gitignore (only the lines between the markers are replaced).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = PLUGIN_ROOT / "templates"
REQUIRED_PLUGINS = ["PythonScriptPlugin", "EditorScriptingUtilities"]
# Optional helper sets for the editor module (templates/editor-module-extras/<name>).
EDITOR_EXTRAS = {
    "statetree": {
        "modules": ["AssetTools", "Json", "GameplayTags", "StateTreeModule", "StateTreeEditorModule", "PropertyBindingUtils"],
        "plugins": ["StateTree"],
    },
    "validators": {
        "modules": ["DataValidation"],
        "plugins": ["DataValidation"],
    },
}
STATE_DIRS = ["Tasks", "Reports/tasks", "Docs/ADR", "Specs", "Catalog", "Scripts/Python"]
# Plugin-owned templates copied into the project (.ueaio/templates/); refresh-templates updates them.
PROJECT_TEMPLATES = ["task.md", "report.md", "adr.md", "release-checklist.md"]
GITIGNORE_BEGIN = "# >>> UEAIO (managed by ueaio:init; edits between these markers are replaced)"
GITIGNORE_END = "# <<< UEAIO"


def gitignore_block(reports: str = "Reports") -> str:
    """Local editor state, and the timestamped run folders the tools write under Reports/<kind>/.
    Tasks, task/request reports, reviews and ADRs stay tracked: they are the request history."""
    lines = [
        GITIGNORE_BEGIN,
        ".ueaio/editor.lock",
        ".ueaio/cache/",
        f"{reports}/logs/",
        f"{reports}/**/*.log",
        f"{reports}/*/20??-??-??T*/",
        GITIGNORE_END,
    ]
    return "\n".join(lines) + "\n"


def update_gitignore(project_dir: Path, reports: str, report: dict) -> None:
    path = project_dir / ".gitignore"
    block = gitignore_block(reports)
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    text = old or ""
    if GITIGNORE_BEGIN in text and GITIGNORE_END in text:
        head, rest = text.split(GITIGNORE_BEGIN, 1)
        tail = rest.split(GITIGNORE_END, 1)[1].lstrip("\r\n")
        new = head + block + tail
    else:
        sep = "" if not text else ("\n" if text.endswith("\n") else "\n\n")
        new = text + sep + block
    if new == old:
        report.setdefault("unchanged", []).append(path.as_posix())
        return
    path.write_text(new, encoding="utf-8", newline="\n")
    report.setdefault("updated" if old is not None else "created", []).append(path.as_posix())


# ---------------------------------------------------------------- helpers

def find_uproject(project_dir: Path) -> Path:
    found = sorted(project_dir.glob("*.uproject"))
    if not found:
        raise SystemExit(f"No .uproject in {project_dir}")
    if len(found) > 1:
        raise SystemExit(f"Several .uproject files in {project_dir}: {[f.name for f in found]}; run init per project folder")
    return found[0]


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent="\t") + "\n", encoding="utf-8")


def write_new(path: Path, text: str, report: dict) -> None:
    if path.exists():
        report.setdefault("skipped", []).append(path.as_posix())
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    report.setdefault("created", []).append(path.as_posix())


def fill(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def copy_template_tree(src_root: Path, dest_root: Path, values: dict[str, str], report: dict) -> None:
    """Copy a template folder, filling {{placeholders}} in file names and contents; never overwrites."""
    for src in sorted(src_root.rglob("*")):
        if src.is_file():
            rel = Path(fill(src.relative_to(src_root).as_posix(), values))
            write_new(dest_root / rel, fill(src.read_text(encoding="utf-8"), values), report)


def engine_candidates(association: str) -> list[dict]:
    """Engine installs that could match EngineAssociation (launcher list, registry, default path)."""
    out: list[dict] = []
    seen: set[str] = set()

    def add(root: str, source: str, version: str | None = None, build_id: str | None = None) -> None:
        norm = Path(root).as_posix().rstrip("/")
        if norm.lower() in seen or not (Path(norm) / "Engine/Build/Build.version").is_file():
            return
        seen.add(norm.lower())
        try:
            v = read_json(Path(norm) / "Engine/Build/Build.version")
            version = f"{v['MajorVersion']}.{v['MinorVersion']}"
            full = f"{version}.{v['PatchVersion']}"
        except (OSError, KeyError, ValueError):
            full = version
        if build_id is not None:  # source builds are associated by their GUID, not their version
            matches = association.strip("{}").lower() == build_id.strip("{}").lower()
        else:
            matches = bool(association) and version == association
        out.append({"root": norm, "version": version, "fullVersion": full, "source": source,
                    "matchesAssociation": matches})

    launcher = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Epic/UnrealEngineLauncher/LauncherInstalled.dat"
    if launcher.is_file():
        try:
            for item in read_json(launcher).get("InstallationList", []):
                if item.get("AppName", "").startswith("UE_"):
                    add(item["InstallLocation"], "launcher")
        except (OSError, ValueError):
            pass

    if sys.platform == "win32":
        import winreg  # read-only lookups
        for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EpicGames\Unreal Engine"),):
            try:
                with winreg.OpenKey(hive, key) as k:
                    i = 0
                    while True:
                        try:
                            sub = winreg.EnumKey(k, i)
                        except OSError:
                            break
                        i += 1
                        try:
                            with winreg.OpenKey(k, sub) as s:
                                add(winreg.QueryValueEx(s, "InstalledDirectory")[0], "registry")
                        except OSError:
                            pass
            except OSError:
                pass
        # Source builds registered by GUID
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Epic Games\Unreal Engine\Builds") as k:
                i = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    add(value, "source-build", build_id=name)
        except OSError:
            pass

    if association:
        add(f"C:/Program Files/Epic Games/UE_{association}", "default-path")
    return out


# ---------------------------------------------------------------- commands

def cmd_detect(args: argparse.Namespace) -> dict:
    project_dir = Path(args.project_dir).resolve()
    up = find_uproject(project_dir)
    data = read_json(up)
    modules = data.get("Modules", [])
    association = data.get("EngineAssociation", "")
    enabled_plugins = [p["Name"] for p in data.get("Plugins", []) if p.get("Enabled")]
    editor_modules = [m["Name"] for m in modules if m.get("Type", "").startswith("Editor")]
    profile = project_dir / ".ueaio/project.json"
    return {
        "projectDir": project_dir.as_posix(),
        "uproject": up.name,
        "name": up.stem,
        "engineAssociation": association,
        "engines": engine_candidates(association),
        "runtimeModules": [m["Name"] for m in modules if m.get("Type") == "Runtime"],
        "editorModules": editor_modules,
        "missingPlugins": [p for p in REQUIRED_PLUGINS if p not in enabled_plugins],
        "hasProfile": profile.is_file(),
        "isGitRepo": (project_dir / ".git").exists(),
        "suggestedEditorModule": editor_modules[0] if editor_modules else f"{up.stem}Editor",
    }


def cmd_scaffold(args: argparse.Namespace) -> dict:
    project_dir = Path(args.project_dir).resolve()
    up = find_uproject(project_dir)
    data = read_json(up)
    name = up.stem
    runtime = [m["Name"] for m in data.get("Modules", []) if m.get("Type") == "Runtime"]
    editor_module = args.editor_module
    prefix = args.test_prefix or name

    scopes: dict[str, list[str]] = {
        "gameplay-cpp": [f"Source/{m}/**" for m in runtime] + ([f"Source/{editor_module}/**"] if editor_module else []),
        "editor-automation": ["Scripts/Python/**"],
        "build-integration": ["Reports/build/**"],
        "qa-testing": ["Tests/**", "Source/**/Tests/**", "Reports/qa/**"],
        "world-builder": ["Specs/levels/**", "Specs/screenshots/**"],
        "asset-integration": ["Catalog/**"],
        # UI code lives in UI/ folders of the runtime modules (ui-ux); gameplay-cpp keeps the rest.
        "ui-ux": [p for m in runtime for p in (f"Source/{m}/Public/UI/**", f"Source/{m}/Private/UI/**",
                                                f"Source/{m}/Private/Tests/UI/**")],
        "vfx-lighting": ["Specs/vfx/**"],
    }
    values = {
        "Project": name,
        "EngineRoot": Path(args.engine_root).as_posix(),
        "EngineVersion": args.engine_version or "",
        "SourceBuild": "true" if args.source_build else "false",
        "RuntimeModules": json.dumps(runtime),
        "EditorModule": json.dumps(editor_module),
        "TestPrefix": prefix,
        "WriteScopes": json.dumps(scopes, indent=4).replace("\n", "\n  "),
        "Date": date.today().isoformat(),
    }
    report: dict = {}
    profile_text = fill((TEMPLATES / "project.json.tmpl").read_text(encoding="utf-8"), values)
    json.loads(profile_text)  # fail loudly if the template produced invalid JSON
    write_new(project_dir / ".ueaio/project.json", profile_text, report)

    for d in STATE_DIRS:
        folder = project_dir / d
        if not folder.exists():
            folder.mkdir(parents=True)
            (folder / ".gitkeep").write_text("", encoding="utf-8")
            report.setdefault("created", []).append(folder.as_posix() + "/")

    adr = fill((TEMPLATES / "ADR-0001-adopt-ueaio.md").read_text(encoding="utf-8"), values)
    write_new(project_dir / "Docs/ADR/ADR-0001-adopt-ueaio.md", adr, report)
    for tmpl in PROJECT_TEMPLATES:
        write_new(project_dir / ".ueaio/templates" / tmpl, (TEMPLATES / tmpl).read_text(encoding="utf-8"), report)
    reports = read_json(project_dir / ".ueaio/project.json").get("paths", {}).get("reports", "Reports")
    update_gitignore(project_dir, reports, report)
    return report


def cmd_refresh_templates(args: argparse.Namespace) -> dict:
    """Replace .ueaio/templates/* with the plugin's current versions (they are plugin-owned)."""
    project_dir = Path(args.project_dir).resolve()
    if not (project_dir / ".ueaio/project.json").is_file():
        raise SystemExit(f"{project_dir} has no .ueaio/project.json; run scaffold first")
    report: dict = {}
    for tmpl in PROJECT_TEMPLATES:
        dest = project_dir / ".ueaio/templates" / tmpl
        new = (TEMPLATES / tmpl).read_text(encoding="utf-8")
        old = dest.read_text(encoding="utf-8") if dest.is_file() else None
        if old == new:
            report.setdefault("unchanged", []).append(dest.as_posix())
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(new, encoding="utf-8")
        report.setdefault("updated" if old is not None else "created", []).append(dest.as_posix())
    reports = read_json(project_dir / ".ueaio/project.json").get("paths", {}).get("reports", "Reports")
    update_gitignore(project_dir, reports, report)
    return report


def cmd_add_editor_module(args: argparse.Namespace) -> dict:
    project_dir = Path(args.project_dir).resolve()
    name = args.name
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise SystemExit(f"Invalid module name: {name}")
    up = find_uproject(project_dir)
    data = read_json(up)
    runtime = args.runtime_module or next(
        (m["Name"] for m in data.get("Modules", []) if m.get("Type") == "Runtime"), up.stem)
    values = {"EditorModule": name, "RuntimeModule": runtime, "EDITOR_MODULE_API": f"{name.upper()}_API"}
    report: dict = {}

    copy_template_tree(TEMPLATES / "editor-module" / "{{EditorModule}}", project_dir / "Source" / name, values, report)

    if add_uproject_module(up, name, "Editor"):
        report["uprojectUpdated"] = True

    # Editor target must compile the module.
    target = project_dir / "Source" / f"{up.stem}Editor.Target.cs"
    status = add_target_module(target, name)
    if status == "updated":
        report["editorTargetUpdated"] = target.as_posix()
    elif status != "present":
        report["warning"] = status
    return report


def add_uproject_module(uproject: Path, name: str, module_type: str, loading_phase: str = "Default") -> bool:
    """Add a module entry to the .uproject. Returns True if it was added."""
    data = read_json(uproject)
    modules = data.setdefault("Modules", [])
    if any(m.get("Name") == name for m in modules):
        return False
    modules.append({"Name": name, "Type": module_type, "LoadingPhase": loading_phase})
    write_json(uproject, data)
    return True


def add_target_module(target: Path, name: str) -> str:
    """Add a module to a Target.cs ExtraModuleNames. Returns 'updated', 'present' or a warning message."""
    if not target.is_file():
        return f"{target.name} not found; add \"{name}\" to its ExtraModuleNames by hand."
    text = target.read_text(encoding="utf-8-sig")
    if f'"{name}"' in text:
        return "present"
    new = re.sub(r'(ExtraModuleNames\.Add(?:Range)?\([^;]*\);)', rf'\1\n\t\tExtraModuleNames.Add("{name}");', text, count=1)
    if new == text:
        return f"Could not find ExtraModuleNames in {target.name}; add \"{name}\" by hand."
    target.write_text(new, encoding="utf-8")
    return "updated"


def test_prefix(project_dir: Path) -> str:
    """The profile's test prefix without the trailing dot (tests.filter), else the .uproject name."""
    profile = project_dir / ".ueaio/project.json"
    if profile.is_file():
        prefix = (read_json(profile).get("tests") or {}).get("filter")
        if prefix:
            return prefix.rstrip(".")
    return find_uproject(project_dir).stem


def cmd_add_editor_extra(args: argparse.Namespace) -> dict:
    """Add an optional helper set (templates/editor-module-extras/<extra>) to an existing editor module."""
    project_dir = Path(args.project_dir).resolve()
    extra = EDITOR_EXTRAS.get(args.extra)
    if extra is None:
        raise SystemExit(f"Unknown extra '{args.extra}'; known: {', '.join(sorted(EDITOR_EXTRAS))}")
    module_dir = project_dir / "Source" / args.name
    build_cs = module_dir / f"{args.name}.Build.cs"
    if not build_cs.is_file():
        raise SystemExit(f"{build_cs} not found; add the editor module first (add-editor-module)")
    values = {"EditorModule": args.name, "EDITOR_MODULE_API": f"{args.name.upper()}_API",
              "TestPrefix": test_prefix(project_dir)}
    report: dict = {}
    copy_template_tree(TEMPLATES / "editor-module-extras" / args.extra, module_dir, values, report)

    text = build_cs.read_text(encoding="utf-8-sig")
    missing = [m for m in extra["modules"] if f'"{m}"' not in text]
    if missing:
        addition = "".join(f'\n\t\tPrivateDependencyModuleNames.Add("{m}");' for m in missing)
        new = re.sub(r"(PrivateDependencyModuleNames\.AddRange\([^;]*\);)", lambda m: m.group(1) + addition, text, count=1)
        if new == text:
            report["warning"] = f"Could not find PrivateDependencyModuleNames in {build_cs.name}; add {missing} by hand."
        else:
            build_cs.write_text(new, encoding="utf-8")
            report["modulesAdded"] = missing
    report["pluginsEnabled"] = enable_plugins(project_dir, extra["plugins"])
    return report


def enable_plugins(project_dir: Path, names: list[str]) -> list[str]:
    up = find_uproject(project_dir)
    data = read_json(up)
    plugins = data.setdefault("Plugins", [])
    enabled = []
    for name in names:
        entry = next((p for p in plugins if p.get("Name") == name), None)
        if entry is None:
            plugins.append({"Name": name, "Enabled": True})
            enabled.append(name)
        elif not entry.get("Enabled"):
            entry["Enabled"] = True
            enabled.append(name)
    if enabled:
        write_json(up, data)
    return enabled


def cmd_enable_plugins(args: argparse.Namespace) -> dict:
    return {"enabled": enable_plugins(Path(args.project_dir).resolve(), REQUIRED_PLUGINS)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("detect")
    p.add_argument("project_dir")
    p.set_defaults(fn=cmd_detect)

    p = sub.add_parser("scaffold")
    p.add_argument("project_dir")
    p.add_argument("--engine-root", required=True)
    p.add_argument("--engine-version")
    p.add_argument("--source-build", action="store_true")
    p.add_argument("--editor-module")
    p.add_argument("--test-prefix")
    p.set_defaults(fn=cmd_scaffold)

    p = sub.add_parser("add-editor-module")
    p.add_argument("project_dir")
    p.add_argument("--name", required=True)
    p.add_argument("--runtime-module")
    p.set_defaults(fn=cmd_add_editor_module)

    p = sub.add_parser("add-editor-extra")
    p.add_argument("project_dir")
    p.add_argument("--name", required=True, help="existing editor module name")
    p.add_argument("--extra", required=True, choices=sorted(EDITOR_EXTRAS))
    p.set_defaults(fn=cmd_add_editor_extra)

    p = sub.add_parser("refresh-templates")
    p.add_argument("project_dir")
    p.set_defaults(fn=cmd_refresh_templates)

    p = sub.add_parser("enable-plugins")
    p.add_argument("project_dir")
    p.set_defaults(fn=cmd_enable_plugins)

    args = ap.parse_args(argv)
    print(json.dumps(args.fn(args), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
