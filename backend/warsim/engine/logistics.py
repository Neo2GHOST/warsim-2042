"""Supply of the armies (docs/TOTAL_WAR.md). Depots hold stock, convoys carry it to the troops, and the command decides: a
convoy goes to a unit, a unit marches back to the supplies, or it fights on without them. Convoys can be ambushed, bombed,
overrun and looted, bad roads slow them down, and hits on silos, refineries and railways make the stock grow more slowly.
Abstract game rules. One "day" of stock or cargo feeds one full brigade for a day."""
from __future__ import annotations

from ..core.schemas import Entity, LatLon, Strength, WorldState
from ..core.world import WorldBase, haversine_km
from .rules import COMBAT_TYPES, COVERT, FIRE_RANGE, at_war, enemies_of, unit_type
from .toll import count, toll

BRIGADE = 2800                      # people that use one day of stock per day
CONVOYS = 4                         # columns a side keeps on the road
CREW, TRUCKS, PER_TRUCK = 250, 120, 0.35
MAX_STOCK, START_STOCK, INCOME_PER_WEEK, RAIL_PER_WEEK = 120.0, 80.0, 24.0, 40.0
WORKING = 40                        # condition of a depot (percent) below which it hands out nothing
DEPOT_KM, CONVOY_KM, SPILL_KM = 25, 15, 25
FULL, LOW, CRITICAL = 10.0, 3.0, 1.5
FIGHT_DAYS = 3                      # an attack burns ammunition for this many days at most, however long the turn is
AMBUSH_KM = 12
FEEDERS = {"silo", "refinery", "rail_hub", "factory", "port"}

POLICIES = {
    "staff_decides": "the general staff chooses for every unit",
    "convoys_forward": "convoys bring supplies to the units, which hold their ground and wait for them; units no convoy is free for may go to a depot",
    "units_to_depots": "units that run out leave the line and march to the nearest supplies; the front gets thinner",
    "push_on": "units attack even without supplies; they fight badly and wear out fast",
}


def _km(a, b) -> float:
    return haversine_km(a.position.lat, a.position.lon, b.position.lat, b.position.lon)


def is_convoy(e: Entity) -> bool:
    return e.kind == "convoy" and e.cargo is not None


def capacity(e: Entity) -> float:
    return round(min(e.strength.vehicles, TRUCKS) * PER_TRUCK, 1)


def size(e: Entity) -> float:
    """Days of stock this unit uses up per day of its own supply."""
    return max(0.15, e.strength.personnel / BRIGADE)


def depots(st: WorldState, f: str) -> list[Entity]:
    """Depots that can hand out supplies now."""
    return [e for e in st.entities.values() if e.faction == f and e.cargo is not None and unit_type(e, st) == "army_base"
            and e.activity != "destroyed" and e.strength.vehicles >= WORKING]


def convoys(st: WorldState, f: str) -> list[Entity]:
    return [e for e in st.entities.values() if e.faction == f and is_convoy(e) and e.activity != "destroyed"]


def customers(st: WorldState, f: str) -> list[Entity]:
    """Units in the field that live from their own stock."""
    return [e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and not e.base and not e.off_map_region
            and (unit_type(e, st) in COMBAT_TYPES | set(FIRE_RANGE) | {"air_defense", "uav_recon", "uav_strike", "missile_medium", "missile_long"})]


def nearest_source(st: WorldState, u: Entity) -> tuple[Entity | None, float]:
    """The nearest depot with stock or loaded convoy."""
    rows = [(_km(u, x), x.id, x) for x in [*depots(st, u.faction), *convoys(st, u.faction)] if (x.cargo or 0) >= 3]
    return (min(rows)[2], min(rows)[0]) if rows else (None, 1e9)


def needy(st: WorldState, f: str, below: float = 6.0) -> list[Entity]:
    """Units a convoy is worth sending to, the worst supplied first."""
    return sorted((u for u in customers(st, f) if u.strength.supply_days < below), key=lambda u: (u.strength.supply_days, u.id))


