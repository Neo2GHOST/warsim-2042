"""Disasters that last (docs/TOTAL_WAR.md): an epidemic, poisoned water, a flood, a fire or fallout holds an area for weeks,
months or years and fades by a simple schedule of phases. Fighting nearby slows the recovery down. Destroyed installations
are repaired in the same spirit. Abstract game rules: every effect is a table value."""
from __future__ import annotations

import datetime as dt

from ..core.schemas import Hazard, LatLon, Marker, WorldState
from ..core.world import haversine_km
from .rules import COMBAT_TYPES, unit_type
from .toll import count, toll

# days and km for low, medium, high severity; phases: name, share of the schedule at which it ends, intensity
# toll: percent of a unit lost per week at full intensity; civil: civilian casualties per week and 100 000 inhabitants; move: factor
PLAN: dict[str, dict] = {
    "nuclear": {"days": (365, 730, 1460), "km": (20, 30, 40), "toll": 2.5, "civil": 60, "move": 0.6,
                "phases": [("fallout", 0.05, 1.0), ("evacuation zone", 0.35, 0.5), ("restricted zone", 1.0, 0.2)]},
    "radiation": {"days": (120, 365, 1095), "km": (12, 22, 32), "toll": 1.5, "civil": 25, "move": 0.7,
                  "phases": [("fallout", 0.05, 1.0), ("evacuation zone", 0.4, 0.5), ("restricted zone", 1.0, 0.2)]},
    "biological": {"days": (90, 120, 180), "km": (30, 40, 50), "toll": 3.0, "civil": 120, "move": 0.7,
                   "phases": [("spreading", 0.15, 0.7), ("peak", 0.45, 1.0), ("under control", 0.8, 0.45), ("aftercare", 1.0, 0.12)]},
    "epidemic": {"days": (28, 60, 120), "km": (12, 22, 35), "toll": 1.5, "civil": 40, "move": 0.85,
                 "phases": [("spreading", 0.2, 0.6), ("peak", 0.5, 1.0), ("under control", 0.8, 0.45), ("aftercare", 1.0, 0.12)]},
    "poisoning": {"days": (10, 30, 75), "km": (7, 13, 20), "toll": 1.0, "civil": 25, "move": 0.9,
                  "phases": [("leak", 0.15, 1.0), ("clean-up", 0.6, 0.6), ("water ban", 1.0, 0.2)]},
    "flood": {"days": (10, 25, 50), "km": (8, 15, 25), "toll": 0.8, "civil": 15, "move": 0.35,
              "phases": [("rising water", 0.15, 1.0), ("standing water", 0.5, 0.75), ("draining", 0.75, 0.4), ("clean-up", 1.0, 0.1)]},
    "fire": {"days": (2, 7, 14), "km": (4, 7, 12), "toll": 0.6, "civil": 6, "move": 0.7,
             "phases": [("burning", 0.5, 1.0), ("under control", 1.0, 0.4)]},
}
WORD = {"nuclear": "Nuclear fallout", "radiation": "Radioactive contamination", "biological": "Weapon-borne epidemic", "epidemic": "Epidemic",
        "poisoning": "Poisoned water and soil", "flood": "Flood", "fire": "Large fire"}
OF_MARKER = {"nuclear_strike": "nuclear", "biological_attack": "biological", "epidemic": "epidemic", "contamination": "poisoning", "flood": "flood"}
FIGHTING_KM, FIGHTING_SPEED = 25, 0.6

# days until a damaged installation works again; a destroyed one needs three times as long to become only damaged
REPAIR_DAYS = {"energy": 60, "dam": 150, "refinery": 90, "rail_hub": 14, "silo": 30, "port": 45, "water": 30, "resource": 60, "factory": 60}


def is_nuclear_plant(o) -> bool:
    return o.kind == "energy" and "nuclear" in o.name.lower()


