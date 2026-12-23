"""Total war rules (docs/TOTAL_WAR.md): how hard pressed a side is, what it may therefore do, which special orders each
unit can really carry out, and how neighbouring states get involved. Execution of the orders is in special.py.
Abstract game pieces only; everything here is inert on classic start maps (WorldState.extended is False)."""
from __future__ import annotations

import random

import h3

from ..core.schemas import Entity, Objective, WorldState
from ..core.world import WorldBase, haversine_km
from . import logistics as L
from .rules import AIRCRAFT, BASES, COMBAT_TYPES, COVERT, DEEP_RANGE, RECON_RANGE, enemies_of, unit_type

LEVELS = (0.12, 0.28, 0.5)         # pressure score where the levels 1, 2 and 3 begin
LAST_LEVEL_LOSSES = 0.25           # nobody fights for survival while three quarters of the army still stand, unless the capital fell
LEAD = 0.1                         # lead in losses from which a side that also holds the ground is winning
LEVEL_NAMES = ["steady", "hard pressed", "desperate", "fighting for survival"]
COVERT_LEVEL, DECAPITATE_LEVEL, BIO_LEVEL, NUCLEAR_LEVEL = 1, 2, 2, 3
MAX_COLLABORATORS, MAX_SABOTEURS = 4, 3
SABOTAGE_KM = 30
INFILTRATE_KM = 200                # how far from an own unit a team can be brought behind the lines
GUARD_KM = 12
FRIENDLY, OBEDIENT = 0.3, 0.7       # influence from which a neighbour lends troops / can no longer refuse help
MAX_WAR_SIDES = 4
COLLAPSE_LOSSES = 0.85              # an army that has lost this share no longer exists
INCIDENT_DAYS = 30
HEAD_ROLES = {"president", "head of state"}

STANCE = {
    "defender": [
        "You were attacked. Your aim is to defend your country and keep your army alive.",
        "The enemy is hurting you. Fight back harder: counterattack where you can, hit supply, bases and railways behind the front, use "
        "saboteurs and win over civilians on enemy territory.",
        "Your losses are severe. Defending the line is no longer enough: your aim is now to break the enemy's will by eliminating its high "
        "command and its head of state. Use every aircraft, missile and covert team for it.",
        "Your state is in mortal danger, but as long as you have troops you fight on. Destroy the enemy command and head of state or force the enemy to capitulate, by any means you still have.",
    ],
    "attacker": [
        "You started this war for territory and resources and want them at any price. Take them step by step with repeated attacks on "
        "one objective after another.",
        "Your advance costs more than planned. Do not stop: attack more often, concentrate your forces and use saboteurs and collaborators.",
        "Your offensive is failing and losses are heavy. Escalate: attack along the whole front, strike the enemy's bases, power and "
        "command, and pull other states to your side by promises, threats or deception.",
        "Defeat would end your rule. Win at any price with everything you have left; giving up is no option while you can still fight.",
    ],
    "ally": ["You have joined this war to protect your own interests and your allies. Defend them, avoid needless losses."] * 4,
}


EFFORTS = {
    "hold_the_line": "defend the present line and save strength",
    "counterattack": "ground units attack the enemy units in reach",
    "seize_ground": "ground units attack step by step to take the next objective",
    "general_offensive": "every fit ground unit attacks along the whole front",
    "strike_rear": "aircraft, missiles and UAVs hit bases, power, fuel and railways behind the front",
    "sabotage_and_recruit": "headquarters sends sabotage teams or wins over civilians on enemy territory; covert groups act",
    "eliminate_command": "missiles, aircraft and covert groups hit the enemy high command and head of state",
    "find_command": "nobody knows where the enemy high command and head of state are now: reconnaissance flights over the capital, radio "
                    "intercepts and covert groups look for them, so that they can be hit later",
}
EFFORTS_BY_LEVEL = {
    "defender": [["hold_the_line", "counterattack", "strike_rear"],
                 ["hold_the_line", "counterattack", "strike_rear", "sabotage_and_recruit"],
                 ["counterattack", "sabotage_and_recruit", "eliminate_command"],
                 ["counterattack", "sabotage_and_recruit", "eliminate_command"]],
    "attacker": [["seize_ground", "strike_rear"],
                 ["seize_ground", "general_offensive", "strike_rear", "sabotage_and_recruit"],
                 ["general_offensive", "strike_rear", "sabotage_and_recruit", "eliminate_command"],
                 ["general_offensive", "sabotage_and_recruit", "eliminate_command"]],
    "ally": [["hold_the_line", "counterattack", "seize_ground"]] * 4,
}
GROUND_EFFORTS = {"counterattack", "seize_ground", "general_offensive"}


