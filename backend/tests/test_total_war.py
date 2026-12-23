"""Extended rules (docs/TOTAL_WAR.md): start map, air and missile strikes, warheads, covert action, neighbours, capitulation."""
import random

import pytest

from warsim.core.world import get_world, haversine_km
from warsim.engine import adjudicate as A
from warsim.engine import information as I
from warsim.engine import special as S
from warsim.engine import total_war as T
from warsim.engine.rules import unit_type
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml


@pytest.fixture(scope="module")
def world():
    return get_world()


@pytest.fixture()
def state(world):
    return build_initial_state(world, load_yaml("start_total_war.yaml"), load_yaml("catastrophe_F.yaml"))


class Luck(random.Random):
    """Every percentage roll succeeds (0.0) or fails (0.999)."""
    def __init__(self, value):
        super().__init__(1)
        self.value = value

    def random(self):
        return self.value


def ctx(world, state, luck=0.0):
    weather = {"type": "clear", "season": "summer", "move": 1.0, "fire": 1.0}
    return A.Ctx(world=world, st=state, rng=Luck(luck), days=1.0, step_no=1, date=state.date, weather=weather)


def order(uid, typ, **kw):
    return {"id": "o1", "recipients": [uid], "type": typ, "objective": "", "target": None, **kw}


def no_air_defence(state):
    for e in state.entities.values():
        if unit_type(e, state) in ("air_defense", "fighter"):
            e.activity = "destroyed"


def contact(state, side, uid):
    return next(k for k in state.knowledge[side].values() if k.about == uid)


def test_classic_map_is_untouched(world):
    st = build_initial_state(world, load_yaml("start_dnieper_line.yaml"), load_yaml("catastrophe_F.yaml"))
    assert not st.extended and not st.pressure and not any(e.base for e in st.entities.values())
    assert T.briefing_block(world, st, "DNU") == ""


def test_start_map_extends_the_classic_one(world, state):
    assert state.extended and state.factions["DNU"].war_role == "defender" and state.factions["EDR"].war_role == "attacker"
    types = {unit_type(e, state) for e in state.entities.values()}
    assert {"air_base", "missile_base", "fighter", "strike_aircraft", "spy_plane", "uav_recon", "uav_strike", "missile_medium", "missile_long"} <= types
    assert state.objectives["obj-znpp"].feeds and state.objectives["obj-znpp"].name
    for e in state.entities.values():   # guests stand where their host stands
        if e.base:
            assert haversine_km(e.position.lat, e.position.lon, state.entities[e.base].position.lat, state.entities[e.base].position.lon) < 0.1


@pytest.mark.parametrize("seed", [1, 2])
def test_forty_days_stay_valid(world, state, seed):
    kinds, st = set(), state
    for n in range(1, 41):
        r = run_step(world, st, n, 1.0, seed * 1000 + n)
        st = r.state
        kinds |= {o.get("kind") for o in r.artifacts["outcomes"]}
        assert not [w for w in r.warnings if "outside the world" in w or "limit" in w or "already exists" in w]
    assert {"strike", "recon", "sabotage", "recruit", "team"} <= kinds
    assert max(p["level"] for p in st.pressure.values()) >= 1
    for e in st.entities.values():
        assert e.strength.personnel >= 0 and (e.ammo or 0) >= 0
        assert not e.base or e.base in st.entities
    assert all(n >= 0 for a in st.arsenal.values() for n in a.values())


def test_pressure_rises_with_losses_and_ground(world, state):
    assert T.level(state, "DNU") == 0
    for e in state.entities.values():
        if e.faction == "DNU" and e.kind != "person":
            e.strength.personnel = int(e.strength.personnel * 0.78)
    T.update_pressure(state)
    assert T.level(state, "DNU") == 2 and T.level(state, "EDR") == 0
    assert "head of state" in T.briefing_block(world, state, "DNU")


