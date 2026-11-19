"""Asset catalog and import tools (docs/05, roadmap phase 8): catalog_assets, import_assets, check_level_spec,
refresh_catalog_presence.

- catalog_assets scans a content root in the editor (editor_scripts/catalog_assets.py) and writes the raw
  facts to Catalog/scans/<pack>.json. The asset-integration agent curates Catalog/assets.json from it.
  With library=<name> it scans an asset library project from the profile's assetLibraries (cold editor on
  that project) instead of the target: packs stay there and are migrated into the target on demand.
- refresh_catalog_presence re-checks which catalogued assets exist in the target (inProject) after a migration.
- validate_catalog checks Catalog/assets.json against the plugin's templates/catalog.schema.json and for
  consistency (unique paths, packs and libraries that exist).
- plan_migration lists what Unreal's Migrate would copy for a set of library assets (their recorded /Game
  dependency closure) and flags packages that already exist in the target outside the same library's packs:
  Migrate would overwrite them (shared template folders such as /Game/Input or /Game/Characters).
- migrate_assets runs Unreal's Migrate headless in the library project (editor_scripts/migrate_assets.py,
  IAssetTools::MigratePackages without prompts) for assets the human approved, then checks every planned
  package arrived and refreshes inProject. It refuses anything plan_migration flags.
- import_assets imports FBX/glTF/OBJ/textures from a folder into a content folder (editor lock, saves).
- check_level_spec checks a level spec (pilot ADR-0004 format) without the editor: shape, duplicate
  labels, and that every mesh/class exists and every /Game mesh is in the catalog.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from .. import envelope, warm
from ..profile import Profile, plugin_root
from .content import _content_roots, _run_editor_script, _script_failed
from .python import check_lock, default_mode

PACK_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
MESH_EXTS = {".fbx", ".gltf", ".glb", ".obj"}
IMAGE_EXTS = {".png", ".tga", ".jpg", ".jpeg", ".exr", ".hdr", ".tif", ".tiff", ".bmp"}
MAX_ISSUES_SHOWN = 40
LIGHT_CLASSES = ("DirectionalLight", "SkyLight", "PointLight", "SpotLight", "RectLight")


def _under(path: str, roots: list[str]) -> bool:
    path = path.rstrip("/")
    return any(path == r.rstrip("/") or path.startswith(r.rstrip("/") + "/") for r in roots)


def _package(path: str) -> str:
    """/Game/A/SM_X.SM_X -> /Game/A/SM_X"""
    return path.split(".")[0].rstrip("/")


def catalog_file(profile: Profile) -> Path:
    return profile.state_dir("catalog") / "assets.json"


def dump_catalog(data: dict[str, Any] | list[Any]) -> str:
    """Catalog/assets.json text in the layout asset-integration keeps: one compact pack or asset per line,
    so a tool updating a few fields changes only those entries' lines in git."""
    def line(o: Any) -> str:
        return json.dumps(o, separators=(",", ":"), ensure_ascii=False)
    nl = "\n"
    if isinstance(data, list):
        return "[" + nl + ("," + nl).join(map(line, data)) + nl + "]" + nl
    head = "".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}," + nl for k, v in data.items()
                   if k not in ("packs", "assets"))
    def block(key: str) -> str:
        items = [line(o) for o in data.get(key) or []]
        return f'"{key}": [' + nl + "".join(i + ("," if n < len(items) - 1 else "") + nl
                                            for n, i in enumerate(items)) + "]"
    return "{" + nl + head + block("packs") + "," + nl + block("assets") + nl + "}" + nl


