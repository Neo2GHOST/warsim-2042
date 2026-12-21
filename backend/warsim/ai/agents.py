"""AI agents for one step (M3): faction Leader + Staff (orders), God Adjudicator (per active sector) and
Chronicler. Every agent falls back to the rule-based stand-in when it fails, so a run never stops on AI errors."""
from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..core.schemas import LatLon, Marker, WorldState
from ..core.world import WorldBase, haversine_km
from ..engine.factions_rule import faction_orders as rule_orders
from ..engine.rules import enemies_of, unit_type
from . import prompts as P
from .llm import LLMResult, call_json

ORDER_TYPES = ["hold", "defend", "move", "attack", "strike", "resupply"]
DIRS = ["", "N", "NE", "E", "SE", "S", "SW", "W", "NW"]
SENSOR_KM = 45          # M3 primitive fog of war: enemies within this distance of own units are known
MARKER_TYPES_AI = ["fire", "explosion", "refugees", "civilian_casualties", "destroyed_target", "accident", "weather", "other"]


def _s(t: str, **kw) -> dict:
    return {"type": "string", **kw}


LEADER_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["assessment", "directives", "public_statements", "diplomacy", "notebook_update"],
    "properties": {
        "assessment": _s(""),
        "directives": {"type": "array", "items": _s("")},
        "public_statements": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                              "required": ["medium", "text"], "properties": {"medium": _s(""), "text": _s("")}}},
        "diplomacy": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                      "required": ["to", "text"], "properties": {"to": _s(""), "text": _s("")}}},
        "notebook_update": _s(""),
    },
}

STAFF_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["orders"],
    "properties": {"orders": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["unit_id", "type", "objective", "target_anchor", "dir", "km", "target_unit", "conditions"],
        "properties": {
            "unit_id": _s(""), "type": {"type": "string", "enum": ORDER_TYPES}, "objective": _s(""),
            "target_anchor": _s(""), "dir": {"type": "string", "enum": DIRS}, "km": {"type": "number"},
            "target_unit": _s(""), "conditions": _s(""),
        }}}},
}

ADJ_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["engagements", "markers", "unit_effects", "sector_summary", "key_moment", "key_moment_text"],
    "properties": {
        "engagements": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                        "required": ["id", "casualty_factor", "narrative"],
                        "properties": {"id": _s(""), "casualty_factor": {"type": "number"}, "narrative": _s("")}}},
        "markers": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                    "required": ["type", "anchor", "dir", "km", "label", "description", "civilian_casualties"],
                    "properties": {"type": {"type": "string", "enum": MARKER_TYPES_AI}, "anchor": _s(""),
                                   "dir": {"type": "string", "enum": DIRS}, "km": {"type": "number"},
                                   "label": _s(""), "description": _s(""), "civilian_casualties": {"type": "integer"}}}},
        "unit_effects": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                         "required": ["unit_id", "morale_delta", "supply_days_delta", "vehicles_lost_pct", "reason"],
                         "properties": {"unit_id": _s(""), "morale_delta": {"type": "number"},
                                        "supply_days_delta": {"type": "number"}, "vehicles_lost_pct": {"type": "number"},
                                        "reason": _s("")}}},
        "sector_summary": _s(""), "key_moment": {"type": "boolean"}, "key_moment_text": _s(""),
    },
}

INTEL_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["report"],
    "properties": {"report": _s("")},
}

CHRON_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["chronicle", "public_news", "key_moments"],
    "properties": {"chronicle": _s(""), "public_news": {"type": "array", "items": _s("")},
                   "key_moments": {"type": "array", "items": _s("")}},
}


