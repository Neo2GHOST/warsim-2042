import random

from warsim.ai.agents import AIAgents
from warsim.ai.config import load_config
from warsim.core.schemas import KnowledgeItem, LatLon
from warsim.core.world import get_world
from warsim.engine import adjudicate as A
from warsim.engine.observe import observe
from warsim.engine.step import run_step
from warsim.scenario import build_initial_state, load_yaml


def _state():
    w = get_world()
    return w, build_initial_state(w, load_yaml("start_dnieper_line.yaml"), load_yaml("catastrophe_F.yaml"))


def test_initial_knowledge_is_about_enemies_only():
    w, st = _state()
    assert st.knowledge["DNU"] and st.knowledge["EDR"]
    for f in ("DNU", "EDR"):
        for k in st.knowledge[f].values():
            assert k.about is None or st.entities[k.about].faction != f


def test_knowledge_after_steps_has_decay_and_no_own_units():
    w, st = _state()
    for n in range(1, 8):
        st = run_step(w, st, n, 1.0, 300 + n).state
    for f, kn in st.knowledge.items():
        if f not in st.factions:
            continue
        for k in kn.values():
            assert 0 <= k.confidence <= 1
            if k.about:
                assert st.entities[k.about].faction != f


def test_agent_situation_uses_contacts_not_truth():
    w, st = _state()
    ag = AIAgents(load_config(), {}, lambda r: None)
    text, own, known, _ = ag._situation(w, st, "DNU", "")
    assert set(known) == {k.id for k in st.knowledge["DNU"].values() if k.confidence >= 0.15 and k.faction == "EDR"}
    edr_ids = [e for e in st.entities if e.startswith("EDR-")]
    assert not any(eid in text for eid in edr_ids), "true enemy ids must not reach the agent"


def test_strike_on_false_contact_hits_empty_ground():
    w, st = _state()
    st = st.model_copy(deep=True)
    art = st.entities["DNU-14AB"]
    st.knowledge["DNU"]["C-fake"] = KnowledgeItem(
        id="C-fake", about=None, is_false=True, faction="EDR", position=LatLon(lat=art.position.lat + 0.1, lon=art.position.lon + 0.1),
        first_seen=st.date, last_seen=st.date, confidence=0.4)
    c = A.Ctx(world=w, st=st, rng=random.Random(1), days=1, step_no=1, date=st.date, weather={"move": 1, "fire": 1, "type": "clear"})
    A.execute_fires(c, [{"id": "o1", "type": "strike", "recipients": ["DNU-14AB"], "target_unit": "C-fake"}])
    assert c.outcomes and c.outcomes[0]["result"] == "empty_position"


def test_observe_is_deterministic():
    w, st = _state()
    a, b = st.model_copy(deep=True), st.model_copy(deep=True)
    observe(w, a, "2042-06-15", 1, "rain", random.Random(5))
    observe(w, b, "2042-06-15", 1, "rain", random.Random(5))
    assert a.knowledge == b.knowledge