def efforts(st: WorldState, f: str) -> list[str]:
    """What the leader can choose as main and supporting effort. The harder pressed, the harsher."""
    if not enemies_of(st, f):
        return ["hold_the_line"]
    rows = EFFORTS_BY_LEVEL[st.factions[f].war_role or "ally"][level(st, f)]
    return rows if command_known(st, f) else ["find_command" if x == "eliminate_command" else x for x in rows]


def command_known(st: WorldState, f: str) -> bool:
    foes = enemies_of(st, f)
    return any(k.faction in foes and k.confidence >= 0.2 and (k.echelon == "command" or is_head(st, k)) for k in st.knowledge.get(f, {}).values())


def narrow(st: WorldState, u: Entity, o: dict, known: dict, chosen: set[str]) -> None:
    """The efforts of the leader bind the special units: who can serve one does not stay idle."""
    if "eliminate_command" in chosen:
        top = [i for i in o["strike"] if known[i].kind == "person" or known[i].echelon == "command"]
        if top:
            o.update(stay=[], strike=top, strike_objective=[], move=[])
        top = [i for i in o["sabotage"] if known[i].kind == "person" or known[i].echelon == "command"]
        if top:
            o.update(stay=["hide"], sabotage=top, sabotage_objective=[])
    if "find_command" in chosen and o["recon"]:
        seats = [st.factions[x].capital for x in enemies_of(st, u.faction)]
        o.update(stay=[], recon=[p for p in o["recon"] if p in seats] or o["recon"])
    if "sabotage_and_recruit" in chosen:
        if o["recruit"] or o["send_team"]:
            o.update(stay=[], march=False, move=[])
        elif o["sabotage"] or o["sabotage_objective"]:
            o["stay"] = ["hide"] if u.strength.personnel < 15 else []
    if "strike_rear" in chosen and (o["strike"] or o["strike_objective"]):
        o["stay"] = []


def head_of_state(st: WorldState, f: str) -> Entity | None:
    return next((e for e in st.entities.values() if e.faction == f and e.kind == "person" and e.activity != "destroyed"
                 and e.role in HEAD_ROLES), None)


def is_head(st: WorldState, k) -> bool:
    """Contact k is a head of state (their names are public)."""
    e = st.entities.get(k.about or "")
    return bool(e and e.role in HEAD_ROLES)


def is_command(e: Entity, st: WorldState) -> bool:
    return e.echelon == "command" and unit_type(e, st) == "hq"


def commands(st: WorldState, f: str) -> list[Entity]:
    return [e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and is_command(e, st)]


def _tally(st: WorldState, f: str) -> dict:
    return {"personnel": sum(e.strength.personnel for e in st.entities.values() if e.faction == f and e.kind != "person" and e.activity != "destroyed"),
            "cells": sum(1 for o in st.owner.values() if o == f), "date": st.date}


def start_war(st: WorldState, f: str) -> None:
    st.baseline[f] = _tally(st, f)
    st.pressure[f] = {"level": 0, "score": 0.0, "losses": 0.0, "ground": 0}


def set_up(st: WorldState, start: dict) -> None:
    st.extended = True
    st.arsenal = {f: dict(a) for f, a in (start.get("arsenal") or {}).items()}
    st.influence = {f: dict(a) for f, a in (start.get("influence") or {}).items()}
    L.prepare(st)
    for f in st.factions.values():
        if f.war_role:
            start_war(st, f.id)


def _ahead(st: WorldState, f: str, losses: float, ground: int) -> bool:
    theirs = [max(0.0, 1 - _tally(st, e)["personnel"] / max(1, st.baseline[e]["personnel"])) for e in enemies_of(st, f) if e in st.baseline]
    return bool(theirs) and ground >= 0 and min(theirs) - losses >= LEAD


def winning(st: WorldState, f: str) -> bool:
    """The side holds its ground and has lost clearly less than its enemies."""
    p = st.pressure.get(f)
    return bool(p) and _ahead(st, f, p.get("losses", 0), p.get("ground", 0))


def _capital_lost(world: WorldBase, st: WorldState, f: str) -> bool:
    p = world.by_name.get((st.factions[f].capital or "").lower())
    return bool(p) and st.owner.get(world.cell_of(p["lat"], p["lon"])) in enemies_of(st, f)


