"""validate_assets: run the editor's data validation (engine + project validators) on assets.

argv[1] = payload JSON: {paths, exclude, limit, result_path}. A path is a folder (validated recursively)
or a package (/Game/Maps/L_Arena). Writes {"checked", "skipped", "assets": [{"path", "class", "result",
"errors", "warnings"}]} to result_path; assets with no messages are left out.
World Partition maps: only actors stored in the map package are checked, not external actors.
"""

import json
import sys

import unreal

payload = json.load(open(sys.argv[1], encoding="utf-8"))
registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.wait_for_completion()
subsystem = unreal.get_editor_subsystem(unreal.EditorValidatorSubsystem)
exclude = [e.rstrip("/") for e in payload.get("exclude") or []]
limit = int(payload.get("limit") or 1000)


def excluded(package):
    return any(package == e or package.startswith(e + "/") for e in exclude)


assets, seen = [], set()
for path in payload["paths"]:
    path = path.rstrip("/")
    found = registry.get_assets_by_package_name(path) or []
    if not found:
        found = registry.get_assets_by_path(path, recursive=True) or []
    for asset in found:
        package = str(asset.package_name)
        if package in seen or excluded(package):
            continue
        seen.add(package)
        assets.append(asset)

results, checked = [], 0
for asset in assets[:limit]:
    result, errors, warnings = subsystem.is_asset_valid(asset, unreal.DataValidationUsecase.SCRIPT)
    checked += 1
    errors, warnings = [str(e) for e in errors], [str(w) for w in warnings]
    if errors or warnings or result == unreal.DataValidationResult.INVALID:
        results.append({"path": str(asset.package_name), "class": str(asset.asset_class_path.asset_name),
                        "result": str(result).split(".")[-1], "errors": errors, "warnings": warnings})

with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"checked": checked, "skipped": max(0, len(assets) - limit), "assets": results}, f)
print(f"validate_assets: {checked} checked, {sum(1 for r in results if r['errors'] or r['result'] == 'INVALID')} invalid")
