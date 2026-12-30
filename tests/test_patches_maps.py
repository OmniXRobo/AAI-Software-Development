"""Offline patches (verify, apply, roll back) and offline maps (GeoJSON, MBTiles, trip status by events)."""

from __future__ import annotations

import json
import sqlite3
import zipfile

import pytest

from aai.maps.engine import MapError
from aai.patches.manager import PatchError, PatchManager, build_patch


def _install(tmp_path):
    root = tmp_path / "install"
    (root / "aai" / "agents").mkdir(parents=True)
    (root / "aai" / "agents" / "catalog.py").write_text("VERSION = 1\n")
    (root / "aai" / "old.py").write_text("x = 1\n")
    return root


def _release(tmp_path, number=1, **kw):
    src = tmp_path / f"release{number}"
    (src / "aai" / "agents").mkdir(parents=True)
    (src / "aai" / "agents" / "catalog.py").write_text(f"VERSION = {number + 1}\n")
    (src / "aai" / "new_feature.py").write_text("def hello():\n    return 'hi'\n")
    return build_patch(number, src, ["aai/agents/catalog.py", "aai/new_feature.py"], tmp_path / "out",
                       title="Better agent catalogue", components=[{"type": "agent", "description": "catalogue"}],
                       requires={"min_version": "1.0.0", "max_version": "1.0.99"}, sets_version="1.0.1",
                       delete=["aai/old.py"], **kw)


def test_a_patch_that_would_be_refused_is_not_built(tmp_path):
    with pytest.raises(PatchError, match="fix is no type"):
        build_patch(1, tmp_path, [], tmp_path / "out", title="x", components=[{"type": "fix", "description": "x"}], requires={})
    assert not (tmp_path / "out").exists()


def test_patch_verify_apply_and_rollback(factory, tmp_path):
    f = factory
    root = _install(tmp_path)
    pm = PatchManager(f.db, home=f.settings.home, audit=f.audit, root=root, current_version="1.0.0")
    zp, sha = _release(tmp_path)
    with pytest.raises(PatchError, match="published checksum"):
        pm.upload(zp, "0" * 64, "admin")
    res = pm.upload(zp, sha, "admin")
    assert res["ok"] and res["status"] == "verified"
    backups = []
    out = pm.apply(res["id"], "admin", backup=lambda: backups.append(1) or tmp_path / "data-backup.zip")
    assert out["restart_required"] and backups
    assert (root / "aai/agents/catalog.py").read_text() == "VERSION = 2\n" and (root / "aai/new_feature.py").exists()
    assert not (root / "aai/old.py").exists() and pm.effective_version() == "1.0.1" and pm.last_applied() == 1
    # the next patch must be 002
    zp1b, sha1b = _release(tmp_path / "again", 1)
    assert "next one is 002" in " ".join(pm.verify(zp1b, sha1b)["problems"])
    restored = []
    pm.rollback(res["id"], "admin", restore=lambda p: restored.append(p))
    assert (root / "aai/agents/catalog.py").read_text() == "VERSION = 1\n" and (root / "aai/old.py").exists()
    assert not (root / "aai/new_feature.py").exists() and restored == []  # no migrations: data untouched
    assert [h["status"] for h in pm.history()] == ["rolled_back"]


def test_rollback_with_migrations_restores_data_under_an_open_database(factory, tmp_path):
    """Found testing the V1.0.26 patch: the data restore replaced aai.db under the open SQLite connection and the
    next write failed with 'database disk image is malformed'."""
    from aai.backup import create_backup, restore_backup
    f = factory
    if getattr(f.db, "dialect", "") != "sqlite":
        pytest.skip("file restore is the SQLite path")
    pm = PatchManager(f.db, home=f.settings.home, audit=f.audit, root=_install(tmp_path), current_version="1.0.0")
    zp, sha = _release(tmp_path, has_migrations=True)
    res = pm.upload(zp, sha, "admin")
    pm.apply(res["id"], "admin", backup=lambda: create_backup(f))
    f.db.execute("INSERT INTO system_state(key,value,updated_at) VALUES ('after_patch','1','now')")
    out = pm.rollback(res["id"], "admin", restore=lambda p: restore_backup(p, f.settings.home))
    assert out["data_restored"]
    assert f.db.one("SELECT value FROM system_state WHERE key='after_patch'") is None  # data is the pre-patch backup
    assert [h["status"] for h in pm.history()] == ["rolled_back"]
    assert f.db.one("PRAGMA integrity_check")["integrity_check"] == "ok"


