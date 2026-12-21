import pytest
from fastapi.testclient import TestClient

import warsim.storage.campaign as storage
from warsim.api import app as app_module
from warsim.core.schemas import WorldState
from warsim.storage.campaign import Campaign, DiscardRequired


@pytest.fixture()
def tmp_campaigns(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "CAMPAIGN_DIR", tmp_path)
    app_module._campaigns.clear()
    yield tmp_path
    for c in app_module._campaigns.values():
        c.close()
    app_module._campaigns.clear()


def test_edit_undo_redo_discard_restore(tmp_campaigns):
    c = Campaign.create("t1", WorldState(date="2042-06-14"), {})
    s1 = WorldState(date="2042-06-15", owner={"x": "A"})
    c.append_step(s1, "2042-06-14", 1)
    c.append_step(WorldState(date="2042-06-16"), "2042-06-15", 1)
    assert c.last_step() == 2

    edited = WorldState(date="2042-06-15", owner={"x": "B"})
    with pytest.raises(DiscardRequired):
        c.record_edit(1, edited, [], "user")
    c.record_edit(1, edited, [{"op": "x"}], "user", confirm_discard=True)
    assert c.last_step() == 1 and c.state(1).owner == {"x": "B"}
    assert c.trash_info()["steps"] == 1

    assert c.undo(1) and c.state(1).owner == {"x": "A"}
    assert c.redo(1) and c.state(1).owner == {"x": "B"}

    assert c.restore_trash() == 1
    assert c.last_step() == 2 and c.state(1).owner == {"x": "A"}
    c.close()


def test_api_flow(tmp_campaigns):
    cl = TestClient(app_module.app)
    assert "fiction" in cl.get("/api/info").json()["fiction_notice"]
    r = cl.post("/api/campaigns", json={"name": "demo"})
    assert r.status_code == 200, r.text
    st = cl.get("/api/campaigns/demo/steps/0/state").json()
    assert st["entities"]["DNU-72MB"]["faction"] == "DNU"
    cell = next(iter(st["owner"]))
    ok = cl.post("/api/campaigns/demo/steps/0/ops", json={"ops": [
        {"op": "set_owner", "cells": [cell], "owner": "EDR"},
        {"op": "move_entity", "id": "DNU-72MB", "position": {"lat": 49.95, "lon": 36.5}},
    ]})
    assert ok.status_code == 200, ok.text
    bad = cl.post("/api/campaigns/demo/steps/0/ops", json={"ops": [{"op": "remove_entity", "id": "NOPE"}]})
    assert bad.status_code == 422
    assert cl.post("/api/campaigns/demo/steps/0/undo", json={}).json()["ok"]
    st2 = cl.get("/api/campaigns/demo/steps/0/state").json()
    assert st2["owner"][cell] == st["owner"][cell]
    res = cl.post("/api/resolve", json={"spec": {"anchor": "Izium", "dir": "S", "km": 10}}).json()
    assert "Izium" in res["describe"]
    assert cl.get("/api/layers/rivers").status_code == 200
