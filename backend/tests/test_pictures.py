import base64
import json
import threading
import time

import pytest

from warsim.ai import gpu, llm, pictures as X
from warsim.ai.config import load_config
from warsim.core.schemas import Marker
from warsim.core.world import get_world
from warsim.engine.runner import Runner
from warsim.scenario import build_initial_state, load_yaml
from warsim.storage.campaign import Campaign, CampaignError

JPEG = base64.b64encode(b"\xff\xd8\xff\xe0 picture").decode()


@pytest.fixture(scope="module")
def start():
    cat = load_yaml("catastrophe_F.yaml")
    return build_initial_state(get_world(), load_yaml("start_total_war.yaml"), cat, 1), cat


def _mark(st, i, typ, sig=0.6, desc="", lat=49.0, **cas):
    st.markers[i] = Marker(id=i, type=typ, label=typ, description=desc, position={"lat": lat, "lon": 35.0}, step=1, significance=sig, casualties=cas)


ORDERS = {"DNU": {"information": [{"to": "EDR", "text": "secret"}, {"to": "ALL", "text": "We will never yield."}]},
          "EDR": {"information": [{"to": "ALL", "text": "We will win."}]}, "PLS": {"information": [{"to": "ALL", "text": "Leave us alone."}]}}


def _choose(st, orders=None, limit=12, recent=(), outcomes=None):
    return X.choose(st, 1, {"orders": orders or {}, "outcomes": outcomes or []}, limit, list(recent), lambda f: (50.0, 30.0))


def test_only_important_events_are_chosen(start):
    st = start[0].model_copy(deep=True)
    st.markers.clear()
    _mark(st, "b", "battle", 0.9, kia=400)
    _mark(st, "s", "missile_strike", 0.2, "It attacked the brigade without effect.", 48.0)
    _mark(st, "r", "drone_activity", 0.2, "It photographed the area.", 47.8)
    _mark(st, "w", "weather", 0.4, "Rain.", 47.6)
    _mark(st, "f", "sabotage", 0.6, "An attempt at sabotage failed.", 47.5)
    assert _choose(st) == []
    _mark(st, "n", "nuclear_strike", 1.0, "", 46.0, civilian=2000)
    _mark(st, "c", "civilian_casualties", 0.6, "", 46.01, civilian=2000)     # the same incident
    _mark(st, "e", "epidemic", 0.8, "", 50.0, civilian=100)
    got = _choose(st, ORDERS)
    assert [x["type"] for x in got] == ["nuclear_strike", "epidemic", "statement", "propaganda"]   # on a big day both sides are heard
    assert got[2]["text"] == "We will never yield." and got[2]["marker"] is None
    assert len(_choose(st, ORDERS, limit=1)) == 1


def test_strikes_accidents_and_unrest_are_shown(start):
    st = start[0].model_copy(deep=True)
    st.markers.clear()
    _mark(st, "a", "missile_strike", 0.5, "It hit the brigade.", 48.0, kia=30, wia=50)
    _mark(st, "b", "air_sortie", 0.6, "The bridge is now damaged.", 47.0)
    for i, (lat, label) in enumerate([(46, "Bread Riot at the Depot"), (45, "Grain Mill Collapse"), (44, "Hoax Broadcast"), (43, "Grain Exchange Reopens"), (42, "School Concert Cancelled")]):
        _mark(st, f"o{i}", "other", 0.5, "Something happened after a protest.", lat)
        st.markers[f"o{i}"].label = label
    assert {x["marker"]: x["kind"] for x in _choose(st)} == {"a": "strike_troops", "b": "strike_site", "o0": "unrest", "o1": "accident", "o2": "propaganda", "o3": "other"}


def test_victims_of_older_disasters(start):
    st = start[0].model_copy(deep=True)
    st.markers.clear()
    dead = [{"type": "disaster", "kind": "flood", "result": "ongoing", "pos": [47.0, 35.0], "place": "X", "text": "40 more.", "losses": {"civilian": 40}, "toll": []},
            {"type": "disaster", "kind": "flood", "result": "phase", "pos": [45.0, 35.0], "place": "Y", "text": "draining"}]
    got = _choose(st, outcomes=dead)
    assert [(x["type"], x["kind"], x["marker"]) for x in got] == [("aftermath", "flood_after", None)]
    assert _choose(st, outcomes=dead, recent=[got, [], []]) == []          # not the same place again at once
    assert _choose(st, outcomes=dead, recent=[got, [], [], [], [], []])