def marker_type(m: Marker) -> str | None:
    if m.type == "contamination" and any(w in f"{m.label} {m.description}".lower() for w in ("nuclear", "radioact", "radiation", "fallout")):
        return "radiation"
    if m.type == "fire":
        return "fire" if m.significance >= 0.5 else None
    return OF_MARKER.get(m.type)


def _age(date: str, now: str) -> float:
    return (dt.datetime.fromisoformat(now) - dt.datetime.fromisoformat(date)).total_seconds() / 86400


def _set_phase(h: Hazard) -> None:
    share = h.age / h.days
    h.phase, _, h.intensity = next((p for p in PLAN[h.type]["phases"] if share < p[1]), PLAN[h.type]["phases"][-1])
    h.radius_km = round(h.max_radius_km * (0.55 + 0.45 * h.intensity ** 0.5), 1)


def adopt(st: WorldState, now: str) -> list[Hazard]:
    """Every marker of a disaster (weapons, world events, the game master, the user) opens an area with a schedule."""
    new = []
    for m in st.markers.values():
        t, hid = marker_type(m), f"hz-{m.id}"
        if not t or hid in st.hazards or not m.date:
            continue
        sev = 0 if m.significance < 0.45 else 1 if m.significance < 0.75 else 2
        plan = PLAN[t]
        if _age(m.date, now) >= plan["days"][sev]:
            continue
        near = next((h for h in st.hazards.values() if h.type == t and haversine_km(h.position.lat, h.position.lon, m.position.lat, m.position.lon)
                     <= h.max_radius_km), None)
        if near:   # the same disaster flares up again
            if m.id not in near.id and _age(m.date, now) < 1:
                near.severity, near.days = max(near.severity, sev), max(near.days, plan["days"][sev])
                near.max_radius_km = max(near.max_radius_km, plan["km"][sev])
                near.age = min(near.age, near.days * 0.2)
                _set_phase(near)
            continue
        km = max(plan["km"][sev], min(m.radius_km or 0, 50))
        h = Hazard(id=hid, type=t, label=m.label, position=LatLon(lat=m.position.lat, lon=m.position.lon), severity=sev, start=m.date,
                   days=plan["days"][sev], max_radius_km=km)
        _set_phase(h)
        st.hazards[hid] = h
        new.append(h)
    return new


def slow_down(c) -> None:
    """Before the orders run: marching through a disaster area takes longer."""
    for e in c.st.entities.values():
        if e.kind == "person" or e.activity == "destroyed":
            continue
        for h in c.st.hazards.values():
            if haversine_km(e.position.lat, e.position.lon, h.position.lat, h.position.lon) <= h.radius_km:
                f = 1 - (1 - PLAN[h.type]["move"]) * h.intensity
                c.move_factor[e.id] = min(c.move_factor.get(e.id, 1.0), f)


def _fighting(st: WorldState, pos, km: float = FIGHTING_KM) -> bool:
    near = {e.faction for e in st.entities.values() if e.activity != "destroyed" and not e.base and unit_type(e, st) in COMBAT_TYPES
            and haversine_km(e.position.lat, e.position.lon, pos.lat, pos.lon) <= km}
    return any(a in near and b in near for a, b in st.wars)