def update_pressure(st: WorldState, world: WorldBase | None = None) -> list[str]:
    """How hard pressed every side is. Returns lines for sides whose level went up."""
    from .step import parse_date
    news = []
    for f, base in st.baseline.items():
        fac, now, old = st.factions[f], _tally(st, f), st.pressure.get(f, {})
        if not enemies_of(st, f):
            continue
        losses = max(0.0, 1 - now["personnel"] / max(1, base["personnel"]))
        ground = now["cells"] - base["cells"]
        days = (parse_date(st.date) - parse_date(base["date"])).total_seconds() / 86400
        score = 1.4 * losses
        if fac.war_role == "attacker":   # an attacker is pressed by failure too
            score += 0.0 if ground >= 5 or days < 14 else min(0.2, 0.1 + 0.1 * (days - 14) / 60)
        else:
            score += min(0.2, max(0, -ground) / 100)
        score -= min(0.12, max(0, ground) / 200)   # ground won is a relief
        if _ahead(st, f, losses, ground):
            score -= 0.08
        dead = [e for e in st.entities.values() if e.faction == f and e.activity == "destroyed"]
        score += 0.1 * min(2, sum(1 for e in dead if e.role in HEAD_ROLES or is_command(e, st)))
        was = old.get("level", 0)
        level = sum(score >= x - (0.05 if i < was else 0) for i, x in enumerate(LEVELS))   # it takes real relief to calm down
        capital = _capital_lost(world, st, f) if world else False
        if level == 3 and losses < LAST_LEVEL_LOSSES and not capital:
            level = 2
        if level > was:
            news.append(f"{fac.name} is now {LEVEL_NAMES[level]}")
        st.pressure[f] = {"level": level, "score": round(score, 3), "losses": round(losses, 3), "ground": ground}
    return news


def level(st: WorldState, f: str) -> int:
    return st.pressure.get(f, {}).get("level", 0)


def may_use(st: WorldState, f: str) -> list[str]:
    """Warheads the leader may release now: under heavy pressure and not while winning, or in answer to the same weapon."""
    hit_by = {i["kind"] for i in st.incidents if i["against"] == f}
    have, lost, wins = st.arsenal.get(f, {}), st.pressure.get(f, {}).get("losses", 0), winning(st, f)
    return [k for k, lv, least in (("biological", BIO_LEVEL, 0.15), ("nuclear", NUCLEAR_LEVEL, 0.3))
            if have.get(k, 0) > 0 and (level(st, f) >= lv and lost >= least and not wins or k in hit_by)]


def last_resort(st: WorldState, f: str) -> list[str]:
    """Warheads the war council insists on this turn. The worse the situation, the more likely; after a strike with such a
    weapon very likely. Empty: the leader decides freely."""
    kinds = may_use(st, f)
    if not kinds:
        return []
    p = st.pressure.get(f, {})
    chance = 0.03 if p.get("level", 0) < 3 else 0.08 + 0.5 * max(0.0, p.get("losses", 0) - 0.4)
    if any(i["kind"] in ("nuclear", "biological") for i in recent_incidents(st, f)):
        chance = 0.5
    return kinds if random.Random(f"{st.date}|{f}|{p.get('score')}").random() < chance else []


def march_goals(world: WorldBase, st: WorldState, f: str, u: Entity, known: dict, places: list[dict]) -> list[str]:
    """Where a ground unit far from the enemy is needed: towns at the nearest enemy contacts and on enemy ground."""
    foes = [k for k in known.values() if k.kind != "person"]
    if any(_km(u, k) <= 40 for k in foes) or not enemies_of(st, f):
        return []
    near = sorted(places, key=lambda p: haversine_km(p["lat"], p["lon"], u.position.lat, u.position.lon))[:5]
    for k in sorted(foes, key=lambda k: _km(u, k))[:3]:
        near.append(min((p for p in world.gazetteer if p["type"] in ("city", "town")),
                        key=lambda p: haversine_km(p["lat"], p["lon"], k.position.lat, k.position.lon)))
    return list(dict.fromkeys(p["name"] for p in near))


def area_targets(world: WorldBase, st: WorldState, f: str, kind: str, ids: list[str], known: dict) -> list[str]:
    """Targets (contacts, objectives) for a warhead: only on enemy territory and never near the side's own troops."""
    km = {"nuclear": 30, "biological": 40}[kind]
    own = [e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and unit_type(e, st) not in COVERT]
    return [i for i in ids if (t := known.get(i) or st.objectives.get(i)) and objective_owner(world, st, t) in enemies_of(st, f)
            and not any(_km(e, t) <= km for e in own)]


def enemy_places(world: WorldBase, st: WorldState, f: str, min_importance: float = 0.4) -> list[dict]:
    foes = enemies_of(st, f)
    return [p for p in world.gazetteer if p["type"] in ("city", "town") and p.get("importance", 0) >= min_importance
            and st.owner.get(world.cell_of(p["lat"], p["lon"])) in foes]


def objective_owner(world: WorldBase, st: WorldState, o: Objective) -> str | None:
    cell = world.cell_of(o.position.lat, o.position.lon)
    if cell in st.owner:
        return st.owner[cell]
    near = [st.owner[x] for x in sorted(h3.grid_disk(cell, 1)) if x in st.owner]   # a port or a dam may lie in a water cell
    return max(near, key=near.count) if near else None


def _km(a, b) -> float:
    return haversine_km(a.position.lat, a.position.lon, b.position.lat, b.position.lon)


