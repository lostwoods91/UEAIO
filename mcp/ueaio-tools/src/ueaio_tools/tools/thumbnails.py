"""render_thumbnails (roadmap phase 8): see catalogued meshes, not only their names and sizes.

A rendering editor (on an asset library project, or the target) renders one PNG per static or skeletal mesh under a
pack root (editor_scripts/render_thumbnails.py) into Catalog/thumbnails/<pack>/. The tool then tiles them
into labelled contact sheets (Catalog/thumbnails/<pack>/sheets/sheet_NN.png, 16 per sheet by default) so an
agent can look at a whole pack in a few images, and adds pivot, boundsOrigin and thumbnail to the pack's
scan file and to its entries already in Catalog/assets.json. asset-integration reads the sheets and writes
each asset's description, category and tags.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .. import envelope, runner
from ..profile import Profile
from .catalog import PACK_NAME, _content_roots, _package, _under, catalog_file, dump_catalog, resolve_library
from .content import _run_editor_script, _script_failed

CELL_LABEL_H = 34
SHEET_BG = (24, 24, 24)
LABEL_FG = (235, 235, 235)


def _font(size: int):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def build_sheets(thumbs: list[dict[str, Any]], folder: Path, cols: int = 4, rows: int = 4,
                 cell: int = 256) -> list[dict[str, Any]]:
    """Tile thumbnails into labelled sheets. Returns [{file, assets: [path...]}] in reading order."""
    from PIL import Image, ImageDraw
    sheets_dir = folder / "sheets"
    if sheets_dir.is_dir():
        shutil.rmtree(sheets_dir)
    sheets_dir.mkdir(parents=True)
    per = cols * rows
    font, small = _font(13), _font(11)
    out = []
    for n, start in enumerate(range(0, len(thumbs), per), 1):
        chunk = thumbs[start:start + per]
        used_rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cell, used_rows * (cell + CELL_LABEL_H)), SHEET_BG)
        draw = ImageDraw.Draw(sheet)
        for i, t in enumerate(chunk):
            x, y = (i % cols) * cell, (i // cols) * (cell + CELL_LABEL_H)
            src = folder / t["file"]
            if src.is_file():
                with Image.open(src) as img:
                    sheet.paste(img.convert("RGB").resize((cell, cell)), (x, y))
            label = t["name"] if len(t["name"]) <= 34 else t["name"][:33] + "…"
            dims = " x ".join(f"{v:g}" for v in t.get("bounds") or [])
            draw.text((x + 4, y + cell + 2), label, fill=LABEL_FG, font=font)
            draw.text((x + 4, y + cell + 18), f"{dims} cm  pivot {t.get('pivot', '?')}", fill=(170, 170, 170), font=small)
            draw.rectangle([x, y, x + cell - 1, y + cell + CELL_LABEL_H - 1], outline=(60, 60, 60))
        name = f"sheet_{n:02d}.png"
        sheet.save(sheets_dir / name, optimize=True)
        out.append({"file": name, "assets": [t["path"] for t in chunk]})
    (sheets_dir / "index.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def _merge(assets: list[dict[str, Any]], thumbs: list[dict[str, Any]], rel_folder: str) -> int:
    by_path = {t["path"]: t for t in thumbs}
    n = 0
    for a in assets:
        t = by_path.get(_package(a.get("path", "")))
        if t:
            a.update({"pivot": t["pivot"], "boundsOrigin": t["boundsOrigin"], "thumbnail": f"{rel_folder}/{t['file']}"})
            n += 1
    return n


def merge_into_scan(scan_file: Path, thumbs: list[dict[str, Any]], rel_folder: str) -> int:
    """Add pivot, boundsOrigin and thumbnail to the scan's assets. Returns how many were updated."""
    if not scan_file.is_file():
        return 0
    scan = json.loads(scan_file.read_text(encoding="utf-8"))
    n = _merge(scan.get("assets") or [], thumbs, rel_folder)
    if n:
        scan_file.write_text(json.dumps(scan, indent=1), encoding="utf-8")
    return n


