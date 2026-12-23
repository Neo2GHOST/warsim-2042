"""Frame for the AI world agent and the minor states. Code draws the subject and the area of every event and
turns the agent's choice into bounded effects; the agent invents what happens. AI-generated fiction."""
from __future__ import annotations

import random
import re

from ..core.schemas import WorldState
from ..core.world import WorldBase, haversine_km

# subject of an event, drawn by code so the world does not repeat itself
THEMES = {
    "animals": "animals: herds, stray dogs, wolves, horses, birds or insects get in the way",
    "disease": "disease, contaminated water or a food poisoning",
    "industry": "an accident in a mine, workshop, mill or factory",
    "railway": "the railway: a derailment, a missing locomotive, a dispute among railway workers",
    "power": "electric power: a transformer, a generator, a blackout or an unexpected repair",
    "weather": "a local natural event: hail, lightning, flash flood, fog, heat, frost or a steppe fire",
    "refugees": "people on the move: a refugee column, a camp, a returning village",
    "protest": "civil unrest: a strike, a bread queue, a protest or a refusal to work",
    "crime": "crime: robbery, smuggling, a black market or stolen military stores",
    "religion": "a religious movement, a pilgrimage, a prophet or a funeral that draws crowds",
    "deserters": "deserters, stragglers or men who refuse to go to the front",
    "discovery": "a discovery of forgotten stores, a pre-collapse archive or a working machine",
    "food": "food and harvest: a failed crop, a good harvest, a shared field, a fishing ban",
    "river": "a river, bridge, ferry or canal",
    "truce": "an unplanned local truce, an exchange of the wounded or an act of mercy between enemies",
    "radio": "radio and rumours: a false broadcast, a mysterious station, a misunderstood message",
    "medicine": "medicine: a hospital, a doctor, a shortage or a small breakthrough",
    "politics": "local politics: a mayor changes sides, a scandal, an election, a resignation",
    "children": "children, schools, sport or music that change the mood of a place",
    "fuel": "fuel: a leaking tank, watered-down diesel, a hidden reserve",
    "old_munitions": "an old unexploded munition or an abandoned minefield",
    "sky": "something in the sky: an aurora, a falling satellite, a lost balloon",
}
EVENT_MARKERS = ["accident", "fire", "explosion", "epidemic", "contamination", "flood", "refugees", "political", "weather",
                 "civilian_casualties", "other"]
SEVERITY = ["low", "medium", "high"]
EFFECTS = ["none", "vehicles_lost", "sickness", "desertion", "morale_drop", "morale_rise", "supply_loss", "supply_gain",
           "slowed", "orders_lost", "objective_damaged"]


# A marker of these types opens a disaster area for weeks (disasters.py), so the text must really tell of such a disaster.
_WATER = r"(water(works)?|reservoir|wells?|rivers?|soil|groundwater|runoff|drain\w*)"
_PROOF = {
    "flood": re.compile(r"\bflood(s|ed|ing|waters?)?\b|\binundat|\bsubmerg|breach\w* (its|the) banks|\boverflow|uncontrolled water release|washout", re.I),
    "contamination": re.compile(rf"(chemical|diesel|oil|fuel|gas|acid) (leak|spill)|\btoxic|\bspill|\bsewage|radioact|radiation|\bpoison|contaminat\w*( \w+){{0,3}} {_WATER}\b"
                                rf"|\b{_WATER}( \w+){{0,4}} contaminat", re.I),
    "epidemic": re.compile(r"\bepidemic|\binfluenza|\bflu\b|\bfever|cholera|typh(oid|us)|dysentery|gastro\w+|\binfect(ed|ion|ious)|\billness|\bsickness|\bvirus|\bviral|pathogen", re.I),
}
_CROPS = re.compile(r"\b(blight|crops?|wheat|harvest|rye|grain|fung\w+|locusts?)\b", re.I)
_FITS = {   # subjects that can bring such a disaster at all
    "flood": {"river", "weather", "industry", "discovery", "old_munitions"},
    "contamination": {"industry", "railway", "fuel", "disease", "river", "weather", "old_munitions", "power", "food", "animals", "medicine"},
    "epidemic": {"disease", "medicine", "animals", "refugees", "children", "food", "religion"},
}
_INSTEAD = {"weather": "weather", "refugees": "refugees", "protest": "political", "politics": "political", "truce": "political", "religion": "political",
            "deserters": "political", "industry": "accident", "railway": "accident", "power": "accident", "fuel": "accident", "river": "accident",
            "old_munitions": "accident"}