def load_catalog(profile: Profile) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(packs, assets) from Catalog/assets.json; both empty if there is no catalog yet."""
    f = catalog_file(profile)
    if not f.is_file():
        return [], []
    data = json.loads(f.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [], data
    return list(data.get("packs") or []), list(data.get("assets") or [])


VERSION = re.compile(r"^\d+\.\d+$")


def resolve_library(profile: Profile, name: str) -> tuple[Path | None, str | None, list[str]]:
    """(uproject, error, warnings) for an assetLibraries entry."""
    libs = {lib["name"]: lib for lib in profile.data.get("assetLibraries") or []}
    if name not in libs:
        known = ", ".join(sorted(libs)) or "none"
        return None, (f"Unknown asset library '{name}' (profile assetLibraries: {known}). "
                      "The human adds libraries to .ueaio/project.json."), []
    uproject = Path(libs[name]["uproject"])
    if not uproject.is_file():
        return None, (f"Asset library '{name}': {uproject} doesn't exist. If the project moved, edit "
                      f"assetLibraries[{name}].uproject in .ueaio/project.json (the only place a library's "
                      "location is stored)."), []
    try:
        data = json.loads(uproject.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        return None, f"Asset library '{name}': {uproject} is not valid JSON ({exc})", []
    warnings = []
    want = str(profile.data["engine"].get("version") or "")
    have = str(data.get("EngineAssociation") or "")
    if want and VERSION.match(have) and have != want:
        return None, (f"Asset library '{name}' is a UE {have} project; this project uses UE {want}. "
                      "Libraries must use the same engine version (newer assets can't be loaded)."), []
    if not VERSION.match(have):
        warnings.append(f"library EngineAssociation '{have}' isn't a version number; engine match not checked")
    if data.get("Modules"):
        warnings.append("library has C++ modules: its editor binaries must be built, or the headless editor won't open it")
    return uproject, None, warnings


def _issue_summary(assets: list[dict[str, Any]]) -> tuple[dict[str, int], list[str]]:
    kinds: Counter[str] = Counter()
    lines = []
    for a in assets:
        for issue in a.get("issues") or []:
            kinds[issue.split(":")[0].split(" on a ")[0]] += 1
            lines.append(f"{a['path']}: {issue}")
    return dict(kinds.most_common()), lines


# ------------------------------------------------------------------------------------------ catalog

def catalog_assets(profile: Profile, root: str, pack: str, source: str | None = None, licence: str | None = None,
                   classes: list[str] | None = None, limit: int = 2000, library: str | None = None) -> dict[str, Any]:
    roots, _ = _content_roots(profile)
    library_project, lib_warnings = None, []
    if library:
        if not root.startswith("/Game/"):
            return envelope.make(envelope.FAILED, f"root must be a content folder under /Game in the library: {root}")
        library_project, error, lib_warnings = resolve_library(profile, library)
        if error:
            return envelope.make(envelope.FAILED, error)
    elif not root.startswith("/") or not _under(root, roots):
        return envelope.make(envelope.FAILED, f"root must be a content folder under {', '.join(roots)}: {root}")
    if not PACK_NAME.match(pack or ""):
        return envelope.make(envelope.FAILED, "pack must be a short name (letters, digits, _ . -), e.g. MedievalVillage")
    payload = {"root": root, "classes": classes or [], "limit": limit}
    mode = "commandlet" if library_project else default_mode(profile, False)
    env, result, _ = _run_editor_script(profile, "catalog_assets", payload, mode=mode, uproject=library_project)
    if result is None:
        return _script_failed(env, "catalog_assets")
    where = f"library '{library}'" if library else "this project"
    if result["total"] == 0:
        return envelope.make(envelope.FAILED, f"No assets under {root} in {where}",
                             hint="Check the folder name; packs added from FAB land under /Game/<PackName>.")
    for a in result["assets"]:
        a.update({"pack": pack, "source": source, "licence": licence, "library": library,
                  "inProject": True if not library else _game_file(profile, a["path"]) is not None})
    scan = {"pack": pack, "root": root.rstrip("/"), "source": source, "licence": licence,
            "library": library,
            "scanned": date.today().isoformat(), "total": result["total"], "scanned_count": result["scanned"],
            "counts": result["counts"], "assets": result["assets"]}
    out = profile.state_dir("catalog") / "scans" / f"{pack}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(scan, indent=1), encoding="utf-8")
    kinds, lines = _issue_summary(result["assets"])
    in_project = sum(1 for a in result["assets"] if a["inProject"])
    summary = f"{result['scanned']} asset(s) scanned under {root} in {where}"
    if result["scanned"] < result["total"]:
        summary += f" (of {result['total']}; raise limit for the rest)"
    summary += f"; {len(lines)} issue(s)" if lines else "; no issues"
    if library:
        summary += f"; {in_project} already in this project"
    return envelope.make(envelope.OK, summary, artifacts=[profile.rel(out)], duration_s=env.get("duration_s"),
                         warnings_count=len(lib_warnings), warnings=lib_warnings or None, library=library,
                         scan_path=profile.rel(out), counts=result["counts"], issue_kinds=kinds or None,
                         issues=lines[:MAX_ISSUES_SHOWN] or None,
                         issues_truncated=max(0, len(lines) - MAX_ISSUES_SHOWN) or None,
                         hint="Read the scan file and curate Catalog/assets.json (category, tags) from it.")


# ------------------------------------------------------------------------------------------- import

def collect_import_files(source: Path) -> tuple[list[Path], list[Path]]:
    """(files to import, skipped images). Images in a folder that also holds a mesh file are the mesh's
    textures: the mesh importer brings them in with its materials, so they aren't imported on their own."""
    files = sorted(p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in MESH_EXTS | IMAGE_EXTS)
    mesh_dirs = {p.parent for p in files if p.suffix.lower() in MESH_EXTS}
    keep = [p for p in files if p.suffix.lower() in MESH_EXTS or p.parent not in mesh_dirs]
    skipped = [p for p in files if p not in keep]
    return keep, skipped