def merge_into_catalog(catalog: Path, thumbs: list[dict[str, Any]], rel_folder: str) -> int:
    """The same fields on entries already in Catalog/assets.json, keeping its one-entry-per-line layout, so
    world-builder reads pivots from the catalog alone."""
    if not catalog.is_file():
        return 0
    data = json.loads(catalog.read_text(encoding="utf-8"))
    n = _merge(data if isinstance(data, list) else data.get("assets") or [], thumbs, rel_folder)
    if n:
        catalog.write_text(dump_catalog(data), encoding="utf-8")
    return n


def render_thumbnails(profile: Profile, root: str, pack: str, library: str | None = None, size: int = 256,
                      limit: int = 600, exposure_bias: float = 0.0) -> dict[str, Any]:
    if not PACK_NAME.match(pack or ""):
        return envelope.make(envelope.FAILED, "pack must be a short name (letters, digits, _ . -), e.g. MedievalVillage")
    uproject, warnings = None, []
    if library:
        if not root.startswith("/Game/"):
            return envelope.make(envelope.FAILED, f"root must be a content folder under /Game in the library: {root}")
        uproject, error, warnings = resolve_library(profile, library)
        if error:
            return envelope.make(envelope.FAILED, error)
    else:
        roots, _ = _content_roots(profile)
        if not root.startswith("/") or not _under(root, roots):
            return envelope.make(envelope.FAILED, f"root must be a content folder under {', '.join(roots)}: {root}")
    if not 64 <= size <= 1024:
        return envelope.make(envelope.FAILED, "size must be between 64 and 1024 pixels")

    folder = profile.state_dir("catalog") / "thumbnails" / pack
    if folder.is_dir():
        for old in folder.glob("*.png"):
            old.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    level_name = f"UEAIO_Thumbnails_{runner.timestamp().replace(':', '').replace('-', '')}"
    payload = {"root": root, "size": size, "limit": limit, "out_dir": str(folder), "exposure_bias": exposure_bias,
               "level_name": level_name}
    try:
        env, result, _ = _run_editor_script(profile, "render_thumbnails", payload, mode="editor", rendering=True,
                                            uproject=uproject)
    finally:
        project_dir = (uproject or profile.uproject).parent
        for leftover in (project_dir / "Saved").glob(f"{level_name}.*"):
            leftover.unlink(missing_ok=True)
    if result is None:
        return _script_failed(env, "render_thumbnails")
    thumbs = result["thumbs"]
    if not thumbs:
        return envelope.make(envelope.FAILED, f"No static or skeletal meshes rendered under {root} (animations, materials and Blueprints get no thumbnail)",
                             errors=[envelope.error(f["path"], None, "RENDER", f["error"]) for f in result["failed"]])
    sheets = build_sheets(thumbs, folder, cell=size)
    rel = profile.rel(folder)
    updated = merge_into_scan(profile.state_dir("catalog") / "scans" / f"{pack}.json", thumbs, rel)
    in_catalog = merge_into_catalog(catalog_file(profile), thumbs, rel)
    pivots: dict[str, int] = {}
    for t in thumbs:
        pivots[t["pivot"]] = pivots.get(t["pivot"], 0) + 1
    summary = f"{len(thumbs)} thumbnail(s) in {len(sheets)} sheet(s) for {pack}"
    if result["failed"]:
        summary += f"; {len(result['failed'])} failed"
    if result["total"] > len(thumbs) + len(result["failed"]):
        summary += f" (of {result['total']} meshes; raise limit for the rest)"
    return envelope.make(envelope.OK, summary, duration_s=env.get("duration_s"), log_path=env.get("log_path"),
                         errors=[envelope.error(f["path"], None, "RENDER", f["error"]) for f in result["failed"]],
                         warnings_count=len(warnings), warnings=warnings or None,
                         artifacts=[f"{rel}/sheets/{s['file']}" for s in sheets],
                         sheets=[{"sheet": f"{rel}/sheets/{s['file']}", "count": len(s["assets"])} for s in sheets],
                         pivots=pivots, scan_updated=updated or None, catalog_updated=in_catalog or None,
                         hint="Open each sheet with Read (cells are labelled with asset name, size and pivot), then write "
                              "description, category and tags per asset in Catalog/assets.json.")
