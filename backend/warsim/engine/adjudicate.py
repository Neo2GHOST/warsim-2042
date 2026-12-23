"""Rule-based stand-in for the God agents (Adjudicator + Resolver, design 4.2). Works on a mutable copy of
the world; step.py turns the differences into validated map operations."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable

import h3

from ..core.schemas import Entity, LatLon, Marker, WorldState  # noqa: F401
from ..core.world import WorldBase, destination, haversine_km
from . import logistics as L
from .disasters import OF_MARKER, start_repair
from .movement import advance
from .rules import BASES, COVERT, DEEP_RANGE, DEFENSE, FIRE_RANGE, SMALL_FLOOR, SPEED, at_war, combat_power, unit_type
from .toll import count, toll

CONTACT_KM = 8.0       # attack reaches its target when within this distance
SKIRMISH_KM = 5.0      # hostile units this close fight even without orders


@dataclass
class Ctx:
    world: WorldBase
    st: WorldState                      # mutable working copy
    rng: random.Random
    days: float
    step_no: int
    date: str
    weather: dict
    outcomes: list[dict] = field(default_factory=list)
    key_moments: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dice: list[dict] = field(default_factory=list)
    mk_n: int = 0
    move_factor: dict[str, float] = field(default_factory=dict)
    cancelled: set[str] = field(default_factory=set)
    tracks: dict[str, list[tuple[float, float]]] = field(default_factory=dict)   # whole way of a unit in this step (attack + retreat...)
    forget: set[tuple[str, str]] = field(default_factory=set)   # (side, contact): nobody was there, or the target moved away
    judge: Callable[[list[dict]], dict[str, dict]] | None = None   # God decides battles (ai.agents.judge_battles)

    def roll(self, what: str, p: float | None = None) -> float:
        r = self.rng.random()
        self.dice.append({"what": what, "roll": round(r, 3), **({"p": round(p, 3)} if p is not None else {})})
        return r

    def marker(self, type_: str, label: str, lat: float, lon: float, **kw) -> Marker:
        self.mk_n += 1
        m = Marker(id=f"s{self.step_no}-m{self.mk_n}", type=type_, label=label, position=LatLon(lat=round(lat, 4), lon=round(lon, 4)),
                   step=self.step_no, date=self.date, **kw)
        self.st.markers[m.id] = m
        return m


def _dist(a: Entity, b: Entity) -> float:
    return haversine_km(a.position.lat, a.position.lon, b.position.lat, b.position.lon)


def _bearing(lat1, lon1, lat2, lon2) -> float:
    return math.degrees(math.atan2(math.radians(lon2 - lon1) * math.cos(math.radians(lat1)), math.radians(lat2 - lat1))) % 360


def _set_pos(c: Ctx, e: Entity, lat: float, lon: float, path: list[tuple[float, float]]) -> None:
    e.position = LatLon(lat=round(lat, 4), lon=round(lon, 4))
    e.path = path[-12:]
    c.tracks.setdefault(e.id, []).extend([*(tuple(p) for p in path), (e.position.lat, e.position.lon)])
    e.near_anchor = c.world.describe(lat, lon)


def _losses(e: Entity, pct: float, veh_pct: float) -> int:
    lost = int(round(e.strength.personnel * pct / 100))
    e.strength.personnel = max(0, e.strength.personnel - lost)
    e.strength.vehicles = max(0, e.strength.vehicles - int(round(e.strength.vehicles * veh_pct / 100)))
    if e.cargo and e.kind == "convoy":
        e.cargo = round(e.cargo * max(0.0, 1 - veh_pct / 100), 1)
    return lost


def _check_destroyed(c: Ctx, e: Entity) -> None:
    floor = {"brigade": 400, "division": 1000, "corps": 1500, "army": 3000}.get(e.echelon, 150)
    if c.st.extended:
        floor = SMALL_FLOOR.get(unit_type(e, c.st), 15 if e.kind == "detachment" else floor)
    if e.activity != "destroyed" and e.kind != "person" and e.strength.personnel < floor:
        e.activity = "destroyed"
        c.key_moments.append(f"{e.name} ({e.faction}) is no longer combat-effective")


def budget_km(c: Ctx, e: Entity) -> float:
    t = unit_type(e, c.st)
    return SPEED.get(t, 25) * c.days * c.weather["move"] * c.move_factor.get(e.id, 1.0) * (1 - 0.3 * e.strength.fatigue)


# ------------------------------------------------------------------ orders -> movement

def execute_movement(c: Ctx, orders: list[dict]) -> list[dict]:
    """Move units according to move/attack orders; returns attack intents that reached contact."""
    attacks = []
    for o in orders:
        for uid in o["recipients"]:
            u = c.st.entities.get(uid)
            if not u or u.activity == "destroyed" or uid in c.cancelled:
                continue
            typ = o["type"]
            if typ in ("hold", "defend"):
                u.activity = "defending" if typ == "defend" else "holding"
                continue
            if typ == "resupply":
                u.activity = "resupplying"
                continue
            if typ == "strike":
                u.activity = "holding"
                continue
            if typ not in ("move", "attack") or not (o.get("target") or o.get("target_unit")):
                continue
            target_unit, aim, contact = resolve_target(c, u, o.get("target_unit"))
            if o.get("target"):
                try:
                    goal = c.world.resolve(o["target"])
                except ValueError as ex:
                    c.warnings.append(f"order {o.get('id', '?')}: {ex}")
                    continue
            elif aim:
                goal = aim
            else:
                c.warnings.append(f"order {o.get('id', '?')}: target {o.get('target_unit')} is not a known contact")
                continue
            if typ == "attack" and aim:
                goal = aim   # where the attacker believes the enemy is
                d = haversine_km(u.position.lat, u.position.lon, *goal)
                if d > CONTACT_KM * 0.6:  # stop at contact distance in front of the target
                    brg = _bearing(goal[0], goal[1], u.position.lat, u.position.lon)
                    goal = destination(goal[0], goal[1], brg, CONTACT_KM * 0.5)
            t = unit_type(u, c.st)
            if u.base or SPEED.get(t) == 0:
                continue
            reach = budget_km(c, u)
            pos, path, _ = advance(c.world, c.st.terrain, (u.position.lat, u.position.lon), goal, t, reach)
            if pos != (u.position.lat, u.position.lon):
                _set_pos(c, u, pos[0], pos[1], path)
            # in a turn of several days the attacker follows an enemy who has moved a little
            if (c.st.extended and c.days >= 2 and typ == "attack" and target_unit and target_unit.activity != "destroyed" and not target_unit.base
                    and CONTACT_KM < _dist(u, target_unit) <= 10 + 4 * min(c.days, 7) and haversine_km(*pos, *goal) < 2):
                pos, path, _ = advance(c.world, c.st.terrain, pos, (target_unit.position.lat, target_unit.position.lon), t, reach * 0.5)
                if _dist(u, target_unit) > haversine_km(*pos, target_unit.position.lat, target_unit.position.lon):
                    _set_pos(c, u, pos[0], pos[1], path)
            u.activity = "attacking" if typ == "attack" else "moving"
            u.destination = LatLon(lat=round(goal[0], 4), lon=round(goal[1], 4))
            if typ == "attack" and target_unit and _dist(u, target_unit) <= CONTACT_KM:
                attacks.append({"order": o["id"], "attacker": u.id, "target": target_unit.id})
            elif typ == "attack" and aim:
                reached = haversine_km(u.position.lat, u.position.lon, *aim) <= CONTACT_KM
                label = contact.name if contact else (target_unit.name if target_unit else "the enemy")
                if reached and contact:
                    c.forget.add((u.faction, contact.id))
                text = (f"{u.name} reached the reported position of {label} but found no enemy there."
                        if reached else f"{u.name} advanced but did not reach {label}.")
                c.outcomes.append({"order": o["id"], "type": "attack", "result": "empty_position" if reached else "no_contact",
                                   "units": [u.id], "text": text})
    return attacks


def resolve_target(c: Ctx, u: Entity, target_id: str | None) -> tuple[Entity | None, tuple[float, float] | None, object]:
    """Target of an order: a contact from the side's knowledge (normal case) or an entity id (God / legacy).
    Returns (real entity or None for a false contact, aim point the side believes in, the contact)."""
    if not target_id:
        return None, None, None
    k = c.st.knowledge.get(u.faction, {}).get(target_id)
    if k:
        real = c.st.entities.get(k.about) if k.about else None
        return real, (k.position.lat, k.position.lon), k
    e = c.st.entities.get(target_id)
    return (e, (e.position.lat, e.position.lon), None) if e else (None, None, None)


# ------------------------------------------------------------------ indirect fire

def execute_fires(c: Ctx, orders: list[dict]) -> None:
    for o in orders:
        if o["type"] != "strike":
            continue
        for uid in o["recipients"]:
            u = c.st.entities.get(uid)
            if not u or u.activity == "destroyed" or uid in c.cancelled:
                continue
            tgt, aim, contact = resolve_target(c, u, o.get("target_unit"))
            if not aim or unit_type(u, c.st) in DEEP_RANGE:   # deep strikes: special.py
                continue
            t = unit_type(u, c.st)
            rng_km = FIRE_RANGE.get(t, 0)
            d = haversine_km(u.position.lat, u.position.lon, *aim)
            label = contact.name if contact else (tgt.name if tgt else "the target")
            if d > rng_km:
                c.outcomes.append({"order": o["id"], "type": "strike", "result": "out_of_range", "units": [u.id],
                                   "text": f"{label} was out of range of {u.name} ({d:.0f} km)."})
                continue
            err = contact.error_km if contact else 0.0
            if not tgt or haversine_km(tgt.position.lat, tgt.position.lon, *aim) > err + 3:
                # fire at a reported position where nothing is (stale or false contact)
                if contact:
                    c.forget.add((u.faction, contact.id))
                mtype = "missile_strike" if t == "rocket_artillery" else "artillery_fire"
                text = f"{u.name} fired on the reported position of {label}; no target was there."
                c.marker(mtype, f"Strike on an empty position", aim[0], aim[1], path=[(u.position.lat, u.position.lon), aim],
                         faction=u.faction, significance=0.15, description=text)
                was, mk = count(c), f"s{c.step_no}-m{c.mk_n}"
                _civilian_harm(c, aim[0], aim[1], scale=0.4)
                c.outcomes.append({"order": o["id"], "type": "strike", "result": "empty_position", "units": [u.id],
                                   "pos": list(aim), "place": c.world.describe(*aim), "marker": mk, "toll": toll(c, was), "text": text})
                continue
            p = 0.55 * c.weather["fire"] * (1.1 if t == "rocket_artillery" else 1.0) * (1.0 if err < 4 else 0.7)
            hit = c.roll(f"fire {u.id}->{tgt.id}", p) < p
            mtype = "missile_strike" if t == "rocket_artillery" else "artillery_fire"
            path = [(u.position.lat, u.position.lon), (tgt.position.lat, tgt.position.lon)]
            kia = wia = 0
            was = count(c)
            if hit:
                pct = c.rng.uniform(0.6, 2.2) * min(c.days, 3) ** 0.7 * (3 if tgt.kind == "convoy" else 1)   # a column of trucks burns easily
                lost = _losses(tgt, pct, pct * 1.3)
                kia, wia = int(lost * 0.25), lost - int(lost * 0.25)
                tgt.strength.morale = max(0.05, tgt.strength.morale - 0.02)
                _check_destroyed(c, tgt)
                if c.rng.random() < 0.3:
                    c.marker("fire", "Fires after shelling", tgt.position.lat + c.rng.uniform(-0.03, 0.03),
                             tgt.position.lon + c.rng.uniform(-0.04, 0.04), faction=u.faction, significance=0.3,
                             description=f"Vehicles and stores of {tgt.name} burning after a strike.")
                civ = _civilian_harm(c, tgt.position.lat, tgt.position.lon, scale=0.4)
                text = f"{u.name} struck {tgt.name}: about {lost} casualties."
                if civ:
                    text += f" {civ} civilian casualties reported nearby."
            else:
                text = f"{u.name} fired on {tgt.name} without effect."
            c.marker(mtype, f"{'Rocket strike' if mtype == 'missile_strike' else 'Artillery fire'} on {tgt.name}",
                     tgt.position.lat, tgt.position.lon, path=path, faction=u.faction, significance=0.4 if hit else 0.2,
                     casualties={k: v for k, v in (("kia", kia), ("wia", wia)) if v}, description=text)
            c.outcomes.append({"order": o["id"], "type": "strike", "result": "hit" if hit else "miss", "p": round(p, 2),
                               "roll": c.dice[-1]["roll"], "unit_losses": {tgt.id: kia + wia} if hit else {},
                               "pos": [tgt.position.lat, tgt.position.lon], "place": c.world.describe(tgt.position.lat, tgt.position.lon),
                               "marker": f"s{c.step_no}-m{c.mk_n}", "toll": toll(c, was),
                               "units": [u.id, tgt.id], "text": text})


def _civilian_harm(c: Ctx, lat: float, lon: float, scale: float = 1.0) -> int:
    cell = c.world.cell_of(lat, lon)
    if c.world.terrain_at(cell, c.st.terrain) != "urban":
        return 0
    if c.rng.random() > 0.45 * scale:
        return 0
    n = int(c.rng.randint(2, 30) * scale) + 1
    c.marker("civilian_casualties", "Civilian casualties", lat + c.rng.uniform(-0.02, 0.02), lon + c.rng.uniform(-0.03, 0.03),
             significance=0.6, casualties={"civilian": n}, visible_to_public=True,
             description=f"{n} civilians killed or injured in {c.world.describe(lat, lon)}.")
    return n


# ------------------------------------------------------------------ ground combat

def execute_attacks(c: Ctx, attacks: list[dict]) -> None:
    by_target: dict[str, list[str]] = {}
    for a in attacks:
        by_target.setdefault(a["target"], []).append(a["attacker"])
    verdicts = _verdicts(c, by_target) if c.judge and by_target else {}
    for tid, att_ids in by_target.items():
        d = c.st.entities.get(tid)
        atts = [c.st.entities[i] for i in att_ids if c.st.entities[i].activity != "destroyed"]
        if not d or d.activity == "destroyed" or not atts:
            continue
        _battle(c, atts, d, verdicts.get(tid))


# God decides who wins and how much it costs, inside these limits (design 4.2)
GOD_MIN_P = 0.08                    # no side wins below this chance, whatever God says
GOD_LOSS = {"winner": (0.3, 6.0), "loser": (1.0, 14.0)}   # percent of personnel per day of fighting
GOD_RETREAT_KM = (2.0, 15.0)


def day_factor(days: float) -> float:
    return min(days, 4) ** 0.6


def _verdicts(c: Ctx, by_target: dict[str, list[str]]) -> dict[str, dict]:
    """Odds and dice for every battle first, then all battles go to God at the same time."""
    facts = []
    for tid, att_ids in by_target.items():
        d = c.st.entities.get(tid)
        atts = [c.st.entities[i] for i in att_ids if c.st.entities[i].activity != "destroyed"]
        if not d or d.activity == "destroyed" or not atts:
            continue
        o = _odds(c, atts, d)
        roll = c.roll(f"battle {'+'.join(a.id for a in atts)} vs {d.id}", o["p"])
        facts.append({"id": tid, "attackers": atts, "defender": d, "roll": roll, **o})
    decided = c.judge(facts) if facts else {}
    return {f["id"]: {**(decided.get(f["id"]) or {}), "p": f["p"], "roll": f["roll"]} for f in facts}


def _odds(c: Ctx, atts: list[Entity], d: Entity) -> dict:
    att_cp = sum(combat_power(a, c.st) for a in atts)
    cell = c.world.cell_of(d.position.lat, d.position.lon)
    terr = c.world.terrain_at(cell, c.st.terrain) or "plains"
    mult = DEFENSE.get(terr, 1.0) * (1.2 if d.activity in ("defending", "holding") else 1.0)
    mult *= 1.1 if c.st.control.get(cell) else 1.0
    helpers = [f for f in c.st.entities.values()
               if f.faction == d.faction and f.id != d.id and f.kind != "person" and not f.base and _dist(f, d) <= 12]
    support = sum(0.4 * combat_power(f, c.st) for f in helpers)
    def_cp = (combat_power(d, c.st) + support) * mult
    R = att_cp / max(def_cp, 0.05)
    return {"R": R, "p": R * R / (R * R + 1.3), "terrain": terr, "support": [f for f in helpers if combat_power(f, c.st) > 0]}


def _battle(c: Ctx, atts: list[Entity], d: Entity, v: dict | None = None) -> None:
    """v: odds and dice drawn earlier plus God's decision, if there is one; without it the dice decide."""
    odds = _odds(c, atts, d)
    R, p = odds["R"], (v or odds)["p"]
    roll = v["roll"] if v else c.roll(f"battle {'+'.join(a.id for a in atts)} vs {d.id}", p)
    win = roll < p
    dayk = day_factor(c.days)
    god = v if v and v.get("winner") else None
    if god:
        want = god["winner"] == "attacker"
        overruled = (p if want else 1 - p) < GOD_MIN_P
        win = not want if overruled else want
    att_pct = c.rng.uniform(1.5, 4.0) * dayk * (0.8 if win else 1.3) / max(R, 0.5) ** 0.3
    def_pct = c.rng.uniform(1.5, 4.0) * dayk * (1.4 if win else 0.7) * min(R, 2.0) ** 0.3
    if god and not overruled:
        lim = {side: [x * dayk for x in GOD_LOSS[side]] for side in GOD_LOSS}
        aw, dw = ("winner", "loser") if win else ("loser", "winner")
        att_pct = max(lim[aw][0], min(lim[aw][1], float(god["attacker_loss_pct"])))
        def_pct = max(lim[dw][0], min(lim[dw][1], float(god["defender_loss_pct"])))
        if win:   # the winner never loses the larger share
            att_pct = min(att_pct, def_pct)
        else:
            def_pct = min(def_pct, att_pct)
    was = count(c)
    unit_losses = {a.id: _losses(a, min(att_pct, 25), min(att_pct * 1.2, 30)) for a in atts}
    att_lost = sum(unit_losses.values())
    def_lost = _losses(d, min(def_pct, 25), min(def_pct * 1.2, 30))
    old = (d.position.lat, d.position.lon)
    lead = atts[0]
    names = " and ".join(a.name for a in atts)
    place = c.world.describe(*old)
    if win:
        brg = _bearing(lead.position.lat, lead.position.lon, *old)
        back = c.rng.uniform(6, 12)
        if god and not overruled:
            back = max(GOD_RETREAT_KM[0], min(GOD_RETREAT_KM[1], float(god["retreat_km"])))
        goal = destination(old[0], old[1], brg, back)
        pos, path, _ = advance(c.world, c.st.terrain, old, goal, unit_type(d, c.st), back * 2)
        fixed = unit_type(d, c.st) in BASES | COVERT
        if fixed:   # a base cannot withdraw, a covert group has nowhere to go
            pos = old
        if pos == old:  # cannot withdraw: heavier losses
            def_lost += _losses(d, 4, 5)
        else:
            _set_pos(c, d, pos[0], pos[1], path)
        d.activity = "destroyed" if fixed else "retreating"
        if fixed:
            back = 0
            c.key_moments.append(f"{d.name} ({d.faction}) was overrun by {lead.name}")
        _set_pos(c, lead, old[0], old[1], [(lead.position.lat, lead.position.lon), old])
        taken = _take_ground(c, old, lead.faction, d.faction)
        for a in atts:
            a.strength.morale = min(1.0, a.strength.morale + 0.03)
        d.strength.morale = max(0.05, d.strength.morale - 0.07)
        loot = L.overrun(c, atts, d) if c.st.extended else ""
        text = f"{names} attacked {d.name} near {place} and {'overran it' if fixed else f'forced it back {back:.0f} km'}; {taken} hexes changed hands.{loot}"
    else:
        for a in atts:
            a.strength.morale = max(0.05, a.strength.morale - 0.05)
        d.strength.morale = min(1.0, d.strength.morale + 0.02)
        text = f"{names} attacked {d.name} near {place} and was repulsed."
    unit_losses[d.id] = def_lost
    text += f" Casualties: attacker about {att_lost}, defender about {def_lost}."
    total = att_lost + def_lost
    kia = int(total * 0.25)
    mid = ((lead.position.lat + old[0]) / 2, (lead.position.lon + old[1]) / 2)
    key = total >= 400 or (win and _objective_near(c, old))
    bm = c.marker("battle", f"Battle near {place.split(' of ')[-1]}", mid[0], mid[1], faction=lead.faction,
             significance=min(1.0, 0.35 + total / 1500), casualties={"kia": kia, "wia": total - kia},
             key_moment=key, visible_to_public=total > 150, description=text)
    _civilian_harm(c, old[0], old[1])
    for e in [*atts, d]:
        e.strength.fatigue = min(1.0, e.strength.fatigue + 0.15 * min(c.days, 3))
        _check_destroyed(c, e)
    decided = {"decided_by": "god", "reason": god["reason"][:300], "against_dice": win != (roll < p)} if god and not overruled else {
        "decided_by": "dice"}
    c.outcomes.append({"type": "battle", **decided, "result": "attacker_won" if win else "defender_held", "R": round(R, 2), "p": round(p, 2),
                       "roll": roll, "unit_losses": unit_losses, "pos": [round(mid[0], 4), round(mid[1], 4)],
                       "place": place, "marker": bm.id, "toll": toll(c, was),
                       "units": [a.id for a in atts] + [d.id], "losses": {"attacker": att_lost, "defender": def_lost}, "text": text})
    if key:
        c.key_moments.append(text)