def _subdir(source: Path, file: Path) -> str:
    rel = file.parent.relative_to(source).as_posix()
    return "" if rel == "." else re.sub(r"[^A-Za-z0-9_/]", "_", rel)


def import_assets(profile: Profile, source_dir: str, dest_path: str, task_id: str,
                  replace: bool = False) -> dict[str, Any]:
    if not task_id:
        return envelope.make(envelope.FAILED, "task_id is required: importing changes content and takes the editor lock.")
    roots, read_only = _content_roots(profile)
    if not dest_path.startswith("/") or not _under(dest_path, roots):
        return envelope.make(envelope.FAILED, f"dest_path must be a content folder under {', '.join(roots)}: {dest_path}")
    if _under(dest_path, read_only):
        return envelope.make(envelope.FAILED, f"dest_path is under a read-only content root: {dest_path}",
                             hint="Import into a new pack folder, then make it read-only (ADR + content.readOnlyRoots). "
                                  "Re-importing into a read-only pack needs the root lifted first, by the orchestrator.")
    source = Path(source_dir)
    if not source.is_absolute():
        source = profile.root / source
    if not source.is_dir():
        return envelope.make(envelope.FAILED, f"Source folder not found: {source_dir}")
    files, skipped = collect_import_files(source)
    if not files:
        return envelope.make(envelope.FAILED, f"No importable files in {source_dir} "
                             f"(meshes: {', '.join(sorted(MESH_EXTS))}; textures: {', '.join(sorted(IMAGE_EXTS))})")
    if (locked := check_lock(profile, task_id)) is not None:
        return locked
    payload = {"files": [str(f) for f in files], "dest_path": dest_path.rstrip("/"), "replace": replace,
               "subdirs": {str(f): _subdir(source, f) for f in files}}
    env, result, run_dir = _run_editor_script(profile, "import_assets", payload, mode=default_mode(profile, False))
    if result is None:
        return _script_failed(env, "import_assets")
    errors = [envelope.error(Path(r["file"]).name, None, "IMPORT", r["error"]) for r in result["files"] if r.get("error")]
    kinds, lines = _issue_summary(result["assets"])
    ok = not errors and bool(result["imported"]) and env.get("status") == envelope.OK
    if env.get("status") != envelope.OK:
        errors.extend(env.get("errors") or [])
    summary = (f"Imported {len(result['imported'])} package(s) from {len(files)} file(s) into {dest_path}"
               if ok else f"Import failed for {len(errors)} file(s) ({len(result['imported'])} package(s) imported)")
    if lines:
        summary += f"; {len(lines)} post-import issue(s)"
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors,
                         artifacts=[profile.rel(run_dir / "result.json")], duration_s=env.get("duration_s"),
                         log_path=env.get("log_path"), imported=result["imported"],
                         skipped_textures=[profile.rel(p) for p in skipped] or None,
                         issue_kinds=kinds or None, issues=lines[:MAX_ISSUES_SHOWN] or None,
                         hint="Run validate_assets on dest_path, then have asset-integration catalog it." if ok else None)


# --------------------------------------------------------------------------------------- level spec

def _is_vec3(v: Any) -> bool:
    return isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)


def _game_file(profile: Profile, package: str) -> Path | None:
    """Content file for a /Game package, or None when it doesn't exist (.uasset or .umap)."""
    rel = package[len("/Game/"):]
    base = profile.root / "Content" / rel
    for ext in (".uasset", ".umap"):
        if base.with_suffix(ext).is_file():
            return base.with_suffix(ext)
    return None