def _table(rows: list[list], header: list[str]) -> str:
    return "\n".join(["|".join(header)] + ["|".join(str(x) for x in r) for r in rows])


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
        lines.append("WARS: " + "; ".join(f"{a} vs {b}" for a, b in state.wars))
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

    def _situation(self, world: WorldBase, state: WorldState, f: str, prev_chronicle: str) -> tuple[str, dict, dict]:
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
        place_rows = [[p["name"], held(p)] for _, p in places[:70]]
        obj_rows = [[o.name, o.kind, o.status, state.owner.get(world.cell_of(o.position.lat, o.position.lon), "-"),
                     world.describe(o.position.lat, o.position.lon)] for o in state.objectives.values()]
        text = (f"DATE: {state.date}\nYOU ARE: {state.factions[f].name} ({f}). ENEMIES: {', '.join(sorted(enemies)) or 'none'}\n"
                f"YOUR NOTEBOOK (your own plan from earlier turns): {state.notebooks.get(f, '(empty: first turn)')}\n"
                f"LAST TURN (public chronicle): {prev_chronicle or '(start of the war)'}\n"
                f"YOUR INTELLIGENCE REPORT: {state.intel_reports.get(f, '(none)')}\n\n"
                f"OWN UNITS:\n{_table(own_rows, ['id', 'name', 'type', 'echelon', 'location', 'activity', 'personnel', 'vehicles', 'morale', 'supply_days'])}\n\n"
                f"KNOWN ENEMY UNITS (your contacts; positions are estimates, old or low-confidence contacts may be wrong or false):\n"
                f"{_table(foe_rows, ['contact', 'name', 'type', 'location', 'uncertainty', 'estimate', 'confidence', 'last seen', 'source']) if foe_rows else '(none reported)'}\n\n"
                f"OBJECTIVES:\n{_table(obj_rows, ['name', 'kind', 'status', 'held by', 'location'])}\n\n"
                f"PLACES (use these names):\n{_table(place_rows, ['name', 'held by'])}")
        return text, {e.id: e for e in own}, {k.id: k for k in known}

    def _one_faction(self, world: WorldBase, state: WorldState, f: str, days: float, prev_chronicle: str) -> dict | None:
        situation, own, known = self._situation(world, state, f, prev_chronicle)
        static = P.FICTION
        campaign = self._campaign_block(state)
        fname = state.factions[f].name
        card = next((c["text"] for c in self.briefing.get("factions", []) if c["id"] == f), "")
        role = P.LEADER.format(faction_name=fname) + (f"\nYOUR STATE (briefing): {card}" if card else "")
        lead = call_json(self.cfg, "faction.leader", [static, campaign, role],
                         situation + f"\n\nTASK: Give your directives for the next {days:g} day(s).", LEADER_SCHEMA,
                         faction=f, log=self._log)
        directives = lead.data if lead.ok else {"assessment": "", "directives": ["Hold the line and keep forces supplied."],
                                                  "public_statements": [], "diplomacy": [], "notebook_update": ""}
        valid_places = {p["name"].lower() for p in world.gazetteer}

        def check(d: dict) -> list[str]:
            errs, seen = [], set()
            for o in d["orders"]:
                uid = o["unit_id"]
                if uid not in own:
                    errs.append(f"unit_id {uid!r} is not one of your units")
                    continue
                if uid in seen:
                    errs.append(f"unit {uid} has more than one order")
                seen.add(uid)
                if o["type"] in ("attack", "strike") and o["target_unit"] not in known:
                    errs.append(f"{uid}: target_unit {o['target_unit']!r} is not in KNOWN ENEMY UNITS")
                if o["type"] == "move" and o["target_anchor"].lower() not in valid_places:
                    errs.append(f"{uid}: target_anchor {o['target_anchor']!r} is not a known place name")
            return errs

        staff_task = (situation + "\n\nLEADER'S DIRECTIVES:\n" + json.dumps(
            {k: directives.get(k) for k in ("assessment", "directives")}, ensure_ascii=False)
            + f"\n\nTASK: Write one order for each unit in OWN UNITS for the next {days:g} day(s).")
        staff = call_json(self.cfg, "faction.staff", [static, campaign, P.STAFF.format(faction_name=fname)], staff_task,
                          STAFF_SCHEMA, faction=f, validate=check, log=self._log)
        if not staff.ok and not staff.data:
            self.notes.append(f"{f}: staff agent failed: {staff.error}")
            return None
        orders, n = [], 0
        for o in (staff.data or {}).get("orders", []):
            if o["unit_id"] not in own:
                continue
            if o["type"] in ("attack", "strike") and o["target_unit"] not in known:
                continue
            target = None
            if o["target_unit"] in known:   # a contact: aim at its believed position
                t = known[o["target_unit"]]
                target = {"lat": t.position.lat, "lon": t.position.lon}
            elif o["target_anchor"] and o["target_anchor"].lower() in valid_places:
                target = {"anchor": world.place(o["target_anchor"])["name"]}
                if o["dir"] and o["km"]:
                    target.update(dir=o["dir"], km=max(0.0, min(float(o["km"]), 60.0)))
            if o["type"] == "move" and not target:
                continue
            n += 1
            orders.append({"id": f"{f}-o{n:02d}", "issuer": f"{f}-staff", "recipients": [o["unit_id"]], "type": o["type"],
                           "objective": o["objective"], "target": target, "target_unit": o["target_unit"] or None,
                           "timing": "", "means": "", "conditions": o["conditions"], "transmission": "radio_encrypted"})
        if not orders:
            return None
        self.authors[f] = f"{staff.provider}:{staff.model}"
        return {"faction": f, "period": {"from": state.date, "days": days}, "orders": orders,
                "communications": [{"from": f, "to": d["to"], "channel": "diplomatic", "text": d["text"]}
                                   for d in directives.get("diplomacy", [])][:2],
                "public_statements": [{"by": f, "medium": s["medium"], "text": s["text"]}
                                      for s in directives.get("public_statements", [])][:2],
                "directives": directives.get("directives", []), "assessment": directives.get("assessment", ""),
                "intel_requests": [], "notebook_update": directives.get("notebook_update", "")[:1500],
                "author": f"ai ({staff.model})" + ("" if staff.ok else " partly repaired")}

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
            lines.append(f"{o['eid']}: {o['type']} near {o.get('place', '')}; result {o['result']} (p={o.get('p')}, roll={o.get('roll')}); "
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

        def check(d: dict) -> list[str]:
            errs = []
            ids = {o["eid"] for o in sec}
            for e in d["engagements"]:
                if e["id"] not in ids:
                    errs.append(f"unknown engagement id {e['id']}")
            for u in d["unit_effects"]:
                if u["unit_id"] not in uid_all:
                    errs.append(f"unit_effects: {u['unit_id']} is not in this sector")
            names = {p["name"].lower() for p in near_places}
            for m in d["markers"]:
                if m["anchor"].lower() not in names:
                    errs.append(f"marker anchor {m['anchor']!r} is not in PLACES NEAR THE SECTOR")
            return errs

        return call_json(self.cfg, "god.adjudicator", [static, campaign, P.ADJUDICATOR], user, ADJ_SCHEMA,
                         validate=check, log=self._log)

    def _apply_adjudication(self, c, sec: list[dict], d: dict) -> None:
        by_id = {o["eid"]: o for o in sec}
        for e in d["engagements"]:
            o = by_id.get(e["id"])
            if not o:
                continue
            f = max(0.7, min(1.3, float(e["casualty_factor"])))
            for uid, lost in list(o.get("unit_losses", {}).items()):
                ent = c.st.entities.get(uid)
                if not ent or not lost:
                    continue
                delta = int(round(lost * (f - 1)))
                ent.strength.personnel = max(0, ent.strength.personnel - delta)
                o["unit_losses"][uid] = lost + delta
            o["mechanics"] = o["text"]
            o["text"] = e["narrative"][:600]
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
            s.vehicles = max(0, int(s.vehicles * (1 - max(0.0, min(5.0, float(u["vehicles_lost_pct"]))) / 100)))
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
        outs = [f"- {o['type']}: {o['text']}" for o in c.outcomes if o["type"] in ("battle", "strike", "sector", "friction", "skirmish")]
        evs = [f"- {e.get('text', e['label'])}" for e in events]
        stmts = [f"- {od['faction']} ({s['medium']}): {s['text']}" for od in orders.values() for s in od.get("public_statements", [])]
        user = (f"DATE: {c.date}. WEATHER: {c.weather['type']} ({c.weather['season']}).\nRESULTS:\n" + ("\n".join(outs) or "- no fighting")
                + "\nEVENTS:\n" + ("\n".join(evs) or "- none") + "\nPUBLIC STATEMENTS BY THE SIDES:\n" + ("\n".join(stmts) or "- none")
                + "\nKEY MOMENTS FOUND BY THE ENGINE:\n" + ("\n".join(f"- {k}" for k in c.key_moments) or "- none")
                + "\n\nTASK: write the chronicle of this turn.")
        r = call_json(self.cfg, "god.chronicler", [P.FICTION, P.CHRONICLER], user, CHRON_SCHEMA, log=self._log)
        return r.data if r.ok else None