def test_patch_rejects_unsafe_or_tampered_content(factory, tmp_path):
    f = factory
    pm = PatchManager(f.db, home=f.settings.home, audit=f.audit, root=_install(tmp_path), current_version="1.0.0")
    zp, sha = _release(tmp_path)
    bad = tmp_path / "bad" / "AAI_Software_Factory_Patch_001.zip"
    bad.parent.mkdir()
    with zipfile.ZipFile(zp) as z, zipfile.ZipFile(bad, "w") as out:
        man = json.loads(z.read("patch.json"))
        man["files"]["../../windows/evil.py"] = man["files"]["aai/new_feature.py"]
        out.writestr("patch.json", json.dumps(man))
        for n in z.namelist():
            if n != "patch.json":
                data = z.read(n)
                out.writestr(n, data + b"# changed\n" if n.endswith("catalog.py") else data)
        out.writestr("files/../../windows/evil.py", b"x=1")
    import hashlib
    res = pm.verify(bad, hashlib.sha256(bad.read_bytes()).hexdigest())
    text = " ".join(res["problems"])
    assert not res["ok"] and "Not allowed to write ../../windows/evil.py" in text and "does not match" in text
    with pytest.raises(PatchError, match="named"):
        pm.verify(zp.rename(zp.with_name("update.zip")), sha)
    zp2, sha2 = _release(tmp_path / "v2", 1)
    pm2 = PatchManager(f.db, home=f.settings.home, audit=f.audit, root=_install(tmp_path / "i2"),
                       current_version="2.0.0")
    assert "up to 1.0.99" in " ".join(pm2.verify(zp2, sha2)["problems"])


def _mbtiles(path):
    con = sqlite3.connect(path)
    con.executescript("CREATE TABLE metadata (name TEXT, value TEXT); CREATE TABLE tiles (zoom_level INTEGER,"
                      " tile_column INTEGER, tile_row INTEGER, tile_data BLOB);")
    con.executemany("INSERT INTO metadata VALUES (?,?)", [("format", "png"), ("bounds", "54,24,56,26")])
    con.execute("INSERT INTO tiles VALUES (1, 1, 0, ?)", (b"\x89PNG tile",))
    con.commit()
    con.close()


TRIPS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "id": "T1", "geometry": {"type": "LineString", "coordinates": [[55.27, 25.2], [54.37, 24.45]]},
     "properties": {"name": "Dubai to Abu Dhabi", "status": "planned", "kind": "trip"}},
    {"type": "Feature", "id": "D1", "geometry": {"type": "Point", "coordinates": [55.3, 25.25]},
     "properties": {"name": "Al Quoz depot", "kind": "depot", "nested": {"dropped": True}}}]}


def test_maps_layers_tiles_and_trip_status(factory, tmp_path):
    f = factory
    pid = f.orchestrator.create_project(name="Transport", created_by="admin")
    with pytest.raises(MapError, match="attribution"):
        f.maps.import_geojson(name="Trips", content=json.dumps(TRIPS).encode(), attribution="", actor="a")
    with pytest.raises(MapError, match="invalid geometry"):
        f.maps.import_geojson(name="Bad", content=json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [500, 25]}}]}).encode(),
            attribution="test data", actor="a")
    layer = f.maps.import_geojson(name="Trips", content=json.dumps(TRIPS).encode(), attribution="Fleet records",
                                  actor="a", project_id=pid)
    assert layer["meta"]["features"] == 2 and layer["meta"]["bbox"] == [54.37, 24.45, 55.3, 25.25]
    assert "nested" not in f.maps.geojson(layer["id"])["features"][1]["properties"]
    with pytest.raises(MapError, match="can next become approved"):
        f.maps.set_feature_status(layer["id"], "T1", "in_progress", "ops")
    for st in ("approved", "in_progress", "arrived"):
        feat = f.maps.set_feature_status(layer["id"], "T1", st, "ops")
    assert feat["properties"]["status"] == "arrived" and len(json.loads(feat["properties"]["history"])) == 3
    mb = tmp_path / "uae.mbtiles"
    _mbtiles(mb)
    tiles = f.maps.import_mbtiles(name="UAE base", path=mb, attribution="© OpenStreetMap contributors", actor="a")
    assert f.maps.tile(tiles["id"], 1, 1, 1)[0].startswith(b"\x89PNG")  # TMS row 0 = XYZ row 1 at zoom 1
    assert f.maps.tile(tiles["id"], 1, 1, 0) is None
    rep = f.reports.generate("map", "html", "en", project_ids=[pid], actor="pm")
    assert rep["status"] == "completed"


