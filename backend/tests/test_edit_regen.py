import time

import pytest
from fastapi.testclient import TestClient

import warsim.storage.campaign as storage
from warsim.api import app as app_module


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "CAMPAIGN_DIR", tmp_path)
    app_module._campaigns.clear()
    app_module._runners.clear()
    cl = TestClient(app_module.app)
    assert cl.post("/api/campaigns", json={"name": "ed"}).status_code == 200
    yield cl
    for c in app_module._campaigns.values():
        c.close()
    app_module._campaigns.clear()
    app_module._runners.clear()


def _wait(cl):
    for _ in range(400):
        s = cl.get("/api/campaigns/ed/run").json()
        if not s["running"]:
            return s
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_edit_texts_orders_and_rerun(client):
    cl = client
    cl.post("/api/campaigns/ed/run", json={"advance_days": 3, "step_size": "1d", "pause_on": []})
    assert _wait(cl)["done_steps"] == 3

    # editing the chronicle of step 2 needs confirmation, then discards step 3
    r = cl.put("/api/campaigns/ed/steps/2/artifacts/chronicle", json={"data": "Edited history."})
    assert r.status_code == 409
    r = cl.put("/api/campaigns/ed/steps/2/artifacts/chronicle", json={"data": "Edited history.", "confirm_discard": True})
    assert r.status_code == 200 and [s["step_no"] for s in r.json()["steps"]] == [0, 1, 2]
    art = cl.get("/api/campaigns/ed/steps/2/artifacts").json()
    assert art["chronicle"] == "Edited history." and art["_meta"]["chronicle"]["locked"]

    # undo puts the generated chronicle back, redo the edited one
    assert cl.post("/api/campaigns/ed/steps/2/undo", json={}).json()["ok"]
    assert cl.get("/api/campaigns/ed/steps/2/artifacts").json()["chronicle"] != "Edited history."
    assert cl.post("/api/campaigns/ed/steps/2/redo", json={}).json()["ok"]
    assert cl.get("/api/campaigns/ed/steps/2/artifacts").json()["chronicle"] == "Edited history."

    # notebook text in the state
    r = cl.post("/api/campaigns/ed/steps/2/ops", json={"ops": [{"op": "set_text", "field": "notebook", "faction": "DNU", "text": "Hold Kharkiv."}]})
    assert r.status_code == 200
    assert cl.get("/api/campaigns/ed/steps/2/state").json()["notebooks"]["DNU"] == "Hold Kharkiv."

    # edit orders of step 2: every DNU unit holds; then re-run step 2 with them
    orders = cl.get("/api/campaigns/ed/steps/2/artifacts").json()["orders"]
    for o in orders["DNU"]["orders"]:
        o.update(type="hold", target=None, target_unit=None)
    bad = {"DNU": {"orders": [{"recipients": ["DNU-72MB"], "type": "fly"}]}}
    assert cl.put("/api/campaigns/ed/steps/2/artifacts/orders", json={"data": bad}).status_code == 400
    assert cl.put("/api/campaigns/ed/steps/2/artifacts/orders", json={"data": orders}).status_code == 200
    assert cl.post("/api/campaigns/ed/steps/2/rerun", json={}).status_code == 200
    assert _wait(cl)["done_steps"] == 1
    art = cl.get("/api/campaigns/ed/steps/2/artifacts").json()
    assert art["orders"]["DNU"]["author"] == "user (edited)"
    assert all(o["type"] == "hold" for o in art["orders"]["DNU"]["orders"])
    assert art["orders"]["EDR"]["author"] == "rules"