def assign(st: WorldState, f: str) -> dict[str, str]:
    """A sensible plan: every convoy to another unit in need, near units first among the equally needy."""
    todo, out = needy(st, f), {}
    for c in convoys(st, f):
        if todo:
            u = min(todo, key=lambda u: u.strength.supply_days + _km(c, u) / 100)
            out[c.id] = u.id
            todo = [x for x in todo if x is not u and _km(x, u) > CONVOY_KM]
    return out


# ------------------------------------------------------------------ set up

def _new_convoy(st: WorldState, f: str, d: Entity, n: int, loaded: bool) -> Entity:
    d.strength.personnel -= CREW
    e = Entity(id=f"{f}-SC{n}", faction=f, kind="convoy", name=f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')} Supply Convoy",
               unit_type="supply", parent=d.id, position=LatLon(lat=d.position.lat, lon=d.position.lon), near_anchor=d.near_anchor,
               task="carry supplies from the depots to the troops", cargo=TRUCKS * PER_TRUCK if loaded else 0.0,
               strength=Strength(personnel=CREW, vehicles=TRUCKS, morale=0.65, supply_days=10))
    st.entities[e.id] = e
    return e


def _number(st: WorldState, f: str) -> int:
    return 1 + max((int(i.rsplit("-SC", 1)[1]) for i in st.entities if i.startswith(f"{f}-SC") and i.rsplit("-SC", 1)[1].isdigit()), default=0)


def prepare(st: WorldState) -> None:
    """Stock and convoys for every warring side that has none yet (new campaigns, older ones, states that enter the war)."""
    for f in sorted(st.factions):
        if not st.factions[f].war_role:
            continue
        new = [e for e in st.entities.values() if e.faction == f and unit_type(e, st) == "army_base" and e.cargo is None and e.activity != "destroyed"]
        for d in new:
            d.cargo = START_STOCK
        new = [d for d in new if d.strength.personnel >= 2 * CREW]
        for i in range(CONVOYS if new and not convoys(st, f) else 0):
            d = max(new, key=lambda d: d.strength.personnel)
            if d.strength.personnel >= 2 * CREW:
                _new_convoy(st, f, d, i + 1, True)


# ------------------------------------------------------------------ orders of the command

def run(c, orders: list[dict]) -> None:
    """After the marches: units that fetch supplies, then the convoys."""
    if not c.st.extended:
        return
    jobs = [(o, c.st.entities.get(uid)) for o in orders for uid in o["recipients"] if o["type"] in ("fetch_supply", "supply", "load") and uid not in c.cancelled]
    for o, u in jobs:
        if u and u.activity != "destroyed" and o["type"] == "fetch_supply" and not u.base:
            _fetch(c, u)
    for o, u in jobs:
        if not u or u.activity == "destroyed" or not is_convoy(u) or o["type"] == "fetch_supply":
            continue
        if o["type"] == "load":
            _to_depot(c, u, _budget(c, u))
        else:
            _serve(c, u, c.st.entities.get(o.get("target_unit") or ""))


def _budget(c, u: Entity) -> float:
    from .adjudicate import budget_km
    return budget_km(c, u)


def _drive(c, u: Entity, to: Entity, budget: float) -> tuple[bool, float]:
    """March towards `to`. Returns (arrived, what is left of the budget)."""
    from .adjudicate import _set_pos
    from .movement import advance
    if _km(u, to) < 3:
        return True, budget
    start = (u.position.lat, u.position.lon)
    pos, path, there = advance(c.world, c.st.terrain, start, (to.position.lat, to.position.lon), unit_type(u, c.st), budget)
    if pos == start:
        return _km(u, to) <= CONVOY_KM, budget
    way = [start, *path]
    _set_pos(c, u, pos[0], pos[1], path)
    u.activity = "moving"
    u.destination = LatLon(lat=to.position.lat, lon=to.position.lon)
    if is_convoy(u):
        _ambush(c, u, way)
    gone = sum(haversine_km(*a, *b) for a, b in zip(way, way[1:])) * 1.15
    return u.activity != "destroyed" and (there or _km(u, to) <= 5), max(0.0, budget - gone)


