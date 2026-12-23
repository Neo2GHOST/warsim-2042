"""The final report of a war: the turn after a side has capitulated (docs/TOTAL_WAR.md). The code counts losses, ground and
weapons from the stored steps; the chronicler agent explains who lost, why, and what comes next. Without AI the rules write it."""
from __future__ import annotations

import re

from .core.schemas import Entity, WorldState
from .core.world import WorldBase
from .engine import total_war as T
from .engine.rules import COVERT, unit_type

WEAPONS = {"nuclear": "Nuclear weapon", "biological": "Biological weapon", "missile_long": "Long-range missile",
           "missile_medium": "Medium-range missile", "strike_aircraft": "Air strike", "uav_strike": "UAV strike",
           "rocket_artillery": "Rocket artillery", "artillery": "Artillery", "sabotage": "Sabotage"}
MAX_USES, MAX_EVENTS = 40, 60
SECTIONS = [("how_it_ended", "How the war ended"), ("why_lost", "Why the war was lost"), ("road", "What led to it"),
            ("why_won", "How the war was won"), ("losses", "The price of the war"), ("weapons", "Weapons that decided it"),
            ("aftermath", "What comes next")]


def war_over(artifacts: dict) -> list[dict]:
    """Capitulations in a step: outcomes with the loser first in 'factions'."""
    return [o for o in artifacts.get("outcomes") or [] if o.get("type") == "neighbour" and o.get("result") == "war_over"]


def _alive(e: dict) -> bool:
    return e["activity"] != "destroyed"


def _troops(e: dict | None) -> int:
    return e["strength"]["personnel"] if e and _alive(e) and e["kind"] != "person" else 0


