"""Supply convoys, the decisions of the command about supply, true disaster markers, the search for the enemy command, the end of a war."""
import random

import pytest

from warsim.ai.agents import AIAgents, leader_schema, staff_schema
from warsim.core.schemas import KnowledgeItem, LatLon
from warsim.core.world import get_world
from warsim.engine import adjudicate as A, logistics as L, observe as O, reserves as R, special as S, total_war as T
from warsim.engine.factions_rule import faction_orders
from warsim.engine.step import run_step
from warsim.engine.world_events import true_marker
from warsim.scenario import build_initial_state, load_yaml

START = load_yaml("start_total_war.yaml")


class Luck(random.Random):
    def __init__(self, value):
        super().__init__(1)
        self.value = value

    def random(self):
        return self.value


@pytest.fixture
def c():
    w = get_world()
    st = build_initial_state(w, START)
    return A.Ctx(world=w, st=st, rng=Luck(0.999), days=7, step_no=1, date="2042-06-21", weather={"type": "clear", "season": "summer", "move": 1, "fire": 1})


def order(uid, typ, **kw):
    return {"id": "o1", "recipients": [uid], "type": typ, "objective": "", "target": None, **kw}


def unit(c, f="DNU", n=0):
    return sorted(L.customers(c.st, f), key=lambda u: u.id)[n]


def beside(u, km=0.0):
    return LatLon(lat=u.position.lat + km / 111, lon=u.position.lon)


def test_every_warring_side_starts_with_stock_and_convoys(c):
    for f in ("DNU", "EDR"):
        assert len(L.convoys(c.st, f)) == L.CONVOYS and all(d.cargo == L.START_STOCK for d in L.depots(c.st, f))
    assert not L.convoys(c.st, "CRL")
    n = len(c.st.entities)
    L.prepare(c.st)
    assert len(c.st.entities) == n
    old = c.st.model_copy(deep=True)      # a campaign from an older version gets them in its next turn
    for e in list(old.entities.values()):
        if e.kind == "convoy":
            del old.entities[e.id]
        e.cargo = None
    r = run_step(c.world, old, 1, 7.0, 3)
    assert L.convoys(r.state, "DNU") and L.depots(r.state, "EDR")[0].cargo is not None


def test_convoy_loads_and_delivers(c):
    u, x = unit(c), L.convoys(c.st, "DNU")[0]
    d = L.depots(c.st, "DNU")[0]
    u.position, u.strength.supply_days, x.position, x.cargo = beside(d, 60), 0.5, beside(d), 0
    stock = d.cargo
    L.run(c, [order(x.id, "supply", target_unit=u.id)])
    assert u.strength.supply_days == pytest.approx(L.FULL) and d.cargo < stock and x.cargo < L.capacity(x)
    assert any(o["result"] == "delivered" and u.id in o["units"] for o in c.outcomes)


def test_unit_marches_to_the_supplies_and_takes_stock(c):
    u, d = unit(c), L.depots(c.st, "DNU")[0]
    u.position, u.strength.supply_days = beside(d, 45), 0
    stock = d.cargo
    L.run(c, [order(u.id, "fetch_supply")])
    assert u.activity == "resupplying" and A._dist(u, d) <= L.DEPOT_KM
    A.upkeep(c)
    assert u.strength.supply_days >= 9 and d.cargo < stock


def test_convoy_can_be_ambushed_and_loot_helps_the_enemy(c):
    x, foe = L.convoys(c.st, "DNU")[0], unit(c, "EDR")
    for e in L.customers(c.st, "DNU")[1:]:
        e.position = LatLon(lat=50.4, lon=25.0)
    foe.position, foe.strength.supply_days = beside(x, 30), 1
    c.rng = Luck(0.0)
    way = [(x.position.lat, x.position.lon), (foe.position.lat, foe.position.lon)]
    L._ambush(c, x, way)
    assert x.cargo < 42 and x.strength.vehicles < L.TRUCKS and foe.strength.supply_days > 1
    assert [o["result"] for o in c.outcomes] == ["ambushed"]


