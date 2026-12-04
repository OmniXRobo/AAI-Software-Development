"""Offline maps and GIS (spec 31): imported map data only, nothing fetched from the internet.

Layers:

* ``geojson``: a FeatureCollection (points, lines, polygons) such as countries, cities, areas, depots, warehouses,
  workshops and routes. Validated (geometry types, coordinate ranges, size) and stored under the AAI home.
* ``mbtiles``: an offline raster tile set (SQLite MBTiles, PNG/JPEG tiles) served to the browser by AAI.

Each layer records its source and licence attribution, which the map shows. Feature status (for example a trip
that was approved, started or arrived) changes only through recorded events with who and when; AAI never invents
positions, and a trip's position is shown only as its recorded status at its origin, route or destination.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from ..storage.db import Database, dumps, loads, now_iso

GEOMS = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"}
MAX_GEOJSON = 25 * 1024 * 1024
MAX_MBTILES = 2 * 1024 * 1024 * 1024
TRIP_FLOW = ["planned", "approved", "in_progress", "arrived", "cancelled"]


class MapError(ValueError):
    pass


def _coords_ok(c: Any, depth: int) -> bool:
    if depth == 0:
        return (isinstance(c, list) and len(c) >= 2 and all(isinstance(v, (int, float)) for v in c[:2])
                and -180 <= c[0] <= 180 and -90 <= c[1] <= 90)
    return isinstance(c, list) and len(c) > 0 and all(_coords_ok(x, depth - 1) for x in c)


DEPTH = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}


def validate_geojson(data: Any) -> tuple[list[dict[str, Any]], list[float]]:
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        raise MapError("Expected a GeoJSON FeatureCollection")
    feats = []
    minx = miny = 999.0
    maxx = maxy = -999.0
    for i, f in enumerate(data["features"]):
        g = (f or {}).get("geometry") or {}
        if g.get("type") not in GEOMS or not _coords_ok(g.get("coordinates"), DEPTH.get(g.get("type"), 0)):
            raise MapError(f"Feature {i}: unsupported or invalid geometry (WGS84 longitude/latitude expected)")
        props = f.get("properties") or {}
        if not isinstance(props, dict):
            raise MapError(f"Feature {i}: properties must be an object")
        feats.append({"type": "Feature", "id": f.get("id", i), "geometry": g,
                      "properties": {str(k)[:60]: v for k, v in props.items() if isinstance(v, (str, int, float, bool))
                                     or v is None}})

        def walk(c: Any) -> None:
            nonlocal minx, miny, maxx, maxy
            if c and isinstance(c[0], (int, float)):
                minx, maxx, miny, maxy = min(minx, c[0]), max(maxx, c[0]), min(miny, c[1]), max(maxy, c[1])
            else:
                for x in c:
                    walk(x)
        walk(g["coordinates"])
    if not feats:
        raise MapError("The layer has no features")
    return feats, [minx, miny, maxx, maxy]


class MapStore:
    def __init__(self, db: Database, *, home: Path, audit: Any) -> None:
        self.db, self.audit = db, audit
        self.folder = home / "maps"

    def layers(self, project_ids: list[int] | None) -> list[dict[str, Any]]:
        out = []
        for r in self.db.query("SELECT * FROM map_layers ORDER BY id"):
            if project_ids is not None and r["project_id"] is not None and r["project_id"] not in project_ids:
                continue
            r["meta"] = loads(r["meta"], {})
            r.pop("path", None)
            out.append(r)
        return out

    def layer(self, lid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM map_layers WHERE id=?", (lid,))
        if not r:
            raise MapError("Unknown layer")
        r["meta"] = loads(r["meta"], {})
        return r

    def import_geojson(self, *, name: str, content: bytes, attribution: str, actor: str,
                       project_id: int | None = None, kind: str = "geojson") -> dict[str, Any]:
        if len(content) > MAX_GEOJSON:
            raise MapError("GeoJSON larger than 25 MB: split it or use MBTiles")
        if len(attribution.strip()) < 3:
            raise MapError("State the data source and licence (attribution), e.g. '© OpenStreetMap contributors, ODbL'")
        try:
            data = json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as e:
            raise MapError(f"Not valid JSON: {e}") from None
        feats, bbox = validate_geojson(data)
        return self._save(name, "geojson", json.dumps({"type": "FeatureCollection", "features": feats}).encode(),
                          {"attribution": attribution.strip()[:300], "features": len(feats), "bbox": bbox},
                          actor, project_id)

    def import_mbtiles(self, *, name: str, path: Path, attribution: str, actor: str) -> dict[str, Any]:
        if path.stat().st_size > MAX_MBTILES:
            raise MapError("MBTiles larger than 2 GB")
        if len(attribution.strip()) < 3:
            raise MapError("State the data source and licence (attribution)")
        try:
            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            meta = dict(con.execute("SELECT name, value FROM metadata").fetchall())
            zooms = con.execute("SELECT MIN(zoom_level), MAX(zoom_level), COUNT(*) FROM tiles").fetchone()
            con.close()
        except sqlite3.Error as e:
            raise MapError(f"Not an MBTiles file: {e}") from None
        fmt = meta.get("format", "png")
        if fmt not in ("png", "jpg", "jpeg", "webp"):
            raise MapError("Only raster MBTiles (png, jpg, webp) are supported; vector tiles: import GeoJSON instead")
        info = {"attribution": attribution.strip()[:300], "format": fmt, "min_zoom": zooms[0], "max_zoom": zooms[1],
                "tiles": zooms[2], "bounds": [float(x) for x in meta["bounds"].split(",")] if meta.get("bounds") else None,
                "source_attribution": meta.get("attribution", "")}
        return self._save(name, "mbtiles", path.read_bytes(), info, actor, None)

    def _save(self, name: str, kind: str, data: bytes, meta: dict[str, Any], actor: str,
              project_id: int | None) -> dict[str, Any]:
        name = " ".join(name.split())[:100]
        if len(name) < 2:
            raise MapError("Give the layer a name")
        sha = hashlib.sha256(data).hexdigest()
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{sha[:16]}.{'geojson' if kind == 'geojson' else 'mbtiles'}"
        path.write_bytes(data)
        cur = self.db.execute("INSERT INTO map_layers (project_id, name, kind, path, sha256, size, meta, created_by,"
                              " created_at) VALUES (?,?,?,?,?,?,?,?,?)", (project_id, name, kind, path.name, sha,
                                                                          len(data), dumps(meta), actor, now_iso()))
        self.audit.record(actor=actor, action="map.import", project_id=project_id, target=f"map_layer:{cur.lastrowid}",
                          details={"name": name, "kind": kind, "sha256": sha})
        return self.layer(int(cur.lastrowid))

    def geojson(self, lid: int) -> dict[str, Any]:
        r = self.layer(lid)
        if r["kind"] != "geojson":
            raise MapError("Not a GeoJSON layer")
        return json.loads((self.folder / r["path"]).read_text(encoding="utf-8"))

    def tile(self, lid: int, z: int, x: int, y: int) -> tuple[bytes, str] | None:
        r = self.layer(lid)
        if r["kind"] != "mbtiles":
            raise MapError("Not a tile layer")
        con = sqlite3.connect(f"file:{self.folder / r['path']}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                              (z, x, (1 << z) - 1 - y)).fetchone()  # MBTiles rows are TMS (flipped)
        finally:
            con.close()
        if not row:
            return None
        fmt = r["meta"].get("format", "png")
        return bytes(row[0]), {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(fmt, "image/png")

    def delete(self, lid: int, actor: str) -> None:
        r = self.layer(lid)
        self.db.execute("DELETE FROM map_layers WHERE id=?", (lid,))
        if not self.db.one("SELECT id FROM map_layers WHERE path=?", (r["path"],)):
            (self.folder / r["path"]).unlink(missing_ok=True)
        self.audit.record(actor=actor, action="map.delete", target=f"map_layer:{lid}")

    # ------------------------------------------------------------------ trips (status by recorded events)
    def set_feature_status(self, lid: int, feature_id: Any, status: str, actor: str, note: str = "") -> dict[str, Any]:
        r = self.layer(lid)
        data = self.geojson(lid)
        feat = next((f for f in data["features"] if str(f.get("id")) == str(feature_id)), None)
        if feat is None:
            raise MapError("Unknown feature")
        if status not in TRIP_FLOW:
            raise MapError(f"Status must be one of {TRIP_FLOW}")
        cur = feat["properties"].get("status", "planned")
        if cur in TRIP_FLOW and status != "cancelled" and TRIP_FLOW.index(status) != TRIP_FLOW.index(cur) + 1:
            raise MapError(f"A {cur} trip can next become {TRIP_FLOW[TRIP_FLOW.index(cur) + 1] if cur not in ('arrived', 'cancelled') else 'nothing'}")
        ts = now_iso()
        feat["properties"]["status"] = status
        feat["properties"]["status_at"] = ts
        feat["properties"]["status_by"] = actor
        hist = loads(feat["properties"].get("history"), []) if isinstance(feat["properties"].get("history"), str) else []
        hist.append({"status": status, "at": ts, "by": actor, "note": note[:200]})
        feat["properties"]["history"] = json.dumps(hist)
        (self.folder / r["path"]).write_text(json.dumps(data), encoding="utf-8")
        self.audit.record(actor=actor, action="map.feature_status", project_id=r["project_id"],
                          target=f"map_layer:{lid}/{feature_id}", details={"from": cur, "to": status})
        return feat

    def summary(self, ids: list[int]) -> dict[str, Any]:
        rows = []
        for layer in self.layers(ids):
            if layer["kind"] != "geojson":
                continue
            counts: dict[str, int] = {}
            for f in self.geojson(layer["id"])["features"]:
                st = str(f["properties"].get("status") or f["properties"].get("type") or f["geometry"]["type"])
                counts[st] = counts.get(st, 0) + 1
            for k, v in sorted(counts.items()):
                rows.append([layer["name"], k, v])
        return {"sections": [{"title": "map_layers", "columns": ["layer", "status", "count"], "rows": rows,
                              "chart": None, "note": "Counts of map features by recorded status or type."}]}
