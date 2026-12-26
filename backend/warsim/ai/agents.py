"""AI agents for one step: Leader + Staff of each side, the world (events), the minor states, and God (Judge of
battles, Adjudicator per active sector, intelligence officers, Chronicler). Allowed ids and places are written into
the JSON schema of every call, so a server that enforces the schema cannot answer with a wrong reference. Every
agent falls back to the rules when it fails, so a run never stops on AI errors."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..core.schemas import WorldState
from ..core.world import WorldBase, haversine_km
from ..engine.factions_rule import faction_orders as rule_orders
from ..engine.adjudicate import GOD_LOSS, day_factor
from ..engine.rules import COMBAT_TYPES, FIRE_RANGE, SPEED, enemies_of, unit_type
from ..engine import disasters
from ..engine import information as I
from ..engine import logistics as L
from ..engine import total_war as T
from ..engine.toll import correct
from ..engine.world_events import ACTION_TYPES, EFFECTS, EVENT_MARKERS, SEVERITY, THEMES, draw_slots, pick_minors, to_event
from . import prompts as P
from .llm import LLMResult, call_json

ROLES = ["faction.leader", "faction.staff", "faction.minor", "world.events", "god.judge", "god.adjudicator", "god.intel",
         "god.chronicler"]
SUPPLY_CRITICAL = 1.5   # days
MARCH_KM = 110          # places offered as march targets of a unit
OFFSET_KM = 15          # largest offset from a named place
DIRS = ["", "N", "NE", "E", "SE", "S", "SW", "W", "NW"]
MARKER_TYPES_AI = ["fire", "explosion", "refugees", "civilian_casualties", "destroyed_target", "accident", "weather", "other"]


def _s(t: str, **kw) -> dict:
    return {"type": "string", **kw}


def _enum(*v) -> dict:
    return {"type": "string", "enum": list(dict.fromkeys(v))}


def _obj(**props) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def _arr(items: dict) -> dict:
    return {"type": "array", "items": items}


NUM, INT = {"type": "number"}, {"type": "integer"}


def leader_schema(others: list[str], warheads: list[str] | None = None, may_give_up: bool = False, efforts: list[str] | None = None,
                  places: list[str] = (), insist: bool = False, supply: bool = False) -> dict:
    """warheads: total war rules, None on classic maps."""
    if warheads is not None:
        return _obj(assessment=_s(""), main_effort=_enum(*efforts), supporting_effort=_enum(*efforts), **({"supply_policy": _enum(*L.POLICIES)} if supply else {}), directives=_arr(_s("")),
                    information=_arr(_obj(to=_enum(I.ALL, *others), topic=_enum(*I.TOPICS), true={"type": "boolean"}, place=_enum("", *places), text=_s(""))),
                    diplomacy=_arr(_obj(to=_enum(*others), approach=_enum("message", "promise", "threat", "manipulate"), text=_s(""))),
                    war_decision=_enum("continue", "demand_surrender", *(["capitulate"] if may_give_up else [])),
                    release_warheads=_enum(*([] if insist else ["none"]), *warheads), notebook_update=_s(""))
    return _obj(assessment=_s(""), directives=_arr(_s("")), public_statements=_arr(_obj(medium=_s(""), text=_s(""))),
                diplomacy=_arr(_obj(to=_enum(*others), text=_s(""))), notebook_update=_s(""))


def staff_schema(options: dict[str, dict]) -> dict:
    """One required entry per unit; each unit can only choose what it can really do (see AIAgents._options)."""
    units = {}
    for uid, o in options.items():
        kinds = [_obj(type=_enum(*o["stay"]), objective=_s(""))] if o["stay"] else []
        if o["move"]:
            kinds.append(_obj(type=_enum("move"), objective=_s(""), target_anchor=_enum(*o["move"]), dir=_enum(*DIRS), km=NUM))
        for t in ("attack", "strike"):
            if o[t]:
                kinds.append(_obj(type=_enum(t), objective=_s(""), target_unit=_enum(*o[t])))
        kinds += _special_kinds(o)
        units[uid] = {"anyOf": kinds} if len(kinds) > 1 else kinds[0]
    return _obj(orders=_obj(**units))


def _special_kinds(o: dict) -> list[dict]:
    """Order types of the total war rules (engine.total_war.options)."""
    kinds, aim = [], _s("")
    for t in ("recon", "recruit", "send_team"):
        if o.get(t):
            kinds.append(_obj(type=_enum(t), objective=aim, target_place=_enum(*o[t])))
    if o.get("supply"):
        kinds.append(_obj(type=_enum("supply"), objective=aim, target_unit=_enum(*o["supply"])))
    for t in ("strike", "sabotage"):
        if o.get(t + "_objective"):
            kinds.append(_obj(type=_enum(t), objective=aim, target_objective=_enum(*o[t + "_objective"])))
    if o.get("sabotage"):
        kinds.append(_obj(type=_enum("sabotage"), objective=aim, target_unit=_enum(*o["sabotage"])))
    if o.get("area_objective"):
        kinds.append(_obj(type=_enum("strike"), objective=aim, warhead=_enum(o["warhead"]), target_objective=_enum(*o["area_objective"])))
    if o.get("area"):
        kinds.append(_obj(type=_enum("strike"), objective=aim, warhead=_enum(o["warhead"]), target_unit=_enum(*o["area"])))
    if o.get("rebase"):
        kinds.append(_obj(type=_enum("rebase"), objective=aim, target_base=_enum(*o["rebase"])))
    return kinds


def adj_schema(eids: list[str], units: list[str], places: list[str]) -> dict:
    return _obj(
        engagements=_obj(**{e: _obj(narrative=_s(""), casualty_factor=NUM) for e in eids}),
        markers=_arr(_obj(type=_enum(*MARKER_TYPES_AI), anchor=_enum(*places or ["(none)"]), dir=_enum(*DIRS), km=NUM,
                          label=_s(""), description=_s(""), civilian_casualties=INT)),
        unit_effects=_arr(_obj(unit_id=_enum(*units or ["(none)"]), morale_delta=NUM, supply_days_delta=NUM, vehicles_lost_pct=NUM, reason=_s(""))),
        sector_summary=_s(""), key_moment={"type": "boolean"}, key_moment_text=_s(""))


JUDGE_SCHEMA = _obj(reason=_s(""), winner=_enum("attacker", "defender"), attacker_loss_pct=NUM, defender_loss_pct=NUM, retreat_km=NUM)


def world_schema(slots: list[dict]) -> dict:
    return _obj(**{s["id"]: _obj(
        title=_s(""), description=_s(""), place=_enum(*s["places"]), marker=_enum(*EVENT_MARKERS),
        affected_unit=_enum(*([] if s["must_affect"] else [""]), *s["units"]),
        effect=_enum(*(x for x in EFFECTS if not s["must_affect"] or x not in ("none", "objective_damaged"))), severity=_enum(s["severity"]),
        affected_objective=_enum("", *s["objectives"]), civilian_casualties=INT) for s in slots})


def minor_schema(others: list[str], military: dict[str, list[str]] | None = None) -> dict:
    if military is not None:
        kinds = [_obj(type=_enum(*ACTION_TYPES), toward=_enum("", *others), objective=_enum(""), description=_s(""))]
        for k, v in military.items():
            site = k == "deploy_guard"
            kinds.append(_obj(type=_enum(k), toward=_enum(*(others if site or k == "withdraw" else v)), objective=_enum(*(v if site else [""])),
                              description=_s("")))
        return _obj(intent=_s(""), actions=_arr({"anyOf": kinds}), public_statement=_s(""), notebook_update=_s(""))
    return _obj(intent=_s(""), actions=_arr(_obj(type=_enum(*ACTION_TYPES), toward=_enum("", *others), description=_s(""))),
                public_statement=_s(""), notebook_update=_s(""))


INTEL_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["report"],
    "properties": {"report": _s("")},
}

_CHRON_HEADING = re.compile(r"^[\s*#_]*(CHRONICLE|PUBLIC[ _]NEWS|KEY[ _]MOMENTS)[\s*_]*(?::[\s*_]*|$)", re.I | re.M)


def split_chronicle(d: dict) -> dict:
    """Some models write the news and the key moments under headings into the text of the chronicle as well. The text
    keeps only the chronicle; what stood under the headings is used where the proper field is empty."""
    parts = _CHRON_HEADING.split(d["chronicle"])   # text, heading, text, heading, text ...
    out, story = dict(d), [parts[0].strip()]
    for head, text in zip(parts[1::2], parts[2::2]):
        k = head.lower().replace(" ", "_")
        if k == "chronicle":
            story.append(text.strip())
        elif not out[k]:
            out[k] = [x for x in (line.strip().lstrip("-*•").strip() for line in text.splitlines()) if x]
    out["chronicle"] = "\n\n".join(x for x in story if x) or d["chronicle"]
    return out


CHRON_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["chronicle", "public_news", "key_moments"],
    "properties": {"chronicle": _s(""), "public_news": {"type": "array", "items": _s("")},
                   "key_moments": {"type": "array", "items": _s("")}},
}


def _table(rows: list[list], header: list[str]) -> str:
    return "\n".join(["|".join(header)] + ["|".join(str(x) for x in r) for r in rows])


def _prose(text: str) -> str:
    """Narrative without schema leftovers such as "Key_moment: false" that small models append."""
    return re.sub(r"\s*\(?\b(key_moment|casualty_factor)\b.*$", "", text, flags=re.I | re.S).strip()


class AIAgents:
    """Hooks used by engine.step.run_step. `log` receives every LLMResult (stored in the campaign)."""

    def __init__(self, cfg: dict, meta: dict, log: Callable[[LLMResult], None], phase: Callable[[str], None] | None = None,
                 briefing: dict | None = None):
        self.cfg = cfg
        self.meta = meta
        self.briefing = briefing or {}
        self.log = log
        self.phase = phase or (lambda s: None)
        self.cost = 0.0
        self.notes: list[str] = []
        self.authors: dict[str, str] = {}

    def _log(self, r: LLMResult) -> None:
        self.cost += r.cost_usd
        self.log(r)

    # ---------------------------------------------------------------- shared context
    def _campaign_block(self, state: WorldState) -> str:
        cat = self.meta.get("catastrophe") or {}
        lines = [f"SCENARIO: {cat.get('name', '')}. {cat.get('summary', '').strip()}",
                 "STATES AND GROUPS:"]
        for f in state.factions.values():
            lines.append(f"- {f.id} {f.name} ({f.kind}): {f.description}")
        lines.append("WARS: " + ("; ".join(f"{a} vs {b}" for a, b in state.wars) or "none, the war is over"))
        if self.briefing.get("world"):
            lines.append("THE WORLD IN 2042 (briefing): " + self.briefing["world"])
        if self.briefing.get("why_war"):
            lines.append("WHY THIS WAR: " + self.briefing["why_war"])
        return "\n".join(lines)

    # ---------------------------------------------------------------- P1 faction orders
    def faction_orders(self, world: WorldBase, state: WorldState, days: float, prev_chronicle: str, rng,
                       skip: set[str] | None = None) -> dict:
        playable = sorted(f.id for f in state.factions.values() if f.playable and f.id not in (skip or set()))
        self.phase("P1 faction agents")
        with ThreadPoolExecutor(max_workers=max(1, len(playable))) as ex:
            futs = {f: ex.submit(self._one_faction, world, state, f, days, prev_chronicle) for f in playable}
            out = {}
            for f, fut in futs.items():
                try:
                    od = fut.result()
                except Exception as e:  # noqa: BLE001
                    od = None
                    self.notes.append(f"{f}: agent crashed: {e}")
                if od is None:
                    od = rule_orders(world, state, f, rng, days)
                    od["author"] = "rules (AI fallback)"
                out[f] = od
        return out

    @staticmethod
    def _messages(state: WorldState, f: str) -> str:
        rows = [m for m in state.messages if m.get("to") == f][-8:]
        return "\n".join(f"- {m['date']} from {m['from']} ({m['channel']}): {m['text']}" for m in rows) or "(none)"

    @staticmethod
    def _named_places(world: WorldBase, own, known) -> list[dict]:
        """Places that appear in the locations of units and contacts: the directives refer to them."""
        texts = [e.near_anchor or "" for e in own] + [world.describe(k.position.lat, k.position.lon) for k in known]
        names = dict.fromkeys(t.split(" of ")[-1].lower() for t in texts)
        return [world.by_name[n] for n in names if n in world.by_name]

    @staticmethod
    def _options(world: WorldBase, state: WorldState, own: dict, known: dict, places: list[str], days: float,
                 warhead: str | None = None, efforts: set[str] = frozenset(), policy: str = "staff_decides") -> tuple[dict[str, dict], str]:
        """What every unit can really do this turn, with distances worked out by code (models guess them badly)."""
        opts, rows = {}, []
        named = [p["name"] for p in AIAgents._named_places(world, own.values(), known.values())]
        f = next(iter(own.values())).faction if own else ""
        behind = T.enemy_places(world, state, f) if state.extended else []
        # a third of the ground units (those nearest to the high command) may guard the rear, the others go where the enemy is
        ground = [u for u in own.values() if unit_type(u, state) in COMBAT_TYPES and not u.base]
        home = next(iter(T.commands(state, f)), None) if state.extended else None
        ground.sort(key=lambda u: haversine_km(u.position.lat, u.position.lon, home.position.lat, home.position.lon) if home else 0)
        forward = {u.id for u in ground[len(ground) // 3:]} if state.extended and (T.level(state, f) or efforts & T.GROUND_EFFORTS) else set()
        for u in own.values():
            x = T.options(world, state, f, u, known, behind)
            if x is not None:
                x["move"] = named[:25] if x["march"] else []
                x["attack"] = []
                reachable = list(x["strike"]), list(x["strike_objective"])
                T.narrow(state, u, x, known, efforts)
                x["warhead"] = warhead
                if warhead and unit_type(u, state) in ("missile_medium", "missile_long"):
                    x["area"] = T.area_targets(world, state, f, warhead, reachable[0], known)
                    x["area_objective"] = [] if x["area"] else T.area_targets(world, state, f, warhead, reachable[1], known)
                    if x["area"] or x["area_objective"]:   # the first unit that can fires the released warhead
                        x.update(stay=[], move=[], strike=[], strike_objective=[])
                        warhead = None
                opts[u.id] = x
                can = "; ".join(f"{k.replace('_objective', ' objective')}: {', '.join(x[k][:8])}" for k in (
                    "strike", "strike_objective", "recon", "sabotage", "sabotage_objective", "recruit", "send_team") if x[k])
                rows.append([u.id, "-", (can or "nothing special now") + (f" ({u.ammo} sorties or missiles ready)" if u.ammo is not None else ""), "ok"])
                continue
            t = unit_type(u, state)
            if u.kind == "person":
                opts[u.id] = {"stay": ["hold"], "move": [], "attack": [], "strike": []}
                continue
            if u.base:
                opts[u.id] = {"stay": ["hold"], "move": [], "attack": [], "strike": []}   # in reserve; engine/reserves.py calls it up
                continue
            near = sorted((haversine_km(u.position.lat, u.position.lon, k.position.lat, k.position.lon), k.id) for k in known.values()
                          if not state.extended or k.kind != "person" and k.error_km <= 40)
            reach = SPEED.get(t, 25) * max(days, 1) * 1.2 + 10
            o = {"stay": ["hold", "defend", "resupply"], "move": named + [p["name"] for d, p in sorted(
                ((haversine_km(u.position.lat, u.position.lon, p["lat"], p["lon"]), p) for p in map(world.place, places)),
                key=lambda x: x[0]) if d <= max(MARCH_KM, reach)][:45],
                 "attack": [i for d, i in near if d <= reach][:8] if t in COMBAT_TYPES else [],
                 "strike": [i for d, i in near if d <= FIRE_RANGE[t]][:8] if t in FIRE_RANGE else []}
            opts[u.id] = o
            can = "; ".join(f"{k}: {', '.join(o[k])}" for k in ("attack", "strike") if o[k]) or "no contact close enough to attack or strike"
            if u.id in forward and not o["attack"] and u.strength.supply_days >= 3 and u.strength.morale >= 0.3:
                goals = T.march_goals(world, state, f, u, known, behind)
                if goals:
                    o.update(stay=[], move=goals)
                    can = "far from the front and needed there: must march"
            rows.append([u.id, ", ".join(f"{i} {d:.0f} km" for d, i in near[:3]) or "none", can,
                         L.note(state, u) if state.extended else "SUPPLY CRITICAL" if u.strength.supply_days < SUPPLY_CRITICAL else "ok"])
        if state.extended:
            columns = L.narrow(state, own, opts, policy)
            rows = [r for r in rows if r[0] not in {c[0] for c in columns}] + columns
            for r in rows:   # the table must not offer what the policy has just ruled out
                o = opts[r[0]]
                if r[2].startswith("attack:") and not o["attack"]:
                    r[2] = "no attack without supplies" + (f"; strike: {', '.join(o['strike'])}" if o["strike"] else "")
        return opts, _table(rows, ["unit", "nearest contacts", "possible", "supply"])

    def _situation(self, world: WorldBase, state: WorldState, f: str, prev_chronicle: str) -> tuple[str, dict, dict, list[str]]:
        enemies = enemies_of(state, f)
        own = [e for e in state.entities.values() if e.faction == f and e.activity != "destroyed" and not e.off_map_region]
        # only this side's own knowledge (design 2.5): contacts with confidence and age, possibly false
        known = [k for k in state.knowledge.get(f, {}).values() if k.faction in enemies and k.confidence >= 0.15]
        known.sort(key=lambda k: -k.confidence)
        own_rows = [[e.id, e.name, unit_type(e, state), e.echelon, e.near_anchor, e.activity, e.strength.personnel,
                     e.strength.vehicles, round(e.strength.morale, 2), e.strength.supply_days] for e in own]
        foe_rows = [[k.id, k.name, k.unit_type or "unknown", world.describe(k.position.lat, k.position.lon),
                     f"±{k.error_km:.0f} km", f"~{k.est_personnel} personnel" if k.est_personnel else "?",
                     f"{k.confidence:.0%}", k.last_seen, k.method] for k in known[:40]]
        # places: important places near own forces and the line of contact
        pts = [(e.position.lat, e.position.lon) for e in own + known]
        places = []
        for p in world.gazetteer:
            if p["type"] not in ("city", "town") or p.get("importance", 0) < 0.4:
                continue
            d = min((haversine_km(p["lat"], p["lon"], a, b) for a, b in pts), default=1e9)
            if d <= 70:
                places.append((d, p))
        places.sort(key=lambda x: (-x[1].get("importance", 0), x[0]))
        def held(p: dict) -> str:
            o = state.owner.get(world.cell_of(p["lat"], p["lon"]))
            return state.factions[o].short if o in state.factions else "-"
        # places named in unit, contact and objective locations come first: the agents talk about them
        named = self._named_places(world, own, known)
        listed = {p["name"]: p for p in named + [p for _, p in places[:70]]}
        place_rows = [[n, held(p)] for n, p in listed.items()]
        obj_rows = [[f"{o.id} {o.name}" if state.extended else o.name, o.kind, o.status, state.owner.get(world.cell_of(o.position.lat, o.position.lon), "-"),
                     world.describe(o.position.lat, o.position.lon)] for o in state.objectives.values()
                    if not state.extended or state.owner.get(world.cell_of(o.position.lat, o.position.lon)) in {f, *enemies}]
        text = (f"DATE: {state.date}\nYOU ARE: {state.factions[f].name} ({f}). ENEMIES: {', '.join(sorted(enemies)) or 'none'}\n"
                f"YOUR NOTEBOOK (your own plan from earlier turns): {state.notebooks.get(f, '(empty: first turn)')}\n"
                f"LAST TURN (public chronicle): {prev_chronicle or '(start of the war)'}\n"
                f"MESSAGES YOU RECEIVED:\n{self._messages(state, f)}\n"
                f"YOUR INTELLIGENCE REPORT: {state.intel_reports.get(f, '(none)')}\n\n"
                f"OWN UNITS:\n{_table(own_rows, ['id', 'name', 'type', 'echelon', 'location', 'activity', 'personnel', 'vehicles', 'morale', 'supply_days'])}\n\n"
                f"KNOWN ENEMY UNITS (your contacts; positions are estimates, old or low-confidence contacts may be wrong or false):\n"
                f"{_table(foe_rows, ['contact', 'name', 'type', 'location', 'uncertainty', 'estimate', 'confidence', 'last seen', 'source']) if foe_rows else '(none reported)'}\n\n"
                f"{disasters.block(world, state)}"
                f"OBJECTIVES:\n{_table(obj_rows, ['name', 'kind', 'status', 'held by', 'location'])}\n\n"
                f"PLACES (use these names):\n{_table(place_rows, ['name', 'held by'])}")
        return text, {e.id: e for e in own}, {k.id: k for k in known}, [r[0] for r in place_rows]

    def _one_faction(self, world: WorldBase, state: WorldState, f: str, days: float, prev_chronicle: str) -> dict | None:
        situation, own, known, places = self._situation(world, state, f, prev_chronicle)
        static = P.FICTION
        campaign = self._campaign_block(state)
        fname = state.factions[f].name
        card = next((c["text"] for c in self.briefing.get("factions", []) if c["id"] == f), "")
        total = state.extended
        stand = "\n\n" + T.briefing_block(world, state, f) + "EFFORTS YOU CAN CHOOSE:\n" + "\n".join(
            f"- {e}: {T.EFFORTS[e]}" for e in T.efforts(state, f)) + "\n\n" + I.leader_block(state, f) if total else ""
        role = P.LEADER.format(faction_name=fname) + (P.LEADER_TOTAL if total else "") + (f"\nYOUR STATE (briefing): {card}" if card else "")
        lead = call_json(self.cfg, "faction.leader", [static, campaign, role],
                         situation + stand + f"\n\nTASK: Give your directives for the next {days:g} day(s).", leader_schema(
                             [x for x in state.factions if x != f], T.may_use(state, f) if total else None, bool(T.reasons_to_capitulate(world, state, f)), T.efforts(state, f), places[:40], total and bool(T.last_resort(state, f)), total and bool(L.block(world, state, f))),
                         faction=f, log=self._log)
        directives = lead.data if lead.ok else {"assessment": "", "directives": ["Hold the line and keep forces supplied."],
                                                  "public_statements": [], "diplomacy": [], "notebook_update": ""}
        warhead = directives.get("release_warheads", "none")
        chosen = {directives.get(k) or T.efforts(state, f)[0] for k in ("main_effort", "supporting_effort")} if total else set()
        policy = directives.get("supply_policy") or "staff_decides"
        options, option_table = self._options(world, state, own, known, places, days, warhead if warhead != "none" else None, chosen, policy)
        fit = [i for i, u in own.items() if options[i]["attack"] and u.strength.morale > 0.45 and u.strength.fatigue < 0.6
               and (u.strength.supply_days >= (L.LOW if total else SUPPLY_CRITICAL) or total and policy == "push_on")] if chosen & T.GROUND_EFFORTS else []
        for i in fit:   # an offensive is not a march: these units attack, or defend where the leader is less resolute
            options[i].update(move=[], stay=[] if "general_offensive" in chosen else ["defend"])
        ground = [f"{i} -> {options[i]['attack'][0]}" for i in fit]
        if total:
            option_table += (f"\n\nMAIN EFFORT: {directives.get('main_effort')}. SUPPORTING EFFORT: {directives.get('supporting_effort')}. SUPPLY POLICY: {policy} ({L.POLICIES[policy]})."
                             + (f"\nFIT TO ATTACK (unit -> nearest contact): {'; '.join(ground)}" if ground else ""))
        # units with nothing to decide (bases, leaders) get their order without asking
        idle = {i: o["stay"][0] for i, o in options.items() if total and len(o["stay"]) == 1 and not any(
            o.get(k) for k in ("move", "attack", "strike", "strike_objective", "recon", "sabotage", "sabotage_objective", "recruit", "send_team", "rebase", "supply"))}
        options = {i: o for i, o in options.items() if i not in idle}
        staff_task = (situation + "\n\nLEADER'S DIRECTIVES:\n" + json.dumps(
            {k: directives.get(k) for k in ("assessment", "directives")}, ensure_ascii=False)
            + f"\n\nOPTIONS (computed, reliable):\n{option_table}"
            + f"\n\nTASK: Write one order for each unit in {'OPTIONS' if total else 'OWN UNITS'} for the next {days:g} day(s).")
        staff = call_json(self.cfg, "faction.staff", [static, campaign, P.STAFF.format(faction_name=fname) + (P.STAFF_TOTAL if total else "")], staff_task,
                          staff_schema(options), faction=f, log=self._log)
        if not staff.ok:
            self.notes.append(f"{f}: staff agent failed: {staff.error}")
            return None
        orders, n = [], 0
        for uid, o in [*staff.data["orders"].items(), *((i, {"type": s, "objective": "Stay in place"}) for i, s in idle.items())]:
            target, tid = None, o.get("target_unit")
            if o["type"] == "supply":   # a unit of the own side
                target = None
            elif tid:   # a contact: aim at its believed position
                target = {"lat": known[tid].position.lat, "lon": known[tid].position.lon}
            elif o.get("target_place"):
                target = {"anchor": o["target_place"]}
            elif o["type"] == "move":
                target = {"anchor": world.place(o["target_anchor"])["name"]}
                if o["dir"] and o["km"] > 0:
                    near = {**target, "dir": o["dir"], "km": min(float(o["km"]), OFFSET_KM)}
                    if world.base_terrain(world.cell_of(*world.resolve(near))) not in ("sea", "lake"):
                        target = near
            n += 1
            orders.append({"id": f"{f}-o{n:02d}", "issuer": f"{f}-staff", "recipients": [uid], "type": o["type"],
                           "objective": o["objective"], "target": target, "target_unit": tid or None,
                           "timing": "", "means": "", "conditions": "", "transmission": "radio_encrypted",
                           **{k: o[k] for k in ("target_objective", "target_base", "warhead") if o.get(k)}})
        if not orders:
            return None
        self.authors[f] = f"{staff.provider}:{staff.model}"
        return {"faction": f, "period": {"from": state.date, "days": days}, "orders": orders,
                "communications": [{"from": f, "to": d["to"], "channel": "diplomatic", "text": d["text"],
                                    **({"approach": d["approach"]} if d.get("approach") else {})}
                                   for d in directives.get("diplomacy", [])][:3 if total else 2],
                **({"war_decision": directives.get("war_decision", "continue")} if total else {}),
                "public_statements": [{"by": f, "medium": s["medium"], "text": s["text"]}
                                      for s in directives.get("public_statements", [])][:2],
                **({"information": I.items({"faction": f, "information": directives.get("information", [])})} if total else {}),
                "directives": directives.get("directives", []), "assessment": directives.get("assessment", ""),
                **({k: directives.get(k) for k in ("main_effort", "supporting_effort", "supply_policy") if directives.get(k)} if total else {}),
                "intel_requests": [], "notebook_update": directives.get("notebook_update", "")[:1500],
                "author": f"ai ({staff.model})"}

    # ---------------------------------------------------------------- P1 the world and the minor states
    def world_events(self, world: WorldBase, state: WorldState, days: float, weather: dict, prev_chronicle: str, rng) -> list[dict] | None:
        """Events nobody controls. Code draws subject and area, the agent invents the event. None = use the event table."""
        slots = draw_slots(world, state, days, rng)
        if not slots:
            return []
        blocks = []
        for s in slots:
            units = "; ".join(f"{u} {state.entities[u].name} ({state.entities[u].faction}, {state.entities[u].activity}, "
                              f"{state.entities[u].near_anchor})" for u in s["units"]) or "none"
            objs = "; ".join(f"{o} {state.objectives[o].name} ({state.objectives[o].kind})" for o in s["objectives"]) or "none"
            held = ", ".join(f"{p} ({state.owner.get(world.cell_of(world.place(p)['lat'], world.place(p)['lon']), 'nobody')})" for p in s["places"])
            blocks.append(f"{s['id']}: subject = {THEMES[s['theme']]}\n  places (held by): {held}\n  units near: {units}{' (choose one; the event must affect it)' if s['must_affect'] else ''}\n  objectives near: {objs}\n  severity: {s['severity']}")
        recent = "; ".join(e["title"] for e in state.recent_events[-12:]) or "none"
        user = (f"DATE: {state.date}, next {days:g} day(s). SEASON: {weather['season']}. WEATHER: {weather['type']}.\n"
                f"LAST TURN: {prev_chronicle or '(start of the war)'}\nRECENT EVENTS (do not repeat): {recent}\n{disasters.block(world, state)}\nSLOTS:\n"
                + "\n".join(blocks) + "\n\nTASK: write one event for each slot.")
        r = call_json(self.cfg, "world.events", [P.FICTION, self._campaign_block(state), P.WORLD], user, world_schema(slots), log=self._log)
        if not r.ok:
            self.notes.append(f"world agent failed, events come from the table: {r.error[:200]}")
            return None
        self.authors["world"] = f"{r.provider}:{r.model}"
        return [to_event(world, state, s, r.data[s["id"]]) for s in slots]

    def minor_states(self, world: WorldBase, state: WorldState, days: float, prev_chronicle: str, rng) -> dict[str, dict]:
        """A few states outside the war act each turn: trade, aid, diplomacy, pressure."""
        campaign = self._campaign_block(state)

        def one(f: str) -> tuple[str, LLMResult]:
            fac = state.factions[f]
            total = f in state.influence
            others = [x for x in state.factions if x != f]
            user = (f"DATE: {state.date}, next {days:g} day(s).\nLAST TURN (public chronicle): {prev_chronicle or '(start of the war)'}\n"
                    f"YOUR NOTEBOOK: {state.notebooks.get(f, '(empty: first turn)')}\nMESSAGES YOU RECEIVED:\n{self._messages(state, f)}\n\n"
                    + (f"YOUR INTERESTS\n{T.neighbour_block(world, state, f)}\n{I.claims_block(state, f)}\n" if total else "") +
                    f"TASK: decide for {fac.name} ({f}).")
            return f, call_json(self.cfg, "faction.minor", [P.FICTION, campaign, P.MINOR.format(faction_name=fac.name, description=fac.description) + (P.MINOR_TOTAL if total else "")],
                                user, minor_schema(others, T.neighbour_options(world, state, f)) if total else minor_schema(others), faction=f, log=self._log)
        out = {}
        urgent = {f for f in state.influence if T.threats(world, state, f) or T.recent_incidents(state, f)} if state.extended else set()
        with ThreadPoolExecutor(max_workers=4) as ex:
            for f, r in ex.map(one, pick_minors(state, days, rng, urgent)):
                if not r.ok:
                    self.notes.append(f"{f}: minor state agent failed: {r.error[:200]}")
                    continue
                d = r.data
                out[f] = {"intent": d["intent"], "actions": [a for a in d["actions"] if a["type"] != "nothing" and a["toward"]][:2], "notebook_update": d["notebook_update"][:1200],
                          "public_statements": [{"by": f, "medium": "statement", "text": d["public_statement"]}] if d["public_statement"] else [],
                          "author": f"ai ({r.model})"}
        return out

    # ---------------------------------------------------------------- P3 God decides the battles
    def judge_battles(self, c, facts: list[dict]) -> dict[str, dict]:
        """facts: engine.adjudicate._verdicts. The engine checks the limits; a missing answer leaves the dice in charge."""
        self.phase(f"P3 God decides {len(facts)} battle(s)")
        dayk = day_factor(c.days)
        lim = {k: f"{a * dayk:.1f} to {b * dayk:.1f}" for k, (a, b) in GOD_LOSS.items()}

        def row(e) -> list:
            s = e.strength
            return [e.name, e.faction, unit_type(e, c.st), e.activity, s.personnel, s.vehicles, round(s.morale, 2), round(s.fatigue, 2), s.supply_days]

        def one(x: dict) -> tuple[str, LLMResult]:
            d = x["defender"]
            head = ["name", "side", "type", "activity", "personnel", "vehicles", "morale", "fatigue", "supply_days"]
            user = (f"DATE: {c.date}. DURATION: {c.days:g} day(s). WEATHER: {c.weather['type']}. "
                    f"PLACE: {c.world.describe(d.position.lat, d.position.lon)}. TERRAIN: {x['terrain']}.\n"
                    f"ATTACKER:\n{_table([row(a) for a in x['attackers']], head)}\nDEFENDER:\n{_table([row(d)], head)}\n"
                    f"DEFENDER'S SUPPORT WITHIN 12 KM: {', '.join(e.name for e in x['support']) or 'none'}\n"
                    f"CHANCE OF THE ATTACKER: {x['p']:.0%}. DICE ROLL: {x['roll']:.0%} (the dice favour the "
                    f"{'attacker' if x['roll'] < x['p'] else 'defender'}).\n"
                    f"LIMITS: loss of the winner {lim['winner']} percent, loss of the loser {lim['loser']} percent.\nTASK: decide this battle.")
            return x["id"], call_json(self.cfg, "god.judge", [P.FICTION, P.JUDGE], user, JUDGE_SCHEMA, log=self._log)
        out = {}
        with ThreadPoolExecutor(max_workers=4) as ex:
            for tid, r in ex.map(one, facts):
                if r.ok:
                    out[tid] = r.data
                else:
                    self.notes.append(f"God could not decide the battle of {tid}, the dice decided: {r.error[:200]}")
        return out

    # ---------------------------------------------------------------- P3 adjudication per sector
    def adjudicate(self, c) -> None:
        """c: engine.adjudicate.Ctx after the mechanics. Applies bounded AI adjustments to c.st in place."""
        events = [o for o in c.outcomes if o["type"] == "battle" or (o["type"] == "strike" and o["result"] == "hit")]
        if not events:
            return
        sectors: list[list[dict]] = []
        for o in events:
            for s in sectors:
                if haversine_km(*o["pos"], *s[0]["pos"]) <= 40:
                    s.append(o)
                    break
            else:
                sectors.append([o])
        self.phase(f"P3 God adjudicator ({len(sectors)} sector(s))")
        static = P.FICTION
        campaign = self._campaign_block(c.st)
        with ThreadPoolExecutor(max_workers=min(4, len(sectors))) as ex:
            results = list(ex.map(lambda s: self._sector(c, s, static, campaign), sectors))
        for sec, res in zip(sectors, results):
            if res and res.ok:
                self._apply_adjudication(c, sec, res.data)

    def _sector(self, c, sec: list[dict], static: str, campaign: str) -> LLMResult:
        lines = []
        for i, o in enumerate(sec):
            o["eid"] = f"E{i + 1}"
            units = ", ".join(f"{uid} {c.st.entities[uid].name} ({c.st.entities[uid].faction}) lost {n}"
                              for uid, n in o.get("unit_losses", {}).items() if uid in c.st.entities)
            ids = [u for u in o["units"] if u in c.st.entities]
            sides = [f"{c.st.entities[u].name} ({c.st.entities[u].faction})" for u in ids]
            lines.append(f"{o['eid']}: {o['type']}{' by ' + o['kind'].replace('_', ' ') if o.get('kind') else ''} near {o.get('place', '')}; {'attacker' if o['type'] == 'battle' else 'firing unit'}: "
                         f"{', '.join(sides[:-1])}; {'defender' if o['type'] == 'battle' else 'hit unit'}: {sides[-1]}; result {o['result']}"
                         + (f" because: {o['reason']}" if o.get("reason") else "") + "; "
                         f"engine text: {o['text']} Units and casualties: {units or 'none'}")
        uid_all = {u for o in sec for u in o.get("unit_losses", {})}
        unit_rows = [[u, c.st.entities[u].name, c.st.entities[u].faction, unit_type(c.st.entities[u], c.st),
                      c.st.entities[u].strength.personnel, round(c.st.entities[u].strength.morale, 2), c.st.entities[u].strength.supply_days]
                     for u in sorted(uid_all) if u in c.st.entities]
        lat, lon = sec[0]["pos"]
        terr = c.world.terrain_at(c.world.cell_of(lat, lon), c.st.terrain)
        near_places = sorted((p for p in c.world.gazetteer if p["type"] in ("city", "town")
                              and haversine_km(p["lat"], p["lon"], lat, lon) < 35), key=lambda p: -p.get("importance", 0))[:25]
        user = (f"DATE: {c.date}. WEATHER: {c.weather['type']}. TERRAIN AT SECTOR: {terr}. SECTOR CENTRE: {c.world.describe(lat, lon)}\n"
                f"ENGAGEMENTS:\n" + "\n".join(lines) + "\n\nUNITS IN SECTOR (after engine casualties):\n"
                + _table(unit_rows, ["id", "name", "faction", "type", "personnel", "morale", "supply_days"])
                + "\n\nPLACES NEAR THE SECTOR (for markers): " + ", ".join(p["name"] for p in near_places)
                + "\n\nTASK: adjudicate this sector. Use the engagement ids E1, E2, ... and unit ids from the table.")

        return call_json(self.cfg, "god.adjudicator", [static, campaign, P.ADJUDICATOR], user,
                         adj_schema([o["eid"] for o in sec], sorted(uid_all), [p["name"] for p in near_places]), log=self._log)

    def _apply_adjudication(self, c, sec: list[dict], d: dict) -> None:
        by_id = {o["eid"]: o for o in sec}
        for eid, e in d["engagements"].items():
            o = by_id[eid]
            # God has already set the losses of a battle he decided
            f = 1.0 if o.get("decided_by") == "god" else max(0.7, min(1.3, float(e["casualty_factor"])))
            for uid, lost in list(o.get("unit_losses", {}).items()):
                ent = c.st.entities.get(uid)
                if not ent or not lost:
                    continue
                delta = int(round(lost * (f - 1)))
                had = ent.strength.personnel
                ent.strength.personnel = max(0, had - delta)
                correct(c, o, uid, "men", had - ent.strength.personnel)
                o["unit_losses"][uid] = lost + delta
            o["mechanics"] = o["text"]
            o["text"] = _prose(e["narrative"])[:600] or o["text"]
            o["casualty_factor"] = f
            m = c.st.markers.get(o.get("marker", ""))
            if m:
                total = sum(o["unit_losses"].values())
                m.description = o["text"]
                if m.type == "battle" and total:
                    m.casualties = {"kia": total // 4, "wia": total - total // 4}
        for u in d["unit_effects"][:3]:
            ent = c.st.entities.get(u["unit_id"])
            if not ent:
                continue
            s = ent.strength
            s.morale = min(1.0, max(0.05, s.morale + max(-0.1, min(0.1, float(u["morale_delta"])))))
            s.supply_days = round(max(0.0, s.supply_days + max(-2.0, min(2.0, float(u["supply_days_delta"])))), 2)
            had = s.vehicles
            s.vehicles = max(0, int(had * (1 - max(0.0, min(5.0, float(u["vehicles_lost_pct"]))) / 100)))
            last = next((o for o in reversed(sec) if any(r.get("unit") == ent.id and r["what"] == "vehicles" for r in o.get("toll") or [])), None)
            if last:
                correct(c, last, ent.id, "vehicles", had - s.vehicles)
            c.outcomes.append({"type": "friction", "result": "effect", "units": [ent.id], "text": f"{ent.name}: {u['reason']}"})
        lat0, lon0 = sec[0]["pos"]
        for m in d["markers"][:3]:
            try:
                lat, lon = c.world.resolve({"anchor": m["anchor"], **({"dir": m["dir"], "km": min(float(m["km"]), 25)} if m["dir"] else {})})
            except ValueError:
                continue
            if haversine_km(lat, lon, lat0, lon0) > 45:
                continue
            kw = {"casualties": {"civilian": int(m["civilian_casualties"])}} if m["civilian_casualties"] > 0 else {}
            c.marker(m["type"], m["label"][:80] or m["type"], lat, lon, significance=0.4, description=m["description"][:400],
                     visible_to_public=m["type"] in ("refugees", "civilian_casualties", "fire"), **kw)
        c.outcomes.append({"type": "sector", "result": "summary", "units": [], "pos": [lat0, lon0], "text": d["sector_summary"][:600]})
        if d["key_moment"] and d["key_moment_text"]:
            c.key_moments.append(d["key_moment_text"][:300])

    # ---------------------------------------------------------------- P7 intelligence reports
    def intel(self, world: WorldBase, st: WorldState, obs_log: dict) -> None:
        """One report per side from its own knowledge only; replaces the rule-based summary when it works."""
        self.phase("P7 intelligence officers")
        sides = [f for f in obs_log if st.knowledge.get(f)]

        def one(f: str):
            kn = sorted((k for k in st.knowledge[f].values() if k.confidence >= 0.15), key=lambda k: -k.confidence)[:30]
            rows = [[k.id, k.name, k.unit_type or "unknown", world.describe(k.position.lat, k.position.lon), f"±{k.error_km:.0f} km",
                     k.est_personnel or "?", f"{k.confidence:.0%}", k.last_seen, k.method] for k in kn]
            lost = sum(1 for o in obs_log[f] if not o.get("delivered"))
            user = (f"DATE: {st.date}. SIDE: {st.factions[f].name}.\nCONTACTS ON RECORD (your side's knowledge only):\n"
                    + _table(rows, ["contact", "name", "type", "location", "uncertainty", "personnel", "confidence", "last seen", "source"])
                    + f"\nObservations that did not reach headquarters this turn: {lost}.\n"
                    "TASK: write the intelligence summary for your leadership: where the enemy main forces probably are, "
                    "what they may intend, which contacts are doubtful (old, single source, low confidence), and what to "
                    "reconnoitre next. Max 150 words. Use contact ids.")
            r = call_json(self.cfg, "god.intel", [P.FICTION, P.INTEL.format(faction_name=st.factions[f].name)], user,
                          INTEL_SCHEMA, faction=f, log=self._log)
            return f, r

        if not sides:
            return
        with ThreadPoolExecutor(max_workers=len(sides)) as ex:
            for f, r in ex.map(one, sides):
                if r.ok and r.data.get("report"):
                    st.intel_reports[f] = r.data["report"][:1500]

    # ---------------------------------------------------------------- P8 chronicle
    def chronicle(self, c, events: list[dict], orders: dict) -> dict | None:
        self.phase("P8 chronicler")
        outs = [f"- {o['type']}: {o['text']}" for o in c.outcomes if o["type"] in ("battle", "strike", "sector", "friction", "skirmish", "diplomacy", "special", "neighbour", "disaster")
                and o["result"] not in ("secret", "ongoing", "replacements", "on_the_way", "no_source")]
        evs = [f"- {e.get('text', e['label'])}" for e in events]
        stmts = [f"- {od['faction']} ({s['medium']}): {s['text']}" for od in orders.values() for s in od.get("public_statements", [])]
        stmts += [f"- {f} (public claim, not verified): {i['text']}" for f, od in orders.items() for i in od.get("information", []) if i["to"] == I.ALL]
        outs += [f"- {o['type']}: {o['text']}" for o in c.outcomes if o["type"] == "information" and o["result"] == "exposed"]
        user = (f"DATE: {c.date}. WEATHER: {c.weather['type']} ({c.weather['season']}).\nRESULTS:\n" + ("\n".join(outs) or "- no fighting")
                + "\nEVENTS:\n" + ("\n".join(evs) or "- none") + "\nPUBLIC STATEMENTS BY THE SIDES:\n" + ("\n".join(stmts) or "- none")
                + "\nKEY MOMENTS FOUND BY THE ENGINE:\n" + ("\n".join(f"- {k}" for k in c.key_moments) or "- none")
                + "\n\nTASK: write the chronicle of this turn.")
        r = call_json(self.cfg, "god.chronicler", [P.FICTION, P.CHRONICLER], user, CHRON_SCHEMA, log=self._log)
        return split_chronicle(r.data) if r.ok else None

    def final_report(self, state: WorldState, facts: str, others: list[str]) -> dict | None:
        """The report after a capitulation (warsim.final_report)."""
        self.phase("final report")
        texts = ("title", "how_it_ended", "why_lost", "road", "why_won", "losses", "weapons", "aftermath")
        schema = {"type": "object", "additionalProperties": False, "required": [*texts, "others"],
                  "properties": {**{k: _s("") for k in texts},
                                 "others": {"type": "array", "maxItems": max(1, len(others)), "items": {
                                     "type": "object", "additionalProperties": False, "required": ["faction", "text"],
                                     "properties": {"faction": _s("", enum=others) if others else _s(""), "text": _s("")}}}}}

        def check(d: dict) -> list[str]:
            return [f"'{k}' is empty" for k in texts if not d[k].strip()]

        user = self._campaign_block(state) + "\n\n" + facts + "\n\nTASK: write the final report of the war."
        r = call_json(self.cfg, "god.chronicler", [P.FICTION, P.FINAL_REPORT], user, schema, validate=check, log=self._log, max_tokens=5000)
        if not r.ok:
            self.notes.append(f"final report: the AI did not answer ({r.error[:200]}), written by the rules")
            return None
        seen: set[str] = set()
        r.data["others"] = [o for o in r.data["others"] if o["faction"] in others and not (o["faction"] in seen or seen.add(o["faction"]))]
        return r.data