def is_special(e: Entity, st: WorldState) -> bool:
    t = unit_type(e, st)
    return t in BASES | AIRCRAFT | COVERT or t in DEEP_RANGE or t in RECON_RANGE or is_command(e, st)


def options(world: WorldBase, st: WorldState, f: str, u: Entity, known: dict, places: list[dict] | None = None) -> dict | None:
    """What a special unit can really do now (None = an ordinary unit). known: contacts of the side by id."""
    if not st.extended or u.kind == "person" or not is_special(u, st):
        return None
    t, lv = unit_type(u, st), level(st, f)
    if places is None:
        places = enemy_places(world, st, f)
    foes = enemies_of(st, f)
    o = {"stay": ["hold", "defend", "resupply"], "strike": [], "strike_objective": [], "recon": [], "sabotage": [], "sabotage_objective": [],
         "recruit": [], "send_team": [], "rebase": [], "march": False}

    def targets(rng_km: float) -> list[str]:
        rows = []
        for k in known.values():
            d = _km(u, k)
            person, hq = k.kind == "person" and is_head(st, k), k.unit_type == "hq" or k.echelon == "command"
            still = person or hq or k.unit_type in BASES
            if not still and k.error_km > 14:   # an old report of a unit that moves is not worth a missile
                continue
            if k.unit_type == "supply" and t.startswith("missile"):   # a column on the road is a target for aircraft
                continue
            cell = world.cell_of(k.position.lat, k.position.lon)
            if all(st.owner.get(x) == f for x in h3.grid_disk(cell, 3)):   # deep in the own country: false reports and saboteurs, not for missiles
                continue
            if d > rng_km or (k.kind == "person" and not person) or (person and lv < DECAPITATE_LEVEL) or k.confidence < 0.2:
                continue
            first = 0 if (person or k.echelon == "command") and lv >= DECAPITATE_LEVEL else 1 if k.unit_type in BASES else 2 if hq or k.unit_type == "supply" else 3
            rows.append((first, d, k.id))
        return [i for _, _, i in sorted(rows)[:10]]

    def sites(rng_km: float) -> list[str]:
        rows = [(-x.importance, x.id) for x in st.objectives.values() if x.status != "destroyed" and _km(u, x) <= rng_km
                and objective_owner(world, st, x) in foes]
        return [i for _, i in sorted(rows)[:8]]

    ready = (u.ammo or 0) > 0 and u.strength.vehicles > 0
    if t in AIRCRAFT:
        home = st.entities.get(u.base or "")
        ready = ready and bool(home) and home.activity != "destroyed" and home.strength.vehicles >= 40
        o["stay"] = ["patrol", "hold"] if t == "fighter" and ready else ["hold"]
        o["rebase"] = [b.id for b in st.entities.values() if b.faction == f and unit_type(b, st) == "air_base" and b.activity != "destroyed" and b.id != u.base]
    elif t in BASES:
        o["stay"] = ["hold"]
    elif t in COVERT:
        o["stay"], o["march"] = ["hide"], t == "saboteur"
        o["sabotage"], o["sabotage_objective"] = targets(SABOTAGE_KM), sites(SABOTAGE_KM)
    elif is_command(u, st):
        o["march"] = True
        if lv >= COVERT_LEVEL:
            own = [e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and e.kind != "person" and not e.base]
            n = {x: sum(1 for e in own if unit_type(e, st) == x) for x in COVERT}
            front = sorted(((min((haversine_km(p["lat"], p["lon"], e.position.lat, e.position.lon) for e in own), default=1e9), p["name"])
                            for p in places), key=lambda x: x[0])
            if n["collaborator"] < MAX_COLLABORATORS:   # by radio, so anywhere on enemy territory
                o["recruit"] = [p for _, p in front[:8]] + [p["name"] for p in sorted(places, key=lambda p: -p.get("importance", 0))[:8]]
                o["recruit"] = list(dict.fromkeys(o["recruit"]))
            if n["saboteur"] < MAX_SABOTEURS:
                o["send_team"] = [p for d, p in front if d <= INFILTRATE_KM][:12]
    else:
        o["march"] = not u.base
    if ready and t in DEEP_RANGE:
        o["strike"], o["strike_objective"] = targets(DEEP_RANGE[t]), sites(DEEP_RANGE[t])
    if ready and t in RECON_RANGE:
        o["recon"] = [p["name"] for p in sorted(places, key=lambda p: -p.get("importance", 0))
                      if haversine_km(p["lat"], p["lon"], u.position.lat, u.position.lon) <= RECON_RANGE[t]][:14]
    return o


