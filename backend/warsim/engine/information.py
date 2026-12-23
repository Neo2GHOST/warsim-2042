"""Information war (total war rules, docs/TOTAL_WAR.md): a side tells everyone or one state something true or false.
The leader decides whom, about what and whether it is true; the dice decide whether it is believed or uncovered, and the
code applies small effects. Receivers never learn from the game that a claim is false unless it was uncovered."""
from __future__ import annotations

import hashlib
import random

from ..core.schemas import KnowledgeItem, LatLon, WorldState
from ..core.world import WorldBase, haversine_km
from . import total_war as T
from .rules import BASES, COMBAT_TYPES, COVERT, enemies_of, unit_type

ALL = "ALL"
TOPICS = {
    "troops": "where forces are or will strike (give place). False to the enemy: he sees a force there that does not exist. True to a "
              "state fighting the same enemy: it receives your best contacts. True to the enemy: it betrays one of your own units",
    "enemy_conduct": "what the enemy does or plans against others; if believed, neighbours turn against the enemy",
    "own_strength": "your successes, strength and will to fight; if believed, neighbours respect you and enemy morale suffers",
    "other": "anything else, such as offers, intentions or warnings; words only",
}
MAX_ITEMS = 3
START_TRUST = 0.6


def trust(st: WorldState, f: str) -> float:
    return st.credibility.get(f, START_TRUST)


def _trust(st: WorldState, f: str, d: float) -> None:
    st.credibility[f] = round(min(0.9, max(0.1, trust(st, f) + d)), 2)


def items(od: dict) -> list[dict]:
    """The usable items of an order set: one for each receiver and topic."""
    out = {}
    for i in od.get("information") or []:
        if i.get("text") and i.get("topic") in TOPICS and i.get("to") not in (None, od.get("faction")):
            out.setdefault((i["to"], i["topic"]), i)
    return list(out.values())[:MAX_ITEMS]


def spread(c, orders: dict[str, dict]) -> list[dict]:
    """Rolls and effects of all information of this step. Returns the messages for the receivers."""
    st: WorldState = c.st
    messages = []
    for f, od in orders.items():
        for i in items(od):
            to, topic, true = i["to"], i["topic"], bool(i["true"])
            if to != ALL and to not in st.factions:
                continue
            if f not in T.belligerents(st):   # a group outside the war: only words
                messages.append({"from": f, "to": to, "channel": "public" if to == ALL else "confidential information", "text": i["text"][:400]})
                continue
            public, foes = to == ALL, enemies_of(st, f)
            neighbours = [n for n in ([to] if not public else st.influence) if n in st.influence and not st.factions[n].playable]
            t = trust(st, f)
            p = min(0.95, t + 0.25) if true else t * 0.8
            roll = c.roll(f"{'true' if true else 'false'} information {f}->{to}", p)
            result = "believed" if roll < p else "exposed" if not true and roll >= (0.55 if public else 0.72) else "doubted"
            i["result"] = result
            w = 0.5 if public else 1.0
            if result == "exposed":
                _trust(st, f, -0.15)
                for n in neighbours:
                    T.shift(st, n, f, -0.05 if public else -0.15)
                if neighbours and not public:
                    T.incident(st, f, to, "disinformation", f"{st.factions[f].name} gave us false information.")
            elif true:
                _trust(st, f, 0.03)
            if result == "believed":
                _effect(c, f, i, neighbours, foes, w)
            who = "everyone" if public else st.factions[to].name
            text = f"{st.factions[f].name} told {who} {'the truth' if true else 'a lie'} about {topic.replace('_', ' ')}, {result}: {i['text']}"
            if result == "exposed":
                text = f"False information spread by {st.factions[f].name} to {who} was uncovered: {i['text']}"
            c.outcomes.append({"type": "information", "result": result, "kind": topic, "true": true, "units": [], "text": text[:500],
                               "factions": [f] if public else [f, to]})
            messages.append({"from": f, "to": to, "channel": "public" if public else "confidential information",
                             "text": i["text"][:400] + (" [UNCOVERED AS FALSE]" if result == "exposed" else "")})
    return messages


def _effect(c, f: str, i: dict, neighbours: list[str], foes: set[str], w: float) -> None:
    st: WorldState = c.st
    if i["topic"] == "enemy_conduct":
        for n in neighbours:
            for e in foes:
                T.shift(st, n, e, -0.1 * w)
    elif i["topic"] == "own_strength":
        for n in neighbours:
            T.shift(st, n, f, 0.06 * w)
        hit = foes if i["to"] == ALL else foes & {i["to"]}
        for e in st.entities.values():
            if e.faction in hit and e.activity != "destroyed" and unit_type(e, st) in COMBAT_TYPES:
                e.strength.morale = round(max(0.05, e.strength.morale - 0.02 * w), 3)
    elif i["topic"] == "troops" and i["true"]:
        for n in neighbours:   # shared intelligence is a sign of trust
            T.shift(st, n, f, 0.04 * w)


