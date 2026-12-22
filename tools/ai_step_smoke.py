"""Run one game step with the AI agents from config/ai.yaml and print what each agent did.

  .venv/Scripts/python tools/ai_step_smoke.py [--days 1] [--seed 7]
"""
from __future__ import annotations

import argparse
import json
import time

from warsim.ai.agents import AIAgents
from warsim.ai.config import load_config
from warsim.core.world import get_world
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=1)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--rules-orders", action="store_true", help="faction orders from the rules (to force fighting)")
    ap.add_argument("--steps", type=int, default=1, help="number of the first AI step; the steps before it use the rules")
    ap.add_argument("--ai-steps", type=int, default=1, help="AI steps to play in a row")
    a = ap.parse_args()
    world = get_world()
    cat = load_yaml("catastrophe_F.yaml")
    st = build_initial_state(world, load_yaml("start_dnieper_line.yaml"), cat)
    calls = []

    def log(r):
        calls.append(r)
        print(f"  [{r.role}] {r.provider}:{r.model} ok={r.ok} attempts={r.attempts} {r.latency_s}s "
              f"tokens in/out={r.usage.get('input')}/{r.usage.get('output')} ${r.cost_usd:.4f}"
              + ("" if r.ok else f"\n      error: {r.error[:300]}"))

    cfg = load_config()
    agents = AIAgents(cfg, {"catastrophe": cat}, log, lambda p: print("phase:", p))
    if a.rules_orders:
        from warsim.engine.factions_rule import faction_orders
        agents.faction_orders = lambda w, s, d, prev, rng, skip=None: {f: faction_orders(w, s, f, rng, d)
                                                            for f in sorted(x.id for x in s.factions.values() if x.playable)}
    for n in range(1, a.steps):
        st = run_step(world, st, n, 1.0, a.seed + n).state
    prev = ""
    for n in range(a.steps, a.steps + a.ai_steps):
        t0 = time.time()
        res = run_step(world, st, n, a.days, a.seed + n, agents=agents, prev_chronicle=prev)
        st, prev = res.state, res.artifacts["chronicle"]
        show(res, n, time.time() - t0)


def show(res, n: int, seconds: float) -> None:
    print(f"\n######## step {n} {res.state.date} done in {seconds:.0f}s")
    for f, od in res.artifacts["orders"].items():
        print(f"\n== {f} orders by {od['author']}")
        for d in od.get("directives", [])[:5]:
            print("   directive:", d)
        for o in od["orders"]:
            print(f"   {o['recipients'][0]:<12} {o['type']:<8} {o['target_unit'] or json.dumps(o['target'])[:70]:<60} {o['objective'][:70]}")
        if od.get("notebook_update"):
            print("   notebook:", od["notebook_update"][:300])
        for m in od.get("communications", []):
            print(f"   message to {m['to']}: {m['text'][:200]}")
    for f, d in res.artifacts["minor_states"].items():
        print(f"\n== {f}: {d['intent']}")
        for x in d["actions"]:
            print(f"   {x['type']} -> {x['toward']}: {x['description'][:200]}")
    print("\n== world events")
    for e in res.artifacts["events"]:
        print(f"   [{e['id']}] {e['label']} at {e.get('place', '')}: {e['text']} {e['effect']} {e.get('unit', '')}")
    print("\n== outcomes")
    for o in res.artifacts["outcomes"]:
        if o["type"] != "diplomacy":
            print("  ", o["type"], o["result"], "-", o["text"][:260])
        if o.get("decided_by"):
            print(f"      decided by {o['decided_by']} p={o['p']} roll={o['roll']:.2f} losses={o['losses']} against dice={o.get('against_dice')}: {o.get('reason', '')}")
    print("\n== chronicle\n", res.artifacts["chronicle"])
    print("== key moments", res.key_moments, "\n== warnings", res.warnings[:8])


if __name__ == "__main__":
    main()
