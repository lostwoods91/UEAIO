# 04 — Target project profile

The profile is the contract between UEAIO and a target Unreal project. The plugin contains no project names, module names or paths; everything it needs to know comes from here.

## Location and discovery

- File: `<TargetProject>/.ueaio/project.json`.
- Discovery: starting from the session's working directory, walk up to the first folder containing `.ueaio/project.json`. If none is found, UEAIO tools and hooks are inactive and the orchestrator offers to run `ueaio:init`.
- One profile per `.uproject`. A repo with several projects has one `.ueaio/` folder per project root.

## Schema

```jsonc
{
  "schemaVersion": 1,
  "name": "<Project>",                       // display name
  "uproject": "<Project>.uproject",          // relative to the profile's project root
  "engine": {
    "root": "C:/Program Files/Epic Games/UE_5.8",   // or a source build path
    "version": "5.8",
    "sourceBuild": false
  },
  "modules": {
    "runtime": ["<RuntimeModule>"],          // gameplay modules agents may extend
    "editor": "<EditorModule>"               // editor-only helper module (validators, Python-exposed helpers)
  },
  "targets": {
    "editor": "<Project>Editor",
    "game": "<Project>",
    "server": null                           // optional
  },
  "platforms": ["Win64"],
  "buildConfigs": {
    "iterate": "Development",                // used for agent builds
    "package": ["Development", "Shipping"]
  },
  "tests": {
    "filter": "<TestPrefix>.",               // automation test prefix run by default
    "smokeFilter": "<TestPrefix>.Smoke.",    // fast subset for every task
    "functionalFilter": "<TestPrefix>.Functional.",  // game-context tests, also run in packaged builds
    "launchTestSeconds": 30
  },
  "content": {
    "roots": ["/Game"],                      // packages editor-automation may write
    "readOnlyRoots": ["/Game/ThirdParty"]    // imported packs: read/reference only
  },
  "paths": {                                 // UEAIO state, relative to project root
    "tasks": "Tasks",
    "reports": "Reports",
    "adr": "Docs/ADR",
    "specs": "Specs",
    "catalog": "Catalog",
    "pythonScripts": "Scripts/Python"
  },
  "writeScopes": {                           // globs, enforced by hooks
    "gameplay-cpp": ["Source/<RuntimeModule>/**", "Source/<EditorModule>/**"],
    "editor-automation": ["Scripts/Python/**"],         // Content/ only through ueaio-tools
    "build-integration": ["Reports/build/**"],
    "qa-testing": ["Tests/**", "Source/**/Tests/**", "Reports/qa/**"],
    "world-builder": ["Specs/levels/**", "Specs/screenshots/**"],
    "asset-integration": ["Catalog/**"]
  },
  "screenshots": {
    "map": "/Game/Maps/<TestMap>",
    "bookmarks": [                            // fixed cameras for visual checks
      { "name": "overview", "location": [0, 0, 2000], "rotation": [-60, 0, 0] }
    ],
    "resolution": [1920, 1080]
  },
  "editor": {
    "warm": true,                            // keep a headless editor running
    "remoteExecution": "python",             // "python" | "remote-control"
    "idleShutdownMinutes": 30
  },
  "git": {
    "lfs": true,
    "lockContent": true,                     // LFS locks for .uasset/.umap
    "worktreesDir": "../MyGame.worktrees"    // optional; parallel C++ task worktrees (create_worktree)
  },
  "assetLibraries": [                        // other UE projects whose packs are catalogued, not imported;
                                             // the only place a library's path is stored (the catalog keeps its name)
    { "name": "Scratch", "uproject": "D:/Dev/AssetScratch/AssetScratch.uproject" }
  ],
  "release": {                               // what a release ships (release_check, approve_release); optional,
                                             // not protected: the orchestrator fills it in the request that defines it
    "config": "Shipping",                    // the release candidate (default buildConfigs.iterate)
    "testConfig": "Development",             // where packaged tests run when config strips automation (default config)
    "maps": ["/Game/Maps/L_MainMenu", "/Game/Maps/L_Level1"],   // start map (GameDefaultMap) first
    "extraCookedMaps": ["/Game/Test/L_PlayerTest"],             // other cooked maps that are expected
    "playthroughTests": ["Game.Functional.Flow.Playthrough"],  // real-input tests from the start map (full names,
                                                               // or a prefix ending with '.'); must pass packaged
    "maxCookWarnings": 0,
    "maxSizeMB": 2048                        // optional
  },
  "humanCheckpoints": [                      // orchestrator stops and asks
    "adr-approval",
    "asset-acquisition",
    "commit",
    "package-release"
  ]
}
```

Missing optional fields use the defaults shown. Hooks and `ueaio-tools` validate the profile against a JSON Schema shipped in `templates/` and refuse to run on an invalid profile, with a clear error.

## Project conventions UEAIO expects

These are conventions, not hard requirements; the profile can point elsewhere.

- **Runtime/editor split**: at least one runtime module and one editor-only module. The editor module hosts data validators, commandlets and C++ helpers exposed to Python for things the stock Python API can't do.
- **Automation tests** live under a common prefix (`tests.filter`) so UEAIO can run "all project tests" without listing them.
- **Third-party content** (FAB packs, marketplace) sits under a read-only root; derived assets are created outside it.
- **State folders** (`Tasks/`, `Reports/`, `Docs/ADR/`, `Specs/`, `Catalog/`) are committed. Large report artifacts (screenshots, logs) can be LFS-tracked or git-ignored per project.

## `ueaio:init`

A skill (and slash command) that onboards a target project:

1. Locate the `.uproject` and read its modules and plugins.
2. Detect the engine (`EngineAssociation`, registry or launcher install list) and confirm with the human.
3. Write `.ueaio/project.json` with detected values and placeholders for the rest.
4. Create the state folders and templates (task, report, ADR-0001 "Adopt UEAIO").
5. If no editor-only module exists, propose generating `<Project>Editor` from the template and adding it to the `.uproject` (asks first).
6. Enable required engine plugins if missing (Python Editor Script Plugin, Editor Scripting Utilities) — asks first.
7. Run `ueaio-tools.build` + `run_tests` (smoke) to confirm the loop works, and write the first report.

## Multi-project use

UEAIO is installed once (user-level plugin). Opening Claude Code inside any project that has a profile activates it for that project. Nothing is copied into the target except the profile, state folders and the optional editor module.
