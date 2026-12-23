"""Execution of the special orders of the total war rules: air and missile strikes, reconnaissance flights, sabotage,
recruiting, warheads, and the upkeep of bases, sorties and covert units (docs/TOTAL_WAR.md).
Abstract game pieces: every effect is a table value and a dice roll."""
from __future__ import annotations

from ..core.schemas import Entity, LatLon, Strength
from ..core.world import destination, haversine_km
from . import reserves
from . import total_war as T
from .disasters import is_nuclear_plant, start_repair
from .adjudicate import Ctx, _bearing, _check_destroyed, _civilian_harm, _losses
from .rules import AIRCRAFT, BASES, COVERT, at_war, enemies_of, unit_type
from .toll import count, toll

# weapon: accuracy, damage in percent (low, high), how easily it is shot down
WEAPON = {"uav_strike": (0.6, (1.5, 4.0), 1.2), "strike_aircraft": (0.65, (3.0, 8.0), 1.0),
          "missile_medium": (0.65, (4.0, 10.0), 0.7), "missile_long": (0.6, (5.0, 12.0), 0.45)}
AIR_DEFENCE_KM, FIGHTER_KM, MAX_INTERCEPT = 45, 300, 0.75
PERSON_HIT = 0.1                                        # chance to hit a person once the strike got through
MAX_AMMO = {"fighter": 4, "strike_aircraft": 4, "spy_plane": 3, "uav_recon": 4, "uav_strike": 4, "missile_medium": 6, "missile_long": 3}
AMMO_PER_DAY = {"fighter": 1.0, "strike_aircraft": 0.7, "spy_plane": 0.5, "uav_recon": 1.0, "uav_strike": 0.8,
                "missile_medium": 0.25, "missile_long": 0.08}
RECON_RADIUS = {"uav_recon": 35, "spy_plane": 60}
MARKER = {"uav_strike": "drone_activity", "strike_aircraft": "air_sortie", "missile_medium": "missile_strike", "missile_long": "missile_strike"}
ARMED_AT = 60                                           # collaborators who reach this number take up arms
AREA = {"nuclear": (15, 30), "biological": (40, 40)}    # km: core and edge of the affected area


def _out(c: Ctx, kind: str, result: str, units: list[str], pos, text: str, **kw) -> dict:
    o = {"type": "special", "kind": kind, "result": result, "units": units, "text": text, **kw}
    if pos:
        o.update(pos=[round(pos[0], 4), round(pos[1], 4)], place=c.world.describe(*pos))
    c.outcomes.append(o)
    return o


def execute(c: Ctx, orders: list[dict]) -> list[dict]:
    """Special orders that the unit can really carry out now. Returns the areas flown over (for observe)."""
    flights: list[dict] = []
    if not c.st.extended:
        return flights
    places: dict[str, list[dict]] = {}
    for o in orders:
        for uid in o["recipients"]:
            u = c.st.entities.get(uid)
            if not u or u.activity == "destroyed" or uid in c.cancelled or not T.is_special(u, c.st):
                continue
            typ = o["type"]
            if typ == "patrol":
                u.activity = "patrolling"
            elif typ == "hide":
                u.activity = "hiding"
            if typ not in ("strike", "recon", "sabotage", "recruit", "send_team", "rebase"):
                continue
            known = {k.id: k for k in c.st.knowledge.get(u.faction, {}).values() if k.faction in enemies_of(c.st, u.faction)}
            if u.faction not in places:
                places[u.faction] = T.enemy_places(c.world, c.st, u.faction)
            can = T.options(c.world, c.st, u.faction, u, known, places[u.faction])
            anchor = (o.get("target") or {}).get("anchor")
            unit, site = o.get("target_unit"), o.get("target_objective")
            ok = {"strike": unit in can["strike"] or site in can["strike_objective"],
                  "sabotage": unit in can["sabotage"] or site in can["sabotage_objective"],
                  "recon": anchor in can["recon"], "recruit": anchor in can["recruit"], "send_team": anchor in can["send_team"],
                  "rebase": o.get("target_base") in can["rebase"]}[typ]
            if not ok:
                c.warnings.append(f"order {o.get('id', '?')}: {u.name} cannot carry out '{typ}' now")
                continue
            if typ == "strike":
                _strike(c, u, unit, site, o.get("warhead"))
            elif typ == "recon":
                _recon(c, u, anchor, flights)
            elif typ == "sabotage":
                _sabotage(c, u, unit, site)
            elif typ == "recruit":
                _recruit(c, u, anchor)
            elif typ == "send_team":
                _send_team(c, u, anchor)
            else:
                _rebase(c, u, c.st.entities[o["target_base"]])
    warned = {x for o in c.outcomes if o["type"] in ("strike", "special") and o["result"] in ("hit", "miss", "intercepted") for x in [*o["units"][1:], o.get("aimed")] if x}
    for f, kn in c.st.knowledge.items():   # a leader or a staff that was attacked changes its quarters and has to be found again
        for k in kn.values():
            t = c.st.entities.get(k.about or "")
            if t and t.id in warned and (t.kind == "person" or T.is_command(t, c.st)):
                c.forget.add((f, k.id))
    return flights


