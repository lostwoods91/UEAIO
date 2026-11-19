"""catalog_assets / import_assets argument handling and check_level_spec. No engine needed."""

import json

from ueaio_tools import envelope, lock
from ueaio_tools.tools import catalog

from test_content import make_project


def _project(tmp_path):
    p = make_project(tmp_path, content={"roots": ["/Game"], "readOnlyRoots": ["/Game/Characters/Mannequins", "/Game/Village"]})
    (tmp_path / "Content" / "Village" / "Meshes").mkdir(parents=True)
    for name in ("SM_House", "SM_Well", "SM_Fence"):
        (tmp_path / "Content" / "Village" / "Meshes" / f"{name}.uasset").write_bytes(b"")
    (tmp_path / "Content" / "Enemy").mkdir(parents=True)
    (tmp_path / "Content" / "Enemy" / "BP_Enemy.uasset").write_bytes(b"")
    return p


def _catalog(tmp_path, assets):
    d = tmp_path / "Catalog"
    d.mkdir(exist_ok=True)
    (d / "assets.json").write_text(json.dumps({"schemaVersion": 1, "packs": [], "assets": assets}), encoding="utf-8")


def _spec(tmp_path, actors, map_path="/Game/Maps/L_Village"):
    d = tmp_path / "Specs" / "levels"
    d.mkdir(parents=True, exist_ok=True)
    (d / "village.json").write_text(json.dumps({"map": map_path, "worldPartition": False, "actors": actors}),
                                    encoding="utf-8")
    return "Specs/levels/village.json"


