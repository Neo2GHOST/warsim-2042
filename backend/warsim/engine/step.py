"""One step of the game (design 3.4): P1 orders, P2 preprocess, P3-P5 adjudication and resolution,
P8 chronicle, P9 commit. In M2 all phases are rule-based; M3 replaces P1, P3, P5, P7 and P8 with agents."""
from __future__ import annotations

import datetime as dt
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from ..core.ops import apply_ops
from ..core.schemas import (AddMarker, CreateEntity, MARKER_TTL, MoveEntity, RemoveEntity, RemoveMarker, SetControl, SetObjective, SetOwner,
                            UpdateEntity, WorldState)
from ..core.world import WorldBase
from . import adjudicate as A
from . import census, disasters, logistics, reserves
from . import information as I
from . import special as S
from . import total_war as T
from .events import draw_events, draw_weather, load_table
from .factions_rule import faction_orders
from .observe import engaged_pairs, observe
from .rules import COVERT, unit_type
from .world_events import apply_minors


def rule_intel_report(world: WorldBase, st: WorldState, faction: str, log: list[dict]) -> str:
    """Plain intelligence summary from the side's own knowledge (stand-in for the IntelOfficer agent)."""
    kn = [k for k in st.knowledge.get(faction, {}).values() if k.confidence >= 0.15]
    fresh = [k for k in kn if k.last_seen == st.date]
    if not kn:
        return "No enemy forces located."
    fresh.sort(key=lambda k: -k.confidence)
    parts = [f"{len(kn)} enemy contacts on record, {len(fresh)} confirmed today."]
    for k in fresh[:6]:
        size = f", about {k.est_personnel} personnel" if k.est_personnel else ""
        where = world.describe(k.position.lat, k.position.lon)
        parts.append(f"{k.name} {'near' if ' of ' not in where else 'about'} {where} ({k.method}, confidence {k.confidence:.0%}{size}).")
    undelivered = sum(1 for o in log if not o.get("delivered"))
    if undelivered:
        parts.append(f"{undelivered} observation(s) did not reach headquarters.")
    return " ".join(parts)


def parse_date(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s if "T" in s else s + "T00:00")


def fmt_date(d: dt.datetime) -> str:
    return d.strftime("%Y-%m-%d") if d.hour == 0 and d.minute == 0 else d.strftime("%Y-%m-%dT%H:%M")


@dataclass
class StepResult:
    state: WorldState
    artifacts: dict
    key_moments: list[str]
    warnings: list[str]


