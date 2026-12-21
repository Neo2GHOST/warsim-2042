import time

import pytest
from fastapi.testclient import TestClient

import warsim.ai.llm as llm
import warsim.storage.campaign as storage
from warsim.ai.llm import LLMResult
from warsim.api import app as app_module


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "CAMPAIGN_DIR", tmp_path)
    app_module._campaigns.clear()
    app_module._runners.clear()
    yield TestClient(app_module.app)
    for c in app_module._campaigns.values():
        c.close()
    app_module._campaigns.clear()
    app_module._runners.clear()


def _run(cl, name, days):
    cl.post(f"/api/campaigns/{name}/run", json={"advance_days": days, "step_size": "1d", "pause_on": []})
    for _ in range(400):
        s = cl.get(f"/api/campaigns/{name}/run").json()
        if not s["running"]:
            return s
        time.sleep(0.05)
    raise AssertionError("run did not finish")


@pytest.mark.parametrize("cat", ["catastrophe_A.yaml", "catastrophe_B.yaml", "catastrophe_F.yaml"])
def test_scenarios_create_brief_and_run(cl, cat):
    name = "s" + cat[12]
    assert cl.post("/api/campaigns", json={"name": name, "catastrophe": cat}).status_code == 200
    b = cl.get(f"/api/campaigns/{name}/steps/0/artifacts").json()["briefing"]
    assert b["world"] and b["why_war"] and {"DNU", "EDR"} <= {c["id"] for c in b["factions"]}
    s = _run(cl, name, 3)
    assert s["error"] == "" and s["done_steps"] == 3


def test_briefer_agent_rewrites_briefing(cl, monkeypatch):
    assert cl.post("/api/campaigns", json={"name": "br"}).status_code == 200
    base = cl.get("/api/campaigns/br/steps/0/artifacts").json()["briefing"]

    def fake(cfg, role, system, user, schema, *, faction=None, validate=None, log=None, max_tokens=None):
        assert role == "god.briefer"
        data = {"world": "A colder, poorer world.", "why_war": "Coal and water.",
                "factions": [{"id": c["id"], "title": c["title"], "text": "Card."} for c in base["factions"]]}
        assert validate(data) == []
        r = LLMResult(ok=True, role=role, provider="fake", model="m", data=data)
        log(r)
        return r

    monkeypatch.setattr(llm, "call_json", fake)
    r = cl.post("/api/campaigns/br/briefing/generate", json={})
    assert r.status_code == 200, r.text
    art = cl.get("/api/campaigns/br/steps/0/artifacts").json()
    assert art["briefing"]["world"] == "A colder, poorer world." and art["_meta"]["briefing"]["locked"]
    assert cl.get("/api/campaigns/br/steps/0/calls").json()[0]["role"] == "god.briefer"
