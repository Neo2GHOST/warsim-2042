"""Rule-based stand-in for the faction agents (M2). It writes orders in the same format the AI agents
will return in M3 (design 2.4), using anchor points for every location."""
from __future__ import annotations

import random

from ..core.schemas import Entity, WorldState
from ..core.world import WorldBase, haversine_km
from . import logistics as L
from .rules import BASES, COMBAT_TYPES, FIRE_RANGE, enemies_of, unit_type
from .information import rule_items
from .total_war import enemy_places, level, march_goals, rule_order

# how often a fit manoeuvre unit attacks when an enemy is close (per day)
AGGRESSION = {"EDR": 0.35, "DNU": 0.22}
ATTACK_RADIUS_KM = 45
ADVANCE_RADIUS_KM = 90


def _loc(world: WorldBase, lat: float, lon: float) -> dict:
    name, km = world.nearest_anchor(lat, lon)
    if km < 3:
        return {"anchor": name}
    p = world.place(name)
    import math
    brg = math.degrees(math.atan2(math.radians(lon - p["lon"]) * math.cos(math.radians(lat)),
                                  math.radians(lat - p["lat"]))) % 360
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return {"anchor": name, "dir": dirs[int((brg + 22.5) // 45) % 8], "km": round(km, 1)}


def _nearest(e: Entity, others: list) -> tuple[object | None, float]:
    best, bd = None, 1e9
    for o in others:
        d = haversine_km(e.position.lat, e.position.lon, o.position.lat, o.position.lon)
        if d < bd:
            best, bd = o, d
    return best, bd


def _front_point(world: WorldBase, state: WorldState, u: Entity, foe, keep_km: float) -> tuple[float, float] | None:
    """Point on the line towards the enemy, keep_km short of it, still inside own territory."""
    d = haversine_km(u.position.lat, u.position.lon, foe.position.lat, foe.position.lon)
    if d <= keep_km + 5:
        return None
    for frac in (1 - keep_km / d, 0.75, 0.5, 0.3):
        lat = u.position.lat + (foe.position.lat - u.position.lat) * frac
        lon = u.position.lon + (foe.position.lon - u.position.lon) * frac
        if state.owner.get(world.cell_of(lat, lon)) == u.faction and state.control.get(world.cell_of(lat, lon)) != "grey":
            if haversine_km(u.position.lat, u.position.lon, lat, lon) > 4:
                return lat, lon
            return None
    return None


def faction_orders(world: WorldBase, state: WorldState, faction: str, rng: random.Random, days: float) -> dict:
    enemies = enemies_of(state, faction)
    own = [e for e in state.entities.values() if e.faction == faction and e.kind != "person"
           and e.activity != "destroyed" and not e.off_map_region]
    # only what this side believes (design 2.5): contacts from its knowledge, not the truth
    foes = [k for k in state.knowledge.get(faction, {}).values() if k.faction in enemies and k.kind != "person"
            and k.confidence >= 0.15]
    orders = []
    n = 0
    known = {k.id: k for k in state.knowledge.get(faction, {}).values() if k.faction in enemies and k.confidence >= 0.15}
    places = enemy_places(world, state, faction) if state.extended and enemies else []
    foes = [k for k in foes if k.unit_type not in BASES or not state.extended]

    def add(unit: Entity, typ: str, objective: str, target: dict | None, **extra):
        nonlocal n
        n += 1
        o = {"id": f"{faction}-o{n:02d}", "issuer": unit.parent or f"{faction}-HQ", "recipients": [unit.id], "type": typ,
             "objective": objective, "target": target, "timing": "dawn", "means": "", "conditions": "",
             "transmission": "radio_encrypted"}
        o.update(extra)
        orders.append(o)

    plan = L.assign(state, faction) if state.extended else {}
    for u in own:
        t = unit_type(u, state)
        x = L.rule_order(state, u, plan) if state.extended and (L.is_convoy(u) or t in COMBAT_TYPES or t in FIRE_RANGE) else None
        x = x or rule_order(world, state, faction, u, known, rng, places)
        if x:
            add(u, x.pop("type"), x.pop("objective"), x.pop("target"), **x)
            continue
        if u.base:
            add(u, "hold", "Wait in reserve", None)
            continue
        if state.extended and t in COMBAT_TYPES and u.strength.supply_days >= 3 and u.strength.morale > 0.3 and (level(state, faction) or rng.random() < 0.4):
            goals = march_goals(world, state, faction, u, {k.id: k for k in foes}, places)
            if goals:
                add(u, "move", "March to the front", {"anchor": goals[0]})
                continue
        if not foes:
            add(u, "hold", "Hold current positions", None)
            continue
        if u.strength.supply_days < 1.5 and not state.extended:
            add(u, "resupply", "Rest and resupply in place", None)
            continue
        if t in FIRE_RANGE:
            in_range = [f for f in foes if haversine_km(u.position.lat, u.position.lon, f.position.lat, f.position.lon) <= FIRE_RANGE[t]]
            if in_range:
                tgt = max(in_range, key=lambda f: (f.confidence, f.est_personnel or 0))
                add(u, "strike", f"Fire on {tgt.name}", _loc(world, tgt.position.lat, tgt.position.lon), target_unit=tgt.id)
            else:
                f, _ = _nearest(u, foes)
                add(u, "move", "Move into firing range of the enemy",
                    _loc(world, (u.position.lat * 2 + f.position.lat) / 3, (u.position.lon * 2 + f.position.lon) / 3))
            continue
        if t not in COMBAT_TYPES:
            add(u, "hold", "Hold current positions", None)
            continue
        f, d = _nearest(u, foes)
        fit = u.strength.morale > 0.5 and u.strength.fatigue < 0.6
        if f and d <= ATTACK_RADIUS_KM and fit and rng.random() < min(0.9, AGGRESSION.get(faction, 0.15) * days * (1 + 0.4 * level(state, faction))):
            add(u, "attack", f"Attack {f.name}", _loc(world, f.position.lat, f.position.lon), target_unit=f.id,
                conditions="abort if losses exceed 15%")
        elif f and d > ATTACK_RADIUS_KM * 0.7 and t in {"armor", "mechanized", "motorized", "infantry", "marines", "recon"}:
            goal = _front_point(world, state, u, f, keep_km=18)
            if goal:
                add(u, "move", "Move up to the line of contact", _loc(world, *goal))
            else:
                add(u, "defend", "Defend current positions", None)
        else:
            add(u, "defend", "Defend current positions", None)
    return {"faction": faction, "period": {"from": state.date, "days": days}, "orders": orders,
            "communications": [], "public_statements": [], "intel_requests": [],
            **({"information": rule_items(world, state, faction, rng, days)} if state.extended else {}),
            "notebook_update": "", "author": "rules"}