def run_step(world: WorldBase, state: WorldState, step_no: int, days: float, seed: int, scenario_id: str = "F",
             agents=None, prev_chronicle: str = "", fixed_orders: dict | None = None) -> StepResult:
    """agents: None for the rule-based stand-ins, or an ai.agents.AIAgents instance (M3)."""
    rng = random.Random(seed)
    if not state.knowledge:   # campaigns created before M4: give both sides an initial picture
        state = state.model_copy(deep=True)
        observe(world, state, state.date, 1.0, "clear", random.Random(seed + 77), initial=True)
    table = load_table(scenario_id)
    start = parse_date(state.date)
    end = start + dt.timedelta(days=days)
    st = state.model_copy(deep=True)
    if st.extended:
        logistics.prepare(st)   # campaigns from older versions and states that enter the war
    weather = draw_weather(table, state.date, rng)
    c = A.Ctx(world=world, st=st, rng=rng, days=days, step_no=step_no, date=fmt_date(end), weather=weather)

    # P1: faction orders (rule-based stand-in for the faction agents)
    # The world and the minor states decide at the same time from the same starting state (AI only).
    extra = ThreadPoolExecutor(max_workers=2)
    f_world = f_minor = None
    if hasattr(agents, "world_events"):
        f_world = extra.submit(agents.world_events, world, state, days, weather, prev_chronicle, random.Random(seed ^ 0x5A17))
        f_minor = extra.submit(agents.minor_states, world, state, days, prev_chronicle, random.Random(seed ^ 0x33C1))
        c.judge = lambda facts: agents.judge_battles(c, facts)
    playable = sorted(f.id for f in st.factions.values() if f.playable)
    fixed = {f: od for f, od in (fixed_orders or {}).items() if f in playable}
    if agents is not None and len(fixed) < len(playable):
        orders = agents.faction_orders(world, state, days, prev_chronicle, rng, skip=set(fixed))
    else:
        orders = {f: faction_orders(world, state, f, rng, days) for f in playable if f not in fixed}
    for f, od in fixed.items():   # orders edited by the user (design 3.2) replace generated ones
        orders[f] = {**od, "author": "user (edited)"}
    orders = {f: orders[f] for f in playable if f in orders}
    all_orders = [o for f in playable for o in orders[f]["orders"]]

    # P2: events of the world agent, or random events from the table; then effects that act before orders
    events = _result(f_world, c, "world agent")
    if events is None:
        events = draw_events(table, world, state, days, rng)
    minors = _result(f_minor, c, "minor states") or {}
    extra.shutdown()
    if st.extended:
        minors.update(T.rule_neighbours(world, st, set(minors), rng))
        T.persuade(c, orders)
        informed = I.spread(c, orders)
        T.force_help(st, minors)
    messages = apply_minors(c, minors)
    if st.extended:
        T.apply_neighbours(c, minors)
    A.apply_events(c, events, "before")
    if st.extended:
        disasters.slow_down(c)
        reserves.call_up(c)

    # P3-P5: movement, fires, attacks, skirmishes, events, upkeep
    attacks = A.execute_movement(c, all_orders)
    if st.extended:
        T.move_neighbours(c)
        logistics.run(c, all_orders)
    A.execute_fires(c, all_orders)
    flights = S.execute(c, all_orders)
    A.execute_attacks(c, attacks)
    S.after_battles(c)
    engaged = {a["attacker"] for a in attacks} | {a["target"] for a in attacks}
    A.execute_skirmishes(c, engaged)
    applied_events = A.apply_events(c, events, "after")
    if agents is not None:
        agents.adjudicate(c)   # bounded AI adjustments and narratives (God, design 4.2)
    A.weather_marker(c)
    A.upkeep(c)
    if st.extended:
        for eid in [i for i, e in state.entities.items() if e.activity == "destroyed" and unit_type(e, state) in COVERT]:
            st.entities.pop(eid, None)   # a covert group leaves no wreck on the map
        S.upkeep(c)
        reserves.upkeep(c)
        logistics.upkeep(c)
        disasters.upkeep(c)
        c.key_moments += T.update_pressure(st, c.world)
        S.capitulation(c, orders)
    _objective_changes(c, state)
    if st.extended:
        census.upkeep(c, state)
    _prune_markers(c, end)

    if st.extended:
        for eid, way in c.tracks.items():   # the whole way of the turn, so that the map operation checks the real road
            if eid in st.entities:
                st.entities[eid].path = way[-200:]
    ops = diff_ops(state, c.st)
    res = apply_ops(state, ops, world, strict=True, step_days=days)
    warnings = list(c.warnings)
    if not res.ok:
        # keep every operation that is valid on its own, report the rest
        new = state
        for op in ops:
            r = apply_ops(new, [op], world, strict=True, step_days=days)
            if r.ok:
                new = r.state
            else:
                warnings.extend(r.errors)
        res_state = new
    else:
        res_state = res.state
        warnings.extend(res.warnings)
    res_state.date = fmt_date(end)
    if st.extended:
        for k in ("wars", "factions", "baseline", "pressure", "arsenal", "influence", "credibility", "incidents", "hazards", "totals"):
            setattr(res_state, k, getattr(st, k))
    for f, od in orders.items():
        if od.get("notebook_update"):
            res_state.notebooks[f] = od["notebook_update"]
        messages += od.get("communications", [])
        if st.extended and od.get("war_decision") == "demand_surrender":
            messages += [{"from": f, "to": e, "channel": "ultimatum", "text": f"{st.factions[f].name} demands your surrender."} for e in sorted(T.enemies_of(st, f))]
    if st.extended:
        messages += informed
    for f, d in minors.items():
        if d.get("notebook_update"):
            res_state.notebooks[f] = d["notebook_update"]
    res_state.messages = (state.messages + [{**m, "date": res_state.date} for m in messages])[-60:]
    res_state.recent_events = (state.recent_events + [{"date": res_state.date, "theme": e["theme"], "title": e["label"]}
                                                      for e in applied_events if e.get("theme")])[-20:]

    # P6 observations and knowledge, P7 intelligence reports
    for f, cid in c.forget:
        res_state.knowledge.get(f, {}).pop(cid, None)
    searching = {f for f, od in orders.items() if "find_command" in (od.get("main_effort"), od.get("supporting_effort"))}
    obs_log = observe(world, res_state, res_state.date, days, weather["type"], random.Random(seed ^ 0x9E3779),
                      engaged_pairs(c.outcomes), flights=flights, searching=searching)
    if st.extended:
        I.plant(world, res_state, orders, random.Random(seed ^ 0x1F0))
    for f in obs_log:
        res_state.intel_reports[f] = rule_intel_report(world, res_state, f, obs_log[f])
    if agents is not None:
        agents.intel(world, res_state, obs_log)

    chronicle = write_chronicle(world, state, res_state, c, applied_events, orders)
    public_news: list[str] = []
    if agents is not None:
        ai = agents.chronicle(c, applied_events, {**orders, **{
            f: {"faction": f, "public_statements": d["public_statements"]} for f, d in minors.items()}})
        if ai:
            chronicle = ai["chronicle"]
            public_news = ai["public_news"][:3]
            for k in ai["key_moments"][:2]:
                if k not in c.key_moments:
                    c.key_moments.append(k)
        warnings.extend(agents.notes)
    artifacts = {
        "orders": orders, "minor_states": minors, "weather": weather, "events": applied_events, "outcomes": c.outcomes, "dice": c.dice,
        "chronicle": chronicle, "public_news": public_news, "key_moments": c.key_moments, "warnings": warnings,
        "tracks": c.tracks, "observations": obs_log, "intel": dict(res_state.intel_reports),
        "ops": [o.model_dump(mode="json") for o in ops],
    }
    return StepResult(state=res_state, artifacts=artifacts, key_moments=c.key_moments, warnings=warnings)