def check_level_spec(profile: Profile, spec_path: str) -> dict[str, Any]:
    try:
        spec_file = profile.resolve_in_project(spec_path)
    except ValueError as exc:
        return envelope.make(envelope.FAILED, str(exc))
    if not spec_file.is_file():
        return envelope.make(envelope.FAILED, f"Level spec not found: {spec_path}")
    try:
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return envelope.make(envelope.FAILED, f"Invalid JSON at line {exc.lineno}: {exc.msg}",
                             errors=[envelope.error(spec_path, exc.lineno, "JSON", exc.msg)])

    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    rel = profile.rel(spec_file)

    def err(code: str, message: str) -> None:
        errors.append(envelope.error(rel, None, code, message))

    roots, _ = _content_roots(profile)
    if not isinstance(spec.get("map"), str) or not _under(spec["map"], roots):
        err("MAP", f"'map' must be a package path under {', '.join(roots)}, e.g. /Game/Maps/L_Village")
    actors = spec.get("actors")
    if not isinstance(actors, list) or not actors:
        err("ACTORS", "'actors' must be a non-empty list")
        actors = []

    _, catalog = load_catalog(profile)
    catalogued = {_package(a["path"]): a for a in catalog if a.get("path")}
    labels: Counter[str] = Counter()
    used_meshes: Counter[str] = Counter()
    to_migrate: dict[str, set[str]] = {}

    def not_migrated(where: str, package: str) -> None:
        # One NOT_MIGRATED error per library (added after the loop); the packages are listed once, in to_migrate.
        library = catalogued[package].get("library") or "unknown library"
        to_migrate.setdefault(library, set()).add(package)
    classes_seen: set[str] = set()

    for i, actor in enumerate(actors):
        where = f"actors[{i}]"
        if not isinstance(actor, dict):
            err("ACTOR", f"{where} is not an object")
            continue
        label = actor.get("label")
        if not isinstance(label, str) or not label:
            err("LABEL", f"{where} has no label")
        else:
            labels[label] += 1
            where = f"{where} '{label}'"
        cls = actor.get("class")
        if not isinstance(cls, str) or not cls.startswith("/"):
            err("CLASS", f"{where}: 'class' must be /Script/<Module>.<Class> or a Blueprint asset path")
        else:
            classes_seen.add(cls.rsplit(".", 1)[-1])
            if cls.startswith("/Game/") and _game_file(profile, _package(cls)) is None:
                if _package(cls) in catalogued:
                    not_migrated(where, _package(cls))
                else:
                    err("CLASS", f"{where}: Blueprint {cls} doesn't exist")
        if not _is_vec3(actor.get("location")):
            err("TRANSFORM", f"{where}: 'location' must be [x, y, z]")
        for key in ("rotation", "scale"):
            if key in actor and not _is_vec3(actor[key]):
                err("TRANSFORM", f"{where}: '{key}' must be three numbers")
        if "folder" in actor and not isinstance(actor["folder"], str):
            err("FOLDER", f"{where}: 'folder' must be a string")
        mesh = actor.get("mesh")
        if mesh is None:
            continue
        if not isinstance(mesh, str) or not mesh.startswith("/"):
            err("MESH", f"{where}: 'mesh' must be an asset path")
            continue
        package = _package(mesh)
        used_meshes[package] += 1
        if package.startswith("/Engine/"):
            continue
        if package.startswith("/Game/") and _game_file(profile, package) is None:
            if package in catalogued:
                not_migrated(where, package)
            else:
                err("MESH", f"{where}: mesh {package} doesn't exist")
        elif catalog and package not in catalogued:
            err("UNCATALOGUED", f"{where}: mesh {package} is not in {profile.rel(catalog_file(profile))}")
        elif package in catalogued:
            entry = catalogued[package]
            if entry.get("use") in ("avoid", "needs-fix"):
                warnings.append(f"{where}: mesh {package} is marked '{entry['use']}' in the catalog")
            if entry.get("collision") is False:
                warnings.append(f"{where}: mesh {package} has no collision (catalog)")

    for label, n in labels.items():
        if n > 1:
            err("DUPLICATE_LABEL", f"label '{label}' is used {n} times; labels must be unique (the builder keys actors by label)")
    if not any(c in classes_seen for c in LIGHT_CLASSES):
        warnings.append("no light actor: the level will render black in screenshots")
    if "PlayerStart" not in classes_seen:
        warnings.append("no PlayerStart")
    if not catalog:
        warnings.append(f"no catalog yet ({profile.rel(catalog_file(profile))}); /Game meshes were checked for existence only")

    for library, packages in sorted(to_migrate.items()):
        err("NOT_MIGRATED", f"{len(packages)} catalogued asset(s) the spec uses are still only in asset library "
                            f"'{library}' (listed in to_migrate[{library!r}]); the human migrates them before the build")

    migration = None
    if to_migrate:
        plans, m_errors, m_warnings = migration_plan(profile, sorted(p for v in to_migrate.values() for p in v))
        errors.extend(e for e in m_errors if e["code"] == "MIGRATION_CONFLICT")
        warnings.extend(m_warnings)
        # Totals only: to_migrate already lists the assets, and plan_migration gives the package list.
        migration = {lib: {"copies": p["copies"], "new": p["new_count"], "already_in_project": p["already_in_project"],
                           "conflicts": p["conflicts"]} for lib, p in plans.items()}

    ok = not errors
    pending = sum(len(v) for v in to_migrate.values())
    summary = (f"Level spec OK: {len(actors)} actor(s), {len(used_meshes)} distinct mesh(es)" if ok
               else f"Level spec has {len(errors)} problem(s)")
    if pending:
        summary += f"; {pending} asset(s) to migrate from {', '.join(sorted(to_migrate))}"
    if warnings:
        summary += f", {len(warnings)} warning(s)"
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors, warnings_count=len(warnings),
                         warnings=warnings or None, actors=len(actors),
                         to_migrate={lib: sorted(p) for lib, p in sorted(to_migrate.items())} or None,
                         migration=migration, distinct_meshes=len(used_meshes))


