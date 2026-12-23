"""The turn after a capitulation: final report, stop of the run, continuing afterwards."""
import pytest

from warsim import final_report as F
from warsim.core.world import get_world
from warsim.engine import total_war as T
from warsim.engine.runner import Runner
from warsim.scenario import build_initial_state, load_yaml
from warsim.storage.campaign import Campaign


@pytest.fixture()
def lost(tmp_path):
    """Total war where the defender has no army left: it capitulates on the first day."""
    world = get_world()
    st = build_initial_state(world, load_yaml("start_total_war.yaml"))
    st.baseline["DNU"]["personnel"] *= 20
    return Campaign.create("lost", st, {"catastrophe": {"id": "F"}}, base_dir=tmp_path)


def run(c, days):
    r = Runner(c)
    r.start(days, "1d", ["key_moment", "warning"])
    r._thread.join(120)
    assert not r.status.error, r.status.log
    return r.status


@pytest.mark.parametrize("days", [1, 5, None])
def test_the_war_ends_with_a_report_and_the_run_stops(lost, days):
    s = run(lost, days)
    assert "war is over" in s.stop_reason and s.done_steps == 2 and lost.last_step() == 2
    assert [x["final"] for x in lost.steps()] == [False, False, True]
    assert lost.raw_state(1) == lost.raw_state(2)          # the map shows the final state
    art = lost.artifacts(2)
    rep = art["final_report"]
    assert rep["author"] == "rules" and rep["losers"] == ["DNU"] and "EDR" in rep["winners"]
    assert {x["id"] for x in rep["sections"]} >= {"how_it_ended", "why_lost", "road", "why_won", "losses", "weapons", "aftermath"}
    assert all(x["text"] for x in rep["sections"]) and rep["others"] and art["chronicle"]
    # numbers agree with the stored states
    a, b = lost.state(0), lost.state(1)
    for side in rep["sides"]:
        now = sum(e.strength.personnel for e in b.entities.values() if e.faction == side["id"] and e.kind != "person" and e.activity != "destroyed")
        assert side["now"] == now and side["military"] >= side["start"] - side["now"]
    # the player goes on with ordinary turns, and no second report comes
    s = run(lost, 1)
    assert s.stop_reason != "" and "war is over" not in s.stop_reason and lost.last_step() == 3
    assert not lost.steps()[3]["final"] and lost.state(3).date > lost.state(2).date
    assert a.date < b.date


def test_the_report_can_be_written_again(lost):
    run(lost, 1)
    lost.truncate_after(1)                                 # what a re-run of the final turn does
    assert run(lost, 1).done_steps == 1 and lost.steps()[2]["final"]


class Historian:
    notes, authors, cost = [], {}, 0.0

    def final_report(self, state, facts, others):
        self.facts = facts
        return {k: f"text of {k}" for k in ("title", "how_it_ended", "why_lost", "road", "why_won", "losses", "weapons", "aftermath")} \
            | {"others": [{"faction": others[0], "text": "It waits."}]}


def test_the_ai_gets_the_facts(lost):
    run(lost, 1)
    lost.truncate_after(1)
    ai = Historian()
    _, art = F.write(get_world(), lost, 1, ai)
    assert art["final_report"]["author"] == "ai" and art["final_report"]["title"] == "text of title"
    assert "DEFEATED: DNU Dnieper Union" in ai.facts and "LARGER WEAPONS" in ai.facts and len(ai.facts) < 25000


def test_weapons_are_told_apart():
    types = {"M": ("EDR", "missile_long"), "G": ("DNU", "mechanized")}
    o = {"type": "special", "kind": "strike", "result": "intercepted", "units": ["M"], "text": "A nuclear missile by M on X was stopped."}
    assert F._weapon(o, types) == ("EDR", "nuclear")
    assert F._weapon({**o, "text": "A missile by M on X was stopped."}, types) == ("EDR", "missile_long")
    assert F._weapon({"type": "strike", "result": "hit", "units": ["G"], "text": ""}, types) == ("DNU", "artillery")
    assert F._weapon({"type": "battle", "result": "attacker_won", "units": ["G"], "text": ""}, types) is None


def test_a_long_war_is_sampled_evenly():
    ev = [{"step": i, "date": str(i), "text": f"event {i}"} for i in range(300)] + [{"step": 300, "date": "x", "text": f"A {T.LEVEL_NAMES[0]} war with B is over"}]
    out = F.select_events(ev, 60)
    assert len(out) <= 60 and out[-1] == ev[-1] and out[0]["step"] < 10


def test_ids_become_names():
    names = {"DNU": "Dnieper Union", "EDR": "Eastern Directorate"}
    assert F._full_names("The Dnieper Union (DNU) lost; the EDR's army won.", names) == "The Dnieper Union lost; the Eastern Directorate's army won."


def test_report_comes_in_the_same_run_after_stop_and_after_a_failure(tmp_path, monkeypatch):
    """A stop request or a crash of the writer must not leave the war without its report."""
    from warsim.engine import runner as RR
    c = Campaign.create("c", build_initial_state(get_world(), load_yaml("start_total_war.yaml")), {"seed": 1}, base_dir=tmp_path)
    r = RR.Runner(c)
    real = RR.run_step

    def ends(world, state, n, days, seed, *a, **kw):
        res = real(world, state, n, days, seed, *a, **kw)
        res.artifacts["outcomes"].append({"type": "neighbour", "result": "war_over", "units": [], "factions": ["EDR", "DNU"], "text": "Over."})
        r.stop()
        return res
    monkeypatch.setattr(RR, "run_step", ends)
    r.start(7, "7d", [])
    r._thread.join(60)
    assert r.status.stop_reason == "stopped, the war is over" and c.steps()[-1]["final"] and c.steps()[-2]["flags"]
