"""Load a start map + catastrophe scenario into the initial WorldState (step 0)."""
from __future__ import annotations

from pathlib import Path

import h3
import yaml
from shapely.geometry import LineString, Point, Polygon
from shapely.prepared import prep

from . import SCENARIO_DIR
from .core.schemas import WATER_TERRAIN, Entity, Faction, LatLon, Objective, Strength, WorldState
from .core.world import WorldBase, haversine_km

KM_PER_DEG = 111.32


def list_scenarios(directory: Path = SCENARIO_DIR) -> dict:
    out = {"catastrophes": [], "start_maps": []}
    for p in sorted(directory.glob("catastrophe_*.yaml")):
        d = yaml.safe_load(p.read_text(encoding="utf-8"))
        out["catastrophes"].append({"id": d["id"], "name": d["name"], "file": p.name, "start_date": d.get("start_date")})
    for p in sorted(directory.glob("start_*.yaml")):
        d = yaml.safe_load(p.read_text(encoding="utf-8"))
        if d.get("rules") == "total_war":   # the plain map is only the base of the others
            out["start_maps"].append({"id": d["id"], "name": d["name"], "file": p.name})
    return out


def load_yaml(name: str, directory: Path = SCENARIO_DIR) -> dict:
    p = directory / name
    if p.parent != directory or not p.exists():
        raise FileNotFoundError(name)
    d = yaml.safe_load(p.read_text(encoding="utf-8"))
    return _extend(load_yaml(d["extends"], directory), d) if d.get("extends") else d


def _extend(base: dict, d: dict) -> dict:
    """A start map built on another one: lists of records are merged by id, everything else is replaced."""
    out = {**base, **{k: v for k, v in d.items() if k != "extends"}}
    for key in ("factions", "entities", "objectives"):
        rows = {r["id"]: dict(r) for r in base.get(key, [])}
        for r in d.get(key, []):
            rows[r["id"]] = {**rows.get(r["id"], {}), **r}
        out[key] = list(rows.values())
    return out


def fill_unclaimed(world: WorldBase, st: WorldState, expanding_kinds: set[str]) -> int:
    """Give every unowned land cell to the nearest state (multi-source breadth-first search over the hex grid,
    crossing water when needed). Zones such as an exclusion zone or a protectorate do not grow."""
    from collections import deque
    sources = [c for c, o in st.owner.items() if st.factions.get(o) and st.factions[o].kind in expanding_kinds]
    seen = {c: st.owner[c] for c in sources}
    q = deque(sources)
    filled = 0
    while q:
        c = q.popleft()
        o = seen[c]
        for nb in h3.grid_disk(c, 1):
            if nb in seen or not world.in_world(nb):
                continue
            if nb in st.owner:            # owned by a non-expanding zone: a barrier
                continue
            seen[nb] = o
            q.append(nb)
            if world.base_terrain(nb) not in WATER_TERRAIN:
                st.owner[nb] = o
                filled += 1
    return filled


def with_borders(start: dict, catastrophe: dict | None) -> dict:
    """The start map with the borders of the chosen world (scenarios/borders_*.yaml)."""
    name = (catastrophe or {}).get("borders")
    return _extend(start, load_yaml(name)) if name and start.get("rules") == "total_war" else start


def build_initial_state(world: WorldBase, start: dict, catastrophe: dict | None = None, seed: int | None = None) -> WorldState:
    """seed: deploys units and bases by chance (warsim.deploy). None keeps the places written in the start map; they suit
    its own borders only, so a world with other borders is always deployed."""
    moved = with_borders(start, catastrophe)
    if moved is not start:
        start, seed = moved, 1 if seed is None else seed
    date = (catastrophe or {}).get("start_date") or start.get("date") or "2042-06-14"
    st = WorldState(date=date)
    for f in start["factions"]:
        st.factions[f["id"]] = Faction.model_validate(f)
    st.wars = [list(p) for p in start.get("wars", [])]

    # territories: centroid of each land cell, highest priority wins
    terr = sorted(start.get("territories", []), key=lambda t: t.get("priority", 0))
    polys = [(t["owner"], prep(Polygon(t["ring"]))) for t in terr]
    for c in world.cells:
        if world.base_terrain(c) in WATER_TERRAIN:
            continue
        lat, lon = h3.cell_to_latlng(c)
        pt = Point(lon, lat)
        owner = None
        for o, poly in polys:
            if poly.contains(pt):
                owner = o
        if owner:
            st.owner[c] = owner
    if start.get("fill_unclaimed", True):
        fill_unclaimed(world, st, expanding_kinds=set(start.get("fill_kinds", ["state", "external"])))

    # grey zone along the front line and around named areas
    gz = start.get("grey_zone") or {}
    line = start.get("front_line")
    if line:
        ls = LineString([(lon, lat) for lat, lon in line])
        width_deg = gz.get("width_km", 6) / KM_PER_DEG
        zone = prep(ls.buffer(width_deg * 1.6))  # widen in longitude terms at ~50°N
        for c in st.owner:
            lat, lon = h3.cell_to_latlng(c)
            if zone.contains(Point(lon, lat)) and ls.distance(Point(lon, lat)) * KM_PER_DEG * 0.75 <= gz.get("width_km", 6) + 4.5:
                st.control[c] = "grey"
    for a in gz.get("areas", []):
        lat0, lon0 = world.resolve(a)
        r = a.get("radius_km", 10)
        for c in st.owner:
            lat, lon = h3.cell_to_latlng(c)
            if haversine_km(lat, lon, lat0, lon0) <= r:
                st.control[c] = "grey"

    for e in start.get("entities", []):
        e = dict(e)
        lat, lon = world.resolve(e.pop("at"))
        strength = Strength.model_validate(e.pop("strength", {}))
        ent = Entity.model_validate({**e, "position": {"lat": round(lat, 4), "lon": round(lon, 4)}, "strength": strength})
        ent.near_anchor = world.describe(lat, lon)
        st.entities[ent.id] = ent

    for o in start.get("objectives", []):
        o = dict(o)
        lat, lon = world.resolve(o.pop("at"))
        st.objectives[o["id"]] = Objective.model_validate({**o, "position": LatLon(lat=round(lat, 4), lon=round(lon, 4))})

    if seed is not None and start.get("rules") == "total_war":
        from .deploy import deploy
        deploy(world, st, start["front_line"], seed)

    if start.get("rules") == "total_war":
        from .engine.total_war import set_up
        set_up(st, start)
        from .engine.census import start as count_people
        count_people(world, st)

    # what each side knows at the start (pre-war reconnaissance)
    import random
    from .engine.observe import observe
    observe(world, st, st.date, 1.0, "clear", random.Random(2042 if seed is None else seed), initial=True)
    return st