# ------------------------------------------------------------------------------------- search

# What a level designer needs per asset; the rest (licence, materials, dependencies...) stays in the file.
SEARCH_FIELDS = ("path", "type", "description", "category", "tags", "bounds", "pivot", "boundsOrigin", "snap",
                 "collision", "inProject", "use", "thumbnail")
SEARCH_DEFAULT = ("path", "description", "category", "bounds", "pivot", "boundsOrigin", "snap", "inProject", "use")
SEARCH_MAX = 200


def search_catalog(profile: Profile, pack: str | None = None, category: str | None = None,
                   tags: list[str] | None = None, text: str | None = None, type: str | None = None,
                   in_project: bool | None = None, fields: list[str] | None = None, limit: int = 60,
                   offset: int = 0) -> dict[str, Any]:
    """Filter Catalog/assets.json and return short rows, so agents never read the whole file."""
    packs, assets = load_catalog(profile)
    if not assets:
        return envelope.make(envelope.FAILED, f"No catalog yet ({profile.rel(catalog_file(profile))})")
    fields = list(fields or SEARCH_DEFAULT)
    unknown = [f for f in fields if f not in SEARCH_FIELDS]
    if unknown:
        return envelope.make(envelope.FAILED, f"Unknown field(s) {unknown}; choose from {list(SEARCH_FIELDS)}")
    if "path" not in fields:
        fields.insert(0, "path")
    limit = max(1, min(int(limit), SEARCH_MAX))
    words = [w.lower() for w in (text or "").split()]
    want_tags = {t.lower() for t in tags or []}
    cat = (category or "").lower().rstrip("/")

    def match(a: dict[str, Any]) -> bool:
        if pack and a.get("pack") != pack:
            return False
        if type and a.get("type") != type:
            return False
        if in_project is not None and bool(a.get("inProject")) != in_project:
            return False
        c = (a.get("category") or "").lower()
        if cat and not (c == cat or c.startswith(cat + "/")):
            return False
        if want_tags and not want_tags <= {t.lower() for t in a.get("tags") or []}:
            return False
        if words:
            hay = " ".join([a.get("name") or "", a.get("path") or "", a.get("description") or "",
                            " ".join(a.get("tags") or [])]).lower()
            if not all(w in hay for w in words):
                return False
        return True

    hits = [a for a in assets if match(a)]
    categories: Counter[str] = Counter(a.get("category") or "(none)" for a in hits)
    rows = []
    for a in hits[offset:offset + limit]:
        row = {f: a[f] for f in fields if a.get(f) not in (None, "", [])}
        row["path"] = _package(a.get("path", ""))
        rows.append(row)
    known_packs = sorted({a["pack"] for a in assets if a.get("pack")} | {p["name"] for p in packs if p.get("name")})
    summary = f"{len(hits)} catalogued asset(s) match"
    if len(hits) > offset + len(rows):
        summary += f"; showing {offset + 1}-{offset + len(rows)}, next offset={offset + len(rows)}"
    return envelope.make(envelope.OK, summary, total=len(hits), rows=rows,
                         categories=dict(categories.most_common()),
                         packs=None if pack else known_packs,
                         hint=None if hits else "No match: try fewer words, a parent category (Props), or leave out tags.")


# ----------------------------------------------------------------------------------- presence