def test_leaders_and_warheads_only_under_pressure(world, state):
    u = state.entities["DNU-M2"]
    known = {k.id: k for k in state.knowledge["DNU"].values()}
    head = contact(state, "DNU", "EDR-DIR").id
    assert head not in T.options(world, state, "DNU", u, known)["strike"]
    assert T.may_use(state, "DNU") == []
    state.pressure["DNU"].update(level=2, losses=0.2)
    assert head in T.options(world, state, "DNU", u, known)["strike"]
    assert T.may_use(state, "DNU") == ["biological"]
    state.pressure["DNU"].update(level=3, losses=0.4)
    assert set(T.may_use(state, "DNU")) == {"nuclear", "biological"}


def test_missile_kills_the_head_of_state(world, state):
    no_air_defence(state)
    state.pressure["DNU"]["level"] = 2
    c = ctx(world, state)
    S.execute(c, [order("DNU-M2", "strike", target_unit=contact(state, "DNU", "EDR-DIR").id)])
    assert state.entities["EDR-DIR"].activity == "destroyed" and T.head_of_state(state, "EDR") is None
    assert state.entities["DNU-M2"].ammo == 1 and c.key_moments


def test_nuclear_strike_costs_the_world(world, state):
    no_air_defence(state)
    k = contact(state, "EDR", "DNU-AB2")
    o = order("EDR-M2", "strike", target_unit=k.id, warhead="nuclear")
    c = ctx(world, state)
    S.execute(c, [o])   # not desperate enough: an ordinary warhead is used
    assert state.arsenal["EDR"]["nuclear"] == 2 and not [m for m in state.markers.values() if m.type == "nuclear_strike"]
    state.pressure["EDR"].update(level=3, losses=0.5)
    before = dict(state.influence["VIS"])
    S.execute(c, [o])
    assert state.arsenal["EDR"]["nuclear"] == 1 and [m for m in state.markers.values() if m.type == "nuclear_strike"]
    assert state.influence["VIS"]["EDR"] < before["EDR"] and state.influence["VIS"]["DNU"] > before["DNU"]
    assert "nuclear" in T.may_use(state, "DNU")   # the victim may answer in kind


def test_air_defence_stops_a_strike(world, state):
    c = ctx(world, state)
    target = contact(state, "DNU", "EDR-HQ")
    before = state.entities["EDR-HQ"].strength.personnel
    S.execute(c, [order("DNU-M2", "strike", target_unit=target.id)])
    assert c.outcomes[-1]["result"] == "intercepted" and state.entities["EDR-HQ"].strength.personnel == before


def test_civilians_become_a_hostile_unit(world, state):
    c = ctx(world, state)
    assert T.options(world, state, "DNU", state.entities["DNU-GS"], {})["recruit"] == []
    state.pressure["DNU"]["level"] = 1
    place = T.options(world, state, "DNU", state.entities["DNU-GS"], {})["recruit"][0]
    S.execute(c, [order("DNU-GS", "recruit", target={"anchor": place})])
    new = next(e for e in state.entities.values() if unit_type(e, state) == "collaborator")
    assert new.faction == "DNU" and state.owner[world.cell_of(new.position.lat, new.position.lon)] == "EDR"
    new.strength.personnel = S.ARMED_AT + 5
    S.upkeep(ctx(world, state, luck=0.999))
    assert new.unit_type == "partisans"


def test_recruits_and_teams_survive_the_step(world, state):
    state.pressure["EDR"]["level"] = 1
    place = T.options(world, state, "EDR", state.entities["EDR-HQ"], {})["send_team"][0]
    fixed = {f: {"faction": f, "orders": [order("EDR-HQ", "send_team", target={"anchor": place})] if f == "EDR" else []} for f in ("DNU", "EDR", "PLS")}
    for seed in range(20):
        r = run_step(world, state, 1, 1.0, seed, fixed_orders=fixed)
        teams = [e for e in r.state.entities.values() if e.unit_type == "saboteur"]
        if teams:
            assert teams[0].faction == "EDR" and teams[0].parent == "EDR-HQ"
            return
    raise AssertionError("no team arrived in 20 attempts")