def test_overrun_convoy_and_depot_are_looted(c):
    foe = unit(c, "EDR")
    foe.strength.supply_days = 0
    x, d = L.convoys(c.st, "DNU")[0], L.depots(c.st, "DNU")[0]
    assert "fell into the hands" in L.overrun(c, [foe], x) and foe.strength.supply_days > 0
    L.overrun(c, [foe], d)
    assert d.cargo == 0


def test_supply_flow_and_income_depend_on_the_situation(c):
    u, st = unit(c), c.st
    cell = c.world.cell_of(u.position.lat, u.position.lon)
    st.owner[cell] = "DNU"
    assert L.flow(c.world, st, u, {}) > 0
    st.owner[cell] = "EDR"
    assert L.flow(c.world, st, u, {}) == 0
    before = L.works(c.world, st, "DNU")
    for o in st.objectives.values():
        if o.kind in L.FEEDERS:
            o.status = "destroyed"
    assert L.works(c.world, st, "DNU") < before


def options(c, f, policy):
    st = c.st
    own = {e.id: e for e in st.entities.values() if e.faction == f and e.activity != "destroyed" and not e.off_map_region}
    known = {k.id: k for k in st.knowledge[f].values()}
    return AIAgents._options(c.world, st, own, known, ["Kyiv", "Poltava"], 7, policy=policy)


def test_the_policy_of_the_leader_binds_units_and_convoys(c):
    st = c.st
    u = next(u for u in L.customers(st, "DNU") if options(c, "DNU", "push_on")[0][u.id]["attack"])
    u.strength.supply_days = 0.5
    x = L.convoys(st, "DNU")[0]
    opts, table = options(c, "DNU", "staff_decides")
    assert not opts[u.id]["attack"] and {"resupply", "fetch_supply"} <= set(opts[u.id]["stay"]) and u.id in opts[x.id]["supply"]
    assert "OUT OF SUPPLY" in table and "no attack without supplies" in table
    assert options(c, "DNU", "units_to_depots")[0][u.id]["stay"] == ["fetch_supply"]
    fwd = options(c, "DNU", "convoys_forward")[0]
    assert fwd[x.id]["stay"] == [] and "fetch_supply" not in fwd[u.id]["stay"]
    assert options(c, "DNU", "push_on")[0][u.id]["attack"]
    for u2 in L.customers(st, "DNU"):
        u2.strength.supply_days = 1
    many = options(c, "DNU", "staff_decides")[0]
    best = [many[v.id]["supply"][0] for v in L.convoys(st, "DNU")]
    assert len(set(best)) == len(best)
    text = str(staff_schema(opts)["properties"]["orders"]["properties"][x.id])
    assert "'supply'" in text and u.id in text and "'load'" in text
    assert "supply_policy" in leader_schema(["EDR"], [], False, ["hold_the_line"], supply=True)["properties"]


def test_rules_command_supply_too(c):
    for u in L.customers(c.st, "EDR"):
        u.strength.supply_days = 0.5
    od = {o["recipients"][0]: o for o in faction_orders(c.world, c.st, "EDR", random.Random(1), 7)["orders"]}
    assert all(od[x.id]["type"] == "supply" for x in L.convoys(c.st, "EDR"))
    assert not any(o["type"] == "attack" for o in od.values())


@pytest.mark.parametrize("theme,marker,title,text,want", [
    ("food", "flood", "Wheat Blight in Belgorod", "Rust spreads over the fields after rain.", "other"),
    ("railway", "flood", "Locomotive Theft in Tambov", "Heavy rainfall led to a derailment.", "accident"),
    ("river", "flood", "Teteriv River Flash Flood", "The river submerged the ferry crossing.", "flood"),
    ("disease", "epidemic", "Typhoid Outbreak in Kyiv", "Contaminated wells caused cases of fever.", "epidemic"),
    ("industry", "contamination", "Factory Roof Collapses", "A chemical leak reached the drains.", "contamination"),
    ("radio", "contamination", "Cryptic Broadcast", "A signal of unknown origin.", "other"),
    ("animals", "fire", "Steppe Fire", "Grass burns.", "fire"),
])
def test_a_disaster_marker_needs_a_disaster(theme, marker, title, text, want):
    assert true_marker(theme, marker, title, text) == want