def true_marker(theme: str, marker: str, title: str, text: str) -> str:
    """The marker the event really deserves: the agent likes to call a wheat blight or a stolen locomotive a flood."""
    if marker not in _PROOF:
        return marker
    whole = f"{title}. {text}"
    crops = bool(_CROPS.search(title) or re.search(r"\bshortage", title, re.I))
    for m in [marker, *(x for x in _PROOF if x != marker)]:
        told = _PROOF[m].search(title) or theme in _FITS[m] and _PROOF[m].search(whole)
        if told and theme in _FITS[m] | ({"power", "food"} if m == "flood" and _PROOF[m].search(title) else set()) and not (crops and m != "flood"):
            return m
    return _INSTEAD.get(theme, "other")


def _effect(kind: str, sev: int) -> dict:
    """Bounded effect in the terms of adjudicate.apply_events; sev 0..2."""
    return {
        "vehicles_lost": {"vehicles_pct": (-2, -4, -7)[sev]},
        "sickness": {"personnel_pct": (-1, -2, -4)[sev], "morale": (-0.01, -0.02, -0.04)[sev]},
        "desertion": {"personnel_pct": (-0.5, -1, -2)[sev], "morale": (-0.02, -0.04, -0.06)[sev]},
        "morale_drop": {"morale": (-0.02, -0.05, -0.08)[sev]},
        "morale_rise": {"morale": (0.02, 0.05, 0.08)[sev]},
        "supply_loss": {"unit_supply_days": (-0.5, -1, -2)[sev]},
        "supply_gain": {"unit_supply_days": (0.5, 1, 2)[sev]},
        "slowed": {"move_factor": (0.8, 0.6, 0.4)[sev]},
        "orders_lost": {"cancel_orders": True} if sev else {"move_factor": 0.7},
    }.get(kind, {})


def draw_slots(world: WorldBase, state: WorldState, days: float, rng: random.Random) -> list[dict]:
    """How many events happen, about what and roughly where. Recent subjects are avoided."""
    n = rng.choice([0, 1, 1] if days < 1 else [1, 2, 2, 3] if days < 3 else [2, 3, 3, 4])
    recent = {e.get("theme") for e in state.recent_events[-10:]}
    themes = [t for t in THEMES if t not in recent] or list(THEMES)
    units = [e for e in state.entities.values() if e.kind != "person" and e.activity != "destroyed" and not e.off_map_region and not e.base
             and e.faction in state.factions and state.factions[e.faction].playable]
    places = [p for p in world.gazetteer if p["type"] in ("city", "town") and p.get("importance", 0) >= 0.4
              and world.cell_of(p["lat"], p["lon"]) in state.owner]
    if not places:
        return []

    def km(p: dict, q) -> float:
        return haversine_km(p["lat"], p["lon"], q.position.lat, q.position.lon)
    places = [p for p in places if any(km(p, u) <= 250 for u in units)] or places
    front = [p for p in places if any(km(p, u) <= 40 for u in units)]
    slots = []
    for i, theme in enumerate(rng.sample(themes, min(n, len(themes)))):
        centre = rng.choice(front if front and rng.random() < 0.65 else places)
        near = sorted(places, key=lambda p: haversine_km(p["lat"], p["lon"], centre["lat"], centre["lon"]))[:5]
        around = [u.id for u in units if km(centre, u) <= 50][:8]
        slots.append({
            "id": f"EV{i + 1}", "theme": theme, "places": [p["name"] for p in near],
            "units": around, "must_affect": bool(around) and rng.random() < 0.6,
            "severity": rng.choices(SEVERITY, (0.4, 0.42, 0.18))[0],
            "objectives": [o.id for o in state.objectives.values() if km(centre, o) <= 40 and o.status == "intact"],
        })
    return slots