def test_neighbour_protects_its_power_plant(world, state):
    o = state.objectives["obj-znpp"]
    o.status = "damaged"
    assert "obj-znpp" in T.neighbour_options(world, state, "BSP")["deploy_guard"]
    c = ctx(world, state)
    T.apply_neighbours(c, T.rule_neighbours(world, state, set(), Luck(0.0)))
    guard = T.deployed(state, "BSP")[0]
    assert guard.base is None and guard.destination
    guard.position = o.position
    S._hit_guards(c, (o.position.lat, o.position.lon), "EDR", "test")
    assert "EDR" in T.neighbour_options(world, state, "BSP")["declare_war"]
    T.apply_neighbours(c, {"BSP": {"actions": [{"type": "declare_war", "toward": "EDR", "description": "Enough."}]}})
    assert ["BSP", "EDR"] in state.wars and state.factions["BSP"].playable


def test_persuasion_and_forced_help(world, state):
    c = ctx(world, state)
    before = state.influence["MOS"]["EDR"]
    T.persuade(c, {"EDR": {"communications": [{"to": "MOS", "approach": "manipulate", "text": "x"}]}})
    assert state.influence["MOS"]["EDR"] > before
    state.influence["MOS"]["EDR"] = 0.8
    minors = {}
    T.force_help(state, minors)
    assert minors["MOS"]["actions"][0]["toward"] == "EDR"
    assert "military_aid" in T.neighbour_options(world, state, "MOS")


def test_capitulation_ends_the_war(world, state):
    c = ctx(world, state, luck=0.999)
    give_up = {"DNU": {"war_decision": "capitulate"}}
    state.pressure["DNU"].update(level=3, losses=0.6)
    S.capitulation(c, give_up)
    assert state.wars and not T.reasons_to_capitulate(world, state, "DNU")   # heavy losses alone are no reason
    T.head_of_state(state, "DNU").activity = "destroyed"
    c.rng = Luck(0.0)
    S.capitulation(c, {"DNU": {"war_decision": "continue"}})
    assert state.wars   # the dice do not overrule an AI leader who fights on
    S.capitulation(c, {"DNU": {"war_decision": "capitulate"}})
    assert not state.wars
    r = run_step(world, state, 2, 1.0, 5)
    assert not [o for o in r.artifacts["outcomes"] if o["type"] == "battle"]


def test_efforts_follow_the_pressure_and_bind_the_staff(monkeypatch, world, state):
    from test_ai import fake_agents
    state.pressure["DNU"].update(level=3, losses=0.75)
    seen = {}

    def answer(role, faction, schema):
        if faction != "DNU":
            return None
        if role == "faction.leader":
            p = schema["properties"]
            assert "eliminate_command" in p["main_effort"]["enum"] and "capitulate" in p["war_decision"]["enum"]
            return {"assessment": "", "main_effort": "eliminate_command", "supporting_effort": "sabotage_and_recruit", "supply_policy": "staff_decides", "directives": ["strike"],
                    "information": [{"to": "EDR", "topic": "troops", "true": False, "place": "", "text": "Two corps are coming."}],
                    "diplomacy": [{"to": "CRL", "approach": "promise", "text": "Help us."}],
                    "war_decision": "continue", "release_warheads": "none", "notebook_update": ""}
        orders = {}
        for uid, s in schema["properties"]["orders"]["properties"].items():
            kind = (s.get("anyOf") or [s])[0]["properties"]
            orders[uid] = {k: v["enum"][0] if "enum" in v else 0 if v["type"] == "number" else "x" for k, v in kind.items()}
        seen.update(orders)
        return {"orders": orders}
    ag, _ = fake_agents(monkeypatch, answer)
    od = ag._one_faction(world, state, "DNU", 1.0, "")
    assert seen["DNU-M2"]["type"] == "strike" and seen["DNU-GS"]["type"] in ("recruit", "send_team")
    assert "DNU-AB1" not in seen   # a base has nothing to decide
    assert {o["recipients"][0] for o in od["orders"]} >= {"DNU-AB1", "DNU-M2"} and od["communications"][0]["approach"] == "promise"
    assert T.efforts(state, "EDR") == ["seize_ground", "strike_rear"]


