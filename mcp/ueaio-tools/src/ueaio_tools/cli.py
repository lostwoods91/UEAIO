"""Developer CLI: call a ueaio-tools command without an MCP client and print its envelope.

    ueaio-tools-cli <tool> ['<json args>'] [--project <dir>]

Example: ueaio-tools-cli run_tests '{"smoke": true}' --project D:/Dev/MyGame
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

from . import envelope
from .engine import EngineError
from .profile import ProfileError, load
from .tools import backfill, catalog, checkout, commit, content, diff, package, project, release, thumbnails, timing, worktree
from .tools.build import build
from .tools.logs import log_excerpt
from .tools.python import run_python_in_editor
from .tools.stub import python_api_stub
from .tools.tests import run_tests

TOOLS: dict[str, Callable[..., dict[str, Any]]] = {
    "profile_info": lambda p: envelope.make(envelope.OK, f"Profile for {p.name} is valid", profile=p.summary()),
    "build": build,
    "run_tests": run_tests,
    "run_python_in_editor": run_python_in_editor,
    "log_excerpt": log_excerpt,
    "python_api_stub": python_api_stub,
    "query_assets": content.query_assets,
    "validate_assets": content.validate_assets,
    "capture_screenshot": content.capture_screenshot,
    "editor_status": content.editor_status,
    "editor_restart": content.editor_restart,
    "release_editor_lock": content.release_editor_lock,
    "checkout_content": checkout.checkout_content,
    "catalog_assets": catalog.catalog_assets,
    "import_assets": catalog.import_assets,
    "migrate_assets": catalog.migrate_assets,
    "check_level_spec": catalog.check_level_spec,
    "search_catalog": catalog.search_catalog,
    "refresh_catalog_presence": catalog.refresh_catalog_presence,
    "plan_migration": catalog.plan_migration,
    "validate_catalog": catalog.validate_catalog,
    "render_thumbnails": thumbnails.render_thumbnails,
    "package": package.package,
    "run_packaged_tests": package.run_packaged_tests,
    "launch_test": package.launch_test,
    "register_module": project.register_module,
    "enable_plugin": project.enable_plugin,
    "git_diff": diff.git_diff,
    "create_worktree": worktree.create_worktree,
    "integrate_worktree": worktree.integrate_worktree,
    "remove_worktree": worktree.remove_worktree,
    "list_worktrees": worktree.list_worktrees,
    "task_times": timing.task_times,
    "commit": commit.commit,
    "release_check": release.release_check,
    "approve_release": release.approve_release,
    "backfill_task_times": backfill.backfill_task_times,
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tool", choices=sorted(TOOLS))
    ap.add_argument("args", nargs="?", default="{}", help="JSON object of keyword arguments")
    ap.add_argument("--project", help="project folder (default: UEAIO_PROJECT_DIR / CLAUDE_PROJECT_DIR / cwd)")
    a = ap.parse_args(argv)

    kwargs = json.loads(a.args)
    if not isinstance(kwargs, dict):
        ap.error("args must be a JSON object")
    try:
        profile = load(Path(a.project) if a.project else None)
        profile = worktree.profile_for(profile, kwargs.pop("worktree", None))
        result = TOOLS[a.tool](profile, **kwargs)
    except ProfileError as exc:
        result = envelope.make(envelope.INVALID_PROFILE, str(exc))
    except EngineError as exc:
        result = envelope.make(envelope.FAILED, str(exc))
    print(json.dumps(result, indent=1))
    return 0 if result["status"] == envelope.OK else 1


if __name__ == "__main__":
    sys.exit(main())