def test_leaders_take_turns_and_do_not_speak_every_day(start):
    st = start[0].model_copy(deep=True)
    st.markers.clear()
    said = [{"type": "statement", "faction": "DNU"}]
    assert _choose(st, ORDERS)[0]["faction"] == "DNU"
    assert [x["type"] for x in _choose(st, ORDERS, recent=[said])] == ["propaganda"]
    spread = [{"type": "propaganda", "faction": "DNU"}]
    assert [(x["type"], x["faction"]) for x in _choose(st, ORDERS, recent=[said, spread])] == [("statement", "EDR")]


def test_scenes_fall_back_to_the_rules(start, monkeypatch):
    st = start[0].model_copy(deep=True)
    st.markers.clear()
    _mark(st, "e", "flood", 0.8, "A dam broke.")
    todo = _choose(st, ORDERS)
    monkeypatch.setattr(llm, "_call_openai_compatible", lambda *a: ("nonsense", {}, "stop", "m"))
    X.describe(load_config(), st, todo, {})
    assert all(len(x["scene"].split()) > 15 and x["caption"] for x in todo)
    assert any("silver-grey hair" in x["scene"] for x in todo)     # the president looks the same in every picture


def test_what_cannot_be_drawn_gets_no_picture(start, monkeypatch):
    st = start[0].model_copy(deep=True)
    st.markers.clear()
    _mark(st, "o", "other", 0.6, "Prices rose.", 45.0)
    _mark(st, "e", "flood", 0.8, "A dam broke.", 49.0, civilian=50)
    todo = _choose(st)
    answer = {"pictures": [{"event": str(i), "drawable": False, "scene": "", "caption": "c"} for i in (1, 2)]}
    monkeypatch.setattr(llm, "_call_openai_compatible", lambda *a: (json.dumps(answer), {}, "stop", "m"))
    X.describe(load_config(), st, todo, {})
    assert [x["type"] for x in todo] == ["flood"]


def test_models_never_work_at_the_same_time():
    log, inside = [], threading.Event()

    def ask():
        with gpu.text():
            log.append("text")
            inside.set()
            time.sleep(0.2)
            log.append("text end")
    a = threading.Thread(target=ask)
    a.start()
    inside.wait()
    with gpu.pictures():
        assert log == ["text", "text end"]
        b = threading.Thread(target=ask)
        b.start()
        time.sleep(0.1)
        assert log == ["text", "text end"]
    a.join()
    b.join()
    assert len(log) == 4


class FakePainter:
    fail = False

    def __init__(self, s):
        self.events.append("start")

    def wait(self):
        if self.fail:
            raise X.PictureError("no memory")

    def draw(self, prompt, seed):
        return JPEG

    def close(self):
        self.events.append("end")


@pytest.mark.parametrize("fail", [False, True])
def test_language_model_comes_back(monkeypatch, fail):
    events = []
    monkeypatch.setattr(FakePainter, "events", events, raising=False)
    monkeypatch.setattr(FakePainter, "fail", fail)
    monkeypatch.setattr(X, "Painter", FakePainter)
    monkeypatch.setattr(X, "missing", lambda s: [])
    free = iter([500, 500, 20000])
    monkeypatch.setattr(gpu, "free_mb", lambda: next(free))
    monkeypatch.setattr(X, "lmstudio_unload", lambda cfg, done: (events.append("unload"), done.append({"m": 1})))
    monkeypatch.setattr(X, "lmstudio_load", lambda x: events.append("load"))
    todo = [{"id": "a", "type": "flood", "scene": "water"}]
    note = X.draw({}, todo)
    assert events == ["unload", "start", "end", "load"]
    assert ("jpeg" in todo[0]) != fail and bool(note) == fail


def test_loaded_model_keeps_its_settings(monkeypatch):
    calls, loaded = [], [{"id": "x1", "config": {"context_length": 32768, "parallel": 2, "flash_attention": True, "other": 1}}]

    class R:
        status_code, text = 200, ""

        def raise_for_status(self): ...

        def json(self):
            return {"models": [{"key": "gem", "loaded_instances": loaded}, {"key": "other", "loaded_instances": [{"id": "o"}]}]}

    def post(url, json, **kw):
        calls.append((url.rsplit("/", 1)[1], json))
        if url.endswith("/unload"):
            loaded.clear()
        return R()
    monkeypatch.setattr(llm.httpx, "get", lambda *a, **k: R())
    monkeypatch.setattr(llm.httpx, "post", post)
    done = []
    llm.lmstudio_unload({"providers": {"lm": {"engine": "lmstudio", "base_url": "http://localhost:1/v1", "model": "gem"}}}, done)
    llm.lmstudio_load(done[0])
    assert calls == [("unload", {"instance_id": "x1"}), ("load", {"model": "gem", "context_length": 32768, "parallel": 2, "flash_attention": True})]