def _result(future, c: A.Ctx, who: str):
    """Answer of a parallel agent; a crash is reported and the rules take over."""
    if future is None:
        return None
    try:
        return future.result()
    except Exception as e:  # noqa: BLE001
        c.warnings.append(f"{who}: agent crashed: {type(e).__name__}: {e}")
        return None


def _objective_changes(c: A.Ctx, before: WorldState) -> None:
    for o in c.st.objectives.values():
        cell = c.world.cell_of(o.position.lat, o.position.lon)
        a, b = before.owner.get(cell), c.st.owner.get(cell)
        if a != b and b:
            c.key_moments.append(f"{o.name} passed from {a or 'no one'} to {b}")


def _prune_markers(c: A.Ctx, end: dt.datetime) -> None:
    """Drop markers long past their display time from the live state (they stay in earlier steps)."""
    for mid in list(c.st.markers):
        m = c.st.markers[mid]
        if not m.date:
            continue
        age = (end - parse_date(m.date)).total_seconds() / 86400
        ttl = (m.ttl_days or MARKER_TTL.get(m.type, 3)) * (0.5 + m.significance)
        if age > 3 * max(ttl, 1) and not m.key_moment:
            del c.st.markers[mid]


def diff_ops(a: WorldState, b: WorldState) -> list:
    """Map operations that turn state a into state b (entities, markers, ownership, control, objectives)."""
    ops: list = []
    for eid, e in b.entities.items():
        old = a.entities.get(eid)
        if old is None:
            ops.append(CreateEntity(op="create_entity", entity=e))
            continue
        if (old.position.lat, old.position.lon) != (e.position.lat, e.position.lon):
            ops.append(MoveEntity(op="move_entity", id=eid, position=e.position, path=e.path, activity=e.activity,
                                  destination=e.destination))
        fields = {}
        for k in ("activity", "near_anchor", "strength", "destination", "faction", "name", "parent", "base", "ammo", "cargo", "task", "unit_type"):
            nv, ov = getattr(e, k), getattr(old, k)
            if nv != ov:
                fields[k] = nv.model_dump() if hasattr(nv, "model_dump") else nv
        if fields:
            ops.append(UpdateEntity(op="update_entity", id=eid, fields=fields))
    for eid in a.entities:
        if eid not in b.entities:
            ops.append(RemoveEntity(op="remove_entity", id=eid))
    for mid, m in b.markers.items():
        if mid not in a.markers:
            ops.append(AddMarker(op="add_marker", marker=m))
    for mid in a.markers:
        if mid not in b.markers:
            ops.append(RemoveMarker(op="remove_marker", id=mid, reason="faded"))
    by_owner: dict[str | None, list[str]] = {}
    for cell in set(a.owner) | set(b.owner):
        if a.owner.get(cell) != b.owner.get(cell):
            by_owner.setdefault(b.owner.get(cell), []).append(cell)
    for owner, cells in by_owner.items():
        ops.append(SetOwner(op="set_owner", cells=sorted(cells), owner=owner, reason="ground changed hands"))
    by_ctl: dict[str, list[str]] = {}
    for cell in set(a.control) | set(b.control):
        if a.control.get(cell) != b.control.get(cell):
            by_ctl.setdefault(b.control.get(cell, "firm"), []).append(cell)
    for ctl, cells in by_ctl.items():
        ops.append(SetControl(op="set_control", cells=sorted(cells), control=ctl))
    for oid, o in b.objectives.items():
        if a.objectives.get(oid) and (a.objectives[oid].status, a.objectives[oid].repair_days) != (o.status, o.repair_days):
            ops.append(SetObjective(op="set_objective", id=oid, fields={"status": o.status, "repair_days": o.repair_days}))
    return ops