def test_no_warhead_on_own_territory(world, state):
    intruder = contact(state, "DNU", "EDR-MB1").model_copy(deep=True)
    assert T.area_targets(world, state, "DNU", "nuclear", [intruder.id], {intruder.id: intruder}) == [intruder.id]
    intruder.position = state.objectives["obj-dniester-water"].position   # far from any own unit, but on own ground
    assert T.area_targets(world, state, "DNU", "nuclear", [intruder.id], {intruder.id: intruder}) == []


def test_judge_schema_without_units():
    from warsim.ai.agents import adj_schema   # a sector with only a strike on an installation; servers refuse an empty enum
    assert adj_schema(["E1"], [], [])["properties"]["unit_effects"]["items"]["properties"]["unit_id"]["enum"]


def info(to, topic, true, place="", text="x"):
    return {"to": to, "topic": topic, "true": true, "place": place, "text": text}


def test_army_that_is_gone_ends_the_war(world, state):
    state.pressure["EDR"]["losses"] = 0.9
    S.capitulation(ctx(world, state, luck=0.999), {"EDR": {"war_decision": "continue"}})
    assert not state.wars


def test_believed_lie_plants_a_force_that_does_not_exist(world, state):
    od = {"DNU": {"faction": "DNU", "information": [info("EDR", "troops", False, "Poltava")]}}
    msgs = I.spread(ctx(world, state, luck=0.0), od)
    before = set(state.knowledge["EDR"])
    I.plant(world, state, od, random.Random(1))
    new = [state.knowledge["EDR"][i] for i in set(state.knowledge["EDR"]) - before]
    assert len(new) == 1 and new[0].is_false and new[0].faction == "DNU"
    assert msgs[0]["to"] == "EDR" and "false" not in msgs[0]["text"].lower()   # the receiver is not warned


def test_uncovered_lie_costs_trust_and_friends(world, state):
    before = state.influence["MOS"]["EDR"]
    msgs = I.spread(ctx(world, state, luck=0.999), {"EDR": {"faction": "EDR", "information": [info("MOS", "enemy_conduct", False)]}})
    assert I.trust(state, "EDR") < I.START_TRUST and state.influence["MOS"]["EDR"] < before and "UNCOVERED" in msgs[0]["text"]


def test_truth_builds_trust_and_reaches_everyone(world, state):
    before = {n: r["EDR"] for n, r in state.influence.items()}
    msgs = I.spread(ctx(world, state, luck=0.0), {"DNU": {"faction": "DNU", "information": [info(I.ALL, "enemy_conduct", True)]}})
    assert I.trust(state, "DNU") > I.START_TRUST and all(state.influence[n]["EDR"] < v for n, v in before.items())
    state.messages = [{**m, "date": state.date} for m in msgs]
    assert "- none" not in I.claims_block(state, "MOS") and "- none" in I.claims_block(state, "DNU")


def test_true_contacts_are_shared_with_an_ally(world, state):
    state.wars.append(["CRL", "EDR"])
    od = {"DNU": {"faction": "DNU", "information": [info("CRL", "troops", True)]}}
    I.spread(ctx(world, state, luck=0.0), od)
    state.knowledge["CRL"] = {}
    I.plant(world, state, od, random.Random(1))
    assert 0 < len(state.knowledge["CRL"]) <= 5