def collect(world: WorldBase, c, last: int) -> dict:
    """Numbers of the war that ended in step `last`, counted from the step after the previous final report (or from the start)."""
    kinds = {s["step_no"]: s for s in c.steps()}
    first = max([n for n, s in kinds.items() if s.get("final") and n < last], default=0)
    start = c.state(first)
    end = c.state(last)
    ended = war_over(c.artifacts(last))
    losers = list(dict.fromkeys(o["factions"][0] for o in ended))
    winners = [f for f in dict.fromkeys(f for o in ended for f in o["factions"][1:]) if f not in losers]
    names = {f.id: f.name for f in end.factions.values()}
    types: dict[str, tuple[str, str]] = {}                # unit -> (side, type), also for units that no longer exist
    sides: dict[str, dict] = {}

    def side(f: str) -> dict:
        return sides.setdefault(f, {"military": 0, "vehicles": 0, "civilian": 0, "destroyed": [], "leaders": []})

    weapons: dict[tuple[str, str], dict] = {}
    uses, events = [], []
    prev = {i: e.model_dump(mode="json") for i, e in start.entities.items()}
    for n in range(first + 1, last + 1):
        raw, art, date = c.raw_state(n), c.artifacts(n), kinds[n]["date_to"]
        cur = raw["entities"]
        for i, e in {**prev, **cur}.items():
            if i not in types:
                types[i] = (e["faction"], unit_type(Entity.model_validate(e), start))
        moved: dict[str, int] = {}                        # sent from a depot to other units, not lost
        for o in art.get("outcomes") or []:
            for i, k in (o.get("moved") or {}).items():
                moved[i] = moved.get(i, 0) + k
            if o.get("type") == "disaster" and (o.get("losses") or {}).get("civilian"):
                owner = raw["owner"].get(world.cell_of(*o["pos"]))
                if owner:
                    side(owner)["civilian"] += o["losses"]["civilian"]
        for i, old in prev.items():
            new, f = cur.get(i), old["faction"]
            if new is None and types[i][1] not in COVERT:
                continue                                  # sent home or removed by the user, not lost
            lost = _troops(old) - _troops(new) - moved.get(i, 0)
            if lost > 0:
                side(f)["military"] += lost
                side(f)["vehicles"] += max(0, old["strength"]["vehicles"] - (new["strength"]["vehicles"] if new and _alive(new) else 0))
            if new and _alive(old) and not _alive(new):
                side(f)["leaders" if old["kind"] == "person" else "destroyed"].append(
                    {"name": old["name"], "role": old.get("role") or "", "date": date})
        prev = cur
        for m in raw["markers"].values():
            civ = (m.get("casualties") or {}).get("civilian", 0)
            if civ and m.get("step") == n:
                p = m["position"]
                owner = raw["owner"].get(world.cell_of(p["lat"], p["lon"]))
                if owner:
                    side(owner)["civilian"] += civ
        for o in art.get("outcomes") or []:
            w = _weapon(o, types)
            if not w:
                continue
            f, what = w
            row = weapons.setdefault((f, what), {"side": f, "weapon": what, "used": 0, "hit": 0, "stopped": 0, "victims": 0})
            row["used"] += 1
            row["hit"] += o["result"] == "hit"
            row["stopped"] += o["result"] == "intercepted"
            row["victims"] += sum((o.get("unit_losses") or {}).values()) + (o.get("losses") or {}).get("military", 0)
            weight = {"nuclear": 9, "biological": 8}.get(what, 0) or (o["result"] == "hit" and (
                6 if o.get("person") else 4 if o.get("objective") else {"missile_long": 3, "missile_medium": 2, "sabotage": 1}.get(what, 0)))
            if weight:
                uses.append({"weight": weight, "step": n, "date": date, "side": f, "weapon": what, "text": o.get("mechanics") or o["text"]})
        events += [{"step": n, "date": date, "text": k} for k in art.get("key_moments") or []]

    for f, s in sides.items():
        a = sum(_troops(e.model_dump(mode="json")) for e in start.entities.values() if e.faction == f)
        s.update(start=a, now=sum(_troops(e) for e in prev.values() if e["faction"] == f),
                 ground=sum(o == f for o in end.owner.values()) - sum(o == f for o in start.owner.values()))
    fought = [f for f in dict.fromkeys([*losers, *winners, *[f for w in start.wars for f in w]])]
    for f in fought:
        if f not in sides:
            n = sum(_troops(e) for e in prev.values() if e["faction"] == f)
            side(f).update(start=n, now=n, ground=0)
    order = list(WEAPONS)
    top = sorted(sorted(uses, key=lambda u: -u["weight"])[:MAX_USES], key=lambda u: u["step"])
    return {
        "losers": losers, "winners": winners, "names": names, "how": [o["text"] for o in ended],
        "date_from": start.date, "date_to": end.date, "days": round((_day(end.date) - _day(start.date)), 1), "steps": last - first,
        "sides": [{"id": f, "name": names.get(f, f), "result": "defeated" if f in losers else "victorious" if f in winners else "", **sides[f]}
                  for f in sorted(sides, key=lambda f: (f not in fought, fought.index(f) if f in fought else 0, f))],
        "weapons": sorted(weapons.values(), key=lambda w: (fought.index(w["side"]) if w["side"] in fought else 99, order.index(w["weapon"]))),
        "uses": [{k: v for k, v in u.items() if k != "weight"} for u in top], "uses_total": len(uses),
        "objectives": [{"name": o.name, "status": o.status, "from": start.owner.get(cell), "to": end.owner.get(cell)}
                       for o in end.objectives.values() for cell in [world.cell_of(o.position.lat, o.position.lon)]
                       if (o.status != "intact" and (o.id not in start.objectives or start.objectives[o.id].status != o.status)) or start.owner.get(cell) != end.owner.get(cell)],
        "held": [{"name": o.name, "owner": f} for o in end.objectives.values()
                 for f in [end.owner.get(world.cell_of(o.position.lat, o.position.lon))] if f in fought],
        "others": [{"id": f.id, "name": f.name, "attitude": end.influence.get(f.id, {}), "before": start.influence.get(f.id, {})}
                   for f in end.factions.values() if f.id not in fought],
        "events": events,
    }


def _share(s: dict) -> float:
    """Share of the troops a side no longer has."""
    return max(0.0, 1 - s["now"] / s["start"]) if s["start"] else 0.0


def _day(date: str) -> float:
    from .engine.step import parse_date
    return parse_date(date).timestamp() / 86400


def _weapon(o: dict, types: dict) -> tuple[str, str] | None:
    """(side, weapon) of an outcome, or None when no larger weapon was used."""
    if not o.get("units") or o["units"][0] not in types or o["result"] in ("out_of_range", "no_contact"):
        return None
    f, t = types[o["units"][0]]
    if o["type"] == "special" and o.get("kind") in ("nuclear", "biological"):
        return f, o["kind"]
    if o["type"] == "special" and o.get("kind") == "sabotage":
        return f, "sabotage"
    if o["type"] == "strike" or (o["type"] == "special" and o.get("kind") == "strike"):
        if o["result"] == "intercepted":                  # a stopped warhead is named only in the text
            for w in ("nuclear", "biological"):
                if o["text"].startswith(f"A {w} missile"):
                    return f, w
        return (f, t) if t in WEAPONS else (f, "artillery")
    return None


