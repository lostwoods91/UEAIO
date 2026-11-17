"""catalog_assets: scan a content root and gather catalog facts per asset, run inside the editor by ueaio-tools.

argv[1] = payload JSON: {root, classes, limit, result_path}. Writes {"total", "scanned", "counts": {class: n},
"assets": [entry]} to result_path, where entry comes from asset_facts.facts (name, type, path, folder,
type-specific facts, dependencies: the recursive /Game packages Migrate would copy along, issues).
Loads each asset; read-only (saves nothing).
"""

import json
import os
import sys

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))
import asset_facts  # noqa: E402

payload = json.load(open(sys.argv[1], encoding="utf-8"))
registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.wait_for_completion()

classes = set(payload.get("classes") or [])
limit = int(payload.get("limit") or 2000)
root = payload["root"].rstrip("/")

found = [a for a in (registry.get_assets_by_path(root, recursive=True) or [])
         if not classes or str(a.asset_class_path.asset_name) in classes]
found.sort(key=lambda a: str(a.package_name))

counts = {}
for a in found:
    cls = str(a.asset_class_path.asset_name)
    counts[cls] = counts.get(cls, 0) + 1

entries = [asset_facts.facts(a, registry) for a in found[:limit]]
asset_facts.mark_duplicates(entries)

with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"total": len(found), "scanned": len(entries), "counts": counts, "assets": entries}, f)
print(f"catalog_assets: {len(entries)} of {len(found)} asset(s) scanned under {root}")
