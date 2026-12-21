"""Build the WARSIM 2042 world base from public geodata.

Steps
  1. --fetch downloads the raw data into world/raw/ (Natural Earth, GeoNames, ETOPO1 subset).
  2. Builds H3 hex cells (resolution 5) over the game extent with terrain, elevation and flags.
  3. Writes clipped and simplified display layers (land, lakes, rivers, urban areas).
  4. Writes the gazetteer of anchor points (towns, rivers, lakes) with unique English names.

Outputs (world/): world.json, gazetteer.json, layers/*.geojson, PROVENANCE.md

Usage:
  .venv/Scripts/python tools/build_world.py --fetch
  .venv/Scripts/python tools/build_world.py
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import math
import re
import sys
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

import h3
import numpy as np
from shapely.geometry import Point, box, mapping, shape
from shapely.ops import unary_union
from shapely.prepared import prep

ROOT = Path(__file__).resolve().parents[1]
WORLD = ROOT / "world"
RAW = WORLD / "raw"

# Game extent (lon_min, lat_min, lon_max, lat_max) and hex resolution.
EXTENT = (20.0, 42.0, 50.0, 58.0)
RES = 5

NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson"
SOURCES = {
    "ne_10m_land.geojson": (f"{NE}/ne_10m_land.geojson", "Natural Earth 10m land, public domain"),
    "ne_10m_lakes.geojson": (f"{NE}/ne_10m_lakes.geojson", "Natural Earth 10m lakes, public domain"),
    "ne_10m_rivers_lake_centerlines.geojson": (f"{NE}/ne_10m_rivers_lake_centerlines.geojson", "Natural Earth 10m rivers, public domain"),
    "ne_10m_rivers_europe.geojson": (f"{NE}/ne_10m_rivers_europe.geojson", "Natural Earth 10m rivers (Europe supplement), public domain"),
    "ne_10m_urban_areas.geojson": (f"{NE}/ne_10m_urban_areas.geojson", "Natural Earth 10m urban areas, public domain"),
    "ne_10m_populated_places_simple.geojson": (f"{NE}/ne_10m_populated_places_simple.geojson", "Natural Earth 10m populated places, public domain"),
    "cities5000.zip": ("https://download.geonames.org/export/dump/cities5000.zip", "GeoNames cities5000, CC BY 4.0 (geonames.org)"),
    "etopo.csv": (
        "https://coastwatch.pfeg.noaa.gov/erddap/griddap/etopo180.csv?altitude%5B(41.5):2:(58.5)%5D%5B(19.5):2:(50.5)%5D",
        "NOAA ETOPO1 (etopo180 via ERDDAP), 2 arc-minute subset, public domain",
    ),
}

# Terrain codes (shared with backend/warsim/core/schemas.py and the frontend).
TERRAIN = ["sea", "lake", "plains", "farmland", "forest", "marsh", "hills", "mountains", "urban"]
T = {name: i for i, name in enumerate(TERRAIN)}

# English spellings used in the game (GeoNames ascii name -> game name).
SPELLING = {
    "Kiev": "Kyiv", "Kyyiv": "Kyiv", "Kharkov": "Kharkiv", "Odessa": "Odesa", "Dnepropetrovsk": "Dnipro",
    "Zaporozhye": "Zaporizhzhia", "Zaporizhia": "Zaporizhzhia", "Nikolayev": "Mykolaiv", "Lvov": "Lviv",
    "Chernigov": "Chernihiv", "Krivoy Rog": "Kryvyi Rih", "Kryvyy Rih": "Kryvyi Rih", "Lugansk": "Luhansk",
    "Rovno": "Rivne", "Vinnitsa": "Vinnytsia", "Zhitomir": "Zhytomyr", "Kherson": "Kherson",
    "Simferopol'": "Simferopol", "Sevastopol'": "Sevastopol", "Zaporizhzhya": "Zaporizhzhia",
    "Chuhuyiv": "Chuhuiv", "Kupyansk": "Kupiansk", "Kupyansk-Vuzlovyi": "Kupiansk-Vuzlovyi", "Izyum": "Izium", "Balakliya": "Balakliia", "Makiyivka": "Makiivka",
    "Novoukrayinka": "Novoukrainka", "Kozyatyn": "Koziatyn", "Mazyr": "Mozyr",
    "Slovyansk": "Sloviansk", "Berdyansk": "Berdiansk", "Lysychansk": "Lysychansk",
    # rivers
    "Dnepr": "Dnieper", "Dnepre": "Dnieper", "Dnieper": "Dnieper", "Donets": "Siverskyi Donets",
    "Severskiy Donets": "Siverskyi Donets", "Dnestr": "Dniester", "Desna": "Desna",
}
# GeoNames feature codes that are not stand-alone settlements (city districts, historical, abandoned).
SKIP_FCODES = {"PPLX", "PPLH", "PPLQ", "PPLW", "PPLCH"}


def fetch(force: bool) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for name, (url, _) in SOURCES.items():
        dest = RAW / name
        if dest.exists() and not force:
            print(f"  have {name}")
            continue
        print(f"  get  {name}")
        req = urllib.request.Request(url, headers={"User-Agent": "warsim-world-builder"})
        with urllib.request.urlopen(req, timeout=300) as r:
            dest.write_bytes(r.read())


def load_geojson(name: str):
    return json.loads((RAW / name).read_text(encoding="utf-8"))["features"]


def clip_features(features, clip_box, simplify: float, keep_props=()):
    out = []
    for f in features:
        g = f.get("geometry")
        if not g:
            continue
        geom = shape(g)
        if not geom.intersects(clip_box):
            continue
        geom = geom.intersection(clip_box)
        if geom.is_empty:
            continue
        if simplify:
            geom = geom.simplify(simplify, preserve_topology=True)
        props = {k: f["properties"].get(k) for k in keep_props}
        if props.get("name"):
            props["name"] = SPELLING.get(props["name"], props["name"])
        out.append({"type": "Feature", "properties": props, "geometry": mapping(geom)})
    return out


def round_coords(obj, nd=4):
    if isinstance(obj, float):
        return round(obj, nd)
    if isinstance(obj, (list, tuple)):
        return [round_coords(x, nd) for x in obj]
    if isinstance(obj, dict):
        return {k: round_coords(v, nd) for k, v in obj.items()}
    return obj


def load_etopo():
    lats, lons, alts = [], [], []
    with open(RAW / "etopo.csv", newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        next(rd)
        next(rd)
        for lat, lon, alt in rd:
            lats.append(float(lat))
            lons.append(float(lon))
            alts.append(float(alt))
    ulat = np.unique(np.array(lats))
    ulon = np.unique(np.array(lons))
    grid = np.full((len(ulat), len(ulon)), np.nan)
    ilat = np.searchsorted(ulat, lats)
    ilon = np.searchsorted(ulon, lons)
    grid[ilat, ilon] = alts
    return ulat, ulon, grid


def sample_elev(ulat, ulon, grid, lat, lon):
    i = np.clip(np.searchsorted(ulat, lat), 1, len(ulat) - 1)
    j = np.clip(np.searchsorted(ulon, lon), 1, len(ulon) - 1)
    la0, la1 = ulat[i - 1], ulat[i]
    lo0, lo1 = ulon[j - 1], ulon[j]
    ty = (lat - la0) / (la1 - la0)
    tx = (lon - lo0) / (lo1 - lo0)
    v00, v01, v10, v11 = grid[i - 1, j - 1], grid[i - 1, j], grid[i, j - 1], grid[i, j]
    return (1 - ty) * ((1 - tx) * v00 + tx * v01) + ty * ((1 - tx) * v10 + tx * v11)


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def build() -> None:
    lon0, lat0, lon1, lat1 = EXTENT
    margin = 1.0
    clip_box = box(lon0 - margin, lat0 - margin, lon1 + margin, lat1 + margin)

    print("cells")
    poly = h3.LatLngPoly([(lat0, lon0), (lat0, lon1), (lat1, lon1), (lat1, lon0)])
    cells = sorted(h3.h3shape_to_cells(poly, RES))
    print(f"  {len(cells)} cells at res {RES}")

    print("land / lakes / urban")
    land = unary_union([shape(f["geometry"]) for f in load_geojson("ne_10m_land.geojson")
                        if shape(f["geometry"]).intersects(clip_box)]).intersection(clip_box)
    lakes_feats = [f for f in load_geojson("ne_10m_lakes.geojson") if f.get("geometry")]
    lakes = unary_union([shape(f["geometry"]) for f in lakes_feats if shape(f["geometry"]).intersects(clip_box)])
    urban_feats = [f for f in load_geojson("ne_10m_urban_areas.geojson") if f.get("geometry")]
    urban = unary_union([shape(f["geometry"]) for f in urban_feats if shape(f["geometry"]).intersects(clip_box)])
    land_p, lakes_p, urban_p = prep(land), prep(lakes), prep(urban)

    print("elevation")
    ulat, ulon, grid = load_etopo()

    terrain, elev, rough, flags = [], [], [], []
    water_set = set()
    for c in cells:
        lat, lon = h3.cell_to_latlng(c)
        pts = [(lat, lon)] + list(h3.cell_to_boundary(c))
        # midpoints between centroid and vertices: 13 samples per cell
        pts += [((lat + a) / 2, (lon + b) / 2) for a, b in h3.cell_to_boundary(c)]
        vals = np.array([sample_elev(ulat, ulon, grid, a, b) for a, b in pts])
        e_mean = float(np.nanmean(vals))
        e_std = float(np.nanstd(vals))
        land_frac = sum(land_p.contains(Point(b, a)) for a, b in pts) / len(pts)
        p = Point(lon, lat)
        if land_frac < 0.5:
            t = T["sea"]
        elif lakes_p.contains(p):
            t = T["lake"]
        elif urban_p.contains(p):
            t = T["urban"]
        elif e_mean > 1200 or (e_mean > 700 and e_std > 180):
            t = T["mountains"]
        elif e_mean > 350 or e_std > 60:
            t = T["hills"]
        else:
            t = T["plains"]
        if t in (T["sea"], T["lake"]):
            water_set.add(c)
        terrain.append(t)
        elev.append(int(round(max(e_mean, -9999))))
        rough.append(int(round(e_std)))
        flags.append(0)
    # coastal flag (bit 0): land cell touching water
    idx = {c: i for i, c in enumerate(cells)}
    for c, i in idx.items():
        if c in water_set:
            continue
        if any(n in water_set for n in h3.grid_disk(c, 1) if n != c):
            flags[i] |= 1
    print("  terrain:", {TERRAIN[k]: v for k, v in sorted(Counter(terrain).items())})

    print("layers")
    layers = WORLD / "layers"
    layers.mkdir(parents=True, exist_ok=True)
    disp_box = box(lon0 - 3, lat0 - 3, lon1 + 3, lat1 + 3)
    land_disp = land.intersection(disp_box).simplify(0.01, preserve_topology=True)
    write_fc(layers / "land.geojson", [{"type": "Feature", "properties": {}, "geometry": mapping(land_disp)}])
    write_fc(layers / "lakes.geojson", clip_features(lakes_feats, disp_box, 0.01, ("name",)))
    rivers = clip_features(load_geojson("ne_10m_rivers_lake_centerlines.geojson"), disp_box, 0.005, ("name", "scalerank"))
    if (RAW / "ne_10m_rivers_europe.geojson").exists():
        rivers += clip_features(load_geojson("ne_10m_rivers_europe.geojson"), disp_box, 0.005, ("name", "scalerank"))
    write_fc(layers / "rivers.geojson", rivers)
    write_fc(layers / "urban.geojson", clip_features(urban_feats, disp_box, 0.005, ()))

    print("gazetteer")
    gaz = build_gazetteer(clip_box, rivers, lakes_feats)
    print(f"  {len(gaz)} anchor points")

    world = {
        "version": 1,
        "built": dt.date.today().isoformat(),
        "extent": EXTENT,
        "h3_res": RES,
        "terrain_names": TERRAIN,
        "flag_bits": {"coastal": 1},
        "cells": cells,
        "terrain": terrain,
        "elev_m": elev,
        "rough_m": rough,
        "flags": flags,
    }
    (WORLD / "world.json").write_text(json.dumps(world, separators=(",", ":")), encoding="utf-8")
    (WORLD / "gazetteer.json").write_text(json.dumps(gaz, ensure_ascii=False, indent=0), encoding="utf-8")
    write_provenance()
    print("done")


def write_fc(path: Path, feats) -> None:
    fc = {"type": "FeatureCollection", "features": round_coords(feats)}
    path.write_text(json.dumps(fc, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def build_gazetteer(clip_box, rivers, lakes_feats):
    places = []
    with zipfile.ZipFile(RAW / "cities5000.zip") as z:
        with z.open("cities5000.txt") as fh:
            for line in io.TextIOWrapper(fh, encoding="utf-8"):
                p = line.rstrip("\n").split("\t")
                if len(p) < 15 or p[6] != "P" or p[7] in SKIP_FCODES:
                    continue
                lat, lon = float(p[4]), float(p[5])
                if not clip_box.contains(Point(lon, lat)):
                    continue
                name = SPELLING.get(p[2], p[2]) or p[1]
                places.append({"name": name, "lat": lat, "lon": lon, "pop": int(p[14] or 0), "gn": p[0], "cc": p[8]})
    places.sort(key=lambda x: -x["pop"])
    big = [p for p in places if p["pop"] >= 100_000]

    def nearest_big(p):
        best, bd = None, 1e9
        for b in big:
            if b is p:
                continue
            d = (b["lat"] - p["lat"]) ** 2 + ((b["lon"] - p["lon"]) * math.cos(math.radians(p["lat"]))) ** 2
            if d < bd:
                best, bd = b, d
        return best

    used = set()
    out = []
    for p in places:  # sorted by population: the largest place keeps the plain name
        name = p["name"]
        if name in used:
            nb = nearest_big(p)
            name = f"{name} ({nb['name']} area)" if nb and nb["name"] != name else name
        base, n = name, 2
        while name in used:
            name = f"{base} #{n}"
            n += 1
        used.add(name)
        imp = 1.0 if p["pop"] >= 1_000_000 else 0.8 if p["pop"] >= 250_000 else 0.6 if p["pop"] >= 100_000 else 0.4 if p["pop"] >= 25_000 else 0.2
        out.append({
            "id": "pl-" + slug(name), "name": name, "type": "town" if p["pop"] < 100_000 else "city",
            "lat": round(p["lat"], 4), "lon": round(p["lon"], 4), "pop2025": p["pop"], "importance": imp,
            "source": f"geonames:{p['gn']}",
        })
    for kind, feats in (("river", rivers), ("lake", [f for f in lakes_feats if f.get("geometry")])):
        seen = set()
        for f in feats:
            name = (f["properties"].get("name") or "").strip()
            if not name or name in seen or name in used:
                continue
            geom = shape(f["geometry"])
            if not geom.intersects(clip_box):
                continue
            geom = geom.intersection(clip_box)
            if geom.is_empty:
                continue
            c = geom.representative_point()
            seen.add(name)
            used.add(name)
            out.append({"id": f"{kind[:2]}-" + slug(name), "name": name, "type": kind,
                        "lat": round(c.y, 4), "lon": round(c.x, 4), "importance": 0.6, "source": "naturalearth"})
    return out


def write_provenance() -> None:
    lines = ["# World data provenance", "", f"Built {dt.date.today().isoformat()} by tools/build_world.py.", "",
             "| File | Source | Licence | SHA-256 |", "|---|---|---|---|"]
    for name, (url, lic) in SOURCES.items():
        f = RAW / name
        h = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else "missing"
        lines.append(f"| {name} | {url} | {lic} | `{h[:16]}…` |")
    lines += ["", "GeoNames data is licensed CC BY 4.0: attribution \"GeoNames (geonames.org)\" is shown in the GUI.",
              "Real state borders are not used; all borders come from scenario files.", ""]
    (WORLD / "PROVENANCE.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fetch", action="store_true", help="download raw data that is missing")
    ap.add_argument("--force", action="store_true", help="with --fetch: download again")
    ap.add_argument("--fetch-only", action="store_true")
    a = ap.parse_args()
    if a.fetch or a.fetch_only:
        fetch(a.force)
    if not a.fetch_only:
        build()


if __name__ == "__main__":
    sys.exit(main())