# ------------------------------------------------------------------ texts

def _facts(d: dict, end: WorldState) -> str:
    n = d["names"]
    who = lambda f: f"{f} {n.get(f, f)}"                  # noqa: E731
    lines = [f"THE WAR: {d['date_from']} to {d['date_to']} ({d['days']:g} days).", "HOW IT ENDED: " + " ".join(d["how"]),
             "DEFEATED: " + ", ".join(map(who, d["losers"])) + ". VICTORIOUS: " + (", ".join(map(who, d["winners"])) or "nobody") + ".",
             "WARS THAT GO ON: " + ("; ".join(f"{a} vs {b}" for a, b in end.wars) or "none")]
    lines.append("LOSSES (military = killed, wounded, missing; troops at the start and now):")
    for s in d["sides"]:
        lines.append(f"- {who(s['id'])}{' (' + s['result'] + ')' if s['result'] else ''}: military {s['military']}, vehicles {s['vehicles']}, "
                     f"civilians on its territory {s['civilian']}; troops {s['start']} -> {s['now']} ({_share(s):.0%} fewer); ground {s['ground']:+d} hexes; "
                     f"units destroyed: {', '.join(x['name'] for x in s['destroyed'][:15]) or 'none'}; "
                     f"leaders killed: {', '.join(x['name'] + ' (' + x['role'] + ')' for x in s['leaders']) or 'none'}")
    lines.append("LARGER WEAPONS (side, weapon, used, hits, stopped by air defence, military casualties):")
    lines += [f"- {w['side']} {WEAPONS[w['weapon']]}: used {w['used']}, hits {w['hit']} ({w['hit'] / w['used']:.0%}), stopped {w['stopped']}, casualties {w['victims']}"
              for w in d["weapons"]]
    if not any(w["weapon"] in ("nuclear", "biological") for w in d["weapons"]):
        lines.append("- no nuclear or biological weapon was used")
    lines.append("INSTALLATIONS LOST OR DAMAGED: " + ("; ".join(
        f"{o['name']} ({o['status']}" + (f", {o['from'] or 'nobody'} -> {o['to'] or 'nobody'}" if o["from"] != o["to"] else "") + ")" for o in d["objectives"][:20]) or "none"))
    held: dict[str, list[str]] = {}
    for o in d["held"]:
        held.setdefault(o["owner"], []).append(o["name"])
    lines += [f"HELD BY {who(f)} AT THE END: {', '.join(v)}" for f, v in held.items()]
    lines.append("OTHER STATES (attitude to the sides, before the war -> now; -1 hostile to +1 friendly):")
    lines += [f"- {who(o['id'])}: " + (", ".join(f"{f} {o['before'].get(f, 0):+.2f} -> {v:+.2f}" for f, v in o["attitude"].items()) or "not known")
              for o in d["others"]]
    lines.append("COURSE OF THE WAR (key moments):")
    lines += [f"- {e['date']}: {e['text'][:220]}" for e in select_events(d["events"], MAX_EVENTS)]
    use = [u for u in d["uses"] if u["weapon"] in ("nuclear", "biological")]
    if use:
        lines.append("USE OF NUCLEAR AND BIOLOGICAL WEAPONS:")
        lines += [f"- {u['date']}: {u['text'][:260]}" for u in use[:12]]
    return "\n".join(lines)


def select_events(events: list[dict], n: int) -> list[dict]:
    """The decisive events and an even sample of the rest, in order of time."""
    seen, uniq = set(), []
    for e in events:
        if e["text"] not in seen:
            seen.add(e["text"])
            uniq.append(e)
    if len(uniq) <= n:
        return uniq
    strong = [i for i, e in enumerate(uniq) if any(k in e["text"] for k in (
        " war with ", "nuclear", "biological", "was killed", " is now ", "declared war", "passed from", "joined"))]
    if len(strong) > n * 2 // 3:
        k = n * 2 // 3
        strong = [strong[int(i * (len(strong) - 1) / (k - 1))] for i in range(k)]
    rest = [i for i in range(len(uniq)) if i not in set(strong)]
    k = min(n - len(strong), len(rest))
    picked = {rest[int(i * len(rest) / k)] for i in range(k)} if k else set()
    return [uniq[i] for i in sorted(picked | set(strong))]