def test_maps_and_patches_api(factory, tmp_path):
    from fastapi.testclient import TestClient

    from aai.web.server import create_app
    from test_api import login
    f = factory
    pid = f.orchestrator.create_project(name="Transport", created_by="admin")
    other = f.orchestrator.create_project(name="Other", created_by="admin")
    f.users.create("dev1", "Dev3loper!2026", roles=["developer"], projects=[pid])
    with TestClient(create_app(f, start_workers=False)) as c:
        login(c, "dev1", "Dev3loper!2026")
        r = c.post(f"/api/maps/layers?name=Trips&attribution=Fleet%20records&project_id={pid}",
                   content=json.dumps(TRIPS), headers={"Content-Type": "application/geo+json"})
        assert r.status_code == 200, r.text
        lid = r.json()["id"]
        assert c.post(f"/api/maps/layers?name=X&attribution=abc&project_id={other}", content=b"{}").status_code == 403
        assert c.post("/api/maps/layers?name=X&attribution=abc", content=json.dumps(TRIPS)).status_code == 403
        assert c.get(f"/api/maps/layers/{lid}/geojson").json()["features"][0]["id"] == "T1"
        assert c.post(f"/api/maps/layers/{lid}/features/T1/status", json={"status": "approved"}).status_code == 200
        assert c.get("/api/patches").json()["last_patch"] == 0
        assert c.post("/api/patches?name=AAI_Software_Factory_Patch_001.zip&sha256=" + "0" * 64,
                      content=b"zip").status_code == 403


def test_the_upgrade_package_knows_its_own_patch_number():
    """A PC that has the release before this one needs exactly the number of this release."""
    import re
    import runpy
    from pathlib import Path

    from aai import __version__
    folder = Path(__file__).resolve().parents[1] / "installer/upgrade"
    tool = runpy.run_path(str(folder / "patch_tool.py"))
    number = tool["LAST"]
    readme = (folder / "README.txt").read_text(encoding="utf-8")
    assert re.search(r"VERSION (\S+) \(code patch-(\d+)\)", readme).groups() == (__version__, f"{number:03d}")
    from aai.harness import prereq_gate
    assert prereq_gate.VERSION == f"patch-{number:03d}"  # what the installer shows as the code version of a PC
    assert tool["TARGET"] == __version__
    notes = (folder.parents[1] / f"docs/RELEASE_NOTES_V{__version__}.md").read_text(encoding="utf-8")
    assert f"patch-{number:03d}" in notes.splitlines()[0]


def test_the_package_holds_the_files_once_and_gives_them_the_number_of_the_pc(tmp_path, monkeypatch, capsys):
    import sys
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "installer/upgrade"))
    monkeypatch.delitem(sys.modules, "patch_tool", raising=False)
    import patch_tool as tool
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/a.md").write_text("new")
    made, sha = build_patch(56, tmp_path, ["docs/a.md"], tmp_path / "patches", title="Upgrade", components=[{"type": "bugfix", "description": "x"}], requires={})
    monkeypatch.setattr(tool, "FILES", made)
    ours = tool.check_package()
    for n in (3, 91):  # a PC with few patches, and one with more than this release has
        z = tool.numbered(n, tmp_path)
        with zipfile.ZipFile(z) as f:
            assert z.name.endswith(f"_{n:03d}.zip") and json.loads(f.read("patch.json"))["patch"] == n and f.read("files/docs/a.md") == b"new"
        store = tmp_path / "home/patches"
        store.mkdir(parents=True, exist_ok=True)
        z.rename(store / z.name)
        assert tool._is_ours(tmp_path, {"file_name": z.name}, ours)
    other, _ = build_patch(4, tmp_path, ["docs/a.md"], tmp_path / "home/patches", title="Another upgrade", components=[{"type": "bugfix", "description": "x"}], requires={})
    assert not tool._is_ours(tmp_path, {"file_name": other.name}, ours) and not tool._is_ours(tmp_path, {"file_name": "gone.zip"}, ours)
    made.write_bytes(made.read_bytes() + b"x")
    with pytest.raises(tool.Stop, match="damaged"):
        tool.check_package()
