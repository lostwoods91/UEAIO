"""rescan_paths: make a running editor's asset registry see files copied into Content behind its back.

argv[1] = payload JSON: {paths, result_path}. Used by migrate_assets in the warm editor, so a later build or
validation in the same editor finds the migrated packages without a restart.
"""

import json
import sys

import unreal

payload = json.load(open(sys.argv[1], encoding="utf-8"))
registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.scan_paths_synchronous(payload["paths"], True)
found = {p: len(registry.get_assets_by_path(p, recursive=True) or []) for p in payload["paths"]}
with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"assets": found}, f)
print(f"rescan_paths: {found}")
