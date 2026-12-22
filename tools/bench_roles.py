"""Benchmark one model on every agent role with the real prompts of the game.

Situations come from rule-based steps with fighting. Besides valid JSON it checks whether the content makes sense:
supplies, attack reach, real contact ids, sensible winners, no invented numbers.

  .venv/Scripts/python tools/bench_roles.py --base-url http://localhost:1235/v1 --model google/gemma-4-e2b
  .venv/Scripts/python tools/bench_roles.py --provider strata1
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from warsim.ai.config import load_config
from warsim.ai.exam import GROUPS, exam_config, grade, run_exam
from warsim.ai.llm import check_providers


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
    cfg = exam_config(cfg, name)
    if problems := check_providers(cfg, ["default"]):
        raise SystemExit("; ".join(problems))
    for x in cfg["routing"].values():
        if a.reasoning_effort:
            x["reasoning_effort"] = a.reasoning_effort
        if a.max_tokens:
            x["max_tokens"] = a.max_tokens

    raw = run_exam(cfg, only, a.situations, a.parallel)
    calls, content, notes = raw["calls"], raw["content"], raw["notes"]
    print(f"steps used: {raw["steps"]}; {len(calls)} calls, wall {raw["seconds"]:.0f} s at {a.parallel} parallel jobs\n")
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
    g = grade(raw)
    print(f"\nverdict: {g['verdict']}; about {g['step_seconds']} s per step")
    for x in g["tasks"]:
        print(f"  {x['grade']:<5} {x['key']:<12} answers {x['answers'][0]}/{x['answers'][1]}, checks {x['checks'][0]}/{x['checks'][1]}")
    if a.out:
        Path(a.out).write_text(json.dumps([{"tag": t, **r.log_record()} for t, r in calls], ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