def refresh_catalog_presence(profile: Profile) -> dict[str, Any]:
    """Set inProject on every /Game catalog entry from the target's Content files; list what changed."""
    f = catalog_file(profile)
    if not f.is_file():
        return envelope.make(envelope.FAILED, f"No catalog: {profile.rel(f)}")
    data = json.loads(f.read_text(encoding="utf-8"))
    assets = data if isinstance(data, list) else data.get("assets") or []
    arrived, gone, missing = [], [], []
    for a in assets:
        path = a.get("path") or ""
        if not path.startswith("/Game/"):
            continue
        present = _game_file(profile, _package(path)) is not None
        before = a.get("inProject")
        if present and before is not True:
            arrived.append(_package(path))
        elif not present and before is True:
            gone.append(_package(path))
        if not present:
            missing.append(_package(path))
        a["inProject"] = present
    if arrived or gone:
        f.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    parts = [f"{len(arrived)} newly in the project", f"{len(gone)} no longer in it", f"{len(missing)} still only in libraries"]
    return envelope.make(envelope.OK, "Catalog presence: " + ", ".join(parts),
                         artifacts=[profile.rel(f)] if arrived or gone else [],
                         arrived=arrived or None, gone=gone or None, library_only=len(missing))


# ---------------------------------------------------------------------------------- migration

MAX_LISTED = 100


def _scans(profile: Profile) -> list[dict[str, Any]]:
    folder = profile.state_dir("catalog") / "scans"
    out = []
    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def migration_plan(profile: Profile, packages: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """({library: plan}, errors, warnings). A plan lists the requested assets, every package Migrate copies
    (requested + /Game dependency closure from the scans), those already in the target from the same library's
    packs (identical, skipped), and conflicts: packages that exist in the target but don't belong to a pack
    catalogued from that library, which Migrate would overwrite."""
    packs, catalog = load_catalog(profile)
    scans = _scans(profile)
    catalogued = {_package(a["path"]): a for a in catalog if a.get("path")}
    scan_deps: dict[str, list[str]] = {}
    roots: dict[str, set[str]] = {}
    for scan in scans:
        if scan.get("library") and scan.get("root"):
            roots.setdefault(scan["library"], set()).add(scan["root"].rstrip("/"))
        for a in scan.get("assets") or []:
            if "dependencies" in a:
                scan_deps[_package(a["path"])] = a["dependencies"]
    for pack in packs:
        if pack.get("library") and pack.get("root"):
            roots.setdefault(pack["library"], set()).add(pack["root"].rstrip("/"))
    owner_of = {r: lib for lib, rs in roots.items() for r in rs}

    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    wanted: dict[str, set[str]] = {}
    copies: dict[str, set[str]] = {}
    for raw in packages:
        pkg = _package(raw)
        entry = catalogued.get(pkg)
        if entry is None:
            errors.append(envelope.error(None, None, "UNCATALOGUED", f"{pkg} is not in the catalog"))
            continue
        lib = entry.get("library")
        if not lib:
            errors.append(envelope.error(None, None, "NOT_IN_LIBRARY", f"{pkg} is not from an asset library"))
            continue
        deps = entry.get("dependencies")
        if deps is None:
            deps = scan_deps.get(pkg)
        if deps is None:
            warnings.append(f"{pkg}: no dependency list in the catalog or scans; re-run catalog_assets for its pack")
            deps = []
        wanted.setdefault(lib, set()).add(pkg)
        copies.setdefault(lib, set()).update([pkg, *deps])

    plans: dict[str, Any] = {}
    for lib in sorted(wanted):
        own = roots.get(lib, set())
        new, already, conflicts = [], [], []
        for pkg in sorted(copies[lib]):
            if _game_file(profile, pkg) is None:
                new.append(pkg)
                other = next((owner_of[r] for r in owner_of if _under(pkg, [r]) and owner_of[r] != lib), None)
                if other:
                    warnings.append(f"{pkg} (needed from {lib}) is under a pack catalogued from library '{other}': "
                                    "two libraries use the same folder")
            elif _under(pkg, sorted(own)):
                already.append(pkg)
            else:
                conflicts.append(pkg)
                errors.append(envelope.error(None, None, "MIGRATION_CONFLICT",
                                             f"Migrating from '{lib}' would overwrite {pkg}, which already exists in this "
                                             "project and isn't part of a pack catalogued from that library"))
        plans[lib] = {"assets": sorted(wanted[lib]), "copies": len(copies[lib]),
                      "new": new[:MAX_LISTED], "new_count": len(new), "new_truncated": max(0, len(new) - MAX_LISTED) or None,
                      "already_in_project": len(already), "conflicts": conflicts,
                      "new_all": new}       # internal: migrate_assets checks each one; plan_migration drops it
    return plans, errors, warnings


def plan_migration(profile: Profile, packages: list[str]) -> dict[str, Any]:
    if not packages:
        return envelope.make(envelope.FAILED, "packages is empty: pass the package paths to migrate")
    plans, errors, warnings = migration_plan(profile, packages)
    plans = {lib: {k: v for k, v in p.items() if k != "new_all"} for lib, p in plans.items()}
    conflicts = sum(len(p["conflicts"]) for p in plans.values())
    total = sum(p["copies"] for p in plans.values())
    ok = not errors
    if ok:
        summary = f"Migration of {len(packages)} asset(s) copies {total} package(s) from {', '.join(plans)}, no conflicts"
    elif conflicts:
        summary = f"Migration would overwrite {conflicts} existing package(s) in this project"
    else:
        summary = f"Migration plan has {len(errors)} problem(s)"
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors, warnings_count=len(warnings),
                         warnings=warnings or None, plans=plans or None,
                         hint=None if not conflicts else
                         "Don't migrate as is. Pick assets without these dependencies, or have the conflicting packages "
                         "renamed in the library first; never let Migrate overwrite project assets.")