def rule_text(d: dict, end: WorldState) -> dict:
    """The report without AI: plain sentences from the numbers."""
    n = d["names"]
    lost, won = " and ".join(n[f] for f in d["losers"]), " and ".join(n[f] for f in d["winners"]) or "Nobody"
    rows = {s["id"]: s for s in d["sides"]}
    price = " ".join(f"{s['name']} lost {s['military']:,} troops and {s['vehicles']:,} vehicles; {s['civilian']:,} civilian casualties were "
                     f"counted on its territory." for s in d["sides"])
    why = []
    for f in d["losers"]:
        s = rows[f]
        why.append(f"{s['name']} entered the war with {s['start']:,} troops and has {s['now']:,} left ({_share(s):.0%} lost)"
                   + f", {len(s['destroyed'])} of its units were destroyed and its territory changed by {s['ground']:+d} hexes."
                   + (f" It lost its leaders {', '.join(x['name'] for x in s['leaders'])}." if s["leaders"] else ""))
    win = [f"{rows[f]['name']} ends the war with {rows[f]['now']:,} of {rows[f]['start']:,} troops and {rows[f]['ground']:+d} hexes of ground."
           for f in d["winners"]]
    arms = [f"{n.get(w['side'], w['side'])}: {WEAPONS[w['weapon']].lower()} used {w['used']} times, {w['hit']} hits." for w in d["weapons"]
            if w["weapon"] in ("nuclear", "biological", "missile_long", "missile_medium")]
    others = [{"faction": o["id"], "text": _attitude(o, d)} for o in d["others"]]
    goes_on = "; ".join(f"{n[a]} and {n[b]} are still at war" for a, b in end.wars)
    return {"title": f"{lost} capitulated", "how_it_ended": " ".join(d["how"]), "why_lost": " ".join(why),
            "road": " ".join(f"{e['date']}: {e['text'].rstrip('.')}." for e in select_events(d["events"], 12)),
            "why_won": " ".join(win) or won, "losses": price, "weapons": " ".join(arms) or "No missiles or warheads were used.",
            "aftermath": goes_on + "." if goes_on else "The guns are silent. The armies hold the lines they reached, and the neighbours now deal with the victor.",
            "others": others}


def _attitude(o: dict, d: dict) -> str:
    row = {f: v for f, v in o["attitude"].items() if f in d["names"]}
    if not row:
        return "Stayed out of the war."
    word = lambda v: "friendly to" if v >= T.FRIENDLY else "hostile to" if v <= -T.FRIENDLY else "reserved towards"   # noqa: E731
    return "It is " + ", ".join(f"{word(v)} {d['names'][f]}" for f, v in row.items()) + "."


def _full_names(text: str, names: dict[str, str]) -> str:
    text = re.sub(r"\s*\((" + "|".join(map(re.escape, names)) + r")\)", "", text)
    return re.sub(r"\b(" + "|".join(map(re.escape, names)) + r")\b", lambda m: names[m.group(1)], text)


def write(world: WorldBase, c, last: int, agents=None) -> tuple[WorldState, dict]:
    """State and artifacts of the final turn. The state is that of the last day of the war."""
    end = c.state(last)
    d = collect(world, c, last)
    text = agents.final_report(end, _facts(d, end), [o["id"] for o in d["others"]]) if agents is not None else None
    author = "ai" if text else "rules"
    if text:   # the text is for readers who do not know the ids of the states
        for k in text:
            if k != "others":
                text[k] = _full_names(text[k], d["names"])
        text["others"] = [{**o, "text": _full_names(o["text"], d["names"])} for o in text["others"]]
    text = text or rule_text(d, end)
    names = d["names"]
    report = {"author": author, "title": text["title"], "sections": [{"id": k, "heading": h, "text": text[k]} for k, h in SECTIONS if text.get(k)],
              "others": [{"id": o["faction"], "name": names.get(o["faction"], o["faction"]), "text": o["text"]} for o in text["others"]],
              "weapon_names": WEAPONS, **{k: v for k, v in d.items() if k not in ("events", "others", "held")}}
    short = text["how_it_ended"] + "\n\n" + text["aftermath"]
    return end, {"final_report": report, "chronicle": short, "key_moments": [f"Final report: {text['title']}"], "public_news": [],
                 "outcomes": [], "events": [], "orders": {}, "warnings": list(agents.notes) if agents is not None else []}