def rule_order(world: WorldBase, st: WorldState, f: str, u: Entity, known: dict, rng: random.Random, places: list[dict]) -> dict | None:
    """Order for a special unit when no AI plays the side. Fields as in the orders of the staff agent; None = ordinary unit."""
    o = options(world, st, f, u, known, places)
    if o is None:
        return None
    t, lv = unit_type(u, st), level(st, f)
    eager = rng.random() < (0.35, 0.55, 0.8, 1.0)[lv]
    if o["send_team"] and rng.random() < 0.2:
        return {"type": "send_team", "objective": "Bring a team behind the enemy lines", "target": {"anchor": rng.choice(o["send_team"])}}
    if o["recruit"] and rng.random() < 0.3:
        return {"type": "recruit", "objective": "Win over civilians on enemy territory", "target": {"anchor": rng.choice(o["recruit"])}}
    if t in COVERT and eager and (o["sabotage_objective"] or o["sabotage"]):
        if o["sabotage_objective"] and (not o["sabotage"] or rng.random() < 0.6):
            return {"type": "sabotage", "objective": "Damage the installation", "target": None, "target_objective": o["sabotage_objective"][0]}
        return {"type": "sabotage", "objective": "Disrupt the enemy", "target": None, "target_unit": o["sabotage"][0]}
    if o["recon"] and eager:
        return {"type": "recon", "objective": "Find enemy forces", "target": {"anchor": rng.choice(o["recon"])}}
    if (o["strike"] or o["strike_objective"]) and eager:
        x = {"type": "strike", "objective": "Strike behind the front", "target": None}
        if t in ("missile_medium", "missile_long") and rng.random() < 0.15:
            for w in reversed(may_use(st, f)):
                aims = area_targets(world, st, f, w, o["strike"] + o["strike_objective"], known)
                if aims:
                    return {**x, "target_unit" if aims[0] in known else "target_objective": aims[0], "warhead": w}
        if o["strike"] and (lv >= DECAPITATE_LEVEL or not o["strike_objective"] or rng.random() < 0.5):
            return {**x, "target_unit": rng.choice(o["strike"][:3 if lv >= DECAPITATE_LEVEL else 4])}
        return {**x, "target_objective": rng.choice(o["strike_objective"][:4])}
    return {"type": o["stay"][0], "objective": "Stay ready", "target": None}


# ------------------------------------------------------------------ neighbours

def incident(st: WorldState, by: str, against: str, kind: str, text: str) -> None:
    st.incidents = (st.incidents + [{"date": st.date, "by": by, "against": against, "kind": kind, "text": text[:300]}])[-60:]


def shift(st: WorldState, neighbour: str, side: str, delta: float) -> None:
    row = st.influence.setdefault(neighbour, {})
    row[side] = round(max(-1.0, min(1.0, row.get(side, 0.0) + delta)), 2)


def belligerents(st: WorldState) -> set[str]:
    return {f for w in st.wars for f in w}


def recent_incidents(st: WorldState, f: str) -> list[dict]:
    from .step import parse_date
    now = parse_date(st.date)
    return [i for i in st.incidents if i["against"] == f and (now - parse_date(i["date"])).total_seconds() / 86400 <= INCIDENT_DAYS]


def threats(world: WorldBase, st: WorldState, f: str) -> list[tuple[Objective, str]]:
    """Places abroad this state lives from that are in danger, with the reason."""
    war = belligerents(st)
    out = []
    for o in st.objectives.values():
        if f not in o.feeds:
            continue
        near = [e for e in st.entities.values() if e.faction in war and e.activity != "destroyed" and e.kind != "person" and not e.base
                and unit_type(e, st) in COMBAT_TYPES and _km(e, o) <= 45]
        if o.status != "intact":
            out.append((o, f"it is {o.status}"))
        elif len({e.faction for e in near}) > 1:
            out.append((o, "both armies stand close to it"))
        elif any(e.faction in enemies_of(st, objective_owner(world, st, o) or "") for e in near):
            out.append((o, "attacking troops are close to it"))
    return out


def reserves(st: WorldState, f: str) -> list[Entity]:
    """Units that wait inside a headquarters or a base."""
    return [e for e in st.entities.values() if e.faction == f and e.base and e.activity != "destroyed" and unit_type(e, st) in COMBAT_TYPES]


def deployed(st: WorldState, f: str) -> list[Entity]:
    return [e for e in st.entities.values() if e.faction == f and (e.task or "").startswith("guard:") and e.activity != "destroyed"]


