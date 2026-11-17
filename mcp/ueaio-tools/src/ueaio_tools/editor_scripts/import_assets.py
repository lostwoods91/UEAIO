"""import_assets: import source files (FBX, glTF/GLB, OBJ, textures) into a content folder, run inside the
editor by ueaio-tools.

argv[1] = payload JSON: {files: [absolute paths], dest_path, replace, result_path}. Each file gets an
automated AssetImportTask (Interchange in UE 5.x) into dest_path, keeping the file's sub-folder under the
source folder (payload "subdirs": {file: "Sub/Dir"}). Imported packages are saved explicitly. Writes
{"files": [{file, dest, objects, error?}], "imported": [package], "assets": [catalog facts]} to result_path.
"""

import json
import os
import sys

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))
import asset_facts  # noqa: E402

payload = json.load(open(sys.argv[1], encoding="utf-8"))
dest_root = payload["dest_path"].rstrip("/")
subdirs = payload.get("subdirs") or {}
replace = bool(payload.get("replace"))
tools = unreal.AssetToolsHelpers.get_asset_tools()

tasks, rows = [], []
for path in payload["files"]:
    dest = dest_root + ("/" + subdirs[path].strip("/") if subdirs.get(path) else "")
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", path)
    task.set_editor_property("destination_path", dest)
    task.set_editor_property("automated", True)
    task.set_editor_property("replace_existing", replace)
    task.set_editor_property("replace_existing_settings", replace)
    task.set_editor_property("save", False)
    tasks.append(task)
    rows.append({"file": path, "dest": dest})

tools.import_asset_tasks(tasks)

imported = []
for task, row in zip(tasks, rows):
    objects = [str(p).split(".")[0] for p in (task.get_editor_property("imported_object_paths") or [])]
    row["objects"] = objects
    if not objects:
        row["error"] = "nothing imported (unsupported file, existing asset without replace, or importer error; see the log)"
    imported.extend(o for o in objects if o not in imported)

for package in imported:
    unreal.EditorAssetLibrary.save_asset(package, only_if_is_dirty=False)

registry = unreal.AssetRegistryHelpers.get_asset_registry()
registry.wait_for_completion()
entries = []
for package in imported:
    for data in registry.get_assets_by_package_name(package) or []:
        entries.append(asset_facts.facts(data, registry))
asset_facts.mark_duplicates(entries)

with open(payload["result_path"], "w", encoding="utf-8") as f:
    json.dump({"files": rows, "imported": imported, "assets": entries}, f)
print(f"import_assets: {len(imported)} package(s) from {len(tasks)} file(s) into {dest_root}")
