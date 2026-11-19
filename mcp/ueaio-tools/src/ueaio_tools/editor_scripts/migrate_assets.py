"""migrate_assets: Unreal's Migrate, run headless in an asset library project by ueaio-tools (roadmap phase 8).

argv[1] = payload JSON: {packages, destination, result_path}. `destination` is the target project's Content
folder. Calls IAssetTools::MigratePackages, the call behind Asset Actions > Migrate: it copies the packages and
their dependencies to the same /Game paths there. No prompts (bPrompt false); assets that already exist in the
target are skipped, never overwritten (the tool refuses conflicts before it gets here). Writes
{"requested": [...], "missing_in_library": [...]} to result_path; the tool checks the copied files itself.
"""

import json
import sys

import unreal

payload = json.load(open(sys.argv[1], encoding="utf-8"))
destination = payload["destination"].replace("\\", "/").rstrip("/") + "/"

registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.wait_for_completion()

requested, missing = [], []
for pkg in payload["packages"]:
    if registry.get_assets_by_package_name(pkg):
        requested.append(pkg)
    else:
        missing.append(pkg)

if requested:
    options = unreal.MigrationOptions()
    options.set_editor_property("prompt", False)
    options.set_editor_property("ignore_dependencies", False)
    # Skip, not Cancel: Cancel aborts the whole migration even when nothing conflicts (AssetTools.cpp).
    options.set_editor_property("asset_conflict", unreal.AssetMigrationConflict.SKIP)
    unreal.AssetToolsHelpers.get_asset_tools().migrate_packages(requested, destination, options)

with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"requested": requested, "missing_in_library": missing}, f)
print(f"migrate_assets: {len(requested)} package(s) migrated to {destination}; {len(missing)} not found in this project")