def neighbour_options(world: WorldBase, st: WorldState, f: str) -> dict[str, list[str]]:
    """Military actions open to a neighbour: action -> allowed values of its parameter."""
    out: dict[str, list[str]] = {}
    free, war = reserves(st, f), belligerents(st)
    inf = st.influence.get(f, {})
    guarded = {(e.task or "").removeprefix("guard:") for e in deployed(st, f)}
    if free:
        sites = [o.id for o in st.objectives.values() if f in o.feeds and o.id not in guarded]
        if sites:
            out["deploy_guard"] = sites
        friends = [s for s in sorted(war) if inf.get(s, 0) >= FRIENDLY]
        if friends:
            out["military_aid"] = friends
    if deployed(st, f):
        out["withdraw"] = [""]
    if len(war) < MAX_WAR_SIDES and f not in war and any(e.faction == f and unit_type(e, st) in COMBAT_TYPES and e.activity != "destroyed"
                                                         for e in st.entities.values()):
        foes = {i["by"] for i in recent_incidents(st, f) if i["by"] in war and i["kind"] in ("guard_hit", "nuclear", "biological", "interest_hit")}
        foes |= {e for s, v in inf.items() if v >= OBEDIENT for e in enemies_of(st, s) if inf.get(e, 0) < 0}
        if foes:
            out["declare_war"] = sorted(foes)
    return out


def rule_neighbours(world: WorldBase, st: WorldState, answered: set[str], rng: random.Random) -> dict[str, dict]:
    """Neighbours that no AI answered for still protect what they live from."""
    out = {}
    for f in sorted(st.influence):
        if f in answered or f not in st.factions or st.factions[f].playable:
            continue
        opts = neighbour_options(world, st, f)
        at_risk = [o for o, _ in threats(world, st, f) if o.id in opts.get("deploy_guard", [])]
        if at_risk and rng.random() < 0.5:
            out[f] = {"intent": f"Protect {at_risk[0].name}.", "notebook_update": "", "public_statements": [], "author": "rules", "actions": [
                {"type": "deploy_guard", "toward": objective_owner(world, st, at_risk[0]) or f, "objective": at_risk[0].id,
                 "description": f"Troops are sent to protect {at_risk[0].name}, which our state depends on."}]}
    return out


def _leave_base(st: WorldState, u: Entity) -> None:
    u.base = None
    u.activity = "holding"


def apply_neighbours(c, minors: dict[str, dict]) -> None:
    """Military actions of the neighbours (the diplomatic ones are in world_events.apply_minors)."""
    st: WorldState = c.st
    for f, d in minors.items():
        me = st.factions[f]
        opts = neighbour_options(c.world, st, f)
        for a in d["actions"]:
            kind, to = a["type"], a.get("toward", "")
            arg = a.get("objective", "") if kind == "deploy_guard" else "" if kind == "withdraw" else to
            if kind not in ("deploy_guard", "withdraw", "military_aid", "declare_war") or arg not in opts.get(kind, []):
                continue
            cap = c.world.place(me.capital) if me.capital else None
            pos = [cap["lat"], cap["lon"]] if cap else None
            text = f"{me.name}: {a['description']}"[:400]
            if kind == "deploy_guard":
                free = reserves(st, f)
                if not free:
                    continue
                o = st.objectives[arg]
                u = min(free, key=lambda e: _km(e, o))
                _leave_base(st, u)
                u.task, u.destination, u.activity = f"guard:{o.id}", o.position, "moving"
                pos = [u.position.lat, u.position.lon]
                text = f"{me.name} sent the {u.name} to protect {o.name}."
            elif kind == "withdraw":
                home = next((e for e in commands(st, f)), None)
                for u in deployed(st, f):
                    u.task, u.activity = "return", "moving"
                    u.destination = home.position if home else None
                text = f"{me.name} recalled its troops."
            elif kind == "military_aid":
                free = reserves(st, f)
                if not free:
                    continue
                u = max(free, key=lambda e: e.strength.personnel)
                _leave_base(st, u)
                u.faction, u.name = to, f"{u.name} ({me.short} volunteers)"
                boss = commands(st, to)
                u.parent = boss[0].id if boss else None
                pos = [u.position.lat, u.position.lon]
                text = f"{me.name} placed the {u.name} under the command of {st.factions[to].name}."
                for e in enemies_of(st, to):
                    shift(st, f, e, -0.2)
                    incident(st, f, e, "military_aid", text)
            else:
                st.wars.append([f, to])
                for u in reserves(st, f):
                    _leave_base(st, u)
                for u in deployed(st, f):
                    u.task = None
                me.playable, me.war_role = True, "ally"
                start_war(st, f)
                text = f"{me.name} entered the war against {st.factions[to].name}. {a['description']}"[:400]
                c.key_moments.append(f"{me.name} entered the war against {st.factions[to].name}")
                opts = {}
            c.outcomes.append({"type": "neighbour", "result": kind, "units": [], "factions": [f, to], "pos": pos, "text": text})
            if pos:
                c.marker("political", f"{me.short}: {kind.replace('_', ' ')}", *pos, faction=f, significance=0.6, description=text, visible_to_public=True)