def migrate_assets(profile: Profile, packages: list[str], task_id: str, request: str | None = None) -> dict[str, Any]:
    """Migrate catalogued library assets (and their dependencies) into the target, as the human approved."""
    if not task_id:
        return envelope.make(envelope.FAILED, "task_id is required: migrating writes content and takes the editor lock.")
    if not packages:
        return envelope.make(envelope.FAILED, "packages is empty: pass the package paths to migrate (check_level_spec's "
                                              "to_migrate, or the migration request's list)")
    request_file = None
    if request:
        try:
            request_file = profile.resolve_in_project(request)
        except ValueError as exc:
            return envelope.make(envelope.FAILED, str(exc))
        migrations = profile.state_dir("catalog") / "migrations"
        if request_file.parent != migrations or not request_file.is_file():
            return envelope.make(envelope.FAILED, f"request must be an existing file in {profile.rel(migrations)}: {request}")
    plans, errors, warnings = migration_plan(profile, packages)
    if errors:
        return envelope.make(envelope.FAILED, f"Not migrated: the migration plan has {len(errors)} problem(s)",
                             errors=errors, warnings_count=len(warnings), warnings=warnings or None,
                             hint="Nothing was copied. Conflicts are never migrated: pick other assets, or have the "
                                  "conflicting folder renamed in the library first.")
    if (locked := check_lock(profile, task_id)) is not None:
        return locked

    destination = (profile.uproject.parent / "Content").as_posix()
    runs, run_errors, logs = {}, [], []
    for lib, plan in plans.items():
        uproject, error, lib_warnings = resolve_library(profile, lib)
        warnings.extend(lib_warnings)
        if error:
            run_errors.append(envelope.error(None, None, "LIBRARY", error))
            continue
        env, result, run_dir = _run_editor_script(profile, "migrate_assets",
                                                  {"packages": plan["assets"], "destination": destination},
                                                  mode="commandlet", uproject=uproject)
        if env.get("log_path"):
            logs.append(env["log_path"])
        if result is None:
            failed = _script_failed(env, f"migrate_assets in {lib}")
            run_errors.extend(failed.get("errors") or [envelope.error(None, None, "MIGRATE", failed["summary"])])
            continue
        for pkg in result.get("missing_in_library") or []:
            run_errors.append(envelope.error(None, None, "MIGRATE_SOURCE", f"{pkg} isn't in library '{lib}' any more"))
        runs[lib] = plan

    # Check on disk: every package the plan said Migrate copies must now be in the target.
    copied, missing = [], []
    for lib, plan in runs.items():
        for pkg in plan["new_all"]:
            (copied if _game_file(profile, pkg) is not None else missing).append(pkg)
    for pkg in missing:
        run_errors.append(envelope.error(None, None, "MIGRATE_MISSING", f"{pkg} was planned but isn't in this project after the migration"))

    presence = refresh_catalog_presence(profile)
    rescan = None
    if copied and warm.status(profile).get("running"):
        roots = sorted({"/".join(p.split("/")[:3]) for p in copied})
        env, result, _ = _run_editor_script(profile, "rescan_paths", {"paths": roots}, mode="warm")
        rescan = result["assets"] if result else f"warm editor rescan failed: {env.get('summary')}"
    ok = not run_errors and bool(runs)
    if ok and request_file is not None:
        with request_file.open("a", encoding="utf-8") as f:
            f.write(f"\nMigrated by migrate_assets on {date.today().isoformat()} ({task_id}): "
                    f"{len(copied)} package(s) present in this project.\n")
    summary = (f"Migrated {len(packages)} asset(s) from {', '.join(runs)}: {len(copied)} package(s) now in this project"
               if ok else f"Migration incomplete: {len(missing)} planned package(s) missing, {len(run_errors)} problem(s)")
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=run_errors,
                         warnings_count=len(warnings), warnings=warnings or None, log_path=logs[0] if logs else None,
                         artifacts=logs + ([profile.rel(request_file)] if ok and request_file else []),
                         copied=len(copied), missing=missing[:MAX_LISTED] or None,
                         arrived=presence.get("arrived"), rescanned=rescan,
                         hint="Run validate_assets on the migrated pack folders; asset-integration then verifies the "
                              "migration (refresh_catalog_presence, check_level_spec)." if ok else None)


