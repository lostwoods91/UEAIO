"""render_thumbnails: contact sheets, scan merge, argument checks. No engine needed."""

import json

from PIL import Image

from ueaio_tools import envelope
from ueaio_tools.tools import thumbnails

from test_catalog import _lib_project, _library
from test_content import make_project


def _thumbs(folder, n, size=64):
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        name = f"SM_Piece_{i:02d}"
        Image.new("RGB", (size, size), (10 * i % 255, 80, 120)).save(folder / f"{name}.png")
        out.append({"path": f"/Game/Kit/{name}", "name": name, "file": f"{name}.png", "pivot": "bottom-center",
                    "boundsOrigin": [0, 0, 50], "bounds": [100, 100, 100]})
    return out


def test_build_sheets(tmp_path):
    folder = tmp_path / "thumbs"
    thumbs = _thumbs(folder, 18)
    sheets = thumbnails.build_sheets(thumbs, folder, cols=4, rows=4, cell=64)
    assert [s["file"] for s in sheets] == ["sheet_01.png", "sheet_02.png"]
    assert len(sheets[0]["assets"]) == 16 and sheets[1]["assets"] == ["/Game/Kit/SM_Piece_16", "/Game/Kit/SM_Piece_17"]
    with Image.open(folder / "sheets" / "sheet_01.png") as img:
        assert img.size == (4 * 64, 4 * (64 + thumbnails.CELL_LABEL_H))
    with Image.open(folder / "sheets" / "sheet_02.png") as img:
        assert img.size == (4 * 64, 1 * (64 + thumbnails.CELL_LABEL_H))       # only the rows it needs
    assert json.loads((folder / "sheets" / "index.json").read_text(encoding="utf-8")) == sheets
    again = thumbnails.build_sheets(thumbs[:3], folder, cell=64)               # rebuild replaces old sheets
    assert len(again) == 1 and not (folder / "sheets" / "sheet_02.png").exists()


def test_merge_into_scan(tmp_path):
    folder = tmp_path / "thumbs"
    thumbs = _thumbs(folder, 2)
    scan = tmp_path / "scan.json"
    assert thumbnails.merge_into_scan(scan, thumbs, "Catalog/thumbnails/Kit") == 0
    scan.write_text(json.dumps({"assets": [{"path": "/Game/Kit/SM_Piece_01.SM_Piece_01"}, {"path": "/Game/Kit/T_Other"}]}),
                    encoding="utf-8")
    assert thumbnails.merge_into_scan(scan, thumbs, "Catalog/thumbnails/Kit") == 1
    a = json.loads(scan.read_text(encoding="utf-8"))["assets"]
    assert a[0]["thumbnail"] == "Catalog/thumbnails/Kit/SM_Piece_01.png" and a[0]["pivot"] == "bottom-center"
    assert a[0]["boundsOrigin"] == [0, 0, 50] and "thumbnail" not in a[1]
    cat = tmp_path / "assets.json"
    cat.write_text(json.dumps({"schemaVersion": 1, "packs": [], "assets": [{"path": "/Game/Kit/SM_Piece_01"}]}),
                   encoding="utf-8")
    assert thumbnails.merge_into_catalog(cat, thumbs, "Catalog/thumbnails/Kit") == 1
    text = cat.read_text(encoding="utf-8")
    assert json.loads(text)["assets"][0]["pivot"] == "bottom-center"
    assert text.splitlines()[5].startswith('{"path":"/Game/Kit/SM_Piece_01"')     # one entry per line


def test_render_thumbnails_arguments(tmp_path):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    assert "pack must be a short name" in thumbnails.render_thumbnails(p, "/Game/Kit", "bad name!")["summary"]
    assert "under /Game in the library" in thumbnails.render_thumbnails(p, "/Kit", "Kit", library="Scratch")["summary"]
    assert "Unknown asset library" in thumbnails.render_thumbnails(p, "/Game/Kit", "Kit", library="Nope")["summary"]
    assert "between 64 and 1024" in thumbnails.render_thumbnails(p, "/Game/Kit", "Kit", size=32)["summary"]
    (tmp_path / "other").mkdir()
    q = make_project(tmp_path / "other")
    assert "content folder under /Game" in thumbnails.render_thumbnails(q, "/Engine/Kit", "Kit")["summary"]


def test_render_thumbnails_flow(tmp_path, monkeypatch):
    up = _library(tmp_path)
    p = _lib_project(tmp_path, up)
    scans = tmp_path / "Catalog" / "scans"
    scans.mkdir(parents=True)
    (scans / "Kit.json").write_text(json.dumps({"assets": [{"path": "/Game/Kit/SM_Piece_00"}]}), encoding="utf-8")
    seen = {}

    def fake_run(profile, name, payload, *, mode, rendering=False, uproject=None):
        seen.update(mode=mode, rendering=rendering, uproject=uproject)
        from pathlib import Path
        thumbs = _thumbs(Path(payload["out_dir"]), 3)
        thumbs[2]["pivot"] = "offset-offset"
        return {"status": "ok", "duration_s": 5.0}, {"thumbs": thumbs, "failed": [{"path": "/Game/Kit/SM_Bad", "error": "boom"}],
                                                      "total": 5}, tmp_path

    monkeypatch.setattr(thumbnails, "_run_editor_script", fake_run)
    r = thumbnails.render_thumbnails(p, "/Game/Kit", "Kit", library="Scratch", size=64)
    assert r["status"] == envelope.OK, r
    assert seen == {"mode": "editor", "rendering": True, "uproject": up}
    assert "3 thumbnail(s) in 1 sheet(s) for Kit; 1 failed (of 5 meshes" in r["summary"]
    assert r["pivots"] == {"bottom-center": 2, "offset-offset": 1} and r["scan_updated"] == 1
    assert r["sheets"] == [{"sheet": "Catalog/thumbnails/Kit/sheets/sheet_01.png", "count": 3}]
    assert r["errors"][0]["code"] == "RENDER"