def _out(c, result: str, units: list[Entity], text: str, **kw) -> None:
    p = units[0].position
    c.outcomes.append({"type": "special", "kind": "supply", "result": result, "units": [u.id for u in units], "text": text,
                       "pos": [p.lat, p.lon], "place": c.world.describe(p.lat, p.lon), **kw})


def _fetch(c, u: Entity) -> None:
    src, _ = nearest_source(c.st, u)
    if not src:
        u.activity = "resupplying"
        _out(c, "no_source", [u], f"{u.name} was told to fetch supplies, but no depot or convoy has any left.")
        return
    there, _ = _drive(c, u, src, _budget(c, u))
    if there or _km(u, src) <= (DEPOT_KM if not is_convoy(src) else CONVOY_KM):
        u.activity, u.destination = "resupplying", None
        _out(c, "fetched", [u], f"{u.name} withdrew to {src.name} to take on supplies.")
    else:
        _out(c, "on_the_way", [u], f"{u.name} left its positions and is marching to {src.name} for supplies.")


def _to_depot(c, u: Entity, budget: float) -> float:
    """Returns what is left of the budget after loading, or -1 when the convoy could not load."""
    ds = [d for d in depots(c.st, u.faction) if (d.cargo or 0) >= 3]
    if not ds:
        return -1
    d = min(ds, key=lambda d: (_km(u, d) + 6 * max(0.0, capacity(u) - u.cargo - d.cargo), d.id))   # an almost empty depot is not worth the way
    there, left = _drive(c, u, d, budget)
    if not there:
        return -1
    n = min(TRUCKS - u.strength.vehicles, 25)
    if n > 0 and d.strength.personnel > 400:   # worn-out columns are made up in the depot
        men = max(0, min(CREW - u.strength.personnel, 60))
        u.strength.vehicles += n
        u.strength.personnel += men
        d.strength.personnel -= men
    load = max(0.0, min(d.cargo, capacity(u) - u.cargo))
    d.cargo, u.cargo = round(d.cargo - load, 1), round(u.cargo + load, 1)
    u.activity, u.destination, u.strength.supply_days = "holding", None, 10
    return left


def _serve(c, u: Entity, target: Entity | None) -> None:
    if not target or target.faction != u.faction or target.activity == "destroyed" or target is u:
        c.warnings.append(f"{u.name}: no unit of its own side to supply")
        return
    budget = _budget(c, u)
    if u.cargo < 0.5 * capacity(u) or u.cargo < 3:
        left = _to_depot(c, u, budget)
        if left < 0:
            if u.activity != "destroyed" and u.cargo < 3:
                return
            left = 0 if left < 0 and u.activity == "moving" else budget
        budget = left
    if u.activity == "destroyed":
        return
    _drive(c, u, target, budget)
    if u.activity == "destroyed" or _km(u, target) > CONVOY_KM:
        return
    fed, given = [], 0.0
    for x in [target, *sorted((x for x in customers(c.st, u.faction) if x is not target and _km(x, u) <= SPILL_KM), key=lambda x: x.strength.supply_days)]:
        days = min(FULL - x.strength.supply_days, u.cargo / size(x))
        if days < 0.5:
            continue
        x.strength.supply_days = round(x.strength.supply_days + days, 2)
        u.cargo = round(max(0.0, u.cargo - days * size(x)), 1)
        given += days * size(x)
        fed.append(x)
    u.activity, u.destination = "holding", None
    if fed:
        _out(c, "delivered", [u, *fed], f"{u.name} brought supplies to {', '.join(x.name for x in fed)}.", stock=round(given, 1))


