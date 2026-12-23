"""Losses of the incidents: the numbers shown on the map agree with the state."""
from warsim.core.world import get_world
from warsim.engine import adjudicate as A
from warsim.engine.step import run_step
from warsim.engine.toll import correct, count, toll
from warsim.scenario import build_initial_state, load_yaml

START = load_yaml("start_total_war.yaml")


def test_losses_agree_with_the_state_and_with_each_other():
    w = get_world()
    st, seen = build_initial_state(w, START), set()
    for n in range(1, 9):
        res = run_step(w, st, n, 7, 40 + n)
        last = {}
        for o in res.artifacts["outcomes"]:
            men = {}
            for r in o.get("toll") or []:
                seen.add(r["what"])
                assert r["lost"] > 0 and r["lost"] <= r.get("was", r["lost"])
                if r["what"] == "men":
                    men[r["unit"]] = r
                    if o.get("type") in ("battle", "strike", "skirmish"):   # recruits come at the end of the turn, before the disasters
                        assert r["was"] <= last.get(r["unit"], 10 ** 9)
                    last[r["unit"]] = r["was"] - r["lost"]
            if "toll" in o:
                for u, lost in (o.get("unit_losses") or {}).items():
                    assert not lost or men[u]["lost"] == lost
        st = res.state
    assert {"men", "vehicles", "civilians"} <= seen


def test_a_later_correction_moves_the_following_numbers():
    w = get_world()
    st = build_initial_state(w, START)
    c = A.Ctx(world=w, st=st, rng=None, days=7, step_no=1, date=st.date, weather={})
    u = next(e for e in st.entities.values() if e.kind == "unit" and e.strength.vehicles > 20)
    for lost in (100, 50):
        was = count(c)
        u.strength.personnel -= lost
        u.strength.vehicles -= 1
        c.outcomes.append({"toll": toll(c, was)})
    start = c.outcomes[0]["toll"][0]["was"]
    correct(c, c.outcomes[0], u.id, "men", 20)
    a, b = (o["toll"][0] for o in c.outcomes)
    assert (a["was"], a["lost"]) == (start, 120) and (b["was"], b["lost"]) == (start - 120, 50)
