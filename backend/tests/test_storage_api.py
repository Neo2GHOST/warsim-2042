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


def test_shipped_sample_unpacks_and_never_overwrites(tmp_path):
    from warsim.storage.campaign import Campaign
    from warsim.storage.sample import export_sample, install_samples
    base = tmp_path / "campaigns"
    assert install_samples(base_dir=base) == ["Campaign 14", "Campaign 6"]
    assert sorted(p.name for p in base.iterdir()) == ["Campaign 14", "Campaign 6"]      # no temporary files left
    c = Campaign.open("Campaign 14", base)
    assert c.last_step() == 36 and c.artifacts(36)["final_report"] and c.artifacts(32)["orders"]   # the intro opens day 32
    c.close()
    c = Campaign.open("Campaign 6", base)
    last = c.last_step()
    assert last >= 100 and c.state(last).entities and c.artifacts(last)["chronicle"] and c.tracks()["units"]
    c.close()
    db = base / "Campaign 6" / "campaign.db"
    before = db.read_bytes()
    assert install_samples(base_dir=base) == [] and db.read_bytes() == before
    # packing it again gives the same campaign
    export_sample(db, tmp_path / "s" / "Again.warsim.xz")
    assert install_samples(tmp_path / "s", base) == ["Again"]
    a = Campaign.open("Again", base)
    assert a.last_step() == last and a.state(last) == Campaign.open("Campaign 6", base).state(last)
    # a damaged file is reported, not installed
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "Broken.warsim.xz").write_bytes(b"nonsense")
    assert install_samples(tmp_path / "bad", base) == [] and not (base / "Broken").exists()