def write_chronicle(world: WorldBase, before: WorldState, after: WorldState, c: A.Ctx, events: list[dict], orders: dict) -> str:
    """Plain English staff-style summary (rule-based stand-in for the Chronicler agent)."""
    lines = [f"{after.date}: {c.weather['type']} weather ({c.weather['season']})."]
    battles = [o for o in c.outcomes if o["type"] == "battle"]
    strikes = [o for o in c.outcomes if o["type"] == "strike" and o["result"] == "hit"]
    if battles:
        lines += [o["text"] for o in battles]
    else:
        lines.append("No major ground engagements.")
    if strikes:
        lines.append(f"{len(strikes)} effective artillery or rocket strikes.")
    sk = [o for o in c.outcomes if o["type"] == "skirmish"]
    if sk:
        lines.append(f"{len(sk)} minor exchanges of fire along the line of contact.")
    lines += [o["text"] for o in c.outcomes if o["type"] in ("special", "neighbour", "disaster") and o["result"] not in ("secret", "miss", "empty_position", "ongoing", "replacements", "on_the_way", "no_source")]
    for ev in events:
        lines.append(ev.get("text", ev["label"]))
    for f, od in orders.items():
        att = sum(1 for o in od["orders"] if o["type"] == "attack")
        if att:
            lines.append(f"{after.factions[f].name} ordered {att} attack(s).")
    return " ".join(lines)
