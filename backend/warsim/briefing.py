"""Player briefing (design 1.4): the world in 2042, a card per side, why war now. A default is composed from the
scenario files at campaign creation; the Briefer agent can rewrite it; the user can edit it. Faction agents read
the world text and their own card."""
from __future__ import annotations

from . import FICTION_NOTICE
from .core.schemas import WorldState
from .core.world import WorldBase
from .engine.rules import enemies_of, unit_type


def default_briefing(world: WorldBase, st: WorldState, catastrophe: dict, start: dict) -> dict:
    tl = " ".join(f"{t['year']}: {t['text']}" for t in catastrophe.get("timeline", []))
    tech = catastrophe.get("technology") or {}
    world_text = (f"{catastrophe.get('summary', '').strip()}\n\nTimeline. {tl}\n\n"
                  f"Population is about {int(catastrophe.get('population_factor', 0.4) * 100)} percent of 2025. "
                  + " ".join(f"{k.replace('_', ' ').capitalize()}: {v}." for k, v in tech.items())
                  + f" Scarce: {', '.join(catastrophe.get('scarce', []))}.")
    cards = []
    for f in st.factions.values():
        units = [e for e in st.entities.values() if e.faction == f.id and e.kind != "person"]
        leaders = [e.name for e in st.entities.values() if e.faction == f.id and e.kind == "person"]
        held = sum(1 for o in st.owner.values() if o == f.id)
        enemies = ", ".join(st.factions[x].name for x in enemies_of(st, f.id)) or "none"
        types: dict[str, int] = {}
        for u in units:
            t = unit_type(u, st)
            types[t] = types.get(t, 0) + 1
        forces = ", ".join(f"{n} {t.replace('_', ' ')}" for t, n in sorted(types.items(), key=lambda x: -x[1])) or "no regular forces"
        cards.append({"id": f.id, "title": f.name,
                      "text": (f"{f.description} Capital: {f.capital or 'none'}. Leader: {', '.join(leaders) or 'unknown'}. "
                               f"Territory: about {held * 250:,} km². Forces: {forces}. At war with: {enemies}.")})
    aims = ", ".join(catastrophe.get("war_aims", []))
    why = (f"The war is fought over {aims}. "
           f"After years of scarcity, neither side can afford to lose the coal, water and farmland along the "
           f"{start.get('name', 'line')}. Border incidents in spring {st.date[:4]} escalated into open war on {st.date}.")
    return {"notice": FICTION_NOTICE, "world": world_text, "factions": cards, "why_war": why, "author": "scenario"}


BRIEFING_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["world", "factions", "why_war"],
    "properties": {
        "world": {"type": "string"},
        "factions": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "title", "text"],
                     "properties": {"id": {"type": "string"}, "title": {"type": "string"}, "text": {"type": "string"}}}},
        "why_war": {"type": "string"},
    },
}

BRIEFER = (
    "ROLE: You write the opening briefing of the wargame for the player. From the scenario data write: "
    "(1) 'world': The World in 2042, what happened since 2026, population, technology, climate, daily life (max 250 words); "
    "(2) 'factions': one card per state or group listed (keep the id), its government, leader, forces, aims, weaknesses "
    "and what it believes about its enemies (max 90 words each); (3) 'why_war': why war, why now, the last incident "
    "(max 120 words). Use only the names and facts given; keep it sober, like a staff briefing."
)


def generate_briefing(cfg: dict, base: dict, log=None) -> tuple[dict | None, str]:
    """Ask the Briefer agent (role god.briefer) to rewrite the briefing. Returns (briefing or None, error)."""
    from .ai.llm import call_json
    from .ai.prompts import FICTION
    ids = [c["id"] for c in base["factions"]]

    def check(d: dict) -> list[str]:
        got = [c["id"] for c in d["factions"]]
        missing = [i for i in ids if i not in got]
        return [f"missing faction cards: {', '.join(missing)}"] if missing else []

    user = ("SCENARIO DATA:\nWORLD: " + base["world"] + "\n\nSIDES:\n"
            + "\n".join(f"- {c['id']} {c['title']}: {c['text']}" for c in base["factions"])
            + "\n\nWHY WAR (facts): " + base["why_war"] + "\n\nTASK: write the briefing.")
    r = call_json(cfg, "god.briefer", [FICTION, BRIEFER], user, BRIEFING_SCHEMA, validate=check, log=log, max_tokens=8000)
    if not r.ok:
        return None, r.error
    titles = {c["id"]: c["title"] for c in base["factions"]}
    cards = [{"id": c["id"], "title": titles.get(c["id"], c["title"]), "text": c["text"]} for c in r.data["factions"] if c["id"] in titles]
    return {"notice": base["notice"], "world": r.data["world"], "factions": cards, "why_war": r.data["why_war"],
            "author": f"ai ({r.model})"}, ""