# ---------------------------------------------------------------------------------- validation

def catalog_schema_path() -> Path:
    return plugin_root() / "templates" / "catalog.schema.json"


def _json_path(parts: Any) -> str:
    out = "$"
    for p in parts:
        out += f"[{p}]" if isinstance(p, int) else f".{p}"
    return out


def validate_catalog(profile: Profile) -> dict[str, Any]:
    import jsonschema

    f = catalog_file(profile)
    rel = profile.rel(f)
    if not f.is_file():
        return envelope.make(envelope.FAILED, f"No catalog: {rel}")
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return envelope.make(envelope.FAILED, f"Invalid JSON at line {exc.lineno}: {exc.msg}",
                             errors=[envelope.error(rel, exc.lineno, "JSON", exc.msg)])
    schema = json.loads(catalog_schema_path().read_text(encoding="utf-8"))
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    fields: Counter[str] = Counter()
    for e in sorted(jsonschema.Draft202012Validator(schema).iter_errors(data), key=lambda e: list(map(str, e.absolute_path))):
        parts = list(e.absolute_path)
        where = _json_path(parts)
        if len(parts) >= 2 and parts[0] == "assets" and isinstance(parts[1], int) and isinstance(data, dict):
            asset = (data.get("assets") or [])[parts[1]]
            if isinstance(asset, dict) and asset.get("path"):
                where += f" ({asset['path']})"
        fields[str(parts[-1]) if parts else "(root)"] += 1
        errors.append(envelope.error(rel, None, "SCHEMA", f"{where}: {e.message}"))

    if isinstance(data, dict):
        packs = [p for p in data.get("packs") or [] if isinstance(p, dict)]
        assets = [a for a in data.get("assets") or [] if isinstance(a, dict)]
        pack_by_name = {p.get("name"): p for p in packs}
        libraries = {lib["name"] for lib in profile.data.get("assetLibraries") or []}
        for p in packs:
            if "libraryProject" in p:
                warnings.append(f"pack {p.get('name')}: drop libraryProject; a library's location lives only in the "
                                "profile's assetLibraries")
            if p.get("library") and p["library"] not in libraries:
                errors.append(envelope.error(rel, None, "LIBRARY",
                                             f"pack {p.get('name')}: library '{p['library']}' is not in the profile's assetLibraries"))
        seen: Counter[str] = Counter(_package(a["path"]) for a in assets if isinstance(a.get("path"), str))
        for path, n in seen.items():
            if n > 1:
                errors.append(envelope.error(rel, None, "DUPLICATE", f"{path} is listed {n} times"))
        for a in assets:
            pack = pack_by_name.get(a.get("pack"))
            if packs and pack is None:
                errors.append(envelope.error(rel, None, "PACK", f"{a.get('path')}: pack '{a.get('pack')}' has no entry in packs[]"))
            elif pack is not None and (a.get("library") or None) != (pack.get("library") or None):
                errors.append(envelope.error(rel, None, "LIBRARY",
                                             f"{a.get('path')}: library '{a.get('library')}' differs from its pack's '{pack.get('library')}'"))

    ok = not errors
    n_assets = len(data.get("assets") or []) if isinstance(data, dict) else 0
    summary = (f"Catalog valid: {n_assets} asset(s)" if ok
               else f"Catalog has {len(errors)} problem(s)")
    return envelope.make(envelope.OK if ok else envelope.FAILED, summary, errors=errors,
                         warnings_count=len(warnings), warnings=warnings or None,
                         schema=profile.rel(catalog_schema_path()),
                         schema_fields={k: v for k, v in fields.most_common()} or None)
