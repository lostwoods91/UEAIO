import json

import pytest

from ueaio_tools import envelope
from ueaio_tools.profile import ProfileError, load
from ueaio_tools.tools.logs import log_excerpt


def make_project(tmp_path, profile: dict | None = None, raw: str | None = None):
    (tmp_path / "Game.uproject").write_text("{}", encoding="utf-8")
    d = tmp_path / ".ueaio"
    d.mkdir()
    if raw is None:
        raw = json.dumps(profile or {
            "schemaVersion": 1,
            "name": "Game",
            "uproject": "Game.uproject",
            "engine": {"root": "C:/UE"},
        })
    (d / "project.json").write_text(raw, encoding="utf-8")
    return tmp_path


def test_minimal_profile_gets_defaults(tmp_path):
    root = make_project(tmp_path)
    p = load(root)
    assert p.root == root
    assert p.data["targets"] == {"editor": "GameEditor", "game": "Game", "server": None}
    assert p.data["tests"]["filter"] == "Game."
    assert p.data["tests"]["smokeFilter"] == "Game.Smoke."
    assert p.data["tests"]["timeoutSeconds"] == 1800
    assert p.data["platforms"] == ["Win64"]
    assert p.data["buildConfigs"]["iterate"] == "Development"
    assert p.data["paths"]["reports"] == "Reports"
    assert p.data["engine"]["sourceBuild"] is False


def test_discovery_walks_up(tmp_path):
    root = make_project(tmp_path)
    sub = root / "Source" / "Game"
    sub.mkdir(parents=True)
    assert load(sub).root == root


def test_missing_profile(tmp_path):
    with pytest.raises(ProfileError, match="ueaio:init"):
        load(tmp_path)


def test_invalid_json(tmp_path):
    make_project(tmp_path, raw="{ nope")
    with pytest.raises(ProfileError, match="invalid JSON"):
        load(tmp_path)


def test_schema_violation_lists_fields(tmp_path):
    make_project(tmp_path, {
        "schemaVersion": 1, "name": "Game", "uproject": "Game.uproject",
        "engine": {"root": "C:/UE"}, "buildConfigs": {"iterate": "Fast"}, "bogus": 1,
    })
    with pytest.raises(ProfileError) as exc:
        load(tmp_path)
    msg = str(exc.value)
    assert "buildConfigs/iterate" in msg
    assert "bogus" in msg


def test_missing_uproject(tmp_path):
    make_project(tmp_path, {
        "schemaVersion": 1, "name": "Game", "uproject": "Other.uproject", "engine": {"root": "C:/UE"},
    })
    with pytest.raises(ProfileError, match="not found"):
        load(tmp_path)


def test_run_tests_rejects_filter_and_smoke_together(tmp_path):
    from ueaio_tools.tools.tests import run_tests

    p = load(make_project(tmp_path))
    r = run_tests(p, filter="Game.Foo.", smoke=True)
    assert r["status"] == envelope.FAILED
    assert "not both" in r["summary"]


def test_log_excerpt_stays_inside_project(tmp_path):
    root = make_project(tmp_path)
    p = load(root)
    log = root / "Reports" / "build" / "x" / "build.log"
    log.parent.mkdir(parents=True)
    log.write_text("a\nerror one\nb\nerror two\n", encoding="utf-8")

    r = log_excerpt(p, "Reports/build/x/build.log", pattern="error")
    assert r["status"] == envelope.OK
    assert r["lines"] == ["2: error one", "4: error two"]

    r = log_excerpt(p, "Reports/build/x/build.log", max_lines=2)
    assert r["lines"] == ["3: b", "4: error two"]

    r = log_excerpt(p, "../outside.log")
    assert r["status"] == envelope.FAILED
    assert "outside" in r["summary"]