def _ambush(c, u: Entity, way: list[tuple[float, float]]) -> None:
    """Whoever of the enemy sits near the road falls upon the column; own combat troops close by cut the danger in half."""
    st = c.st
    near = lambda e: min(haversine_km(e.position.lat, e.position.lon, *p) for p in way)
    foes = sorted((near(e), e.id, e) for e in st.entities.values() if e.activity != "destroyed" and e.kind != "person" and not e.base
                  and at_war(st, e.faction, u.faction) and unit_type(e, st) in COMBAT_TYPES | COVERT)
    for d, _, e in foes[:2]:
        if d > AMBUSH_KM:
            return
        covert = unit_type(e, st) in COVERT | {"partisans"}
        p = 0.22 if covert else 0.28
        if any(x.faction == u.faction and x.activity != "destroyed" and not x.base and unit_type(x, st) in COMBAT_TYPES and _km(x, e) <= AMBUSH_KM
               for x in st.entities.values()):
            p /= 2
        if c.roll(f"ambush {e.id} on {u.id}", p) >= p:
            continue
        damage(c, u, e, c.rng.uniform(15, 45), f"{e.name} ambushed the {u.name}")
        return


def damage(c, u: Entity, by: Entity, pct: float, what: str) -> None:
    from .adjudicate import _check_destroyed, _losses
    was = count(c)
    before = u.cargo or 0
    lost = _losses(u, pct, pct)
    loot = _loot(c, by, (before - (u.cargo or 0)) * 0.5)
    text = f"{what}: about {lost} casualties and {pct:.0f} % of the trucks lost{', supplies were taken' if loot else ''}."
    m = c.marker("destroyed_target", f"{u.name} ambushed", u.position.lat, u.position.lon, faction=by.faction, significance=0.5,
                 casualties={"kia": lost // 3, "wia": lost - lost // 3}, description=text)
    _check_destroyed(c, u)
    _out(c, "ambushed", [by, u], text, unit_losses={u.id: lost}, marker=m.id, toll=toll(c, was))


def _loot(c, by: Entity, stock: float) -> float:
    days = max(0.0, min(stock / size(by), FULL - by.strength.supply_days))
    by.strength.supply_days = round(by.strength.supply_days + days, 2)
    return days


def overrun(c, atts: list[Entity], d: Entity) -> str:
    """The winner of a battle for a depot or a convoy takes what is left there."""
    if not d.cargo:
        return ""
    if is_convoy(d):
        share = d.cargo * 0.6
        d.cargo = round(d.cargo - share, 1)
    else:
        share, d.cargo = d.cargo * 0.5, 0.0   # the rest burns
    for a in atts:
        _loot(c, a, share / len(atts))
    return " Its supplies fell into the hands of the attacker."


# ------------------------------------------------------------------ the daily need

def flow(world: WorldBase, st: WorldState, e: Entity, ds: dict[str, list[Entity]]) -> float:
    """Days of supply per day that reach a unit without a convoy: only on the ground of its own state, less far from the depots."""
    cell = world.cell_of(e.position.lat, e.position.lon)
    if st.owner.get(cell) != e.faction:
        return 0.0
    if e.faction not in ds:
        ds[e.faction] = depots(st, e.faction)
    km = min((_km(e, d) for d in ds[e.faction]), default=1e9)
    rate = 0.6 if km <= 60 else 0.45 if km <= 150 else 0.35
    return max(rate, 0.5) if world.terrain_at(cell, st.terrain) == "urban" else rate   # a town of its own feeds a garrison


def balance(c, e: Entity, ds: dict[str, list[Entity]]) -> float:
    """Change of the supply days of a unit in this turn, before the convoys."""
    use = 0.5 * c.days + (0.5 * min(c.days, FIGHT_DAYS) if e.activity == "attacking" else 0)
    gain = flow(c.world, c.st, e, ds) * c.days
    if e.activity == "resupplying":
        src = next((x for x in sorted([*depots(c.st, e.faction), *convoys(c.st, e.faction)], key=lambda x: _km(x, e)) if (x.cargo or 0) >= 1
                    and _km(x, e) <= (CONVOY_KM if is_convoy(x) else DEPOT_KM)), None)
        if src and not is_convoy(e):
            want = max(0.0, min(2.0 * c.days, FULL - e.strength.supply_days + use - gain))
            got = min(want, src.cargo / size(e))
            src.cargo = round(src.cargo - got * size(e), 1)
            gain += got
        else:
            gain += (0.5 if gain else 0.2) * c.days   # rations are cut and the country is searched for food
    return gain - use


def upkeep(c) -> None:
    """End of a turn: income of the depots, hunger, and new columns for lost ones."""
    st: WorldState = c.st
    weeks = min(c.days, 14) / 7
    for e in st.entities.values():
        if is_convoy(e) and e.activity != "destroyed":
            e.cargo, e.strength.supply_days = min(e.cargo, capacity(e)), 10
            if e.activity == "moving" and not e.destination:
                e.activity = "holding"
        elif e.strength.supply_days <= 0 and e.kind != "person" and not e.base and e.activity != "destroyed" and unit_type(e, st) in COMBAT_TYPES:
            e.strength.morale = max(0.05, round(e.strength.morale - 0.03 * weeks, 3))
    for f in sorted(st.baseline):
        if not enemies_of(st, f):
            continue
        ds = depots(st, f)
        if not ds:
            continue
        up = works(c.world, st, f)
        income = INCOME_PER_WEEK * up * weeks / len(ds)
        for d in ds:
            d.cargo = min(MAX_STOCK, d.cargo + income)
        low, high = min(ds, key=lambda d: d.cargo), max(ds, key=lambda d: d.cargo)   # the railway evens the stocks out
        n = min(RAIL_PER_WEEK * up * weeks, (high.cargo - low.cargo) / 2)
        low.cargo, high.cargo = low.cargo + n, high.cargo - n
        for d in ds:
            d.cargo = round(d.cargo, 1)
        if len(convoys(st, f)) < CONVOYS and c.rng.random() < 0.5 * weeks:
            d = max(ds, key=lambda d: d.strength.personnel)
            if d.strength.personnel >= 3 * CREW:
                e = _new_convoy(st, f, d, _number(st, f), False)
                _out(c, "formed", [e, d], f"{d.name} put together a new column, the {e.name}.", moved={d.id: CREW})


def works(world: WorldBase, st: WorldState, f: str) -> float:
    """Share of the income of stock that silos, refineries, railways, factories and ports still allow."""
    from .total_war import objective_owner
    mine = [o for o in st.objectives.values() if o.kind in FEEDERS and objective_owner(world, st, o) == f]
    up = sum({"intact": 1.0, "damaged": 0.4}.get(o.status, 0.0) for o in mine)
    return 0.35 + 0.65 * up / len(mine) if mine else 0.35


# ------------------------------------------------------------------ what the command reads

def block(world: WorldBase, st: WorldState, f: str) -> str:
    us = customers(st, f)
    low = [u for u in us if u.strength.supply_days < LOW]
    plan = assign(st, f).values()
    alone = [f"{u.name} ({s.name} is {km:.0f} km away)" for u in low if u.id not in plan for s, km in [nearest_source(st, u)] if s]
    if not us or not (depots(st, f) or convoys(st, f)):
        return ""
    return (f"SUPPLY: {len(low)} of {len(us)} units have less than {LOW:g} days left{': ' + ', '.join(u.name for u in low[:8]) if low else ''}. "
            + (f"No convoy is free for: {', '.join(alone[:5])}. " if alone else "") +
            f"Depots: {'; '.join(f'{d.name} {d.cargo:.0f}' for d in depots(st, f)) or 'none works'}. "
            f"Convoys: {'; '.join(f'{x.name} {x.cargo:.0f} of {capacity(x):.0f} {x.near_anchor}' for x in convoys(st, f)) or 'none left'} "
            "(1 = one brigade for one day). A unit attacking for a week uses about 5 days, one that holds about 3.5; on own ground most of that arrives by "
            "itself, on enemy ground nothing.\nSUPPLY POLICIES:\n" + "\n".join(f"- {k}: {v}" for k, v in POLICIES.items()))


def narrow(st: WorldState, own: dict[str, Entity], opts: dict[str, dict], policy: str) -> list[list]:
    """Orders about supply for the units and convoys, as the policy of the leader allows. Returns rows for the table of the staff."""
    if not own:
        return []
    f = next(iter(own.values())).faction
    plan, rows = assign(st, f), []
    need = needy(st, f)
    for i, u in own.items():
        o = opts.get(i)
        if o is None:
            continue
        if is_convoy(u):
            others = {t for x, t in plan.items() if x != i}   # so that not all columns drive to the same unit
            ids = [x.id for x in sorted((x for x in need if x.id not in others), key=lambda x: (x.id != plan.get(i), x.strength.supply_days))][:8]
            o.update(stay=["hold", "load"], move=[], attack=[], strike=[], supply=ids)
            if ids and policy in ("convoys_forward", "push_on"):
                o["stay"] = []
            rows.append([i, f"cargo {u.cargo:.0f} of {capacity(u):.0f}", "supply: " + ", ".join(f"{x} ({st.entities[x].strength.supply_days:.0f} days left, {_km(u, st.entities[x]):.0f} km)" for x in ids)
                         if ids else "nobody needs supplies now", f"best: {plan[i]}" if i in plan else "ok"])
        elif "resupply" in o["stay"] and u in need:
            src, km = nearest_source(st, u)
            days = u.strength.supply_days
            if src and days < LOW + 2:
                o["stay"] = [*o["stay"], "fetch_supply"]
            if days < CRITICAL and policy != "push_on":   # empty units do not attack unless the leader wants it
                o["attack"] = []
                o["stay"] = [x for x in o["stay"] if x != "hold"]
                if policy == "units_to_depots" and src:
                    o.update(stay=["fetch_supply"], move=[])
                elif policy == "convoys_forward" and i in plan.values():
                    o.update(stay=[x for x in o["stay"] if x != "fetch_supply"], move=[])
                elif policy == "convoys_forward" and src and km <= 150:   # nobody comes to them in time
                    o.update(stay=["defend", "fetch_supply"], move=[])
    return rows


def note(st: WorldState, u: Entity) -> str:
    """Column 'supply' in the table of the staff."""
    d = u.strength.supply_days
    if d >= LOW:
        return "ok"
    src, km = nearest_source(st, u)
    return f"{'OUT OF SUPPLY' if d < CRITICAL else 'low'}, {d:.0f} days; " + (f"nearest supplies {src.name} {km:.0f} km" if src else "no supplies in reach")


def rule_order(st: WorldState, u: Entity, plan: dict[str, str]) -> dict | None:
    """Decision for one unit or convoy when no AI commands it."""
    if is_convoy(u):
        if u.id in plan:
            return {"type": "supply", "objective": f"Bring supplies to {st.entities[plan[u.id]].name}", "target": None, "target_unit": plan[u.id]}
        return {"type": "load" if u.cargo < capacity(u) - 1 else "hold", "objective": "Load at the depot and stand by", "target": None}
    if u.strength.supply_days >= CRITICAL or u.base:
        return None
    src, km = nearest_source(st, u)
    if u.id in plan.values() or not src or km > 120:
        return {"type": "resupply", "objective": "Hold and wait for supplies", "target": None}
    return {"type": "fetch_supply", "objective": f"Withdraw to {src.name} for supplies", "target": None}
