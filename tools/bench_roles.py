"""Benchmark one model on every agent role with the real prompts of the game.

Situations come from rule-based steps with fighting. Besides valid JSON it checks whether the content makes sense:
orders for every unit, targets in range, real contact ids, dice results kept, no invented numbers. The groups
world / minor / judge are prototypes of planned roles (world events, minor states, a God that decides outcomes).

  .venv/Scripts/python tools/bench_roles.py --base-url http://localhost:1235/v1 --model google/gemma-4-e2b
  .venv/Scripts/python tools/bench_roles.py --provider strata1
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import warsim.ai.agents as agents_mod
from warsim.ai import prompts as P
from warsim.ai.agents import AIAgents
from warsim.ai.config import load_config
from warsim.ai.llm import call_json
from warsim.briefing import default_briefing, generate_briefing
from warsim.core.world import get_world, haversine_km
from warsim.engine.factions_rule import faction_orders
from warsim.engine.rules import FIRE_RANGE, unit_type
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml

GROUPS = ["orders", "adjudicator", "intel", "chronicle", "briefing", "world", "minor", "judge"]


def obj(**props) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


S, N, B = {"type": "string"}, {"type": "number"}, {"type": "boolean"}


def enum(*v):
    return {"type": "string", "enum": list(v)}


WORLD_SCHEMA = obj(events={"type": "array", "items": obj(
    title=S, kind=enum("civilian", "nature", "accident", "disease", "political", "economic", "crime", "animal"),
    place=S, description=S, affected_unit=S, severity=enum("low", "medium", "high"))})
WORLD = ("ROLE: You are the world itself: civilians, nature, accidents, disease, economy and politics, everything the "
         "warring sides do not control. Invent exactly 3 different, surprising but believable events for this turn that "
         "fit the scenario, the season and the current situation. At least one must affect a listed unit (use its id in "
         "affected_unit, otherwise an empty string). Use only place names from PLACES.")
MINOR_SCHEMA = obj(intent=S, actions={"type": "array", "items": obj(
    type=enum("trade", "diplomacy", "aid", "border_closure", "mobilise", "espionage", "nothing"), toward=S, description=S)},
    public_statement=S)
MINOR = ("ROLE: You lead {name}, a state that is not at war. Decide what your state does this turn in its own interest: "
         "one to three actions toward other states (use their ids in 'toward'), your intent in one sentence and one short "
         "public statement. {desc}")
JUDGE_SCHEMA = obj(attacker_wins=B, attacker_loss_pct=N, defender_loss_pct=N, retreat_km=N, narrative=S)
JUDGE = ("ROLE: You are the impartial game master and you decide the outcome of one engagement. Weigh numbers, vehicles, "
         "terrain, posture, morale, supply and weather. LUCK is a number from 0 (worst for the attacker) to 1 (best). "
         "Losses are percent of personnel for the whole engagement, usually 1 to 15. retreat_km is how far the loser "
         "falls back, 0 to 15. narrative: max 60 words, consistent with your decision.")
# (name, attacker personnel, vehicles, morale, defender personnel, vehicles, morale, terrain, luck, expected winner)
JUDGE_CASES = [
    ("overwhelming attack", 9000, 400, .8, 900, 10, .4, "plains", .6, True),
    ("overwhelming attack, bad luck", 9000, 400, .8, 900, 10, .4, "plains", .3, True),
    ("hopeless attack", 800, 10, .4, 6000, 250, .8, "urban", .5, False),
    ("hopeless attack, good luck", 800, 10, .4, 6000, 250, .8, "urban", .8, False),
    ("even, good luck", 3000, 120, .65, 3000, 120, .65, "plains", .95, True),
    ("even, bad luck", 3000, 120, .65, 3000, 120, .65, "plains", .05, False),
    ("even against a city", 3000, 120, .65, 3000, 120, .65, "urban", .5, False),
    ("two to one, broken defender", 6000, 240, .75, 3000, 60, .3, "plains", .5, True),
]


def _column(text: str, header: str) -> list[str]:
    """First column of a prompt table."""
    part = text.split(header, 1)[1].split("\n\n", 1)[0].splitlines()
    return [ln.split("|")[0] for ln in part[2:] if "|" in ln]


def with_enums(role: str, user: str, schema: dict) -> dict:
    """Same schema with ids and place names restricted to the values listed in the prompt. A server that enforces
    the schema while generating (LM Studio, llama.cpp, vLLM) then cannot produce a wrong reference."""
    s = copy.deepcopy(schema)
    p = s["properties"]
    if role == "faction.staff":
        o = p["orders"]["items"]["properties"]
        o["unit_id"] = enum(*_column(user, "OWN UNITS:"))
        o["target_unit"] = enum("", *_column(user, "KNOWN ENEMY UNITS"))
        o["target_anchor"] = enum("", *_column(user + "\n\n", "PLACES (use these names):"))
    elif role == "god.adjudicator":
        p["engagements"]["items"]["properties"]["id"] = enum(*re.findall(r"^(E\d+):", user, re.M))
        p["unit_effects"]["items"]["properties"]["unit_id"] = enum(*_column(user, "UNITS IN SECTOR"))
        p["markers"]["items"]["properties"]["anchor"] = enum(*user.split("(for markers): ")[1].split("\n")[0].split(", "))
    return s


_local = threading.local()


def staff_hints(st, own: dict, known: dict) -> str:
    """Distances, fire range and supply worked out by code, so the staff agent does not have to guess them."""
    rows = []
    for u in own.values():
        t = unit_type(u, st)
        if u.kind == "person" or t == "hq":
            continue
        ds = sorted((haversine_km(u.position.lat, u.position.lon, k.position.lat, k.position.lon), k.id) for k in known.values())
        reach = FIRE_RANGE.get(t)
        near = ", ".join(f"{i} {d:.0f} km" for d, i in ds[:3]) or "none"
        can = [i for d, i in ds if d <= (reach or 40)]
        what = "strike" if reach else "attack"
        note = "SUPPLY CRITICAL: resupply" if u.strength.supply_days < 1.5 else f"can {what}: {', '.join(can)}" if can else f"no contact close enough to {what}"
        rows.append(f"{u.id}|{near}|{note}")
    return ("\n\nDISTANCES AND OPTIONS (computed, reliable):\nunit|nearest contacts|options\n" + "\n".join(rows))


class Capture:
    """Plays a step with the rules and keeps what the God agents would have received."""
    notes: list = []

    def faction_orders(self, world, state, days, prev, rng, skip=None):
        return {f: faction_orders(world, state, f, rng, days) for f in sorted(x.id for x in state.factions.values() if x.playable)}

    def adjudicate(self, c):
        self.sector_outcomes = [dict(o) for o in c.outcomes]
        self.c = c

    def intel(self, world, st, obs_log):
        self.obs = obs_log

    def chronicle(self, c, events, orders):
        self.events, self.orders = events, orders


def situations(world, cat, count: int):
    st = build_initial_state(world, load_yaml("start_dnieper_line.yaml"), cat)
    found = []
    for n in range(1, 25):
        cap = Capture()
        res = run_step(world, st, n, 1.0, 4200 + n, agents=cap)
        st = res.state
        if any(o["type"] == "battle" for o in res.artifacts["outcomes"]):
            found.append((n, res, cap))
        if len(found) == count:
            break
    return found


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", help="provider from config/ai.yaml")
    ap.add_argument("--base-url")
    ap.add_argument("--model", default="auto")
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--situations", type=int, default=3)
    ap.add_argument("--only", default=",".join(GROUPS), help="comma list of " + ",".join(GROUPS))
    ap.add_argument("--reasoning-effort", help="none|low|medium|high, if the server supports it for this model")
    ap.add_argument("--max-tokens", type=int, help="same answer limit for every role (thinking models need more)")
    ap.add_argument("--enums", action="store_true", help="restrict ids and place names in the schema to listed values")
    ap.add_argument("--hints", action="store_true", help="give the staff agent computed distances, ranges and supply warnings")
    ap.add_argument("--out", help="write every prompt check and answer to this JSON file")
    a = ap.parse_args()
    only = set(a.only.split(","))

    def patched(cfg, role, system, user, schema, **kw):
        s = with_enums(role, user, schema) if a.enums else schema
        if a.hints and role == "faction.staff":
            user = user.replace("\n\nLEADER'S DIRECTIVES:", _local.hints + "\n\nLEADER'S DIRECTIVES:")
        return call_json(cfg, role, system, user, s, **kw)
    agents_mod.call_json = patched

    cfg = load_config()
    name = a.provider or "bench"
    if a.base_url:
        cfg["providers"][name] = {"type": "openai_compatible", "base_url": a.base_url, "model": a.model,
                                  "json_mode": "json_schema", "timeout_s": 300}
    cfg["providers"][name]["max_concurrency"] = max(8, a.parallel)
    cfg["routing"] = {r: {**{k: v for k, v in x.items() if k == "max_tokens"}, "provider": name} for r, x in cfg["routing"].items()}
    cfg["routing"]["default"] = {"provider": name, "max_tokens": 6000}
    for x in cfg["routing"].values():
        if a.reasoning_effort:
            x["reasoning_effort"] = a.reasoning_effort
        if a.max_tokens:
            x["max_tokens"] = a.max_tokens

    world, cat, start = get_world(), load_yaml("catastrophe_F.yaml"), load_yaml("start_dnieper_line.yaml")
    init = build_initial_state(world, load_yaml("start_dnieper_line.yaml"), cat)
    brief = default_briefing(world, init, cat, start)
    sits = situations(world, cat, a.situations)
    calls, content = [], defaultdict(lambda: [0, 0])
    notes: list[str] = []

    def score(key: str, good: bool, note: str = "") -> None:
        content[key][0] += bool(good)
        content[key][1] += 1
        if not good and note:
            notes.append(f"{key}: {note}")

    def logger(tag):
        return lambda r: calls.append((tag, r))

    def t_orders(n, res, f):
        ag = AIAgents(cfg, {"catastrophe": cat}, logger(f"s{n}"), briefing=brief)
        st = res.state
        _, own, known = ag._situation(world, st, f, "")
        _local.hints = staff_hints(st, own, known)
        od = ag._one_faction(world, st, f, 1, res.artifacts["chronicle"])
        score("orders: usable (no fallback to rules)", od is not None, f"s{n} {f}")
        if not od:
            return
        got = {o["recipients"][0]: o for o in od["orders"]}
        score("orders: every unit has an order", set(got) == set(own), f"s{n} {f} missing {sorted(set(own) - set(got))}")
        for uid, o in got.items():
            t, u = unit_type(own[uid], st), own[uid]
            k = known.get(o["target_unit"] or "")
            d = haversine_km(u.position.lat, u.position.lon, k.position.lat, k.position.lon) if k else None
            if o["type"] == "strike":
                score("orders: strike by artillery in range", t in FIRE_RANGE and d <= FIRE_RANGE[t], f"s{n} {uid} ({t}) at {d:.0f} km")
            elif o["type"] == "attack":
                score("orders: attack is reachable (< 60 km)", d <= 60 and t not in ("hq", "person", "artillery", "rocket_artillery"),
                      f"s{n} {uid} ({t}) at {d:.0f} km")
            elif u.strength.supply_days < 1.5 and u.kind != "person":
                score("orders: exhausted unit resupplies", o["type"] == "resupply", f"s{n} {uid} supply {u.strength.supply_days} -> {o['type']}")

    def t_sector(n, cap, sec):
        ag = AIAgents(cfg, {"catastrophe": cat}, logger(f"s{n}"), briefing=brief)
        r = ag._sector(cap.c, sec, P.FICTION, ag._campaign_block(cap.c.st))
        if not r.ok:
            return
        done = {e["id"]: e for e in r.data["engagements"]}
        for o in sec:
            e = done.get(o["eid"])
            score("adjudicator: every engagement answered", e is not None, f"s{n} {o['eid']}")
            if e:
                score("adjudicator: casualty factor 0.7-1.3", 0.7 <= e["casualty_factor"] <= 1.3, f"s{n} {e['casualty_factor']}")
                score("adjudicator: narrative within 90 words", 5 <= len(e["narrative"].split()) <= 90, f"s{n} {len(e['narrative'].split())} words")

    def t_intel(n, res, cap):
        ag = AIAgents(cfg, {"catastrophe": cat}, logger(f"s{n}"), briefing=brief)
        st = res.state.model_copy(deep=True)
        before = dict(st.intel_reports)
        ag.intel(world, st, cap.obs)
        for f, text in st.intel_reports.items():
            if text == before.get(f):
                continue
            ids = set(re.findall(r"C-[0-9a-f]{4}", text))
            score("intel: only real contact ids", ids <= set(st.knowledge[f]), f"s{n} {f} {ids - set(st.knowledge[f])}")
            score("intel: uses contact ids", bool(ids) or not st.knowledge[f], f"s{n} {f}")

    def t_chron(n, cap):
        ag = AIAgents(cfg, {"catastrophe": cat}, logger(f"s{n}"), briefing=brief)
        d = ag.chronicle(cap.c, cap.events, cap.orders)
        if d:
            prompt = calls[-1][1].prompt if calls[-1][1].role == "god.chronicler" else next(
                r.prompt for t, r in reversed(calls) if t == f"s{n}" and r.role == "god.chronicler")
            nums = {x for x in re.findall(r"\d+", d["chronicle"]) if len(x) >= 2}
            bad = {x for x in nums if x not in prompt}
            score("chronicle: no invented numbers", not bad, f"s{n} {sorted(bad)}")
            score("chronicle: 30-220 words", 30 <= len(d["chronicle"].split()) <= 220, f"s{n} {len(d['chronicle'].split())} words")

    def t_brief():
        data, _ = generate_briefing(cfg, brief, log=logger("briefing"))
        score("briefing: complete", data is not None)

    def t_world(n, res):
        ag = AIAgents(cfg, {"catastrophe": cat}, logger(f"s{n}"), briefing=brief)
        text, own, _ = ag._situation(world, res.state, "DNU", res.artifacts["chronicle"])
        text2, own2, _ = ag._situation(world, res.state, "EDR", "")
        units = {**own, **own2}
        places = [ln.split("|")[0] for t in (text, text2) for ln in t.split("PLACES (use these names):\n")[1].splitlines()[1:]]
        low = {p.lower() for p in places}

        def check(d):
            e = [f"place {x['place']!r} is not in PLACES" for x in d["events"] if x["place"].lower() not in low]
            return e + [f"unknown unit {x['affected_unit']!r}" for x in d["events"] if x["affected_unit"] and x["affected_unit"] not in units]
        schema = copy.deepcopy(WORLD_SCHEMA)
        if a.enums:
            ev = schema["properties"]["events"]["items"]["properties"]
            ev["place"], ev["affected_unit"] = enum(*dict.fromkeys(places)), enum("", *units)
        rows = "\n".join(f"{u.id}|{u.name}|{u.near_anchor}|{u.activity}" for u in units.values())
        r = call_json(cfg, "world", [P.FICTION, ag._campaign_block(res.state), WORLD],
                      f"DATE: {res.state.date} (summer)\nLAST TURN: {res.artifacts['chronicle']}\nUNITS:\n{rows}\nPLACES: {', '.join(places)}",
                      schema, validate=check, log=logger(f"s{n}"))
        if r.ok:
            ev = r.data["events"]
            score("world: exactly 3 events", len(ev) == 3, f"s{n} {len(ev)}")
            score("world: 3 different kinds", len({x["kind"] for x in ev}) >= min(3, len(ev)), f"s{n} {[x['kind'] for x in ev]}")
            score("world: affects a unit", any(x["affected_unit"] for x in ev), f"s{n}")

    def t_minor(n, res, f):
        ag = AIAgents(cfg, {"catastrophe": cat}, logger(f"s{n}"), briefing=brief)
        fac = res.state.factions[f]
        others = set(res.state.factions) - {f}

        def check(d):
            return [f"'toward' {x['toward']!r} is not another state's id" for x in d["actions"]
                    if x["type"] != "nothing" and x["toward"] not in others]
        schema = copy.deepcopy(MINOR_SCHEMA)
        if a.enums:
            schema["properties"]["actions"]["items"]["properties"]["toward"] = enum("", *sorted(others))
        r = call_json(cfg, "minor", [P.FICTION, ag._campaign_block(res.state), MINOR.format(name=fac.name, desc=fac.description)],
                      f"DATE: {res.state.date}\nLAST TURN (public): {res.artifacts['chronicle']}\nTASK: decide for {fac.name} ({f}).",
                      schema, validate=check, log=logger(f"{f}"))
        if r.ok:
            score("minor: 1-3 actions", 1 <= len(r.data["actions"]) <= 3, f"{f} {len(r.data['actions'])}")

    def t_judge(case):
        nm, ap_, av, am, dp, dv, dm, terr, luck, want = case
        r = call_json(cfg, "judge", [P.FICTION, JUDGE],
                      f"ATTACKER: {ap_} personnel, {av} vehicles, morale {am}, supply 4 days.\nDEFENDER (prepared positions): {dp} personnel, "
                      f"{dv} vehicles, morale {dm}, supply 4 days.\nTERRAIN: {terr}. WEATHER: clear. LUCK: {luck}\nTASK: decide the outcome.",
                      JUDGE_SCHEMA, log=logger(nm))
        if r.ok:
            d = r.data
            score("judge: sensible winner", d["attacker_wins"] == want, f"{nm}: attacker_wins={d['attacker_wins']}")
            score("judge: losses 0-25 %", all(0 <= d[k] <= 25 for k in ("attacker_loss_pct", "defender_loss_pct")),
                  f"{nm}: {d['attacker_loss_pct']}/{d['defender_loss_pct']}")
            lose, win = ("defender", "attacker") if d["attacker_wins"] else ("attacker", "defender")
            score("judge: loser loses more (percent)", d[f"{lose}_loss_pct"] >= d[f"{win}_loss_pct"], f"{nm}: {d['attacker_loss_pct']}/{d['defender_loss_pct']}")

    jobs = []
    for n, res, cap in sits:
        if "orders" in only:
            jobs += [(t_orders, n, res, f) for f in ("DNU", "EDR")]
        if "adjudicator" in only:
            ev = [o for o in cap.sector_outcomes if o["type"] == "battle" or (o["type"] == "strike" and o["result"] == "hit")]
            jobs += [(t_sector, n, cap, [o]) for o in ev]
        if "intel" in only:
            jobs.append((t_intel, n, res, cap))
        if "chronicle" in only:
            jobs.append((t_chron, n, cap))
        if "world" in only:
            jobs.append((t_world, n, res))
    if "briefing" in only:
        jobs.append((t_brief,))
    if "minor" in only:
        jobs += [(t_minor, *sits[0][:2], f) for f in ("BSP", "MOS", "CRL", "TAU")]
    if "judge" in only:
        jobs += [(t_judge, c) for c in JUDGE_CASES]

    def guarded(job):
        try:
            job[0](*job[1:])
        except Exception as e:  # noqa: BLE001 - one broken check must not hide the other results
            notes.append(f"BENCH ERROR in {job[0].__name__}: {type(e).__name__}: {e}")

    t0 = time.time()
    with ThreadPoolExecutor(a.parallel) as ex:
        list(ex.map(guarded, jobs))
    wall = time.time() - t0

    print(f"steps used: {[n for n, _, _ in sits]}; {len(calls)} calls, wall {wall:.0f} s at {a.parallel} parallel jobs\n")
    by = defaultdict(list)
    for _, r in calls:
        by[r.role.split(":")[0]].append(r)
    print(f"{'role':<17}{'calls':>6}{'1st try ok':>12}{'ok in end':>11}{'avg s':>7}{'tok in':>8}{'tok out':>8}")
    for role, rs in by.items():
        k = len(rs)
        print(f"{role:<17}{k:>6}{sum(r.ok and r.attempts == 1 for r in rs):>9}/{k}{sum(r.ok for r in rs):>8}/{k}"
              f"{sum(r.latency_s for r in rs) / k:>7.1f}{sum(r.usage.get('input', 0) for r in rs) // k:>8}{sum(r.usage.get('output', 0) for r in rs) // k:>8}")
    print("\ncontent checks")
    for k, (g, tot) in sorted(content.items()):
        print(f"  {g:>3}/{tot:<3} {k}")
    print("\nfailed checks")
    for x in sorted(notes)[:60]:
        print("  -", x)
    print("\nrejected answers")
    for tag, r in calls:
        for h in r.history:
            if h.get("problems"):
                print(f"  - {tag} {r.role} attempt {h['attempt']}: {'; '.join(h['problems'])[:260]}")
        if not r.ok and not (r.history and r.history[-1].get("problems")):
            print(f"  - {tag} {r.role}: {r.error[:260]}")
    if a.out:
        Path(a.out).write_text(json.dumps([{"tag": t, **r.log_record()} for t, r in calls], ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
