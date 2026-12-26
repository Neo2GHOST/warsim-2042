import random
import time

import jsonschema
import pytest

import warsim.ai.agents as agents_mod
from warsim.ai.config import load_config, route, validate_config
from warsim.ai.llm import LLMResult, _fill_defaults, check_providers
from warsim.core.world import get_world, haversine_km
from warsim.engine import adjudicate as A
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
    d = _fill_defaults({"engagements": {"E1": {}}}, agents_mod.adj_schema(["E1"], ["U1"], ["Izium"]))
    assert d["key_moment"] is False and d["markers"] == [] and d["sector_summary"] == ""
    assert d["engagements"]["E1"] == {"narrative": "", "casualty_factor": 0}


@pytest.fixture()
def start():
    world = get_world()
    return world, build_initial_state(world, load_yaml("start_dnieper_line.yaml"), load_yaml("catastrophe_F.yaml"))


def fake_agents(monkeypatch, answer):
    """AIAgents whose model is `answer(role, faction, schema)`; None means that the model is down."""
    calls = []

    def fake_call(cfg, role, system, user, schema, *, faction=None, validate=None, log=None, max_tokens=None):
        data = answer(role, faction, schema)
        if data is not None:
            jsonschema.validate(data, schema)
        r = LLMResult(ok=data is not None, role=role, provider="fake", model="m", data=data, error="" if data else "down", prompt=user)
        calls.append(r)
        return r
    monkeypatch.setattr(agents_mod, "call_json", fake_call)
    return agents_mod.AIAgents(load_config(), {}, lambda r: None), calls


def hold_all(schema):
    return {"orders": {u: {"type": "hold", "objective": "wait"} for u in schema["properties"]["orders"]["required"]}}


def test_agents_orders_world_minor_states_and_fallback(monkeypatch, start):
    world, st = start

    def answer(role, faction, schema):
        if role == "faction.leader":
            return {"assessment": "calm", "directives": ["hold"], "public_statements": [{"medium": "radio", "text": "Calm."}],
                    "diplomacy": [{"to": "BSP", "text": "Sell us fuel."}], "notebook_update": f"plan of {faction}"}
        if role == "faction.staff":
            if faction != "DNU":
                return None
            d = hold_all(schema)
            d["orders"]["DNU-72MB"] = {"type": "move", "objective": "advance", "target_anchor": "Chuhuiv", "dir": "NE", "km": 5}
            return d
        if role == "world.events":
            return {k: {"title": "Wolves", "description": "Wolves near the camp.", "place": s["properties"]["place"]["enum"][0],
                        "marker": "other", "affected_unit": s["properties"]["affected_unit"]["enum"][-1], "effect": "morale_drop",
                        "severity": s["properties"]["severity"]["enum"][0], "affected_objective": "", "civilian_casualties": 5000} for k, s in schema["properties"].items()}
        if role == "faction.minor":
            return {"intent": "profit", "actions": [{"type": "aid", "toward": "DNU", "description": "Medicine."}],
                    "public_statement": "We are neutral.", "notebook_update": f"plan of {faction}"}
        if role == "god.chronicler":
            return {"chronicle": "A quiet day.", "public_news": ["Nothing new."], "key_moments": []}
        return None

    ag, calls = fake_agents(monkeypatch, answer)
    res = run_step(world, st, 1, 1.0, 3, agents=ag)
    dnu = res.artifacts["orders"]["DNU"]
    by = {o["recipients"][0]: o for o in dnu["orders"]}
    assert set(by) == {e.id for e in st.entities.values() if e.faction == "DNU"}          # one order for every unit
    assert by["DNU-72MB"]["target"] == {"anchor": "Chuhuiv", "dir": "NE", "km": 5.0}
    assert res.artifacts["orders"]["EDR"]["author"].startswith("rules")       # failed staff -> rules
    assert res.state.notebooks["DNU"] == "plan of DNU"
    assert res.artifacts["chronicle"] == "A quiet day." and res.artifacts["public_news"] == ["Nothing new."]
    # world: bounded effects, remembered in the state
    events = res.artifacts["events"]
    assert events and all(e["casualties"]["civilian"] <= 120 for e in events)
    assert [e["title"] for e in res.state.recent_events] == [e["label"] for e in events]
    # minor states: notebook, message to the side, limited supply effect
    assert res.artifacts["minor_states"] and all(res.state.notebooks[f] == f"plan of {f}" for f in res.artifacts["minor_states"])
    assert any(m["to"] == "DNU" and "Medicine" in m["text"] for m in res.state.messages)
    # the message to the Free Ports makes them act next turn, and they can read it
    calls.clear()
    run_step(world, res.state, 2, 1.0, 4, agents=ag)
    bsp = [c for c in calls if c.role == "faction.minor" and "decide for Black Sea Free Ports" in c.prompt]
    assert bsp and "Sell us fuel." in bsp[0].prompt


