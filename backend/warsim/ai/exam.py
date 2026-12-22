"""Exam of a language model: does it manage the tasks of the game?

The model plays every agent role with the real prompts of the game, in situations made by rule-based steps with fighting.
Code checks the answers against what is known to be right: valid JSON, orders a unit can carry out, supplies, attack reach,
real contact ids, winners of clear-cut battles, no invented numbers. Style and depth cannot be checked this way; the
result has samples of the text for the user to read.
"""
from __future__ import annotations

import random
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import httpx

from ..briefing import default_briefing, generate_briefing
from ..core.world import get_world, haversine_km
from ..engine.factions_rule import faction_orders
from ..engine.rules import DEFENSE, FIRE_RANGE, combat_power, unit_type
from ..engine.step import run_step
from ..scenario import build_initial_state, load_yaml
from . import prompts as P
from .agents import AIAgents
from .config import api_key_for
from .llm import check_providers

MIN_B, GOOD_B = 14, 25   # recommended size of a model in billions of parameters
# group of checks -> (task as shown to the user, roles, important for the course of the war)
TASKS = {
    "orders": ("Commands the armies", ("faction.leader", "faction.staff"), True),
    "judge": ("Decides battles", ("god.judge",), True),
    "adjudicator": ("Describes fighting and damage", ("god.adjudicator",), False),
    "intel": ("Writes intelligence reports", ("god.intel",), False),
    "world": ("Invents events", ("world.events",), False),
    "minor": ("Plays the other states", ("faction.minor",), False),
    "chronicle": ("Writes the chronicle", ("god.chronicler",), False),
    "briefing": ("Writes the opening briefing", ("god.briefer",), False),
}
GROUPS = list(TASKS)
GOOD, WEAK = 0.85, 0.65   # share of answers and checks that must be right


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


def exam_config(cfg: dict, name: str) -> dict:
    """Every role on one provider and its own model, with the answer limits of the game."""
    routing = {r: {**{k: v for k, v in x.items() if k == "max_tokens"}, "provider": name}
               for r, x in cfg["routing"].items() if r.count(".") < 2}
    routing["default"] = {"provider": name, "max_tokens": 6000}
    return {**cfg, "routing": routing}


def model_size(p: dict, key: str | None, model: str) -> float | None:
    """Billions of parameters, as LM Studio reports them or as written in the name of the model."""
    text = ""
    if p.get("engine") == "lmstudio":
        try:
            res = httpx.get(p["base_url"].rstrip("/").removesuffix("/v1") + "/api/v1/models", timeout=10,
                            headers={"Authorization": f"Bearer {key}"} if key else {})
            text = next((m.get("params_string") or "" for m in res.json().get("models", []) if m.get("key") == model), "")
        except (httpx.HTTPError, ValueError):
            pass
    m = re.match(r"([\d.]+)B", text) or re.search(r"(?<![a-zA-Z\d.])(\d+(?:\.\d+)?)b(?![a-z])", model, re.I)
    return float(m[1]) if m else None


def run_exam(cfg: dict, only: set[str] | None = None, count: int = 2, parallel: int = 4,
             progress: Callable[[int, int], None] | None = None, stopped: Callable[[], bool] = lambda: False) -> dict:
    """`cfg` comes from exam_config(). Returns the raw calls, checks and notes; grade() turns them into a verdict."""
    only = only or set(GROUPS)
    world, cat, start = get_world(), load_yaml("catastrophe_F.yaml"), load_yaml("start_dnieper_line.yaml")
    init = build_initial_state(world, load_yaml("start_dnieper_line.yaml"), cat)
    brief = default_briefing(world, init, cat, start)
    sits = situations(world, cat, count)
    calls, content = [], defaultdict(lambda: [0, 0])
    notes: list[str] = []
    samples: dict[str, str] = {}
    lock = threading.Lock()

    def score(key: str, good: bool, note: str = "") -> None:
        with lock:
            content[key][0] += bool(good)
            content[key][1] += 1
            if not good:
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
            samples.setdefault("Chronicle", d["chronicle"])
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
        if ev:
            samples.setdefault("Event", ev[0]["text"])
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

    done = 0

    def guarded(job):
        nonlocal done
        if stopped():
            return
        try:
            job[0](*job[1:])
        except Exception as e:  # noqa: BLE001 - one broken check must not hide the other results
            notes.append(f"EXAM ERROR in {job[0].__name__}: {type(e).__name__}: {e}")
        with lock:
            done += 1
            if progress:
                progress(done, len(jobs))

    if progress:
        progress(0, len(jobs))
    t0 = time.time()
    with ThreadPoolExecutor(parallel) as ex:
        list(ex.map(guarded, jobs))
    return {"calls": calls, "content": dict(content), "notes": notes, "samples": samples, "seconds": time.time() - t0,
            "steps": [n for n, _, _ in sits], "groups": [g for g in GROUPS if g in only]}