def persuade(c, orders: dict[str, dict]) -> None:
    """Warring sides work on the neighbours: promises, threats and deception change their influence."""
    st: WorldState = c.st
    for f, od in orders.items():
        done = set()
        for m in od.get("communications", []):
            to, how = m.get("to"), m.get("approach", "message")
            if how not in ("promise", "threat", "manipulate") or to not in st.influence or to in done or st.factions[to].playable:
                continue
            done.add(to)
            p = {"promise": 0.6, "threat": 0.45, "manipulate": 0.5}[how]
            ok = c.roll(f"{how} {f}->{to}", p) < p
            shift(st, to, f, {"promise": (0.06, 0.0), "threat": (0.1, -0.12), "manipulate": (0.15, -0.2)}[how][not ok])
            if how == "manipulate" and not ok:
                for e in enemies_of(st, f):
                    shift(st, to, e, 0.1)
                incident(st, f, to, "manipulation", f"An attempt of {st.factions[f].name} to deceive and steer us was uncovered.")
                c.outcomes.append({"type": "diplomacy", "result": "exposed", "units": [], "factions": [f, to],
                                   "text": f"{st.factions[to].name} uncovered an attempt by {st.factions[f].name} to manipulate it."})


def force_help(st: WorldState, minors: dict[str, dict]) -> None:
    """A state under the thumb of a warring side cannot refuse: it sends at least supplies."""
    for f, row in st.influence.items():
        side = max(row, key=row.get, default=None)
        if not side or row[side] < OBEDIENT or st.factions[f].playable or side not in belligerents(st):
            continue
        d = minors.setdefault(f, {"intent": "", "actions": [], "notebook_update": "", "public_statements": [], "author": "rules"})
        if not any(a["type"] in ("aid", "trade", "military_aid", "declare_war") for a in d["actions"]):
            d["actions"].append({"type": "aid", "toward": side, "objective": "",
                                 "description": f"Supplies are sent under pressure from {st.factions[side].name}."})


def move_neighbours(c) -> None:
    """Troops of states that take no part in the war march to the place they protect, or home into their base."""
    from .adjudicate import _set_pos, budget_km
    from .movement import advance
    st: WorldState = c.st
    for u in list(st.entities.values()):
        if st.factions[u.faction].playable or u.base or u.activity == "destroyed" or not (u.task or "").startswith(("guard:", "return")):
            continue
        u.strength.supply_days = max(u.strength.supply_days, 4)   # supplied from home
        if not u.destination:
            continue
        goal = (u.destination.lat, u.destination.lon)
        pos, path, there = advance(c.world, st.terrain, (u.position.lat, u.position.lon), goal, unit_type(u, st), budget_km(c, u))
        if pos != (u.position.lat, u.position.lon):
            _set_pos(c, u, pos[0], pos[1], path)
        if there:
            u.destination = None
            u.activity = "defending"
            if u.task == "return":
                home = commands(st, u.faction)
                u.task, u.base, u.activity = None, home[0].id if home else None, "holding"


def guards_at(st: WorldState, lat: float, lon: float, by: str) -> list[Entity]:
    """Neutral troops close enough to be hit by an action of side `by`."""
    war = belligerents(st)
    return [e for e in st.entities.values() if (e.task or "").startswith("guard:") and e.activity != "destroyed" and e.faction not in war
            and e.faction != by and haversine_km(e.position.lat, e.position.lon, lat, lon) <= GUARD_KM]


def reasons_to_capitulate(world: WorldBase, st: WorldState, f: str) -> list[str]:
    """Why a side could no longer be blamed for giving up. Empty: it fights on, whatever its losses so far."""
    losses = st.pressure.get(f, {}).get("losses", 0)
    if level(st, f) < 3 or losses < 0.5 or not enemies_of(st, f):
        return []
    out = [f"{losses:.0%} of the troops are lost"] if losses >= 0.7 else []
    if _capital_lost(world, st, f):
        out.append("the capital is in enemy hands")
    if any(e.faction == f and e.role in HEAD_ROLES for e in st.entities.values()) and not head_of_state(st, f):
        out.append("the head of state is dead")
    if any(e.faction == f and is_command(e, st) for e in st.entities.values()) and not commands(st, f):
        out.append("the high command is destroyed")
    if any(i["kind"] == "nuclear" and i["against"] == f for i in st.incidents):
        out.append("the country was hit by nuclear weapons")
    return out


def end_war(c, loser: str, how: str) -> None:
    st: WorldState = c.st
    winners = sorted(enemies_of(st, loser))
    st.wars = [w for w in st.wars if loser not in w]
    for f in st.factions.values():   # allies without an enemy go home
        if f.war_role == "ally" and not enemies_of(st, f.id):
            f.playable, f.war_role = False, None
    for e in st.entities.values():
        if e.faction == loser and e.activity in ("attacking", "advancing"):
            e.activity = "holding"
    text = f"{st.factions[loser].name} {how}: its war with {' and '.join(st.factions[w].name for w in winners)} is over"
    c.key_moments.insert(0, text)
    head = head_of_state(st, loser)
    pos = [head.position.lat, head.position.lon] if head else None
    c.outcomes.append({"type": "neighbour", "result": "war_over", "units": [], "factions": [loser, *winners], "pos": pos, "text": text + "."})
    if pos:
        c.marker("political", "The war is over", *pos, faction=loser, significance=1.0, key_moment=True, visible_to_public=True, description=text)