def test_world_agent_failure_uses_event_table(monkeypatch, start):
    world, st = start
    ag, _ = fake_agents(monkeypatch, lambda *a: None)
    res = run_step(world, st, 1, 3.0, 5, agents=ag)
    assert res.artifacts["minor_states"] == {}
    assert all("roll" in e for e in res.artifacts["events"])
    assert any("world agent failed" in w for w in res.warnings) and res.artifacts["chronicle"]


def test_staff_options_respect_range(start):
    world, st = start
    ag = agents_mod.AIAgents(load_config(), {}, lambda r: None)
    _, own, known, places = ag._situation(world, st, "EDR", "")
    options, _ = ag._options(world, st, own, known, places, 1.0)
    assert own["EDR-7AB"].near_anchor.split(" of ")[-1] in options["EDR-7AB"]["move"]   # the place it stands at is offered
    guns = options["EDR-7AB"]
    km = {i: haversine_km(own["EDR-7AB"].position.lat, own["EDR-7AB"].position.lon, k.position.lat, k.position.lon) for i, k in known.items()}
    assert set(guns["strike"]) == {i for i, d in km.items() if d <= 70} and not guns["attack"]
    assert options["EDR-DIR"]["stay"] == ["hold"] and not options["EDR-DIR"]["move"]
    schema = agents_mod.staff_schema(options)
    d = hold_all(schema)
    jsonschema.validate(d, schema)
    d["orders"]["EDR-7AB"] = {"type": "strike", "objective": "", "target_unit": "C-0000"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(d, schema)


def battle(world, st, judge, power=(3000, 3000)):
    st = st.model_copy(deep=True)
    a, d = st.entities["DNU-72MB"], st.entities["EDR-11MB"]
    a.strength.personnel, d.strength.personnel = power
    c = A.Ctx(world=world, st=st, rng=random.Random(1), days=1.0, step_no=1, date="2042-06-15",
              weather={"type": "clear", "move": 1.0, "fire": 1.0}, judge=judge)
    A.execute_attacks(c, [{"attacker": a.id, "target": d.id}])
    return next(o for o in c.outcomes if o["type"] == "battle")


def test_god_decides_battles_within_limits(start):
    world, st = start

    def verdict(winner):
        return lambda facts: {f["id"]: {"reason": "x", "winner": winner, "attacker_loss_pct": 0, "defender_loss_pct": 90, "retreat_km": 99}
                              for f in facts}
    won, held = battle(world, st, verdict("attacker")), battle(world, st, verdict("defender"))
    assert won["result"] == "attacker_won" and held["result"] == "defender_held" and won["decided_by"] == held["decided_by"] == "god"
    assert won["losses"]["defender"] == 420 and won["losses"]["attacker"] == 9          # 14 % and 0.3 %
    # an impossible victory is overruled by the engine
    impossible = battle(world, st, verdict("attacker"), power=(300, 9000))
    assert impossible["result"] == "defender_held" and impossible["decided_by"] == "dice"
    # no answer: the dice decide, exactly as without God
    a, b = battle(world, st, lambda facts: {}), battle(world, st, None)
    assert a == b


def test_run_progress_and_estimate():
    from warsim.engine.runner import Runner, RunStatus
    r = Runner(None)
    r.status = RunStatus(running=True, total_steps=4, done_steps=1, step_progress=0.6)
    r._t0 = time.time() - 160
    d = r.snapshot()
    assert d["progress"] == 0.4 and 235 < d["eta_s"] < 245 and not d["stopping"]
    r.stop()   # only the current step is finished
    d = r.snapshot()
    assert d["progress"] == 0.8 and d["stopping"] and 35 < d["eta_s"] < 45
    r.status.running, r.status.done_steps = False, 2
    d = r.snapshot()
    assert d["progress"] == 0.5 and d["eta_s"] is None and not d["stopping"]


def test_unlimited_run_goes_on_until_stopped(monkeypatch, tmp_path, start):
    from warsim.engine import runner as R
    from warsim.storage.campaign import Campaign
    monkeypatch.setattr("warsim.storage.campaign.CAMPAIGN_DIR", tmp_path)
    c = Campaign.create("endless", start[1], {"catastrophe": {"id": "F"}})
    r = R.Runner(c)
    r.start(None, "1d", [])
    t = time.time()
    while r.status.done_steps < 3 and time.time() - t < 60:
        assert r.status.running
        time.sleep(0.05)
    assert r.snapshot()["total_steps"] == 0 and r.snapshot()["eta_s"] is None
    r.stop()
    r._thread.join(60)
    assert r.status.stop_reason == "stopped by user" and not r.status.error
    assert c.last_step() == r.status.done_steps >= 3
    with pytest.raises(ValueError):
        r.start(0, "1d", [])


def test_tracks_follow_the_real_way(tmp_path, start):
    from warsim.storage.campaign import Campaign
    world, st = start
    c = Campaign.create("tracks", st, {}, base_dir=tmp_path)
    for n in range(1, 4):
        res = run_step(world, c.state(n - 1), n, 1.0, n)
        c.append_step(res.state, res.state.date, 1.0, 1, res.artifacts)
    t = c.tracks()
    assert t["units"] and t == c.tracks()
    for uid, segs in t["units"].items():
        pos = lambda n: (c.state(n).entities[uid].position.lat, c.state(n).entities[uid].position.lon)   # noqa: E731
        for n, pts in segs:
            assert tuple(pts[0]) == pos(n - 1) and tuple(pts[-1]) == pos(n) and len(pts) > 1
        moved = {n for n in range(1, 4) if pos(n) != pos(n - 1)}
        assert moved <= {n for n, _ in segs}


def test_run_stops_when_models_are_unavailable(monkeypatch, tmp_path):
    cfg = load_config()
    cfg["providers"]["lmstudio"]["base_url"] = "http://127.0.0.1:9/v1"
    problems = check_providers(cfg, agents_mod.ROLES)
    assert problems and "lmstudio" in problems[0]


def test_lm_studio_loads_the_recommended_settings(monkeypatch):
    import httpx
    from warsim.ai import llm
    from warsim.ai.config import load_config
    p, sent = load_config()["providers"]["lmstudio"], []
    req = httpx.Request("GET", "http://test")
    monkeypatch.setattr(llm.httpx, "get", lambda *a, **k: httpx.Response(200, json={"models": [{"key": p["model"], "loaded_instances": []}]}, request=req))
    monkeypatch.setattr(llm.httpx, "post", lambda url, json, **k: sent.append(json) or httpx.Response(200, json={}, request=req))
    llm.ensure_loaded("lmstudio", p, max_age_s=0)
    llm._loaded_at.clear()
    assert sent == [{"model": p["model"], "context_length": 60160, "parallel": 4, "eval_batch_size": 1024,
                     "flash_attention": True, "offload_kv_cache_to_gpu": True}]


def test_a_model_that_cannot_stop_thinking_gets_its_lowest_effort(monkeypatch):
    import httpx
    from warsim.ai import llm
    options = {"thinker": ["low", "medium", "high", "xhigh"], "gemma": ["off", "on"], "plain": None}
    models = [{"key": k, "variants": [k + "@q4"], "capabilities": {"reasoning": {"allowed_options": o}} if o else {}} for k, o in options.items()]
    req = httpx.Request("GET", "http://test")
    monkeypatch.setattr(llm, "_reasoning", {})
    monkeypatch.setattr(llm.httpx, "get", lambda *a, **k: httpx.Response(200, json={"models": models}, request=req))
    p = {"engine": "lmstudio", "base_url": "http://test/v1"}
    assert [llm._least_effort(p, m, None) for m in ("thinker", "thinker@q4", "gemma", "plain", "unknown")] == ["low", "low", "none", "none", "none"]
    assert llm._least_effort({"base_url": "http://test/v1"}, "thinker", None) == "none"   # another server: as configured

    sent = []
    answer = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
    monkeypatch.setattr(llm, "ensure_loaded", lambda *a, **k: None)
    monkeypatch.setattr(llm.httpx, "post", lambda url, json, **k: sent.append(json["reasoning_effort"]) or httpx.Response(200, json=answer, request=req))
    for eff in ("none", "high"):
        llm._call_openai_compatible("x", {**p, "model": "thinker", "reasoning_effort": eff}, {}, ["s"], "u", {}, 100)
    assert sent == ["low", "high"]                                                           # a chosen effort stays


def test_news_in_the_text_of_the_chronicle_are_taken_out():
    from warsim.ai.agents import split_chronicle
    text = "The front held.\n\nPUBLIC_NEWS: \n- Grain ships leave Odesa.\n- Calm.\n\n**KEY MOMENTS:**\n- The bridge fell."
    d = split_chronicle({"chronicle": text, "public_news": [], "key_moments": ["Kept."]})
    assert d == {"chronicle": "The front held.", "public_news": ["Grain ships leave Odesa.", "Calm."], "key_moments": ["Kept."]}
    plain = {"chronicle": "In public news from Odesa: calm.\nThe key moments were few.", "public_news": [], "key_moments": []}
    assert split_chronicle(plain) == plain
    assert split_chronicle({**plain, "chronicle": "CHRONICLE:\nThe front held."})["chronicle"] == "The front held."
