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
    ap.add_argument("--god-local", action="store_true", help="route god.adjudicator to strata1 (test without Claude)")
    ap.add_argument("--rules-orders", action="store_true", help="faction orders from the rules (to force fighting)")
    ap.add_argument("--steps", type=int, default=1, help="rule-based warm-up steps before the AI step")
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
    if a.god_local:
        cfg["routing"]["god.adjudicator"] = {"provider": "strata1", "reasoning_effort": "low", "max_tokens": 8000}
    agents = AIAgents(cfg, {"catastrophe": cat}, log, lambda p: print("phase:", p))
    if a.rules_orders:
        from warsim.engine.factions_rule import faction_orders
        agents.faction_orders = lambda w, s, d, prev, rng: {f: faction_orders(w, s, f, rng, d)
                                                            for f in sorted(x.id for x in s.factions.values() if x.playable)}
    for n in range(1, a.steps):
        st = run_step(world, st, n, 1.0, a.seed + n).state
    t0 = time.time()
    res = run_step(world, st, a.steps, a.days, a.seed, agents=agents)
    print(f"\nstep done in {time.time() - t0:.0f}s, cost ${agents.cost:.4f}")
    for f, od in res.artifacts["orders"].items():
        print(f"\n== {f} orders by {od['author']}")
        for d in od.get("directives", [])[:5]:
            print("   directive:", d)
        for o in od["orders"]:
            print(f"   {o['recipients'][0]:<12} {o['type']:<8} {json.dumps(o['target'])[:70]:<72} {o['objective'][:60]}")
        if od.get("notebook_update"):
            print("   notebook:", od["notebook_update"][:300])
        for s in od.get("public_statements", []):
            print("   statement:", s["text"][:200])
    print("\n== outcomes")
    for o in res.artifacts["outcomes"]:
        print("  ", o["type"], o["result"], "-", o["text"][:200])
    print("\n== chronicle\n", res.artifacts["chronicle"])
    print("\n== warnings", res.warnings[:8])


if __name__ == "__main__":
    main()
