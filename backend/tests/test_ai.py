import random

import warsim.ai.agents as agents_mod
from warsim.ai.config import load_config, route, validate_config
from warsim.ai.llm import LLMResult, _fill_defaults
from warsim.core.world import get_world
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml


def test_routing_and_config():
    cfg = load_config()
    validate_config(cfg)
    name, p, r = route(cfg, "faction.staff", "DNU")
    assert name in cfg["providers"] and r["provider"] == name
    cfg["routing"]["faction.DNU.staff"] = {"provider": "anthropic", "model": "claude-opus-5-5"}
    assert route(cfg, "faction.staff", "DNU")[0] == "anthropic"
    assert route(cfg, "faction.staff", "EDR")[0] != "anthropic"


def test_fill_defaults_only_simple_fields():
    d = _fill_defaults({"engagements": [{"id": "E1"}]}, agents_mod.ADJ_SCHEMA)
    assert d["key_moment"] is False and d["markers"] == [] and d["sector_summary"] == ""
    assert d["engagements"][0]["narrative"] == "" and d["engagements"][0]["casualty_factor"] == 0


def test_agents_orders_conversion_and_fallback(monkeypatch):
    world = get_world()
    st = build_initial_state(world, load_yaml("start_dnieper_line.yaml"), load_yaml("catastrophe_F.yaml"))

    def fake_call(cfg, role, system, user, schema, *, faction=None, validate=None, log=None, max_tokens=None):
        if role == "faction.leader":
            data = {"assessment": "calm", "directives": ["hold"], "public_statements": [{"medium": "radio", "text": "Calm."}],
                    "diplomacy": [], "notebook_update": f"plan of {faction}"}
        elif role == "faction.staff" and faction == "DNU":
            data = {"orders": [
                {"unit_id": "DNU-72MB", "type": "move", "objective": "advance", "target_anchor": "Chuhuiv", "dir": "NE",
                 "km": 5, "target_unit": "", "conditions": ""},
                {"unit_id": "EDR-4TB", "type": "hold", "objective": "not ours", "target_anchor": "", "dir": "", "km": 0,
                 "target_unit": "", "conditions": ""},
            ]}
            assert validate(data)  # the foreign unit is reported as an error
        elif role == "faction.staff":
            return LLMResult(ok=False, role=role, provider="fake", model="m", error="down")
        else:
            data = {"chronicle": "A quiet day.", "public_news": ["Nothing new."], "key_moments": []}
        r = LLMResult(ok=True, role=role, provider="fake", model="m", data=data)
        log(r)
        return r

    monkeypatch.setattr(agents_mod, "call_json", fake_call)
    logged = []
    ag = agents_mod.AIAgents(load_config(), {}, logged.append)
    res = run_step(world, st, 1, 1.0, 3, agents=ag)
    dnu = res.artifacts["orders"]["DNU"]
    assert [o["recipients"][0] for o in dnu["orders"]] == ["DNU-72MB"]
    assert dnu["orders"][0]["target"] == {"anchor": "Chuhuiv", "dir": "NE", "km": 5.0}
    assert res.artifacts["orders"]["EDR"]["author"].startswith("rules")       # failed staff -> rules
    assert res.state.notebooks["DNU"] == "plan of DNU"
    assert res.artifacts["chronicle"] == "A quiet day." and res.artifacts["public_news"] == ["Nothing new."]
    assert logged