def _objective_near(c: Ctx, pos: tuple[float, float]) -> bool:
    return any(haversine_km(o.position.lat, o.position.lon, *pos) < 15 for o in c.st.objectives.values())


def _take_ground(c: Ctx, pos: tuple[float, float], winner: str, loser: str) -> int:
    cell = c.world.cell_of(*pos)
    n = 0
    for nb in h3.grid_disk(cell, 1):
        if c.st.owner.get(nb) == loser:
            c.st.owner[nb] = winner
            c.st.control[nb] = "contested"
            n += 1
    return n


def execute_skirmishes(c: Ctx, engaged: set[str]) -> None:
    units = [e for e in c.st.entities.values() if e.kind != "person" and e.activity != "destroyed" and not e.off_map_region
             and not e.base and unit_type(e, c.st) not in COVERT]
    done = set()
    for i, a in enumerate(units):
        for b in units[i + 1:]:
            if a.id in engaged or b.id in engaged or (a.id, b.id) in done or not at_war(c.st, a.faction, b.faction):
                continue
            if _dist(a, b) > SKIRMISH_KM:
                continue
            done.add((a.id, b.id))
            was = count(c)
            la = _losses(a, c.rng.uniform(0.3, 1.0), 0.8)
            lb = _losses(b, c.rng.uniform(0.3, 1.0), 0.8)
            text = f"Exchange of fire between {a.name} and {b.name} near {c.world.describe(a.position.lat, a.position.lon)}; about {la + lb} casualties."
            m = c.marker("battle", "Skirmish", (a.position.lat + b.position.lat) / 2, (a.position.lon + b.position.lon) / 2,
                     significance=0.2, casualties={"kia": (la + lb) // 4, "wia": la + lb - (la + lb) // 4}, description=text)
            c.outcomes.append({"type": "skirmish", "result": "exchange", "units": [a.id, b.id], "marker": m.id,
                               "pos": [m.position.lat, m.position.lon], "toll": toll(c, was), "text": text})


# ------------------------------------------------------------------ upkeep and events

def upkeep(c: Ctx) -> None:
    ds: dict = {}
    for e in c.st.entities.values():
        if e.kind == "person" or e.activity == "destroyed":
            continue
        s = e.strength
        busy = e.activity in ("moving", "advancing", "attacking", "retreating")
        s.fatigue = min(1.0, max(0.0, s.fatigue + (0.08 if busy else -0.12) * c.days))
        use = (1.0 if e.activity == "attacking" else 0.5) * c.days
        gain = 2.0 * c.days if e.activity == "resupplying" else 0.0
        own_cell = c.st.owner.get(c.world.cell_of(e.position.lat, e.position.lon)) == e.faction
        gain += 0.45 * c.days if own_cell else 0.0
        change = L.balance(c, e, ds) if c.st.extended and not e.base else gain - use
        s.supply_days = round(min(15.0, max(0.0, s.supply_days + change)), 2)
        if e.activity in ("retreating",) and c.rng.random() < 0.5:
            e.activity = "defending"


def apply_events(c: Ctx, events: list[dict], phase: str) -> list[dict]:
    """phase 'before': effects that change how orders run; 'after': losses, markers, objectives."""
    applied = []
    for ev in events:
        eff = ev.get("effect", {})
        u = c.st.entities.get(ev.get("unit", ""))
        if phase == "before":
            if u and eff.get("cancel_orders"):
                c.cancelled.add(u.id)
            if u and eff.get("move_factor"):
                c.move_factor[u.id] = eff["move_factor"]
            continue
        was = count(c)
        if u:
            if eff.get("personnel_pct"):
                _losses(u, -eff["personnel_pct"], 0)
            if eff.get("vehicles_pct"):
                u.strength.vehicles = max(0, int(u.strength.vehicles * (1 + eff["vehicles_pct"] / 100)))
            if eff.get("morale"):
                u.strength.morale = min(1.0, max(0.05, u.strength.morale + eff["morale"]))
        if eff.get("supply_days"):
            near = [e for e in c.st.entities.values() if e.kind != "person"
                    and haversine_km(e.position.lat, e.position.lon, ev["lat"], ev["lon"]) < 30]
            for e in near:
                e.strength.supply_days = max(0.0, e.strength.supply_days + eff["supply_days"])
        if u and eff.get("unit_supply_days"):
            u.strength.supply_days = round(min(15.0, max(0.0, u.strength.supply_days + eff["unit_supply_days"])), 2)
        if eff.get("faction_supply_days") and ev.get("faction"):
            for e in c.st.entities.values():
                if e.faction == ev["faction"] and e.kind != "person":
                    e.strength.supply_days = max(0.0, e.strength.supply_days + eff["faction_supply_days"])
        if eff.get("objective_status") and ev.get("objective") in c.st.objectives:
            c.st.objectives[ev["objective"]].status = eff["objective_status"]
            start_repair(c.st.objectives[ev["objective"]])
        if ev["marker"] in OF_MARKER and not ev.get("severity"):   # events of the table have no severity of their own
            ev["severity"] = c.rng.choices(["low", "medium", "high"], (0.5, 0.35, 0.15))[0]
        m = c.marker(ev["marker"], ev["label"], ev["lat"], ev["lon"], faction=ev.get("faction"),
                 significance={"medium": 0.5, "high": 0.8}.get(ev.get("severity"), 0.3),
                 description=ev.get("text", ""), casualties=ev.get("casualties", {}),
                 visible_to_public=ev["marker"] in ("political", "fire") or ev.get("author") == "ai")
        lost = toll(c, was, (u.id,) if u else ())
        if lost:
            ev["toll"], ev["marker_id"] = lost, m.id
        applied.append(ev)
    return applied


def weather_marker(c: Ctx) -> None:
    if c.weather["type"] in ("storm", "snow", "mud"):
        c.marker("weather", c.weather["type"].capitalize(), 49.0 + c.rng.uniform(-1, 1), 35.5 + c.rng.uniform(-2, 2),
                 significance=0.4, radius_km=120, visible_to_public=True,
                 description=f"{c.weather['type'].capitalize()} over the front slows movement.")
