"""query_assets: Asset Registry query, run inside the editor by ueaio-tools.

argv[1] = payload JSON: {paths, class?, tags?, dependencies?, limit, result_path}. Writes the result JSON
to result_path: {"total", "assets": [{"path", "class", "tags"?, "dependencies"?}]}.
"""

import json
import sys

import unreal

payload = json.load(open(sys.argv[1], encoding="utf-8"))
registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.wait_for_completion()

wanted_class = payload.get("class")
tags = payload.get("tags") or {}
limit = int(payload.get("limit") or 200)


def tag_value(asset, key):
    value = asset.get_tag_value(key)
    if isinstance(value, tuple):  # (found, value) in some engine versions
        return value[1] if value[0] else None
    return value or None


def class_matches(asset):
    if not wanted_class:
        return True
    cp = asset.asset_class_path
    short, full = str(cp.asset_name), f"{cp.package_name}.{cp.asset_name}"
    return wanted_class in (short, full)


found = []
seen = set()
for root in payload.get("paths") or ["/Game"]:
    root = root.rstrip("/")
    for asset in registry.get_assets_by_path(root, recursive=True) or []:
        key = f"{asset.package_name}.{asset.asset_name}"
        if key in seen or not class_matches(asset):
            continue
        values = {k: tag_value(asset, k) for k in tags}
        if any(v is None or str(want).lower() not in str(v).lower() for v, want in zip(values.values(), tags.values())):
            continue
        seen.add(key)
        found.append((asset, values))

items = []
for asset, values in found[:limit]:
    item = {"path": f"{asset.package_name}.{asset.asset_name}", "class": str(asset.asset_class_path.asset_name)}
    if values:
        item["tags"] = values
    if payload.get("dependencies"):
        options = unreal.AssetRegistryDependencyOptions()
        deps = registry.get_dependencies(asset.package_name, options) or []
        item["dependencies"] = sorted(str(d) for d in deps if not str(d).startswith("/Script/"))
    items.append(item)

with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"total": len(found), "assets": items}, f)
print(f"query_assets: {len(found)} match(es)")