def test_hidden_command_is_searched_and_found_again(c):
    st = c.st
    st.pressure["DNU"].update(level=2, losses=0.3)
    assert "eliminate_command" in T.efforts(st, "DNU")
    st.knowledge["DNU"] = {i: k for i, k in st.knowledge["DNU"].items() if k.echelon != "command" and k.kind != "person"}
    assert "find_command" in T.efforts(st, "DNU") and "eliminate_command" not in T.efforts(st, "DNU")
    found = {True: 0, False: 0}
    for seek in found:
        for i in range(30):
            s = st.model_copy(deep=True)
            O.observe(c.world, s, s.date, 7, "clear", random.Random(i), searching={"DNU"} if seek else set())
            found[seek] += T.command_known(s, "DNU")
    assert found[True] > found[False] > 0


def test_attacked_leader_changes_quarters(c):
    st = c.st
    k = next(k for k in st.knowledge["DNU"].values() if k.about == "EDR-DIR")
    st.pressure["DNU"].update(level=2)
    u = next(e for e in st.entities.values() if e.faction == "DNU" and k.id in (T.options(c.world, st, "DNU", e, {k.id: k}) or {}).get("strike", []))
    S.execute(c, [order(u.id, "strike", target_unit=k.id)])
    assert ("DNU", k.id) in c.forget


def test_winning_side_calms_down_and_keeps_its_warheads(c):
    st = c.st
    for e in st.entities.values():
        if e.faction in ("DNU", "EDR") and e.kind != "person":
            e.strength.personnel = int(e.strength.personnel * (0.65 if e.faction == "DNU" else 0.35))
    cells = [x for x, o in st.owner.items() if o == "EDR"][:34]
    for x in cells:
        st.owner[x] = "DNU"
    T.update_pressure(st, c.world)
    assert T.winning(st, "DNU") and T.level(st, "DNU") < 3 and T.level(st, "EDR") == 3
    assert not T.may_use(st, "DNU") and "nuclear" in T.may_use(st, "EDR")
    st.incidents.append({"date": st.date, "by": "EDR", "against": "DNU", "kind": "nuclear", "text": ""})
    assert T.may_use(st, "DNU") == ["nuclear"]      # an answer in kind stays possible


def test_a_beaten_remnant_does_not_fight_for_months(c):
    st = c.st
    st.pressure["EDR"].update(level=3, losses=0.6)
    base = st.baseline["EDR"]["personnel"]
    army = R.army(st, "EDR")
    for e in (e for e in st.entities.values() if e.faction == "EDR"):   # reserves in the bases count as well
        e.strength.personnel = int(e.strength.personnel * 0.15 * base / army)
    assert R.no_army(st, "EDR")
    for e in L.customers(st, "DNU"):
        e.strength.personnel = int(e.strength.personnel * 0.3)
    assert not R.no_army(st, "EDR")               # the enemy is just as worn out


def test_units_without_a_free_convoy_may_go_to_the_depot(c):
    st = c.st
    for u in L.customers(st, "DNU"):
        u.strength.supply_days = 0.5
    for x in L.convoys(st, "DNU")[1:]:            # one column is left, so only one unit is served
        del st.entities[x.id]
    near, other, far = L.customers(st, "DNU")[:3]
    d = L.depots(st, "DNU")[0]
    near.position, other.position = beside(d, 90), beside(d, 100)
    if near.id in L.assign(st, "DNU").values():
        near = other
    assert near.id not in L.assign(st, "DNU").values()
    opts = options(c, "DNU", "convoys_forward")[0]
    assert opts[near.id]["stay"] == ["defend", "fetch_supply"] and "resupply" in opts[far.id]["stay"]
    assert "No convoy is free for" in L.block(c.world, st, "DNU")
