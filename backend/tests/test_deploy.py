"""Borders of the three worlds and the deployment by chance."""
from collections import Counter

import pytest

from warsim.core.world import get_world
from warsim.deploy import problems
from warsim.engine.rules import BASES, unit_type
from warsim.scenario import build_initial_state, list_scenarios, load_yaml, with_borders

START = load_yaml("start_total_war.yaml")
CATS = {x: load_yaml(f"catastrophe_{x}.yaml") for x in "ABF"}


def _places(st):
    return {k: (e.position.lat, e.position.lon) for k, e in st.entities.items()}


@pytest.mark.parametrize("x", "ABF")
def test_deployments_are_sound_and_differ(x):
    w, line = get_world(), with_borders(START, CATS[x])["front_line"]
    states = [build_initial_state(w, START, CATS[x], seed) for seed in range(5)]
    for st in states:
        assert problems(w, st, line) == []
        assert set(st.entities) == set(states[0].entities)
        assert sum(e.strength.personnel for e in st.entities.values()) == sum(e.strength.personnel for e in states[0].entities.values())
    moving = [e.id for e in states[0].entities.values() if unit_type(e, states[0]) in BASES or e.id in ("DNU-72MB", "EDR-11MB", "DNU-OC-EAST", "EDR-2A")]
    assert all(len({_places(st)[i] for st in states}) >= 4 for i in moving)
    assert _places(build_initial_state(w, START, CATS[x], 3)) == _places(states[3])


def test_every_world_has_borders_of_its_own():
    w = get_world()
    size = {x: Counter(build_initial_state(w, START, CATS[x], 1).owner.values()) for x in "ABF"}
    for a, b in ("AB", "AF", "BF"):
        for f in ("CRL", "BSP", "TAU", "VIS", "DAN", "CHC", "POZ", "MOS", "DNU", "EDR"):
            assert size[a][f] > 20 and size[a][f] != size[b][f], (a, b, f)


def test_only_total_war_is_offered():
    assert [m["id"] for m in list_scenarios()["start_maps"]] == ["total_war"]
