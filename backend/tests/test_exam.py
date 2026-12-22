import re
import time

import pytest
from fastapi.testclient import TestClient

from warsim.ai import exam as E
from warsim.ai import llm
from warsim.ai.config import load_config
from warsim.api import app as app_module


def _answer(schema, pick):
    t = schema.get("type")
    if "enum" in schema:
        return pick(schema["enum"])
    if t == "object":
        return {k: _answer(v, pick) for k, v in schema["properties"].items()}
    if t == "array":
        return [_answer(schema["items"], pick) for _ in range(schema.get("minItems", 0))]
    return {"number": schema.get("minimum", 1), "integer": schema.get("minimum", 1), "boolean": False}.get(t, "Quiet day.")


@pytest.fixture()
def model(monkeypatch):
    def use(fn):
        monkeypatch.setattr(llm, "_call_openai_compatible", fn)
        monkeypatch.setattr(E, "check_providers", lambda cfg, roles: [])
        monkeypatch.setattr(E, "model_size", lambda *a: 4.6)
    return use


def _wait(cl):
    for _ in range(600):
        s = cl.get("/api/ai/exam").json()
        if not s["running"]:
            return s
        time.sleep(0.05)
    raise AssertionError("exam did not finish")


def test_bad_model_is_recognised(model):
    import json
    model(lambda pname, p, r, sysb, user, schema, mt: (json.dumps(_answer(schema, lambda e: e[0])), {}, "stop", "tiny"))
    cl = TestClient(app_module.app)
    s = cl.post("/api/ai/exam", json={"provider": "lmstudio"}).json()
    assert s["running"] and s["min_b"] == 14 and s["good_b"] == 25
    assert cl.post("/api/ai/exam", json={"provider": "lmstudio"}).status_code == 409
    r = _wait(cl)["result"]
    assert r["verdict"] == "bad" and r["size_b"] == 4.6 and len(r["tasks"]) == 8
    judge = next(t for t in r["tasks"] if t["key"] == "judge")
    assert judge["grade"] == "bad" and judge["problems"]      # the same winner every time


def test_broken_answers_and_errors(model, monkeypatch):
    model(lambda *a: ("no json", {}, "stop", "tiny"))
    cl = TestClient(app_module.app)
    cl.post("/api/ai/exam", json={"provider": "lmstudio"})
    r = _wait(cl)["result"]
    assert r["verdict"] == "bad" and all(t["grade"] == "bad" for t in r["tasks"])
    monkeypatch.setattr(E, "check_providers", lambda cfg, roles: ["no answer"])
    cl.post("/api/ai/exam", json={"provider": "lmstudio"})
    s = _wait(cl)
    assert s["error"] == "no answer" and not s["result"]
    assert cl.post("/api/ai/exam", json={"provider": "anthropic"}).status_code == 400
    assert cl.post("/api/ai/exam", json={"provider": "nobody"}).status_code == 404


def test_unsaved_settings_are_tested(monkeypatch):
    seen = {}
    monkeypatch.setattr(app_module, "test_provider", lambda cfg, n: seen.update(cfg["providers"][n]) or {"ok": True})
    cfg = load_config()
    cfg["providers"]["lmstudio"]["base_url"] = "http://localhost:9/v1"
    assert TestClient(app_module.app).post("/api/ai/test", json={"provider": "lmstudio", "config": cfg}).json()["ok"]
    assert seen["base_url"] == "http://localhost:9/v1" and load_config()["providers"]["lmstudio"]["base_url"] != seen["base_url"]


def test_model_size():
    p = {"engine": "generic", "base_url": "http://localhost:9/v1"}
    size = lambda m: E.model_size(p, None, m)   # noqa: E731
    assert size("google/gemma-4-26b-a4b-qat") == 26 and size("Qwen3-14B-Instruct") == 14 and size("some-model") is None
    assert re.fullmatch(r"\d+", str(E.MIN_B))


def test_one_weak_side_task_does_not_spoil_the_verdict():
    from types import SimpleNamespace as N

    def verdict(**wrong):
        calls = [("", N(role=r, ok=True, latency_s=1, error="", model="m")) for _, roles, _ in E.TASKS.values() for r in roles]
        content = {f"{g}: check": [10 - wrong.get(g, 0), 10] for g in E.TASKS}
        return E.grade({"calls": calls, "content": content, "notes": [], "samples": {}, "seconds": 1, "groups": E.GROUPS})["verdict"]

    assert verdict() == verdict(minor=3) == "good"
    assert verdict(minor=3, world=3) == verdict(judge=3) == verdict(minor=8) == "limited"
    assert verdict(judge=8) == "bad"