# ------------------------------------------------------------------ what the leader reads

def briefing_block(world: WorldBase, st: WorldState, f: str) -> str:
    if not st.extended:
        return ""
    fac, p = st.factions[f], st.pressure.get(f, {})
    lv = p.get("level", 0)
    lines = [f"YOUR SITUATION: {LEVEL_NAMES[lv]} (level {lv} of 3; {p.get('losses', 0):.0%} of your troops lost, {p.get('ground', 0):+d} hexes of ground).",
             "YOUR AIM NOW: " + STANCE[fac.war_role or "ally"][lv]]
    why = reasons_to_capitulate(world, st, f)
    lines.append("CAPITULATION: " + (f"possible, because {', '.join(why)}. It is the very last step: choose it only when fighting on makes no sense at all."
                                     if why else "out of the question. Your army can still fight, and nobody would forgive a surrender now."))
    left = ", ".join(f"{n} {k}" for k, n in st.arsenal.get(f, {}).items()) or "none"
    allowed = may_use(st, f)
    lines.append(f"WARHEADS LEFT: {left}. You may release now: {', '.join(allowed) or 'none, you are not desperate enough'}."
                 + (" Their use turns every other state against you and invites the same in return, but it can save a war that is being lost." if allowed else ""))
    if winning(st, f):
        lines.append("You are winning: you lost clearly less than the enemy and hold your ground. Press on and finish the enemy with your army.")
    supply = L.block(world, st, f)
    if supply:
        lines.append(supply)
    if why and any(m.get("to") == f and m.get("channel") == "ultimatum" and m.get("date") == st.date for m in st.messages):
        lines.append("The enemy demands your surrender. Weigh whether more sacrifice still makes sense.")
    if last_resort(st, f):
        lines.append("WAR COUNCIL: your generals see no other way to stop the defeat and demand the release now. You have agreed; choose which weapon.")
    rows = []
    for n, row in st.influence.items():
        if st.factions[n].playable:
            continue
        needs = [o.name for o in st.objectives.values() if n in o.feeds]
        rows.append(f"- {n} {st.factions[n].name}: attitude to you {row.get(f, 0):+.2f}, to your enemy "
                    f"{max((row.get(e, 0) for e in enemies_of(st, f)), default=0):+.2f}"
                    + (f"; depends on {', '.join(needs)}" if needs else "") + (f"; has troops at {', '.join(st.objectives[(e.task or '')[6:]].name for e in deployed(st, n) if (e.task or '')[6:] in st.objectives)}" if deployed(st, n) else ""))
    if rows:
        lines.append(f"NEIGHBOURS (-1 hostile to +1 obedient; from {FRIENDLY} they may lend troops, from {OBEDIENT} they cannot refuse help):\n" + "\n".join(rows))
    return "\n".join(lines) + "\n"


def neighbour_block(world: WorldBase, st: WorldState, f: str) -> str:
    """What a neighbour reads about its interests in the war zone."""
    inf = ", ".join(f"{st.factions[s].name} ({s}) {v:+.2f}" for s, v in st.influence.get(f, {}).items()) or "none"
    risk = "\n".join(f"- {o.id} {o.name}: {why}" for o, why in threats(world, st, f)) or "- none"
    needs = ", ".join(f"{o.id} {o.name}" for o in st.objectives.values() if f in o.feeds) or "none"
    hits = "\n".join(f"- {i['date']} {st.factions[i['by']].name if i['by'] in st.factions else i['by']}: {i['text']}" for i in recent_incidents(st, f)[-5:]) or "- none"
    units = ", ".join(f"{e.name} ({e.strength.personnel})" for e in reserves(st, f)) or "none"
    out = ", ".join(f"{e.name} near {e.near_anchor}" for e in deployed(st, f)) or "none"
    opts = neighbour_options(world, st, f)
    return (f"YOUR ATTITUDE TO THE WARRING SIDES (-1 hostile, +1 obedient): {inf}\nPLACES ABROAD YOU LIVE FROM: {needs}\nIN DANGER:\n{risk}\n"
            f"RECENT ACTS AGAINST YOU:\n{hits}\nTROOPS IN RESERVE: {units}\nTROOPS ABROAD: {out}\n"
            f"MILITARY ACTIONS OPEN TO YOU: {', '.join(opts) or 'none'}\n")


