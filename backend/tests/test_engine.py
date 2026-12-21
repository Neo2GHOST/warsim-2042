import time

import pytest
from fastapi.testclient import TestClient

import warsim.storage.campaign as storage
from warsim.api import app as app_module
from warsim.core.world import get_world
from warsim.engine.movement import advance
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml


@pytest.fixture(scope="module")
def world():
    return get_world()


@pytest.fixture()
def state(world):
    return build_initial_state(world, load_yaml("start_dnieper_line.yaml"), load_yaml("catastrophe_F.yaml"))


def test_movement_avoids_water(world):
    # Kherson -> Nova Kakhovka by land; the path must not enter sea or lake cells
    start, goal = (46.64, 32.61), (46.76, 33.37)
    pos, path, _ = advance(world, {}, start, goal, "mechanized", 200)
    for lat, lon in path:
        assert world.base_terrain(world.cell_of(lat, lon)) not in ("sea", "lake")


def test_step_is_deterministic(world, state):
    a = run_step(world, state, 1, 1.0, 42)
    b = run_step(world, state, 1, 1.0, 42)
    assert a.state.model_dump() == b.state.model_dump()
    assert a.artifacts["dice"] == b.artifacts["dice"]
    assert a.state.date == "2042-06-15"


def test_short_and_long_steps(world, state):
    r = run_step(world, state, 1, 0.25, 1)
    assert r.state.date == "2042-06-14T06:00"
    r = run_step(world, state, 1, 7, 1)
    assert r.state.date == "2042-06-21"


def test_campaign_of_two_weeks_has_fighting_and_valid_ops(world, state):
    kinds = set()
    for n in range(1, 15):
        r = run_step(world, state, n, 1.0, 500 + n)
        state = r.state
        kinds |= {o["type"] for o in r.artifacts["outcomes"]}
        assert not [w for w in r.warnings if "outside the world" in w]
        assert r.artifacts["chronicle"]
    assert "battle" in kinds and "strike" in kinds
    for e in state.entities.values():
        assert 0 <= e.strength.morale <= 1 and e.strength.personnel >= 0


def test_run_via_api(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "CAMPAIGN_DIR", tmp_path)
    app_module._campaigns.clear()
    app_module._runners.clear()
    cl = TestClient(app_module.app)
    assert cl.post("/api/campaigns", json={"name": "run"}).status_code == 200
    r = cl.post("/api/campaigns/run/run", json={"advance_days": 3, "step_size": "1d", "pause_on": []})
    assert r.status_code == 200, r.text
    for _ in range(200):
        s = cl.get("/api/campaigns/run/run").json()
        if not s["running"]:
            break
        time.sleep(0.05)
    assert s["error"] == "" and s["done_steps"] == 3, s
    info = cl.get("/api/campaigns/run").json()
    assert [x["step_no"] for x in info["steps"]] == [0, 1, 2, 3]
    art = cl.get("/api/campaigns/run/steps/2/artifacts").json()
    assert {"orders", "outcomes", "chronicle", "weather"} <= set(art)
    # editing an earlier step needs confirmation, truncate discards the future
    assert cl.post("/api/campaigns/run/steps/1/truncate", json={}).status_code == 409
    t = cl.post("/api/campaigns/run/steps/1/truncate", json={"confirm_discard": True}).json()
    assert t["discarded"] == 2 and t["trash"]["steps"] == 2
    # regenerated step 2 uses the same seed -> same result as before
    cl.post("/api/campaigns/run/run", json={"advance_days": 1, "step_size": "1d", "pause_on": []})
    for _ in range(200):
        if not cl.get("/api/campaigns/run/run").json()["running"]:
            break
        time.sleep(0.05)
    art2 = cl.get("/api/campaigns/run/steps/2/artifacts").json()
    assert art2["dice"] == art["dice"]
    for c in app_module._campaigns.values():
        c.close()
    app_module._campaigns.clear()
    app_module._runners.clear()