def upkeep(c) -> None:
    from .adjudicate import _check_destroyed, _losses
    st: WorldState = c.st
    weeks = min(c.days, 7) / 7
    fresh = {h.id for h in adopt(st, c.date)}
    towns = [p for p in c.world.gazetteer if p["type"] in ("city", "town")]
    for h in list(st.hazards.values()):
        was, plan, civ, before = h.phase, PLAN[h.type], 0, count(c)
        if h.id not in fresh:
            h.age = round(h.age + c.days * (FIGHTING_SPEED if _fighting(st, h.position) else 1.0), 2)
            if h.age >= h.days:
                del st.hazards[h.id]
                _tell(c, h, "over", f"{_name(h)} is over after {_age(h.start, c.date):.0f} days." + _toll(h))
                continue
            _set_phase(h)
            pop = sum((p.get("pop2025") or 3000) * 0.4 for p in towns if haversine_km(p["lat"], p["lon"], h.position.lat, h.position.lon) <= h.radius_km)
            civ = int(min(pop, 2e6) / 1e5 * plan["civil"] * h.intensity * weeks * c.rng.uniform(0.6, 1.4))
            h.civilians += civ
            for e in st.entities.values():
                if e.kind == "person" or e.activity == "destroyed" or haversine_km(e.position.lat, e.position.lon, h.position.lat, h.position.lon) > h.radius_km:
                    continue
                _losses(e, plan["toll"] * h.intensity * weeks, 0)
                e.strength.morale = max(0.05, round(e.strength.morale - 0.03 * h.intensity * weeks, 3))
                _check_destroyed(c, e)
        lost = toll(c, before, civilians=civ, pos=(h.position.lat, h.position.lon))
        if civ:
            _tell(c, h, "ongoing", f"{_name(h)} ({h.phase}): {civ} more civilian casualties.", losses={"civilian": civ}, toll=lost)
        elif lost:
            _tell(c, h, "ongoing", f"{_name(h)} ({h.phase}): about {sum(r['lost'] for r in lost if r['what'] == 'men')} soldiers are out of action.", toll=lost)
        elif h.id in fresh or h.phase != was:
            left = f"about {h.days - h.age:.0f} days until recovery"
            _tell(c, h, "start" if h.id in fresh else "phase", f"{_name(h)}, now {h.phase}, {left}.")
    repair(c)


def _name(h: Hazard) -> str:
    word = WORD[h.type]
    return h.label if word.split()[-1].lower() in h.label.lower() else f"{word}: {h.label}"


def _toll(h: Hazard) -> str:
    return f" It caused about {h.civilians} civilian casualties." if h.civilians else ""


def _tell(c, h: Hazard, result: str, text: str, **kw) -> None:
    c.outcomes.append({"type": "disaster", "kind": h.type, "result": result, "units": [], "severity": h.severity, "text": text,
                       "pos": [h.position.lat, h.position.lon], "place": c.world.describe(h.position.lat, h.position.lon), **kw})


# ------------------------------------------------------------------ installations

def start_repair(o) -> None:
    """After a hit: how long the work takes. A destroyed nuclear plant stays a ruin."""
    if is_nuclear_plant(o) and o.status == "destroyed":
        o.repair_days = None
    elif o.kind in REPAIR_DAYS:
        o.repair_days = REPAIR_DAYS[o.kind] * (3 if o.status == "destroyed" else 1)


def repair(c) -> None:
    st: WorldState = c.st
    for o in st.objectives.values():
        if o.repair_days is None or o.status == "intact":
            continue
        flooded = any(h.type != "epidemic" and h.intensity > 0.4 and haversine_km(h.position.lat, h.position.lon, o.position.lat, o.position.lon) <= h.radius_km
                      for h in st.hazards.values())
        if flooded or _fighting(st, o.position):
            continue
        o.repair_days -= c.days
        if o.repair_days > 0:
            continue
        o.status = "damaged" if o.status == "destroyed" else "intact"
        o.repair_days = REPAIR_DAYS.get(o.kind) if o.status == "damaged" else None
        text = f"{o.name} is running again." if o.status == "intact" else f"{o.name} is running again in part."
        c.outcomes.append({"type": "disaster", "kind": "repair", "result": "repaired", "units": [], "text": text,
                           "pos": [o.position.lat, o.position.lon], "place": c.world.describe(o.position.lat, o.position.lon)})


def block(world, st: WorldState) -> str:
    """What every agent may know: the disaster areas are public."""
    rows = [f"- {WORD[h.type]} {world.describe(h.position.lat, h.position.lon)}: {h.phase}, radius {h.radius_km:.0f} km, about {h.days - h.age:.0f} days until recovery"
            for h in sorted(st.hazards.values(), key=lambda h: (-h.severity, -h.intensity))[:10]]
    return "DISASTER AREAS (troops there lose people and march slowly; keep out where you can):\n" + "\n".join(rows) + "\n" if rows else ""