# ------------------------------------------------------------------ air defence

def intercepted(c: Ctx, u: Entity, aim: tuple[float, float], ease: float, what: str) -> bool:
    p = 0.0
    fighters = []
    for e in c.st.entities.values():
        if e.activity == "destroyed" or not at_war(c.st, e.faction, u.faction):
            continue
        d = haversine_km(e.position.lat, e.position.lon, *aim)
        t = unit_type(e, c.st)
        if t == "air_defense" and d <= AIR_DEFENCE_KM:
            p += 0.25
        elif t == "fighter" and e.activity == "patrolling" and (e.ammo or 0) > 0 and d <= FIGHTER_KM:
            p += 0.2
            fighters.append(e)
    for e in fighters[:1]:
        e.ammo -= 1
    p = min(MAX_INTERCEPT, p * ease)
    return p > 0 and c.roll(f"interception of {what}", p) < p


def _start(u: Entity) -> tuple[float, float]:
    return u.position.lat, u.position.lon


# ------------------------------------------------------------------ strikes

def _strike(c: Ctx, u: Entity, target_unit: str | None, site: str | None, warhead: str | None) -> None:
    st, t = c.st, unit_type(u, c.st)
    accuracy, dmg, ease = WEAPON[t]
    u.ammo -= 1
    if t in AIRCRAFT:
        u.activity = "patrolling"
    k = st.knowledge.get(u.faction, {}).get(target_unit) if target_unit and not site else None
    obj = st.objectives.get(site) if site else None
    aim = (k.position.lat, k.position.lon) if k else (obj.position.lat, obj.position.lon)
    label = k.name if k else obj.name
    path = [_start(u), aim]
    if warhead not in T.may_use(st, u.faction) or t not in ("missile_medium", "missile_long") or not T.area_targets(c.world, 
            st, u.faction, warhead, [site or target_unit], st.knowledge.get(u.faction, {})):
        warhead = None
    if warhead:
        st.arsenal[u.faction][warhead] -= 1
    what = {"uav_strike": "a UAV attack", "strike_aircraft": "an air attack"}.get(t, f"a {warhead} missile" if warhead else "a missile")
    was = count(c)
    if intercepted(c, u, aim, ease, f"{u.id} -> {label}"):
        lost = ""
        if t == "strike_aircraft":
            n = min(u.strength.vehicles, c.rng.randint(1, 2))
            u.strength.vehicles -= n
            lost = f" {n} aircraft were lost."
        text = f"{what[0].upper()}{what[1:]} by {u.name} on {label} was stopped by air defence.{lost}"
        m = c.marker(MARKER[t], "Attack intercepted", *aim, path=path, faction=u.faction, significance=0.3, description=text)
        _out(c, "strike", "intercepted", [u.id], aim, text, marker=m.id, toll=toll(c, was), **({"aimed": k.about} if k and k.about else {}))
        if warhead:
            _outrage(c, u.faction, warhead, None, aim, text)
        return
    if warhead:
        _mass_destruction(c, u, warhead, aim, label, path)
        return
    if obj:
        p = accuracy * c.weather["fire"]
        if c.roll(f"{t} {u.id}->{obj.id}", p) >= p:
            text = f"{u.name} attacked {obj.name} without effect."
            c.marker(MARKER[t], f"Attack on {obj.name}", *aim, path=path, faction=u.faction, significance=0.2, description=text)
            _out(c, "strike", "miss", [u.id], aim, text)
        else:
            text = f"{u.name} hit {obj.name}. " + damage_objective(c, obj, u.faction)
            civ = _civilian_harm(c, *aim, scale=0.8)
            if civ:
                text += f" {civ} civilian casualties were reported."
            m = c.marker(MARKER[t], f"Attack on {obj.name}", *aim, path=path, faction=u.faction, significance=0.6, description=text, visible_to_public=True)
            _out(c, "strike", "hit", [u.id], aim, text, objective=obj.id, weapon=t, marker=m.id, toll=toll(c, was))
        _hit_guards(c, aim, u.faction, text)
        return
    tgt = st.entities.get(k.about) if k.about else None
    if tgt and tgt.base:
        tgt = st.entities.get(tgt.base) or tgt
    if not tgt or tgt.activity == "destroyed" or haversine_km(*_start(tgt), *aim) > (
            k.error_km + 3 + 4 * min(c.days, 7) + (80 if tgt.kind == "convoy" else 0)):   # aircraft hunt a column along its road; missiles and aircraft look for a target that moved a little
        text = f"{u.name} attacked the reported position of {label}; no target was there."
        c.forget.add((u.faction, k.id))
        m = c.marker(MARKER[t], "Attack on an empty position", *aim, path=path, faction=u.faction, significance=0.2, description=text)
        _civilian_harm(c, *aim, scale=0.5)
        _out(c, "strike", "empty_position", [u.id], aim, text, marker=m.id, toll=toll(c, was))
        return
    pos = _start(tgt)
    if tgt.kind == "person":
        p = PERSON_HIT * c.weather["fire"]
        hit = c.roll(f"{t} {u.id}->{tgt.id}", p) < p
        text = f"{u.name} attacked the residence of {tgt.name}. " + (_eliminate(c, tgt) if hit else f"{tgt.name} survived.")
        m = c.marker(MARKER[t], f"Attack on {tgt.name}", *pos, path=[path[0], pos], faction=u.faction, significance=0.9 if hit else 0.5,
                 key_moment=hit, visible_to_public=True, description=text)
        _civilian_harm(c, *pos, scale=0.8)
        _out(c, "strike", "hit" if hit else "miss", [u.id, tgt.id], pos, text, person=tgt.id, weapon=t, marker=m.id, toll=toll(c, was))
        return
    p = accuracy * c.weather["fire"] * (1.0 if k.error_km < 6 else 0.75)
    hit = c.roll(f"{t} {u.id}->{tgt.id}", p) < p
    lost = 0
    if hit:
        pct = c.rng.uniform(*dmg) * (2.5 if T.is_command(tgt, st) else 3.0 if tgt.kind == "convoy" else 1.0)   # a headquarters is a small, fixed target
        if unit_type(tgt, st) in BASES:
            text = f"{u.name} hit {tgt.name}. " + damage_base(c, tgt, pct * 4)
        else:
            lost = _losses(tgt, pct, pct * 1.3)
            text = f"{u.name} hit {tgt.name}: about {lost} casualties."
        tgt.strength.morale = max(0.05, tgt.strength.morale - 0.03)
        _check_destroyed(c, tgt)
        civ = _civilian_harm(c, *pos, scale=0.6)
        if civ:
            text += f" {civ} civilian casualties were reported."
    else:
        text = f"{u.name} attacked {tgt.name} without effect."
    m = c.marker(MARKER[t], f"Attack on {tgt.name}", *pos, path=[path[0], pos], faction=u.faction, significance=0.5 if hit else 0.2,
                 casualties={"kia": lost // 4, "wia": lost - lost // 4} if lost else {}, description=text)
    c.outcomes.append({"type": "strike", "kind": t, "result": "hit" if hit else "miss", "p": round(p, 2), "roll": c.dice[-1]["roll"],
                       "unit_losses": {tgt.id: lost} if lost else {}, "pos": list(pos), "place": c.world.describe(*pos), "marker": m.id, "toll": toll(c, was),
                       "units": [u.id, tgt.id], "text": text})
    _hit_guards(c, pos, u.faction, text)


def _eliminate(c: Ctx, person: Entity) -> str:
    person.activity = "destroyed"
    f = person.faction
    for e in c.st.entities.values():
        if e.faction == f and e.kind != "person":
            e.strength.morale = max(0.05, e.strength.morale - 0.1)
    text = f"{person.name}, {person.role or 'a leader'} of {c.st.factions[f].name}, was killed"
    c.key_moments.append(text)
    return text + "."


def damage_objective(c: Ctx, o, by: str) -> str:
    """One level of damage; the states that live from the place remember who did it."""
    st = c.st
    o.status = "destroyed" if o.status == "damaged" else "damaged"
    owner = T.objective_owner(c.world, st, o)
    if owner and at_war(st, owner, by) and o.kind in ("energy", "dam", "refinery", "water", "rail_hub", "silo", "factory", "port"):
        for e in st.entities.values():
            if e.faction == owner and e.kind != "person" and e.activity != "destroyed":
                e.strength.supply_days = round(max(0.0, e.strength.supply_days - 0.4), 2)
    text = f"It is now {o.status}."
    if o.status == "destroyed":
        c.key_moments.append(f"{o.name} was destroyed")
    text += _after_effects(c, o)
    for n in o.feeds:
        if n == by or n not in st.influence:
            continue
        T.shift(st, n, by, -0.15)
        for e in enemies_of(st, by):
            T.shift(st, n, e, 0.05)
        T.incident(st, by, n, "interest_hit", f"{o.name}, which we depend on, was {o.status} by {st.factions[by].name}.")
    return text


def _after_effects(c: Ctx, o) -> str:
    """What a hit installation does to its surroundings (the area and its schedule: disasters.py)."""
    start_repair(o)
    lost = o.status == "destroyed"
    at = (o.position.lat, o.position.lon)
    kw = {"visible_to_public": True, "key_moment": lost, "significance": 0.8 if lost else 0.4}
    if is_nuclear_plant(o):
        c.marker("contamination", f"Radioactive contamination around {o.name}", *at, description=f"{o.name} is {o.status} and releases radioactive material.", **kw)
        return " The surroundings are contaminated."
    if o.kind == "dam":
        c.marker("flood", f"Flood below {o.name}", *at, description=f"{o.name} is {o.status}; the valley is under water.", **kw)
        return " The valley below is flooded."
    if o.kind == "water":
        c.marker("contamination", f"Poisoned water around {o.name}", *at, description=f"{o.name} is {o.status}; the tap water is not safe.", **{**kw, "significance": 0.6 if lost else 0.3})
        return " The drinking water of the area is unsafe."
    if o.kind in ("refinery", "silo", "factory"):
        c.marker("fire", f"Fire at {o.name}", *at, description=f"{o.name} is burning.", **{**kw, "key_moment": False, "significance": 0.8 if lost else 0.5})
        return " It is burning."
    return ""


def damage_base(c: Ctx, b: Entity, pct: float) -> str:
    """vehicles of a base = its condition in percent."""
    st = c.st
    b.strength.vehicles = max(0, b.strength.vehicles - int(round(pct)))
    if b.cargo:   # stores burn with the depot
        b.cargo = round(b.cargo * max(0.0, 1 - pct / 100), 1)
    _losses(b, pct / 5, 0)
    guests = [e for e in st.entities.values() if e.base == b.id and e.activity != "destroyed"]
    planes = 0
    for e in guests:
        if unit_type(e, st) in AIRCRAFT and e.strength.vehicles and c.rng.random() < 0.5:
            e.strength.vehicles -= 1
            planes += 1
        elif unit_type(e, st) not in AIRCRAFT:
            _losses(e, pct / 6, pct / 6)
    text = f"Its condition fell to {b.strength.vehicles}%." + (f" {planes} aircraft were lost on the ground." if planes else "")
    if b.strength.vehicles < 10:
        ruin(c, b)
        text += " The base was abandoned."
    return text


def ruin(c: Ctx, host: Entity) -> None:
    """A base or headquarters is lost: its guests disperse, aircraft need another base."""
    st = c.st
    if host.activity != "destroyed":
        host.activity = "destroyed"
        c.key_moments.append(f"{host.name} ({host.faction}) was put out of action")
    for e in st.entities.values():
        if e.base != host.id or e.activity == "destroyed":
            continue
        if unit_type(e, st) not in AIRCRAFT:
            e.base = None
            continue
        other = next((b for b in st.entities.values() if b.faction == e.faction and unit_type(b, st) == "air_base" and b.activity != "destroyed"), None)
        if other:
            _rebase(c, e, other)
        else:
            e.activity = "destroyed"
            c.key_moments.append(f"{e.name} ({e.faction}) has no base left and is disbanded")


def _rebase(c: Ctx, u: Entity, b: Entity) -> None:
    old = _start(u)
    u.base, u.position, u.near_anchor = b.id, b.position, b.near_anchor
    u.path = [old, _start(b)]
    _out(c, "rebase", "moved", [u.id], _start(b), f"{u.name} moved to {b.name}.")


def _hit_guards(c: Ctx, pos, by: str, what: str) -> None:
    for g in T.guards_at(c.st, *pos, by):
        was = count(c)
        lost = _losses(g, c.rng.uniform(1, 3), 1)
        T.shift(c.st, g.faction, by, -0.3)
        T.incident(c.st, by, g.faction, "guard_hit", f"Our {g.name} was hit: {what}")
        _out(c, "neutral_hit", "hit", [g.id], pos, f"{g.name} of {c.st.factions[g.faction].name}, which protects the place, lost about {lost} people.",
             toll=toll(c, was))


# ------------------------------------------------------------------ weapons of mass destruction

def _outrage(c: Ctx, by: str, kind: str, victim: str | None, pos, text: str) -> None:
    st = c.st
    loss = {"nuclear": 0.5, "biological": 0.35}[kind]
    for n in st.influence:
        T.shift(st, n, by, -loss)
        for e in enemies_of(st, by):
            T.shift(st, n, e, 0.15)
        T.incident(st, by, n, kind, text)
    for e in enemies_of(st, by):
        T.incident(st, by, e, kind, text)


def _mass_destruction(c: Ctx, u: Entity, kind: str, aim, label: str, path) -> None:
    st, (core, edge) = c.st, AREA[kind]
    was = count(c)
    lost = 0
    for e in list(st.entities.values()):
        if e.activity == "destroyed" or e.off_map_region:
            continue
        d = haversine_km(*_start(e), *aim)
        if d > edge:
            continue
        if e.kind == "person":
            if kind == "nuclear" and d <= 10 and c.rng.random() < 0.6:
                _eliminate(c, e)
            continue
        if kind == "nuclear":
            pct = c.rng.uniform(35, 60) if d <= core else c.rng.uniform(5, 15)
            if unit_type(e, st) in BASES:
                damage_base(c, e, 100 if d <= core else 25)
        else:
            pct = c.rng.uniform(3, 8)
        lost += _losses(e, pct, pct if kind == "nuclear" else 0)
        e.strength.morale = max(0.05, e.strength.morale - 0.12)
        _check_destroyed(c, e)
    civ = 0
    for p in c.world.gazetteer:
        if p["type"] in ("city", "town") and haversine_km(p["lat"], p["lon"], *aim) <= (12 if kind == "nuclear" else 25):
            pop = (p.get("pop2025") or 5000) * 0.4
            civ += int(pop * (c.rng.uniform(0.05, 0.15) if kind == "nuclear" else c.rng.uniform(0.002, 0.01)))
    civ = min(civ, 60000 if kind == "nuclear" else 4000)
    if kind == "nuclear":
        for o in st.objectives.values():
            if haversine_km(o.position.lat, o.position.lon, *aim) <= 12:
                o.status = "destroyed"
                start_repair(o)
    place = c.world.describe(*aim)
    text = (f"{st.factions[u.faction].name} used a {kind} weapon against {label} near {place}: about {lost} military and {civ} civilian casualties.")
    mtype = "nuclear_strike" if kind == "nuclear" else "biological_attack"
    m = c.marker(mtype, f"{kind.capitalize()} strike near {place.split(' of ')[-1]}", *aim, path=path, faction=u.faction, significance=1.0,
             radius_km=edge, key_moment=True, visible_to_public=True, casualties={"kia": lost // 2, "wia": lost - lost // 2, "civilian": civ}, description=text)
    if kind == "biological" and c.rng.random() < 0.35:   # nobody controls where it goes
        pos = destination(*aim, c.rng.uniform(0, 360), c.rng.uniform(60, 130))
        if c.world.in_world(c.world.cell_of(*pos)):
            c.marker("biological_attack", "The epidemic spreads", *pos, faction=None, significance=0.8, radius_km=30, visible_to_public=True,
                     description="The disease released by a weapon has spread to another area.")
            text += " The disease spread beyond the target."
    c.key_moments.append(text)
    _out(c, kind, "hit", [u.id], aim, text, losses={"military": lost, "civilian": civ}, marker=m.id, toll=toll(c, was))
    _outrage(c, u.faction, kind, None, aim, text)
    _hit_guards(c, aim, u.faction, text)


# ------------------------------------------------------------------ reconnaissance and covert action

def _recon(c: Ctx, u: Entity, anchor: str, flights: list[dict]) -> None:
    t, p = unit_type(u, c.st), c.world.place(anchor)
    aim = (p["lat"], p["lon"])
    u.ammo -= 1
    if t in AIRCRAFT:
        u.activity = "patrolling"
    mtype = "air_sortie" if t == "spy_plane" else "drone_activity"
    if intercepted(c, u, aim, 0.4 if t == "spy_plane" else 0.6, f"{u.id} over {anchor}"):
        u.strength.vehicles = max(0, u.strength.vehicles - 1)
        text = f"{u.name} lost {'an aircraft' if t == 'spy_plane' else 'a UAV'} on a reconnaissance flight over {anchor}."
        c.marker(mtype, "Reconnaissance flight shot down", *aim, path=[_start(u), aim], faction=u.faction, significance=0.4, description=text)
        _out(c, "recon", "intercepted", [u.id], aim, text)
        return
    flights.append({"faction": u.faction, "by": u.id, "pos": aim, "radius": RECON_RADIUS[t], "method": "aircraft" if t == "spy_plane" else "drone"})
    text = f"{u.name} photographed the area of {anchor}."
    c.marker(mtype, f"Reconnaissance over {anchor}", *aim, path=[_start(u), aim], faction=u.faction, significance=0.2, description=text)
    _out(c, "recon", "secret", [u.id], aim, text)


def _sabotage(c: Ctx, u: Entity, target_unit: str | None, site: str | None) -> None:
    st = c.st
    u.activity = "hiding"
    k = st.knowledge.get(u.faction, {}).get(target_unit) if target_unit and not site else None
    obj = st.objectives.get(site) if site else None
    tgt = st.entities.get(k.about) if k and k.about else None
    if tgt and tgt.base:
        tgt = st.entities.get(tgt.base) or tgt
    label = obj.name if obj else k.name
    if not obj and (not tgt or tgt.activity == "destroyed" or haversine_km(*_start(tgt), *_start(u)) > T.SABOTAGE_KM + 10):
        _out(c, "sabotage", "empty_position", [u.id], _start(u), f"{u.name} did not find {label}.")
        return
    pos = (obj.position.lat, obj.position.lon) if obj else _start(tgt)
    skill = 1.0 if unit_type(u, st) == "saboteur" else 0.6
    p = (0.08 if tgt and tgt.kind == "person" else 0.5) * skill
    done = c.roll(f"sabotage {u.id}->{obj.id if obj else tgt.id}", p) < p
    was = count(c)
    if done and obj:
        text = f"Saboteurs damaged {obj.name}. " + damage_objective(c, obj, u.faction)
    elif done and tgt.kind == "person":
        text = "A covert team struck in the capital. " + _eliminate(c, tgt)
    elif done and unit_type(tgt, st) in BASES:
        text = f"Saboteurs entered {tgt.name}. " + damage_base(c, tgt, c.rng.uniform(8, 22))
    elif done:
        s = tgt.strength
        s.supply_days = round(max(0.0, s.supply_days - 1.5), 2)
        s.vehicles = int(s.vehicles * (1 - c.rng.uniform(0.02, 0.07)))
        if tgt.kind == "convoy" and tgt.cargo:
            tgt.cargo = round(tgt.cargo * 0.6, 1)
        s.morale = max(0.05, s.morale - 0.04)
        text = f"Saboteurs destroyed stores and vehicles of {tgt.name}."
    else:
        text = f"An attempt at sabotage against {label} failed."
    m = c.marker("sabotage", f"Sabotage: {label}", *pos, faction=u.faction if done else None, significance=0.6 if done else 0.3,
             visible_to_public=done, description=text)
    _out(c, "sabotage", "hit" if done else "failed", [u.id] + ([tgt.id] if tgt else []), pos, text,
         marker=m.id, toll=toll(c, was, (tgt.id,) if tgt else ()))
    risk = 0.25 if done else 0.45
    if c.roll(f"{u.id} discovered", risk) < risk:
        _caught(c, u, (30, 70))


def _caught(c: Ctx, u: Entity, share: tuple[float, float]) -> None:
    was = count(c)
    lost = max(1, _losses(u, c.rng.uniform(*share), 0))
    text = f"Security forces found {u.name} near {c.world.describe(*_start(u))}: about {lost} people killed or arrested."
    if u.strength.personnel < 8:
        u.activity = "destroyed"
        text += " The group no longer exists."
    _out(c, "covert", "exposed", [u.id], _start(u), text, toll=toll(c, was))


def _new_id(c: Ctx, prefix: str) -> str:
    n = 1
    while f"{prefix}{c.step_no}-{n}" in c.st.entities:
        n += 1
    return f"{prefix}{c.step_no}-{n}"


def _add_covert(c: Ctx, boss: Entity, kind: str, name: str, place: dict, people: int, task: str) -> Entity:
    e = Entity(id=_new_id(c, f"{boss.faction}-{'SAB' if kind == 'saboteur' else 'COL'}"), faction=boss.faction, kind="detachment", name=name,
               unit_type=kind, parent=boss.id, position=LatLon(lat=place["lat"], lon=place["lon"]), near_anchor=c.world.describe(place["lat"], place["lon"]),
               activity="hiding", task=task, strength=Strength(personnel=people, vehicles=0, morale=0.7, fatigue=0.0, supply_days=7))
    c.st.entities[e.id] = e
    return e


def _recruit(c: Ctx, boss: Entity, anchor: str) -> None:
    st, p = c.st, c.world.place(anchor)
    pos = (p["lat"], p["lon"])
    owner = st.owner.get(c.world.cell_of(*pos))
    here = next((e for e in st.entities.values() if e.faction == boss.faction and unit_type(e, st) == "collaborator" and e.activity != "destroyed"
                 and haversine_km(*_start(e), *pos) <= 10), None)
    chance = min(0.6, 0.25 + 0.07 * T.level(st, owner or ""))   # people of a losing state listen more
    if c.roll(f"recruiting in {anchor}", chance) < chance:
        n = c.rng.randint(12, 35)
        if here:
            here.strength.personnel += n
            e, text = here, f"{here.name} won about {n} more people for {st.factions[boss.faction].name}."
        else:
            e = _add_covert(c, boss, "collaborator", f"{anchor} Collaborators", p, n, f"work secretly for {st.factions[boss.faction].name}")
            text = f"By radio {st.factions[boss.faction].name} won over about {n} civilians in {anchor}; they now work against their own state."
        c.marker("recruitment", f"Civilians recruited in {anchor}", *pos, faction=boss.faction, significance=0.4, description=text)
        _out(c, "recruit", "secret", [e.id], pos, text)
    elif c.rng.random() < 0.35:
        _out(c, "recruit", "exposed", [boss.id], pos, f"Attempts of {st.factions[boss.faction].name} to recruit civilians in {anchor} were uncovered; several people were arrested.")
    else:
        _out(c, "recruit", "secret", [boss.id], pos, f"Nobody in {anchor} answered the call of {st.factions[boss.faction].name}.")


def _send_team(c: Ctx, boss: Entity, anchor: str) -> None:
    p, st = c.world.place(anchor), c.st
    n = min(c.rng.randint(25, 45), boss.strength.personnel)
    boss.strength.personnel -= n
    if c.roll(f"team to {anchor}", 0.7) < 0.7:
        count = 1 + sum(1 for e in st.entities.values() if e.faction == boss.faction and unit_type(e, st) == "saboteur")
        e = _add_covert(c, boss, "saboteur", f"{anchor} Sabotage Team {count}", p, n, "sabotage behind the enemy lines")
        _out(c, "team", "secret", [e.id], (p["lat"], p["lon"]), f"A sabotage team of {n} reached the area of {anchor}.")
    else:
        text = f"A sabotage team of {st.factions[boss.faction].name} was caught on the way to {anchor}."
        _out(c, "team", "exposed", [boss.id], (p["lat"], p["lon"]), text)


# ------------------------------------------------------------------ end of the step

def after_battles(c: Ctx) -> None:
    """Battles next to the troops of a neutral state."""
    if not c.st.extended:
        return
    for o in [o for o in c.outcomes if o["type"] == "battle" and o.get("pos")]:
        by = c.st.entities[o["units"][0]].faction
        if T.guards_at(c.st, *o["pos"], by) and c.rng.random() < 0.5:
            _hit_guards(c, o["pos"], by, o["text"])


def upkeep(c: Ctx) -> None:
    st = c.st
    if not st.extended:
        return
    for e in list(st.entities.values()):
        t = unit_type(e, st)
        if e.activity == "destroyed":
            continue
        if t in BASES:
            e.strength.vehicles = min(100, e.strength.vehicles + int(3 * c.days + c.rng.random()))
        if t in AMMO_PER_DAY and (e.ammo or 0) < MAX_AMMO[t] and e.strength.supply_days >= 1:
            gain = AMMO_PER_DAY[t] * c.days
            e.ammo = min(MAX_AMMO[t], (e.ammo or 0) + int(gain) + (c.rng.random() < gain % 1))
        if e.base:
            e.strength.supply_days = max(e.strength.supply_days, 6)
        if t in COVERT:
            e.strength.supply_days = 7
            _covert_life(c, e, t)
    for e in list(st.entities.values()):   # guests of a headquarters or base that was lost in any other way
        if e.activity == "destroyed" and any(x.base == e.id for x in st.entities.values()):
            ruin(c, e)


def _covert_life(c: Ctx, e: Entity, t: str) -> None:
    st = c.st
    owner = st.owner.get(c.world.cell_of(*_start(e)))
    if owner == e.faction:   # the front has passed over them
        if t == "collaborator":
            e.activity = "destroyed"
            _out(c, "covert", "joined", [e.id], _start(e), f"{e.name} came into the open after the arrival of friendly troops.")
        return
    near = any(x.faction == owner and x.kind != "person" and not x.base and x.activity != "destroyed"
               and haversine_km(*_start(x), *_start(e)) <= 15 for x in st.entities.values())
    p = min(0.6, (0.1 if near else 0.04) * c.days)
    if c.rng.random() < p:
        _caught(c, e, (30, 80))
        return
    if t == "collaborator":
        more = int(e.strength.personnel * 0.05 * min(c.days, 7) + c.rng.random())
        e.strength.personnel += more
        reserves.joined(st, e.faction, more)
        if e.strength.personnel >= ARMED_AT:
            place = (e.near_anchor or "").split(" of ")[-1]
            e.unit_type, e.name, e.activity = "partisans", f"{place} Partisans", "holding"
            e.task = f"fight for {st.factions[e.faction].name} behind the front"
            text = f"Collaborators near {place} took up arms for {st.factions[e.faction].name}."
            c.marker("recruitment", f"Uprising near {place}", *_start(e), faction=e.faction, significance=0.6, visible_to_public=True, description=text)
            _out(c, "covert", "uprising", [e.id], _start(e), text)


def capitulation(c: Ctx, orders: dict[str, dict]) -> None:
    """Nobody gives up early: a side needs a grave reason (T.reasons_to_capitulate). With an AI leader the leader alone decides;
    the dice decide only for sides played by the rules. An army that no longer exists ends the war in any case."""
    st = c.st
    for f in sorted(st.baseline):
        foes = enemies_of(st, f)
        if not foes:
            continue
        if st.pressure[f]["losses"] >= T.COLLAPSE_LOSSES or reserves.no_army(st, f):
            T.end_war(c, f, "has only remnants of its army left and capitulated")
            continue
        why = T.reasons_to_capitulate(c.world, st, f)
        if not why:
            continue
        decision = orders.get(f, {}).get("war_decision")
        demanded = any(orders.get(e, {}).get("war_decision") == "demand_surrender" for e in foes)
        if decision == "capitulate":
            T.end_war(c, f, f"capitulated by decision of its leadership, because {', '.join(why)}")
        elif decision is None:
            chance = min(0.5, (0.02 * len(why) + (0.05 if demanded else 0)) * c.days)
            if c.roll(f"capitulation of {f}", chance) < chance:
                T.end_war(c, f, f"{'gave in to the demands of the enemy' if demanded else 'asked for terms and capitulated'}, because {', '.join(why)}")
