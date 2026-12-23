"""Lasting disasters, reserves, warheads in the hardest moments, marks of the timeline, report in the same run."""
import random

import pytest

from warsim.core.schemas import LatLon, Marker
from warsim.core.world import get_world
from warsim.engine import adjudicate as A, census, disasters as D, reserves as R, total_war as T
from warsim.engine.rules import BASES, unit_type
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml
from warsim.storage.flags import step_flags

START = load_yaml("start_total_war.yaml")


@pytest.fixture
def ctx():
    w = get_world()
    st = build_initial_state(w, START)
    return A.Ctx(world=w, st=st, rng=random.Random(1), days=7, step_no=1, date="2042-06-21", weather={"type": "clear", "season": "summer", "move": 1, "fire": 1})


def test_every_state_has_bases_and_installations(ctx):
    st = ctx.st
    for f in ("DNU", "EDR", "CRL", "BSP", "TAU", "MOS", "VIS", "DAN", "CHC"):
        assert any(e.faction == f and unit_type(e, st) in BASES for e in st.entities.values()), f
        sites = [o for o in st.objectives.values() if T.objective_owner(ctx.world, st, o) == f]
        assert len(sites) >= (2 if f in ("BSP", "TAU") else 5), (f, len(sites))
    for e in st.entities.values():   # a base stands on the land of its own state
        if e.kind == "base":
            assert st.owner.get(ctx.world.cell_of(e.position.lat, e.position.lon)) == e.faction, e.id


def test_disaster_runs_through_its_schedule(ctx):
    st = ctx.st
    st.markers["m1"] = Marker(id="m1", type="epidemic", label="Fever in Poltava", position=LatLon(lat=49.6, lon=34.55), date=ctx.date, significance=0.5)
    D.upkeep(ctx)
    h = st.hazards["hz-m1"]
    assert (h.phase, h.days) == ("spreading", 60)
    phases, turns = [h.phase], 0
    while st.hazards and turns < 60:
        turns += 1
        D.upkeep(ctx)
        phases += [x.phase for x in st.hazards.values()]
    assert list(dict.fromkeys(phases)) == ["spreading", "peak", "under control", "aftercare"] and 8 <= turns <= 15
    assert h.civilians > 0 and any(o["type"] == "disaster" and o["result"] == "over" for o in ctx.outcomes)


def test_installations_are_repaired_but_a_nuclear_ruin_is_not(ctx):
    st = ctx.st
    dam, npp = st.objectives["obj-kaniv-hpp"], st.objectives["obj-khmelnytska-npp"]
    for o in (dam, npp):
        o.status = "destroyed"
        D.start_repair(o)
    ctx.days = 500
    D.repair(ctx)
    assert dam.status == "damaged" and npp.status == "destroyed" and npp.repair_days is None
    assert st.objectives["obj-kakhovka"].status == "destroyed"   # ruined before the war


def test_pressure_empties_the_bases(ctx):
    st = ctx.st
    assert T.reserves(st, "EDR")
    R.call_up(ctx)
    assert T.reserves(st, "EDR")                      # a quiet front leaves them where they are
    st.pressure["EDR"].update(level=3, losses=0.6)
    before = sum(e.strength.personnel for e in st.entities.values() if e.faction == "EDR")
    R.call_up(ctx)
    assert not T.reserves(st, "EDR") and "EDR-AB1-G" in st.entities
    assert before == sum(e.strength.personnel for e in st.entities.values() if e.faction == "EDR")
    u = st.entities["EDR-23IB"]
    u.strength.personnel, u.position = 900, st.entities["EDR-D1"].position
    R.upkeep(ctx)
    assert u.strength.personnel > 900


def test_last_resort_only_in_the_hardest_moments(ctx):
    st = ctx.st
    assert not T.may_use(st, "EDR")
    st.pressure["EDR"].update(level=3, losses=0.7)
    asked = 0
    for i in range(100):
        st.pressure["EDR"]["score"] = i
        asked += bool(T.last_resort(st, "EDR"))
    assert set(T.may_use(st, "EDR")) == {"biological", "nuclear"} and 8 <= asked <= 45


def test_an_army_without_troops_ends_the_war(ctx):
    st = ctx.st
    st.pressure["EDR"].update(level=3, losses=0.6)
    assert not R.no_army(st, "EDR")
    for e in st.entities.values():
        if e.faction == "EDR" and e.kind == "unit":
            e.activity = "destroyed"
    assert R.no_army(st, "EDR")


def test_marks_of_the_timeline():
    out = [{"type": "special", "kind": "nuclear", "result": "hit", "text": "used", "losses": {"military": 10, "civilian": 1900}},
           {"type": "neighbour", "result": "war_over", "text": "over"}]
    assert [f["kind"] for f in step_flags(out, ["Jan Novak, president of X, was killed", "Dam was destroyed"])] == [
        "superweapon", "capitulation", "leader", "massdeath", "destruction"]
    assert step_flags([], []) == []


def test_census_and_step_keep_the_new_state(ctx):
    st = ctx.st
    assert st.totals["DNU"]["bases"] == 8 and st.totals["DNU"]["civilians"] > 1e6
    st.markers["f"] = Marker(id="f", type="flood", label="Flood", position=LatLon(lat=50.4, lon=30.6), date=st.date, significance=0.9)
    r = run_step(ctx.world, st, 1, 7.0, 5)
    assert "hz-f" in r.state.hazards and r.state.totals["DNU"]["personnel"] >= census.count(r.state, "DNU")["personnel"]
