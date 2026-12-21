"""Game rules: unit types, combat power, speeds, terrain factors. Simple, explicit tables that the
God agents later receive as context (design 4.1)."""
from __future__ import annotations

from ..core.schemas import Entity, WorldState

# km per day off-road in good weather, by unit type
SPEED = {
    "armor": 30, "mechanized": 35, "motorized": 45, "infantry": 20, "marines": 22, "airborne": 22,
    "artillery": 25, "rocket_artillery": 35, "air_defense": 30, "recon": 50, "engineers": 25, "hq": 30,
    "supply": 60, "partisans": 25, "civilian": 15, "ship": 400, "air": 1500, "drone": 500, "person": 200,
}
# terrain movement factor (0 = impassable for ground units)
MOVE_FACTOR = {"sea": 0, "lake": 0, "plains": 1.0, "farmland": 1.0, "forest": 0.6, "marsh": 0.4,
               "hills": 0.75, "mountains": 0.4, "urban": 0.7}
# defender bonus by terrain
DEFENSE = {"sea": 1.0, "lake": 1.0, "plains": 1.0, "farmland": 1.0, "forest": 1.4, "marsh": 1.3,
           "hills": 1.3, "mountains": 1.8, "urban": 1.8}
# combat weight by unit type
TYPE_POWER = {
    "armor": 1.6, "mechanized": 1.4, "motorized": 1.1, "infantry": 1.0, "marines": 1.1, "airborne": 1.1,
    "artillery": 0.6, "rocket_artillery": 0.5, "air_defense": 0.4, "recon": 0.5, "engineers": 0.6, "hq": 0.3,
    "supply": 0.1, "partisans": 0.7, "civilian": 0.0, "ship": 0.8, "air": 0.0, "drone": 0.0,
}
# fire range in km for indirect fire
FIRE_RANGE = {"artillery": 28, "rocket_artillery": 70}
COMBAT_TYPES = {"armor", "mechanized", "motorized", "infantry", "marines", "airborne", "partisans", "recon", "engineers"}


def unit_type(e: Entity, state: WorldState) -> str:
    """Same derivation as the frontend (unitIcons.ts unitTypeOf)."""
    if e.kind == "person":
        return "person"
    if e.unit_type:
        return e.unit_type
    by_kind = {"ship": "ship", "air_group": "air", "drone_group": "drone", "convoy": "supply", "civilian_group": "civilian"}
    if e.kind in by_kind:
        return by_kind[e.kind]
    s = (e.symbol or "").upper()
    fn = s[4:10]
    t = "infantry"
    if len(s) > 2 and s[2] == "S":
        t = "ship"
    elif len(s) > 2 and s[2] == "A":
        t = "drone" if fn.startswith("MFQ") else "air"
    elif len(s) > 10 and s[10] == "A":
        t = "hq"
    elif fn.startswith("UCA"):
        t = "armor"
    elif fn.startswith("UCIZ"):
        t = "mechanized"
    elif fn.startswith("UCIA"):
        t = "marines"
    elif fn.startswith(("UCIL", "UCIM")):
        t = "motorized"
    elif fn.startswith("UCFR"):
        t = "rocket_artillery"
    elif fn.startswith("UCF"):
        t = "artillery"
    elif fn.startswith("UCD"):
        t = "air_defense"
    elif fn.startswith("UCR"):
        t = "recon"
    elif fn.startswith("UCE"):
        t = "engineers"
    elif fn.startswith("US"):
        t = "supply"
    f = state.factions.get(e.faction)
    if t == "infantry" and f and f.kind == "nonstate":
        t = "partisans"
    return t


def combat_power(e: Entity, state: WorldState) -> float:
    s = e.strength
    if e.activity == "destroyed":
        return 0.0
    base = (s.personnel / 1000.0) * (1 + s.vehicles / 100.0) * TYPE_POWER.get(unit_type(e, state), 0.5)
    supply = 1.0 if s.supply_days >= 1 else 0.6
    return base * (0.4 + 0.6 * s.morale) * (1 - 0.4 * s.fatigue) * supply


def at_war(state: WorldState, a: str, b: str) -> bool:
    return a != b and ([a, b] in state.wars or [b, a] in state.wars)


def enemies_of(state: WorldState, faction: str) -> set[str]:
    out = set()
    for a, b in state.wars:
        if a == faction:
            out.add(b)
        elif b == faction:
            out.add(a)
    return out
