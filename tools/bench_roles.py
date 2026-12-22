"""Benchmark one model on every agent role with the real prompts of the game.

Situations come from rule-based steps with fighting. Besides valid JSON it checks whether the content makes sense:
supplies, attack reach, real contact ids, sensible winners, no invented numbers.

  .venv/Scripts/python tools/bench_roles.py --base-url http://localhost:1235/v1 --model google/gemma-4-e2b
  .venv/Scripts/python tools/bench_roles.py --provider strata1
"""
from __future__ import annotations

import argparse
import json
import random
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from warsim.ai import prompts as P
from warsim.ai.agents import AIAgents
from warsim.ai.config import load_config
from warsim.ai.llm import check_providers
from warsim.briefing import default_briefing, generate_briefing
from warsim.core.world import get_world, haversine_km
from warsim.engine.factions_rule import faction_orders
from warsim.engine.rules import DEFENSE, FIRE_RANGE, combat_power, unit_type
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml

GROUPS = ["orders", "adjudicator", "intel", "chronicle", "briefing", "world", "minor", "judge"]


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
    ap.add_argument("--out", help="write every prompt check and answer to this JSON file")
    a = ap.parse_args()
    only = set(a.only.split(","))

    cfg = load_config()
    name = a.provider or "bench"
    if a.base_url:
        cfg["providers"][name] = {"type": "openai_compatible", "base_url": a.base_url, "model": a.model,
                                  "json_mode": "json_schema", "timeout_s": 300, "reasoning_effort": "none"}
    cfg["providers"][name]["max_concurrency"] = max(8, a.parallel)
    cfg["routing"] = {r: {**{k: v for k, v in x.items() if k == "max_tokens"}, "provider": name} for r, x in cfg["routing"].items()}
    cfg["routing"]["default"] = {"provider": name, "max_tokens": 6000}
    if problems := check_providers(cfg, ["default"]):
        raise SystemExit("; ".join(problems))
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
        _, own, known, _ = ag._situation(world, st, f, "")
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
        done = r.data["engagements"]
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
        ev = ag.world_events(world, res.state, 1.0, res.artifacts["weather"], res.artifacts["chronicle"], random.Random(n))
        score("world: answered", ev is not None, f"s{n}")
        for e in ev or []:
            score("world: at most 70 words", len(e["text"].split()) <= 70, f"s{n} {len(e['text'].split())}")

    def t_minor(n, res):
        ag = AIAgents(cfg, {"catastrophe": cat}, logger(f"s{n}"), briefing=brief)
        out = ag.minor_states(world, res.state, 7.0, res.artifacts["chronicle"], random.Random(n))
        for f, d in out.items():
            score("minor: acts", any(x["type"] != "nothing" and x["toward"] for x in d["actions"]), f"s{n} {f}")

    def t_judge(case):
        nm, ap_, av, am, dp, dv, dm, terr, luck, want = case
        c = sits[0][2].c
        att, dfn = (c.st.entities[i].model_copy(deep=True) for i in ("DNU-72MB", "EDR-11MB"))
        for e, pers, veh, mor in ((att, ap_, av, am), (dfn, dp, dv, dm)):
            e.strength.personnel, e.strength.vehicles, e.strength.morale = pers, veh, mor
            e.strength.supply_days, e.strength.fatigue = 4, 0.1
        dfn.activity = "defending"
        ratio = combat_power(att, c.st) / (combat_power(dfn, c.st) * DEFENSE[terr] * 1.2)
        fact = {"id": "X", "attackers": [att], "defender": dfn, "terrain": terr, "support": [],
                "p": ratio ** 2 / (ratio ** 2 + 1.3), "roll": 1 - luck}
        d = AIAgents(cfg, {"catastrophe": cat}, logger(nm), briefing=brief).judge_battles(c, [fact]).get("X")
        if d:
            score("judge: sensible winner", (d["winner"] == "attacker") == want, f"{nm}: {d['winner']}")
            a_, d_ = d["attacker_loss_pct"], d["defender_loss_pct"]
            score("judge: losses inside the limits", all(0.3 <= x <= 14 for x in (a_, d_)), f"{nm}: {a_}/{d_}")
            score("judge: loser loses more (percent)", (d_ >= a_) == (d["winner"] == "attacker"), f"{nm}: {a_}/{d_}")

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
        jobs += [(t_minor, *x[:2]) for x in sits]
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
