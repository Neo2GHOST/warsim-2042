"""Weather and random events drawn by code (design 4.1): the dice decide, the narrative comes later."""
from __future__ import annotations

import random
from functools import lru_cache

import yaml

from .. import SCENARIO_DIR
from ..core.schemas import WorldState
from ..core.world import WorldBase
from .rules import enemies_of


@lru_cache(maxsize=8)
def load_table(scenario_id: str) -> dict:
    p = SCENARIO_DIR / "event_tables" / f"{scenario_id}.yaml"
    if not p.exists():
        p = SCENARIO_DIR / "event_tables" / "F.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def season(date: str) -> str:
    m = int(date[5:7])
    return {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
            6: "summer", 7: "summer", 8: "summer"}.get(m, "autumn")


def draw_weather(table: dict, date: str, rng: random.Random) -> dict:
    probs = table["weather"][season(date)]
    r, acc, kind = rng.random(), 0.0, "clear"
    for k, p in probs.items():
        acc += p
        if r < acc:
            kind = k
            break
    eff = table["weather"]["effects"][kind]
    return {"type": kind, "season": season(date), "move": eff["move"], "fire": eff["fire"], "roll": round(r, 3)}


def draw_events(table: dict, world: WorldBase, state: WorldState, days: float, rng: random.Random) -> list[dict]:
    """Return concrete events with a place and a target, effects still to be applied."""
    units = [e for e in state.entities.values() if e.kind != "person" and e.activity != "destroyed"
             and state.factions.get(e.faction) and state.factions[e.faction].playable and not e.off_map_region]
    warring = sorted({f for pair in state.wars for f in pair})
    out = []
    for ev in table.get("events", []):
        p = min(0.95, ev["p"] * days)
        roll = rng.random()
        if roll >= p:
            continue
        where = ev["where"]
        rec = {"id": ev["id"], "label": ev["label"], "marker": ev["marker"], "effect": ev.get("effect", {}),
               "roll": round(roll, 3), "p": round(p, 3)}
        if where in ("unit", "front", "rear") and units:
            if where == "front":
                cand = [u for u in units if enemies_of(state, u.faction)]
            elif where == "rear":
                cand = [u for u in units if u.activity in ("holding", "resupplying", "defending")]
            else:
                cand = units
            if not cand:
                continue
            u = rng.choice(cand)
            lat, lon = u.position.lat + rng.uniform(-0.08, 0.08), u.position.lon + rng.uniform(-0.12, 0.12)
            rec.update(unit=u.id, faction=u.faction, lat=lat, lon=lon)
            rec["text"] = ev["text"].format(unit=f"{u.name} ({state.factions[u.faction].name})", place=world.describe(lat, lon),
                                           faction=state.factions[u.faction].name)
        elif where == "objective_dam":
            dams = [o for o in state.objectives.values() if o.kind == "dam" and o.status == "intact"]
            if not dams:
                continue
            o = rng.choice(dams)
            rec.update(objective=o.id, lat=o.position.lat, lon=o.position.lon, text=ev["text"].format(place=o.name))
        elif where == "city":
            cities = [p for p in world.gazetteer if p["type"] == "city" and world.cell_of(p["lat"], p["lon"]) in state.owner]
            if not cities:
                continue
            c = rng.choice(cities)
            rec.update(lat=c["lat"], lon=c["lon"], text=ev["text"].format(place=c["name"]))
        elif where == "faction" and warring:
            f = rng.choice(warring)
            cap = state.factions[f].capital
            pl = world.place(cap) if cap else None
            rec.update(faction=f, lat=pl["lat"] if pl else 50.0, lon=pl["lon"] if pl else 35.0,
                       text=ev["text"].format(faction=state.factions[f].name))
        else:
            continue
        out.append(rec)
    return out
