"""People and equipment of every state over the whole game, for the labels on the map: what it had, what was lost."""
from __future__ import annotations

from ..core.schemas import WorldState
from ..core.world import WorldBase
from .rules import BASES, unit_type

POPULATION = 0.4   # share of the inhabitants of 2025 who live in 2042


def count(st: WorldState, f: str) -> dict:
    out = {"personnel": 0, "vehicles": 0, "bases": 0}
    for e in st.entities.values():
        if e.faction != f or e.kind == "person" or e.activity == "destroyed":
            continue
        out["personnel"] += e.strength.personnel
        if unit_type(e, st) in BASES:
            out["bases"] += 1
        else:
            out["vehicles"] += e.strength.vehicles
    return out


def start(world: WorldBase, st: WorldState) -> None:
    people: dict[str, float] = {}
    for p in world.gazetteer:
        if p["type"] in ("city", "town"):
            f = st.owner.get(world.cell_of(p["lat"], p["lon"]))
            if f:
                people[f] = people.get(f, 0) + (p.get("pop2025") or 0) * POPULATION
    st.totals = {f: {**count(st, f), "warheads": sum(st.arsenal.get(f, {}).values()), "civilians": int(people.get(f, 0)), "civilians_lost": 0}
                 for f in st.factions}


def upkeep(c, before: WorldState) -> None:
    """New bases and vehicles raise the totals; civilian casualties go to the state that holds the place."""
    st = c.st
    if not st.totals:   # a campaign from an older version
        start(c.world, st)
    for f, t in st.totals.items():
        now = count(st, f)
        for k in ("personnel", "vehicles", "bases"):
            t[k] = max(t[k], now[k])
    lost = [(m.position.lat, m.position.lon, m.casualties.get("civilian", 0)) for i, m in st.markers.items() if i not in before.markers]
    lost += [(*o["pos"], o["losses"]["civilian"]) for o in c.outcomes if o["type"] == "disaster" and o.get("losses")]
    for lat, lon, n in lost:
        f = st.owner.get(c.world.cell_of(lat, lon))
        if n and f in st.totals:
            st.totals[f]["civilians_lost"] += int(n)