def plant(world: WorldBase, st: WorldState, orders: dict[str, dict], rng: random.Random) -> None:
    """After the reconnaissance of the step: believed information about troops changes what the receiver thinks it knows."""
    for f, od in orders.items():
        for i in items(od):
            if i.get("result") != "believed" or i["topic"] != "troops":
                continue
            foes = enemies_of(st, f)
            for to in sorted(foes if i["to"] == ALL else {i["to"]} & set(st.knowledge)):
                known = st.knowledge.setdefault(to, {})
                if to in foes:
                    p = world.by_name.get((i.get("place") or "").lower())
                    if not p:
                        continue
                    if i["true"]:
                        own = [e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and e.kind != "person" and not e.base
                               and unit_type(e, st) not in COVERT | BASES and haversine_km(e.position.lat, e.position.lon, p["lat"], p["lon"]) <= 40]
                        if own:
                            u = min(own, key=lambda e: haversine_km(e.position.lat, e.position.lon, p["lat"], p["lon"]))
                            _add(st, known, to, u.id, f, unit_type(u, st), u.name, u.position, u.strength.personnel, 0.7, 4.0, u.echelon)
                    else:
                        ut = rng.choice(["armor", "mechanized", "infantry"])
                        pos = LatLon(lat=round(p["lat"] + rng.uniform(-0.05, 0.05), 4), lon=round(p["lon"] + rng.uniform(-0.05, 0.05), 4))
                        _add(st, known, to, None, f, ut, f"{ut} brigade", pos, rng.randrange(2000, 4500, 100), 0.6, 8.0, "brigade")
                elif i["true"] and enemies_of(st, to) & foes:   # both fight the same enemy
                    best = sorted((k for k in st.knowledge.get(f, {}).values() if k.faction in enemies_of(st, to)),
                                  key=lambda k: -k.confidence)[:5]
                    for k in best:
                        _add(st, known, to, k.about, k.faction, k.unit_type, k.name, k.position, k.est_personnel, k.confidence * 0.85,
                             k.error_km + 2, k.echelon, k.kind)


def _add(st: WorldState, known: dict, to: str, about: str | None, side: str, ut: str | None, name: str, pos: LatLon, men: int | None,
         conf: float, err: float, echelon: str, kind: str = "unit") -> None:
    from .observe import contact_id
    cid = contact_id(to, about) if about else "C-" + hashlib.sha1(f"{to}:planted:{st.date}:{name}:{pos.lat}".encode()).hexdigest()[:4]
    if cid in known and known[cid].confidence >= conf:
        return
    known[cid] = KnowledgeItem(id=cid, about=about, is_false=about is None, faction=side, kind=kind, unit_type=ut, name=name, echelon=echelon,
                               position=pos, error_km=round(err, 1), est_personnel=men, confidence=round(conf, 2), first_seen=st.date,
                               last_seen=st.date, method="report", sources=[])


def rule_items(world: WorldBase, st: WorldState, f: str, rng: random.Random, days: float) -> list[dict]:
    """What a side says when no AI plays it."""
    foes = sorted(enemies_of(st, f))
    if not st.extended or not foes or rng.random() >= min(0.7, 0.25 * days):
        return []
    me, foe = st.factions[f].name, st.factions[foes[0]].name
    topic = rng.choice(["troops", "enemy_conduct", "own_strength"])
    true = rng.random() < (0.7, 0.55, 0.4, 0.3)[T.level(st, f)]
    if topic == "troops":
        objs = sorted((o for o in st.objectives.values() if T.objective_owner(world, st, o) == f), key=lambda o: o.id)
        if not objs:
            return []
        at = rng.choice(objs).position
        place = world.nearest_anchor(at.lat, at.lon)[0]
        return [{"to": foes[0], "topic": topic, "true": False, "place": place, "text": f"Strong reserves of {me} are gathering near {place}."}]
    if topic == "enemy_conduct":
        return [{"to": ALL, "topic": topic, "true": true, "place": "", "text": f"{foe} endangers the power, water and fuel of its neighbours."}]
    return [{"to": ALL, "topic": topic, "true": true, "place": "", "text": f"The forces of {me} hold firm and the losses of {foe} are heavy."}]


def claims_block(st: WorldState, f: str) -> str:
    claims = [m for m in st.messages if m.get("to") == ALL and m["from"] != f][-4:]
    return ("PUBLIC CLAIMS OF OTHERS (true or false, judge for yourself):\n" + ("\n".join(f"- {m['date']} {m['from']}: {m['text']}" for m in claims) or "- none") + "\n")


def leader_block(st: WorldState, f: str) -> str:
    return (claims_block(st, f) + f"HOW FAR OTHERS TRUST YOUR WORD: {trust(st, f):.0%}. INFORMATION TOPICS:\n" + "\n".join(f"- {k}: {v}" for k, v in TOPICS.items()) + "\n")