def to_event(world: WorldBase, state: WorldState, slot: dict, d: dict) -> dict:
    """The agent's answer for one slot as an event record of the engine (same form as events.draw_events)."""
    p = world.place(d["place"])
    sev = SEVERITY.index(d["severity"])
    unit = state.entities.get(d["affected_unit"]) if d["affected_unit"] in slot["units"] else None
    eff = _effect(d["effect"], sev) if unit else {}
    rec = {"id": f"world:{slot['theme']}", "theme": slot["theme"], "label": d["title"][:80], "text": d["description"][:500],
           "marker": true_marker(slot["theme"], d["marker"], d["title"], d["description"]), "effect": eff, "severity": d["severity"], "lat": p["lat"], "lon": p["lon"],
           "place": p["name"], "author": "ai"}
    if unit and eff:
        rec.update(unit=unit.id, faction=unit.faction)
    if d["effect"] == "objective_damaged" and sev and d["affected_objective"] in slot["objectives"]:
        rec.update(objective=d["affected_objective"], effect={"objective_status": "damaged"})
    civ = max(0, min(int(d["civilian_casualties"]), (5, 30, 120)[sev]))
    if civ:
        rec["casualties"] = {"civilian": civ}
    return rec


# ------------------------------------------------------------------ minor states

ACTION_TYPES = ["trade", "aid", "diplomacy", "sanctions", "border_closure", "mobilise", "espionage", "nothing"]
SUPPLY = {"trade": 0.3, "aid": 0.6, "sanctions": -0.3}      # supply days for every unit of a warring side
MESSAGE_ACTIONS = {"trade", "aid", "diplomacy", "sanctions"}


def minor_factions(state: WorldState) -> list[str]:
    """States that are not run by a full side pipeline but can act (lawless zones cannot)."""
    return sorted(f.id for f in state.factions.values() if not f.playable and not (f.kind == "zone" and not f.capital))


def pick_minors(state: WorldState, days: float, rng: random.Random, urgent: set[str] = frozenset()) -> list[str]:
    """A few minor states act each turn; whoever received a message last turn answers first."""
    ids = minor_factions(state)
    n = 2 if days < 1 else 3 if days < 3 else 4
    asked = {m["to"] for m in state.messages if m.get("date") == state.date}
    rng.shuffle(ids)
    ids.sort(key=lambda f: (f not in urgent, f not in asked))
    return sorted(ids[:n])


def apply_minors(c, minors: dict[str, dict]) -> list[dict]:
    """Bounded effects of the minor states on the working copy c.st. Returns messages to be delivered."""
    messages, supply = [], {}
    for f, d in minors.items():
        me = c.st.factions[f]
        for a in d["actions"]:
            kind, to = a["type"], a["toward"]
            other = c.st.factions.get(to)
            if kind == "nothing" or kind not in ACTION_TYPES or not other:
                continue
            secret = kind == "espionage"
            exposed = secret and c.roll(f"espionage {f}->{to} exposed", 0.35) < 0.35
            if kind in MESSAGE_ACTIONS:
                messages.append({"from": f, "to": to, "channel": "diplomatic", "text": f"[{kind}] {a['description']}"[:400]})
            if exposed:
                messages.append({"from": to, "to": to, "channel": "counter-intelligence",
                                 "text": f"Espionage by {me.name} was uncovered."})
            if kind in SUPPLY:
                supply[to] = supply.get(to, 0.0) + SUPPLY[kind] * min(c.days, 3)
            a["exposed"] = exposed
            c.outcomes.append({"type": "diplomacy", "result": "exposed" if exposed else "secret" if secret else kind, "units": [],
                               "factions": [f, to], "text": f"{me.name} towards {other.name} ({kind.replace('_', ' ')}): {a['description']}"})
            if (kind in ("border_closure", "mobilise") or exposed) and me.capital:
                try:
                    p = c.world.place(me.capital)
                except (KeyError, ValueError):
                    p = None
                if p:
                    c.marker("political", f"{me.short}: {kind.replace('_', ' ')}", p["lat"], p["lon"], faction=f, significance=0.35,
                             description=a["description"][:400], visible_to_public=True)
    for f, days in supply.items():
        delta = max(-1.0, min(1.0, days))
        for e in c.st.entities.values():
            if e.faction == f and e.kind != "person" and e.activity != "destroyed":
                e.strength.supply_days = round(min(15.0, max(0.0, e.strength.supply_days + delta)), 2)
    return messages