BASE = [
    {"label": "Sun", "class": "/Script/Engine.DirectionalLight", "location": [0, 0, 1000], "rotation": [-45, 30, 0]},
    {"label": "PlayerStart", "class": "/Script/Engine.PlayerStart", "location": [0, 0, 100]},
    {"label": "Floor", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Engine/BasicShapes/Cube", "location": [0, 0, 0]},
]


# ------------------------------------------------------------------------------------ check_level_spec

def test_spec_ok_with_catalogued_meshes(tmp_path):
    p = _project(tmp_path)
    _catalog(tmp_path, [{"name": "SM_House", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_House", "pack": "Village",
                         "collision": True}])
    actors = BASE + [
        {"label": "House_1", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_House.SM_House",
         "location": [500, 0, 0], "folder": "Village/Houses"},
        {"label": "Enemy_1", "class": "/Game/Enemy/BP_Enemy", "location": [900, 0, 100]},
    ]
    r = catalog.check_level_spec(p, _spec(tmp_path, actors))
    assert r["status"] == envelope.OK, r
    assert r["actors"] == 5 and r["distinct_meshes"] == 2
    assert r["warnings_count"] == 0, r


def test_spec_errors(tmp_path):
    p = _project(tmp_path)
    _catalog(tmp_path, [{"name": "SM_House", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_House", "pack": "Village"}])
    actors = [
        {"label": "A", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_Well", "location": [0, 0, 0]},
        {"label": "A", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_Missing", "location": [0, 0]},
        {"label": "B", "class": "/Game/Enemy/BP_Nope", "location": [0, 0, 0], "scale": 2},
        {"class": "StaticMeshActor", "location": [0, 0, 0]},
    ]
    r = catalog.check_level_spec(p, _spec(tmp_path, actors, map_path="Maps/L_Village"))
    assert r["status"] == envelope.FAILED
    codes = [e["code"] for e in r["errors"]]
    for code in ("MAP", "UNCATALOGUED", "MESH", "TRANSFORM", "CLASS", "LABEL", "DUPLICATE_LABEL"):
        assert code in codes, (code, r["errors"])
    msgs = " ".join(e["message"] for e in r["errors"])
    assert "SM_Well is not in Catalog/assets.json" in msgs and "SM_Missing doesn't exist" in msgs
    assert "BP_Nope doesn't exist" in msgs and "'scale' must be three numbers" in msgs
    assert any("no light actor" in w for w in r["warnings"]) and any("no PlayerStart" in w for w in r["warnings"])


def test_spec_without_catalog_checks_existence_only(tmp_path):
    p = _project(tmp_path)
    actors = BASE + [{"label": "Well", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_Well",
                      "location": [0, 0, 0]}]
    r = catalog.check_level_spec(p, _spec(tmp_path, actors))
    assert r["status"] == envelope.OK and any("no catalog yet" in w for w in r["warnings"]), r


def test_spec_catalog_warnings(tmp_path):
    p = _project(tmp_path)
    _catalog(tmp_path, [{"name": "SM_Fence", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_Fence", "pack": "Village",
                         "collision": False, "use": "avoid"}])
    actors = BASE + [{"label": "Fence", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_Fence",
                      "location": [0, 0, 0]}]
    r = catalog.check_level_spec(p, _spec(tmp_path, actors))
    assert r["status"] == envelope.OK and r["warnings_count"] == 2, r


def test_spec_bad_json_and_outside_project(tmp_path):
    p = _project(tmp_path)
    d = tmp_path / "Specs" / "levels"
    d.mkdir(parents=True)
    (d / "bad.json").write_text("{ nope", encoding="utf-8")
    assert catalog.check_level_spec(p, "Specs/levels/bad.json")["errors"][0]["code"] == "JSON"
    assert "outside the project" in catalog.check_level_spec(p, "../x.json")["summary"]
    assert "not found" in catalog.check_level_spec(p, "Specs/levels/none.json")["summary"]


# --------------------------------------------------------------------------- catalog / import arguments

def test_catalog_assets_rejects_bad_arguments(tmp_path):
    p = _project(tmp_path)
    assert "content folder under /Game" in catalog.catalog_assets(p, "/Engine/BasicShapes", "Shapes")["summary"]
    assert "content folder under /Game" in catalog.catalog_assets(p, "Village", "Village")["summary"]
    assert "pack must be a short name" in catalog.catalog_assets(p, "/Game/Village", "my pack!")["summary"]


def test_import_assets_rejects_bad_arguments(tmp_path):
    p = _project(tmp_path)
    src = tmp_path / "Drop"
    src.mkdir()
    assert "task_id is required" in catalog.import_assets(p, str(src), "/Game/Kit", "")["summary"]
    assert "under /Game" in catalog.import_assets(p, str(src), "/Engine/Kit", "T-1")["summary"]
    r = catalog.import_assets(p, str(src), "/Game/Village/New", "T-1")
    assert "read-only content root" in r["summary"] and r["hint"]
    assert "not found" in catalog.import_assets(p, "NoSuchDir", "/Game/Kit", "T-1")["summary"]
    assert "No importable files" in catalog.import_assets(p, str(src), "/Game/Kit", "T-1")["summary"]


def test_import_assets_respects_lock(tmp_path):
    p = _project(tmp_path)
    src = tmp_path / "Drop"
    src.mkdir()
    (src / "SM_Crate.fbx").write_bytes(b"")
    lock.acquire(p, "T-001", "editor-automation")
    r = catalog.import_assets(p, str(src), "/Game/Kit", "T-002")
    assert r["status"] == envelope.LOCKED and "T-001" in r["summary"]


def test_collect_import_files_skips_mesh_textures(tmp_path):
    src = tmp_path / "Drop"
    (src / "Props" / "Barrel").mkdir(parents=True)
    (src / "Textures").mkdir()
    for f in ("Props/Barrel/barrel.gltf", "Props/Barrel/barrel.bin", "Props/Barrel/barrel_albedo.png",
              "Textures/T_Ground.png", "readme.txt", "Props/crate.FBX"):
        (src / f).write_bytes(b"")
    keep, skipped = catalog.collect_import_files(src)
    names = sorted(f.relative_to(src).as_posix() for f in keep)
    assert names == ["Props/Barrel/barrel.gltf", "Props/crate.FBX", "Textures/T_Ground.png"]
    assert [f.name for f in skipped] == ["barrel_albedo.png"]
    assert catalog._subdir(src, src / "Props" / "Barrel" / "barrel.gltf") == "Props/Barrel"
    assert catalog._subdir(src, src / "x.fbx") == ""


def test_load_catalog_accepts_list_and_object(tmp_path):
    p = _project(tmp_path)
    assert catalog.load_catalog(p) == ([], [])
    (tmp_path / "Catalog").mkdir()
    (tmp_path / "Catalog" / "assets.json").write_text(json.dumps([{"path": "/Game/A"}]), encoding="utf-8")
    assert catalog.load_catalog(p) == ([], [{"path": "/Game/A"}])


# ------------------------------------------------------------------------------- asset libraries

def _library(tmp_path, association="5.8", modules=False, name="Scratch"):
    lib = tmp_path / "libs" / name
    lib.mkdir(parents=True)
    up = lib / f"{name}.uproject"
    data = {"FileVersion": 3, "EngineAssociation": association}
    if modules:
        data["Modules"] = [{"Name": name, "Type": "Runtime"}]
    up.write_text(json.dumps(data), encoding="utf-8")
    return up


def _lib_project(tmp_path, up):
    p = make_project(tmp_path, engine={"root": "C:/UE", "version": "5.8"},
                     assetLibraries=[{"name": "Scratch", "uproject": up.as_posix()}])
    (tmp_path / "Content" / "Village" / "Meshes").mkdir(parents=True)
    (tmp_path / "Content" / "Village" / "Meshes" / "SM_House.uasset").write_bytes(b"")
    return p


def test_profile_accepts_asset_libraries(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    assert p.data["assetLibraries"][0]["name"] == "Scratch"
    assert p.summary()["assetLibraries"][0]["uproject"].endswith("Scratch.uproject")


def test_resolve_library(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    path, error, warnings = catalog.resolve_library(p, "Scratch")
    assert path == up and error is None and warnings == []
    assert "Unknown asset library 'Nope'" in catalog.resolve_library(p, "Nope")[1]


def test_resolve_library_version_and_modules(tmp_path):
    up = _library(tmp_path, association="5.9", modules=True)
    p = _lib_project(tmp_path, up)
    _, error, _ = catalog.resolve_library(p, "Scratch")
    assert "UE 5.9 project; this project uses UE 5.8" in error
    up.write_text(json.dumps({"EngineAssociation": "{GUID}", "Modules": [{"Name": "X"}]}), encoding="utf-8")
    path, error, warnings = catalog.resolve_library(p, "Scratch")
    assert error is None and len(warnings) == 2 and any("C++ modules" in w for w in warnings)
    up.unlink()
    assert "doesn't exist" in catalog.resolve_library(p, "Scratch")[1]


def test_catalog_assets_library_arguments(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    assert "under /Game in the library" in catalog.catalog_assets(p, "/Other/Pack", "Pack", library="Scratch")["summary"]
    assert "Unknown asset library" in catalog.catalog_assets(p, "/Game/Pack", "Pack", library="Nope")["summary"]


def test_catalog_assets_library_runs_cold_in_library(tmp_path, monkeypatch):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    seen = {}

    def fake_run(profile, name, payload, *, mode, rendering=False, uproject=None):
        seen.update(mode=mode, uproject=uproject, root=payload["root"])
        result = {"total": 2, "scanned": 2, "counts": {"StaticMesh": 2}, "assets": [
            {"name": "SM_House", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_House", "issues": []},
            {"name": "SM_Well", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_Well", "issues": ["no collision (x)"]}]}
        return {"status": "ok", "duration_s": 1.0}, result, tmp_path

    monkeypatch.setattr(catalog, "_run_editor_script", fake_run)
    r = catalog.catalog_assets(p, "/Game/Village", "Village", source="FAB", licence="FAB Standard", library="Scratch")
    assert r["status"] == envelope.OK, r
    assert seen == {"mode": "commandlet", "uproject": up, "root": "/Game/Village"}
    assert "in library 'Scratch'" in r["summary"] and "1 already in this project" in r["summary"]
    scan = json.loads((tmp_path / "Catalog" / "scans" / "Village.json").read_text(encoding="utf-8"))
    assert scan["library"] == "Scratch" and "libraryProject" not in scan
    by_name = {a["name"]: a for a in scan["assets"]}
    assert by_name["SM_House"]["inProject"] is True and by_name["SM_Well"]["inProject"] is False
    assert by_name["SM_Well"]["library"] == "Scratch" and by_name["SM_Well"]["licence"] == "FAB Standard"


def test_spec_not_migrated(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    _catalog(tmp_path, [
        {"name": "SM_House", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_House", "pack": "Village", "library": "Scratch"},
        {"name": "SM_Well", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_Well", "pack": "Village", "library": "Scratch"},
        {"name": "BP_Torch", "type": "Blueprint", "path": "/Game/Village/BP_Torch", "pack": "Village", "library": "Scratch"},
    ])
    actors = BASE + [
        {"label": "House", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_House", "location": [0, 0, 0]},
        {"label": "Well_1", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_Well", "location": [0, 0, 0]},
        {"label": "Well_2", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_Well", "location": [9, 0, 0]},
        {"label": "Torch", "class": "/Game/Village/BP_Torch", "location": [0, 0, 0]},
    ]
    r = catalog.check_level_spec(p, _spec(tmp_path, actors))
    assert r["status"] == envelope.FAILED
    assert [e["code"] for e in r["errors"]] == ["NOT_MIGRATED"], r["errors"]     # one per library
    assert "2 catalogued asset(s)" in r["errors"][0]["message"] and "'Scratch'" in r["errors"][0]["message"]
    assert r["to_migrate"] == {"Scratch": ["/Game/Village/BP_Torch", "/Game/Village/Meshes/SM_Well"]}
    assert "2 asset(s) to migrate from Scratch" in r["summary"]


def test_refresh_catalog_presence(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    assert "No catalog" in catalog.refresh_catalog_presence(p)["summary"]
    _catalog(tmp_path, [
        {"name": "SM_House", "path": "/Game/Village/Meshes/SM_House", "inProject": False},
        {"name": "SM_Well", "path": "/Game/Village/Meshes/SM_Well", "inProject": True},
        {"name": "SM_Fence", "path": "/Game/Village/Meshes/SM_Fence"},
        {"name": "Cube", "path": "/Engine/BasicShapes/Cube"},
    ])
    r = catalog.refresh_catalog_presence(p)
    assert r["arrived"] == ["/Game/Village/Meshes/SM_House"] and r["gone"] == ["/Game/Village/Meshes/SM_Well"]
    assert r["library_only"] == 2
    saved = {a["name"]: a for a in catalog.load_catalog(p)[1]}
    assert saved["SM_House"]["inProject"] is True and saved["SM_Well"]["inProject"] is False
    assert saved["SM_Fence"]["inProject"] is False and "inProject" not in saved["Cube"]
    again = catalog.refresh_catalog_presence(p)
    assert again["artifacts"] == [] and "0 newly" in again["summary"]


# ---------------------------------------------------------------------------------- migration plan

def _scan(tmp_path, pack, library, root, assets):
    d = tmp_path / "Catalog" / "scans"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{pack}.json").write_text(json.dumps({"pack": pack, "library": library, "root": root, "assets": assets}),
                                    encoding="utf-8")


def _migration_project(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)       # pilot has /Game/Village/Meshes/SM_House
    (tmp_path / "Content" / "Input").mkdir(parents=True)
    (tmp_path / "Content" / "Input" / "IA_Move.uasset").write_bytes(b"")
    _catalog(tmp_path, [
        {"name": "SM_Well", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_Well", "pack": "Village", "library": "Scratch"},
        {"name": "BP_Guard", "type": "Blueprint", "path": "/Game/Village/BP_Guard", "pack": "Village", "library": "Scratch"},
        {"name": "SM_Lamp", "type": "StaticMesh", "path": "/Game/Lamps/SM_Lamp", "pack": "Lamps", "library": "Scratch"},
        {"name": "SM_Pot", "type": "StaticMesh", "path": "/Game/Pots/SM_Pot", "pack": "Pots", "library": "Other"},
    ])
    _scan(tmp_path, "Village", "Scratch", "/Game/Village", [
        {"path": "/Game/Village/Meshes/SM_Well", "dependencies": ["/Game/Village/Materials/M_Stone", "/Game/Village/Meshes/SM_House"]},
        {"path": "/Game/Village/BP_Guard", "dependencies": ["/Game/Input/IA_Move", "/Game/Village/Meshes/SM_Well"]},
    ])
    _scan(tmp_path, "Lamps", "Scratch", "/Game/Lamps", [{"path": "/Game/Lamps/SM_Lamp", "dependencies": ["/Game/Pots/M_Clay"]}])
    _scan(tmp_path, "Pots", "Other", "/Game/Pots", [{"path": "/Game/Pots/SM_Pot"}])
    return p


def test_plan_migration_clean(tmp_path):
    p = _migration_project(tmp_path)
    r = catalog.plan_migration(p, ["/Game/Village/Meshes/SM_Well.SM_Well"])
    assert r["status"] == envelope.OK, r
    plan = r["plans"]["Scratch"]
    assert plan["assets"] == ["/Game/Village/Meshes/SM_Well"] and plan["copies"] == 3
    assert plan["new"] == ["/Game/Village/Materials/M_Stone", "/Game/Village/Meshes/SM_Well"]
    assert plan["already_in_project"] == 1 and plan["conflicts"] == []    # SM_House: same library's pack


def _fake_migrate(tmp_path, copy=True, missing=()):
    """A stand-in for the library editor: 'migrates' by creating the target files, and records the runs."""
    runs = []

    def fake_run(profile, name, payload, *, mode, rendering=False, uproject=None):
        runs.append({"name": name, "mode": mode, "uproject": uproject, "payload": payload})
        if name == "migrate_assets" and copy:
            plans, _, _ = catalog.migration_plan(profile, payload["packages"])
            for pkg in next(iter(plans.values()))["new_all"]:
                if pkg in missing:
                    continue
                f = tmp_path / "Content" / (pkg[len("/Game/"):] + ".uasset")
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b"")
        result = {"requested": payload.get("packages", []), "missing_in_library": []} if name == "migrate_assets" else None
        return {"status": "ok", "log_path": "Reports/python/x/editor.log"}, result, tmp_path
    return runs, fake_run


def test_migrate_assets(tmp_path, monkeypatch):
    p = _migration_project(tmp_path)
    request = tmp_path / "Catalog" / "migrations" / "2026-11-19-village.md"
    request.parent.mkdir(parents=True)
    request.write_text("# Migration request" + chr(10), encoding="utf-8")
    runs, fake = _fake_migrate(tmp_path)
    monkeypatch.setattr(catalog, "_run_editor_script", fake)
    monkeypatch.setattr(catalog.warm, "status", lambda profile: {"running": False})
    r = catalog.migrate_assets(p, ["/Game/Village/Meshes/SM_Well"], "T-074",
                               request="Catalog/migrations/2026-11-19-village.md")
    assert r["status"] == envelope.OK, r
    assert r["copied"] == 2 and not r.get("missing")                 # SM_Well + M_Stone; SM_House was there
    assert [x["name"] for x in runs] == ["migrate_assets"]
    run = runs[0]
    assert run["mode"] == "commandlet" and run["uproject"].name == "Scratch.uproject"
    assert run["payload"]["destination"].endswith("/Content") and run["payload"]["packages"] == ["/Game/Village/Meshes/SM_Well"]
    assert "/Game/Village/Meshes/SM_Well" in r["arrived"]
    cat = json.loads((tmp_path / "Catalog" / "assets.json").read_text(encoding="utf-8"))
    assert next(a for a in cat["assets"] if a["name"] == "SM_Well")["inProject"] is True
    assert "Migrated by migrate_assets on" in request.read_text(encoding="utf-8")


def test_migrate_assets_refuses_and_reports(tmp_path, monkeypatch):
    p = _migration_project(tmp_path)
    runs, fake = _fake_migrate(tmp_path)
    monkeypatch.setattr(catalog, "_run_editor_script", fake)
    monkeypatch.setattr(catalog.warm, "status", lambda profile: {"running": False})
    assert "task_id is required" in catalog.migrate_assets(p, ["/Game/Village/Meshes/SM_Well"], "")["summary"]
    assert "packages is empty" in catalog.migrate_assets(p, [], "T-1")["summary"]
    assert "request must be an existing file" in catalog.migrate_assets(p, ["/Game/Village/Meshes/SM_Well"], "T-1",
                                                                         request="Tasks/T-1.md")["summary"]
    r = catalog.migrate_assets(p, ["/Game/Village/BP_Guard"], "T-1")          # pulls in /Game/Input/IA_Move
    assert r["status"] == envelope.FAILED and "Not migrated" in r["summary"]
    assert any(e["code"] == "MIGRATION_CONFLICT" for e in r["errors"]) and runs == []   # nothing ran


def test_migrate_assets_missing_files_and_warm_rescan(tmp_path, monkeypatch):
    p = _migration_project(tmp_path)
    runs, fake = _fake_migrate(tmp_path, missing={"/Game/Village/Materials/M_Stone"})
    monkeypatch.setattr(catalog, "_run_editor_script", fake)
    monkeypatch.setattr(catalog.warm, "status", lambda profile: {"running": True})
    r = catalog.migrate_assets(p, ["/Game/Village/Meshes/SM_Well"], "T-1")
    assert r["status"] == envelope.FAILED and r["missing"] == ["/Game/Village/Materials/M_Stone"]
    assert any(e["code"] == "MIGRATE_MISSING" for e in r["errors"])
    assert runs[1]["name"] == "rescan_paths" and runs[1]["mode"] == "warm" and runs[1]["payload"]["paths"] == ["/Game/Village"]


def test_plan_migration_hides_internal_list(tmp_path):
    p = _migration_project(tmp_path)
    assert "new_all" not in catalog.plan_migration(p, ["/Game/Village/Meshes/SM_Well"])["plans"]["Scratch"]


def test_plan_migration_conflict(tmp_path):
    p = _migration_project(tmp_path)
    r = catalog.plan_migration(p, ["/Game/Village/BP_Guard"])
    assert r["status"] == envelope.FAILED and r["hint"]
    assert r["plans"]["Scratch"]["conflicts"] == ["/Game/Input/IA_Move"]
    assert r["errors"][0]["code"] == "MIGRATION_CONFLICT" and "overwrite /Game/Input/IA_Move" in r["errors"][0]["message"]


def test_plan_migration_problems_and_warnings(tmp_path):
    p = _migration_project(tmp_path)
    r = catalog.plan_migration(p, ["/Game/Nope/SM_X", "/Game/Lamps/SM_Lamp", "/Game/Pots/SM_Pot"])
    assert r["errors"][0]["code"] == "UNCATALOGUED"
    assert any("two libraries use the same folder" in w for w in r["warnings"])          # M_Clay under Other's pack
    assert any("/Game/Pots/SM_Pot: no dependency list" in w for w in r["warnings"])
    assert set(r["plans"]) == {"Scratch", "Other"}
    assert "packages is empty" in catalog.plan_migration(p, [])["summary"]


def test_spec_reports_migration_conflict(tmp_path):
    p = _migration_project(tmp_path)
    actors = BASE + [
        {"label": "Well", "class": "/Script/Engine.StaticMeshActor", "mesh": "/Game/Village/Meshes/SM_Well", "location": [0, 0, 0]},
        {"label": "Guard", "class": "/Game/Village/BP_Guard", "location": [0, 0, 0]},
    ]
    r = catalog.check_level_spec(p, _spec(tmp_path, actors))
    codes = [e["code"] for e in r["errors"]]
    assert codes.count("NOT_MIGRATED") == 1 and codes.count("MIGRATION_CONFLICT") == 1, r["errors"]
    assert r["migration"]["Scratch"]["conflicts"] == ["/Game/Input/IA_Move"]
    assert set(r["migration"]["Scratch"]) == {"copies", "new", "already_in_project", "conflicts"}   # totals only


# ------------------------------------------------------------------------------------ search_catalog

SEARCH_ASSETS = [
    {"name": "SM_Wall_A", "type": "StaticMesh", "path": "/Game/Kit/SM_Wall_A.SM_Wall_A", "pack": "Kit", "category": "Modular/Wall",
     "tags": ["stone", "dungeon"], "description": "stone wall panel, 4 m", "bounds": [400, 20, 300], "pivot": "bottom-center",
     "inProject": False, "licence": "FAB Standard License", "materials": ["/Game/Kit/M_Stone"]},
    {"name": "SM_Floor_A", "type": "StaticMesh", "path": "/Game/Kit/SM_Floor_A", "pack": "Kit", "category": "Modular/Floor",
     "tags": ["stone"], "description": "cracked stone floor tile", "bounds": [400, 400, 20], "inProject": True},
    {"name": "SM_Barrel", "type": "StaticMesh", "path": "/Game/Town/SM_Barrel", "pack": "Town", "category": "Props",
     "tags": ["wood"], "description": "wooden barrel"},
]


def test_search_catalog_filters(tmp_path):
    p = _project(tmp_path)
    _catalog(tmp_path, SEARCH_ASSETS)
    r = catalog.search_catalog(p, pack="Kit")
    assert r["status"] == envelope.OK and r["total"] == 2
    assert r["categories"] == {"Modular/Wall": 1, "Modular/Floor": 1}
    wall = r["rows"][0]
    assert wall["path"] == "/Game/Kit/SM_Wall_A" and wall["bounds"] == [400, 20, 300]
    assert "licence" not in wall and "materials" not in wall and "tags" not in wall     # short rows
    assert [x["path"] for x in catalog.search_catalog(p, category="Modular")["rows"]] ==         ["/Game/Kit/SM_Wall_A", "/Game/Kit/SM_Floor_A"]                                  # parent category
    assert catalog.search_catalog(p, tags=["stone", "dungeon"])["total"] == 1
    assert catalog.search_catalog(p, text="stone tile")["rows"][0]["path"] == "/Game/Kit/SM_Floor_A"
    assert catalog.search_catalog(p, in_project=False, pack="Kit")["total"] == 1
    r = catalog.search_catalog(p, text="barrel", fields=["tags"])
    assert r["rows"] == [{"path": "/Game/Town/SM_Barrel", "tags": ["wood"]}] and r["packs"] == ["Kit", "Town"]
    assert "packs" not in catalog.search_catalog(p, pack="Kit") or catalog.search_catalog(p, pack="Kit")["packs"] is None


def test_search_catalog_paging_and_errors(tmp_path):
    p = _project(tmp_path)
    assert "No catalog yet" in catalog.search_catalog(p)["summary"]
    _catalog(tmp_path, SEARCH_ASSETS)
    r = catalog.search_catalog(p, limit=2)
    assert len(r["rows"]) == 2 and r["total"] == 3 and "next offset=2" in r["summary"]
    assert catalog.search_catalog(p, offset=2)["rows"][0]["path"] == "/Game/Town/SM_Barrel"
    assert "Unknown field" in catalog.search_catalog(p, fields=["licence"])["summary"]
    assert catalog.search_catalog(p, text="castle")["hint"]


# ---------------------------------------------------------------------------------- validate_catalog

def test_validate_catalog_ok_and_missing(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    assert "No catalog" in catalog.validate_catalog(p)["summary"]
    d = tmp_path / "Catalog"
    d.mkdir()
    (d / "assets.json").write_text(json.dumps({"schemaVersion": 1, "packs": [
        {"name": "Village", "root": "/Game/Village", "library": "Scratch", "source": "FAB", "licence": "FAB Standard License"}],
        "assets": [{"name": "SM_House", "type": "StaticMesh", "path": "/Game/Village/Meshes/SM_House", "pack": "Village",
                    "library": "Scratch", "snap": 500, "bounds": [500, 500, 10], "use": "ok"},
                   {"name": "SM_House", "type": "StaticMesh", "path": "/Game/Village/Old/SM_House", "pack": "Village",
                    "library": "Scratch"}]}), encoding="utf-8")
    r = catalog.validate_catalog(p)
    assert r["status"] == envelope.OK and "2 asset(s)" in r["summary"] and not r.get("warnings"), r
    data = json.loads((d / "assets.json").read_text(encoding="utf-8"))
    data["packs"][0]["libraryProject"] = "D:/Old/Scratch.uproject"
    (d / "assets.json").write_text(json.dumps(data), encoding="utf-8")
    r = catalog.validate_catalog(p)
    assert r["status"] == envelope.OK and "drop libraryProject" in r["warnings"][0], r


def test_moved_library_says_where_to_fix(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    up.unlink()
    _, error, _ = catalog.resolve_library(p, "Scratch")
    assert "doesn't exist" in error and "assetLibraries[Scratch].uproject" in error


def test_validate_catalog_errors(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    d = tmp_path / "Catalog"
    d.mkdir()
    (d / "assets.json").write_text(json.dumps({"schemaVersion": 1, "packs": [
        {"name": "Village", "root": "/Game/Village", "library": "Nope", "source": "FAB", "licence": "x"}],
        "assets": [
            {"name": "A", "type": "StaticMesh", "path": "/Game/Village/A", "pack": "Village", "library": "Nope", "snap": {"grid": 500}},
            {"name": "A", "type": "StaticMesh", "path": "/Game/Village/A.A", "pack": "Village", "library": "Nope"},
            {"name": "B", "type": "StaticMesh", "path": "/Game/Village/B", "pack": "Other", "use": "maybe"},
            {"name": "C", "type": "StaticMesh", "path": "/Game/Village/C", "pack": "Village", "library": "Scratch"},
        ]}), encoding="utf-8")
    r = catalog.validate_catalog(p)
    assert r["status"] == envelope.FAILED
    codes = [e["code"] for e in r["errors"]]
    for code in ("SCHEMA", "LIBRARY", "DUPLICATE", "PACK"):
        assert code in codes, (code, r["errors"])
    msgs = " ".join(e["message"] for e in r["errors"])
    assert "$.assets[0].snap (/Game/Village/A): {'grid': 500} is not of type 'number'" in msgs
    assert "library 'Nope' is not in the profile's assetLibraries" in msgs
    assert "/Game/Village/A is listed 2 times" in msgs and "pack 'Other' has no entry" in msgs
    assert "library 'Scratch' differs from its pack's 'Nope'" in msgs
    assert r["schema_fields"]["snap"] == 1 and r["schema_fields"]["use"] == 1
    (d / "assets.json").write_text("{ bad", encoding="utf-8")
    assert catalog.validate_catalog(p)["errors"][0]["code"] == "JSON"