def test_pictures_are_stored_with_the_step(start, tmp_path, monkeypatch):
    st, cat = start
    c = Campaign.create("P", st, {"catastrophe": cat}, tmp_path)
    s1 = st.model_copy(deep=True)
    s1.markers.clear()
    _mark(s1, "n", "nuclear_strike", 1.0, "", 46.0, civilian=2000)
    c.append_step(s1, st.date, 1, artifacts={"orders": ORDERS, "weather": {"type": "rain"}})
    monkeypatch.setattr(X, "missing", lambda s: [])
    monkeypatch.setattr(llm, "_call_openai_compatible", lambda *a: ("{}", {}, "stop", "m"))
    monkeypatch.setattr(X, "draw", lambda cfg, todo, *a: [x.update(jpeg=JPEG) for x in todo] and "")
    r = Runner(c)
    r.start_pictures(1)
    r._thread.join(20)
    assert r.status.log == ["3 of 3 pictures drawn"], r.status.log
    assert r.status.error == "" and not r.status.running
    pics = c.artifacts(1)["pictures"]
    assert [p["type"] for p in pics] == ["nuclear_strike", "statement", "propaganda"] and pics[0]["marker"] == "n"
    assert c.picture(pics[0]["img"]).startswith(b"\xff\xd8")
    with pytest.raises(CampaignError):
        c.picture(c.steps()[0]["state_hash"])      # only pictures leave through this door
    monkeypatch.setattr(X, "draw", lambda cfg, todo, *a: "no pictures")
    r.start_pictures(1)
    r._thread.join(20)
    assert c.artifacts(1)["pictures"] == pics      # a failure keeps the old ones
    assert json.dumps(pics)
    c.close()


@pytest.mark.parametrize("mode", ["step", "off"])
def test_pictures_of_a_run(start, tmp_path, monkeypatch, mode):
    st, cat = start
    c = Campaign.create("R", st, {"catastrophe": cat}, tmp_path)
    monkeypatch.setattr(X, "missing", lambda s: [])
    monkeypatch.setattr(X, "settings", lambda cfg: {**X.DEFAULTS, "mode": mode})
    monkeypatch.setattr(llm, "check_providers", lambda *a: [])
    monkeypatch.setattr(llm, "_call_openai_compatible", lambda *a: ("{}", {}, "stop", "m"))
    monkeypatch.setattr(X, "choose", lambda state, n, *a: [{"id": f"e{n}", "marker": None, "type": "flood", "kind": "flood", "faction": None, "lat": 50.0, "lon": 30.0,
                                                            "title": "T", "text": "", "casualties": {}, "score": 90}])
    draws = []

    def draw(cfg, todo, *a):
        draws.append((c.last_step(), len(todo)))
        for x in todo:
            x["jpeg"] = JPEG
        return ""
    monkeypatch.setattr(X, "draw", draw)
    r = Runner(c)
    r.start(2, "1d", [], use_ai=True)
    r._thread.join(50)
    assert not r.status.running and r.status.error == "" and c.last_step() == 2
    # once per turn, before the step is shown
    assert draws == {"step": [(0, 1), (1, 1)], "off": []}[mode]
    assert [p["step"] for p in c.pictures()] == ([] if mode == "off" else [1, 2])
    c.close()


def test_a_sample_keeps_its_pictures(start, tmp_path):
    from warsim.storage.sample import SUFFIX, export_sample, install_samples
    st, cat = start
    c = Campaign.create("S", st, {"catastrophe": cat}, tmp_path / "a")
    c.append_step(st.model_copy(deep=True), st.date, 1, artifacts={"orders": {}})
    with c.tx():
        c.add_pictures(1, [{"id": "x", "type": "flood", "jpeg": JPEG}])
    c.close()
    export_sample(tmp_path / "a" / "S" / "campaign.db", tmp_path / "s" / ("S" + SUFFIX))
    assert install_samples(tmp_path / "s", tmp_path / "b") == ["S"]
    c = Campaign(tmp_path / "b" / "S" / "campaign.db")
    assert c.picture(c.pictures()[0]["img"]) == base64.b64decode(JPEG)
    c.close()