def grade(raw: dict, size_b: float | None = None) -> dict:
    """Verdict: good (every task; one weak side task is allowed, its few checks vary by chance), limited (the war works, some texts or states fall back to the rules) or bad."""
    by = defaultdict(list)
    for _, r in raw["calls"]:
        by[r.role.split(":")[0]].append(r)
    tasks = []
    for g in raw["groups"]:
        label, roles, important = TASKS[g]
        rs = [r for x in roles for r in by[x]]
        checks = [v for k, v in raw["content"].items() if k.startswith(g + ":")]
        right, total = sum(c[0] for c in checks), sum(c[1] for c in checks)
        answered = sum(r.ok for r in rs)
        # a rule that was tried often enough counts alone too, so that easy checks do not hide a wrong kind of answer
        shares = [answered / len(rs), right / total if total else 1.0] + [a / b for a, b in checks if b >= 5] if rs else [0.0]
        share = min(shares)
        problems = [n.split(": ", 1)[1] for n in raw["notes"] if n.startswith(g + ":")]
        problems += [r.error[:200] for r in rs if not r.ok]
        tasks.append({"key": g, "label": label, "grade": "good" if share >= GOOD else "weak" if share >= WEAK else "bad",
                      "important": important, "answers": [answered, len(rs)], "checks": [right, total],
                      "seconds": round(sum(r.latency_s for r in rs) / len(rs), 1) if rs else None, "problems": problems[:6]})
    bad = [t for t in tasks if t["grade"] == "bad"]
    verdict = ("good" if not bad and all(t["grade"] == "good" for t in tasks if t["important"]) and sum(t["grade"] == "weak" for t in tasks) <= 1
               else "bad" if any(t["important"] for t in bad) or len(bad) > 2 else "limited")
    # agents of one phase answer at the same time, the phases follow one another
    avg = {k: sum(r.latency_s for r in v) / len(v) for k, v in by.items()}
    chain = ("faction.leader", "faction.staff", "god.judge", "god.adjudicator", "god.intel", "god.chronicler")
    return {"verdict": verdict, "tasks": tasks, "size_b": size_b, "samples": raw["samples"], "seconds": round(raw["seconds"]),
            "calls": len(raw["calls"]), "step_seconds": round(sum(avg.get(k, 0) for k in chain)) if by else None,
            "model": next((r.model for _, r in raw["calls"] if r.model), "")}


class Exam:
    """The exam run from the AI settings: one at a time, in the background."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: dict = {"running": False}
        self._stop = threading.Event()

    def start(self, cfg: dict, name: str) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            self._stop.clear()
            self.state = {"running": True, "provider": name, "done": 0, "total": 0, "stopping": False, "error": "", "result": None}
        threading.Thread(target=self._run, args=(exam_config(cfg, name), name), daemon=True).start()
        return True

    def stop(self) -> None:
        self._stop.set()
        self.state["stopping"] = self.state["running"]

    def _run(self, cfg: dict, name: str) -> None:
        end: dict = {}
        try:
            if problems := check_providers(cfg, ["default"]):
                raise RuntimeError("; ".join(problems))
            p = cfg["providers"][name]
            raw = run_exam(cfg, parallel=max(1, int(p.get("max_concurrency", 4))), stopped=self._stop.is_set,
                           progress=lambda d, t: self.state.update(done=d, total=t))
            if self._stop.is_set():
                end["error"] = "stopped"
            else:
                res = grade(raw)
                res["size_b"] = model_size(p, api_key_for(name, p), res["model"])
                end["result"] = res
        except Exception as e:  # noqa: BLE001 - shown in the settings
            end["error"] = str(e)
        self.state = {**self.state, **end, "running": False}
