"""Nobody stays in the rear while the front breaks (docs/TOTAL_WAR.md): depots send recruits and reserve units, in a grave
situation every base arms a part of its own people, and resting troops recover."""
from __future__ import annotations

from ..core.schemas import Entity, LatLon, Strength, WorldState
from ..core.world import haversine_km
from . import total_war as T
from .rules import AIRCRAFT, BASES, COMBAT_TYPES, COVERT, FIRE_RANGE, enemies_of, unit_type

NORM = {"division": 8000, "brigade": 2800, "regiment": 1500, "battalion": 500}   # people a unit is filled up to
DRAFT_PER_WEEK = 0.09      # share of the people in a depot that goes to the front each week, more under pressure
RECRUITS_PER_WEEK = 0.004  # new recruits, share of the army at the start of the war
GUARD_SHARE, GUARD_KM = 0.45, 150


def _km(a, b) -> float:
    return haversine_km(a.position.lat, a.position.lon, b.position.lat, b.position.lon)


def _out(c, result: str, units: list[Entity], text: str, **kw) -> None:
    p = units[0].position
    c.outcomes.append({"type": "special", "kind": "reserve", "result": result, "units": [u.id for u in units], "text": text,
                       "pos": [p.lat, p.lon], "place": c.world.describe(p.lat, p.lon), **kw})


def joined(st: WorldState, f: str, people: int) -> None:
    if f in st.totals:
        st.totals[f]["personnel"] += people


def call_up(c) -> None:
    """At the start of a turn: reserve units leave their depots, bases form guard battalions."""
    st: WorldState = c.st
    if not st.extended:
        return
    for f in sorted(st.baseline):
        if not st.factions[f].playable or not enemies_of(st, f):
            continue
        lv = T.level(st, f)
        foes = [e for e in st.entities.values() if e.faction in enemies_of(st, f) and e.activity != "destroyed" and not e.base
                and unit_type(e, st) in COMBAT_TYPES]
        near = lambda b: min((_km(b, e) for e in foes), default=1e9)
        waiting = sorted(T.reserves(st, f), key=near)
        go = waiting[:(0, 1, 2, 99)[lv]] or [u for u in waiting if near(u) <= 60]
        boss = T.commands(st, f)
        for u in go:
            home = st.entities.get(u.base or "")
            u.base, u.activity, u.parent = None, "holding", u.parent or (boss[0].id if boss else None)
            _out(c, "released", [u], f"{u.name} was called up from {home.name if home else 'the rear'} and leaves for the front.")
        if lv < 2:
            continue
        for b in [e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and unit_type(e, st) in BASES]:
            gid = f"{b.id}-G"
            n = int(b.strength.personnel * GUARD_SHARE)
            if gid in st.entities or n < 200 or (lv < 3 and near(b) > GUARD_KM):
                continue
            b.strength.personnel -= n
            place = b.name.split("Base ")[-1].split("Depot ")[-1]
            st.entities[gid] = Entity(id=gid, faction=f, name=f"{place} Guard Battalion", unit_type="infantry", echelon="battalion",
                                      parent=boss[0].id if boss else None, position=LatLon(lat=b.position.lat, lon=b.position.lon), near_anchor=b.near_anchor,
                                      strength=Strength(personnel=n, vehicles=8, morale=0.6, supply_days=8))
            _out(c, "formed", [st.entities[gid], b], f"{b.name} armed {n} of its own people as the {place} Guard Battalion.", moved={b.id: n})


def upkeep(c) -> None:
    """At the end of a turn: recruits, replacements for worn-out units away from the enemy, and rest."""
    st: WorldState = c.st
    weeks = min(c.days, 14) / 7
    for e in st.entities.values():
        if e.kind == "person" or e.activity == "destroyed" or unit_type(e, st) in COVERT | AIRCRAFT:
            continue
        s = e.strength
        if s.supply_days >= 3 and e.activity in ("holding", "resupplying", "defending") and s.morale < 0.65:
            s.morale = round(min(0.65, s.morale + (0.02 if e.activity == "resupplying" else 0.012) * c.days), 3)
    for f, base in st.baseline.items():
        if not enemies_of(st, f):
            continue
        depots = [e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and unit_type(e, st) == "army_base" and e.strength.vehicles >= 40]
        if not depots:
            continue
        new = int(base["personnel"] * RECRUITS_PER_WEEK * weeks)
        for d in depots:
            d.strength.personnel += new // len(depots)
        joined(st, f, new // len(depots) * len(depots))
        foes = [e for e in st.entities.values() if e.faction in enemies_of(st, f) and e.activity != "destroyed" and not e.base and unit_type(e, st) in COMBAT_TYPES]
        weak = []
        for u in st.entities.values():
            norm = NORM.get(u.echelon)
            if u.faction != f or u.activity == "destroyed" or u.base or not norm or unit_type(u, st) not in COMBAT_TYPES | set(FIRE_RANGE):
                continue
            if u.strength.personnel < 0.75 * norm and min((_km(u, e) for e in foes), default=1e9) > 15:
                weak.append((u.strength.personnel / norm, u.id, u, int(0.75 * norm) - u.strength.personnel))
        for d in depots:
            pool = int(min(d.strength.personnel - 300, d.strength.personnel * DRAFT_PER_WEEK * weeks * (1 + T.level(st, f) * 0.6)))
            for _, _, u, need in sorted(weak, key=lambda x: x[:2])[:2]:
                n = min(pool, need)
                if n < 40:
                    continue
                s = u.strength
                s.morale = round((s.morale * s.personnel + 0.6 * n) / (s.personnel + n), 3)
                s.personnel += n
                s.vehicles += n // 60
                d.strength.personnel -= n
                pool -= n
                weak = [x for x in weak if x[2] is not u]
                _out(c, "replacements", [u, d], f"{d.name} sent {n} replacements to {u.name}.", moved={d.id: n})


REMNANT, BEATEN = 0.11, 0.17       # shares of the troops at the start of the war that still fight on the ground


def army(st: WorldState, f: str) -> int:
    return sum(e.strength.personnel for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and e.kind == "unit" and not e.off_map_region
               and unit_type(e, st) in COMBAT_TYPES | set(FIRE_RANGE))


def no_army(st: WorldState, f: str) -> bool:
    """Bases, aircraft and staffs alone cannot hold a country: a remnant, or a small rest that faces an enemy more than twice as strong, collapses."""
    base = st.baseline.get(f, {}).get("personnel", 0)
    if base <= 0 or T.level(st, f) < 3:
        return False
    own, foe = army(st, f), max((army(st, e) for e in enemies_of(st, f)), default=0)
    return own < REMNANT * base and foe > own or own < BEATEN * base and foe > 2.2 * own
