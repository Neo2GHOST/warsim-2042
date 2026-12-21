import pytest

from warsim.core.ops import apply_ops
from warsim.core.schemas import AddMarker, CreateEntity, Marker, MoveEntity, SetOwner, SetTerrain, UpdateEntity
from warsim.core.world import LocationError, get_world, haversine_km
from warsim.scenario import build_initial_state, load_yaml


@pytest.fixture(scope="module")
def world():
    return get_world()


@pytest.fixture()
def state(world):
    return build_initial_state(world, load_yaml("start_dnieper_line.yaml"), load_yaml("catastrophe_F.yaml"))


def test_world_loaded(world):
    assert len(world.cells) > 10000
    assert world.base_terrain(world.cell_of(50.45, 30.52)) in {"urban", "plains"}
    assert world.base_terrain(world.cell_of(43.0, 34.0)) == "sea"


def test_anchor_resolution(world):
    lat, lon = world.resolve({"anchor": "Chuhuiv", "dir": "NE", "km": 5})
    p = world.place("Chuhuiv")
    assert abs(haversine_km(lat, lon, p["lat"], p["lon"]) - 5) < 0.1
    assert lat > p["lat"] and lon > p["lon"]
    with pytest.raises(LocationError):
        world.resolve({"anchor": "Nowhereville"})
    assert world.describe(*world.resolve({"anchor": "Kharkiv", "dir": "E", "km": 12})).endswith("of Kharkiv")


def test_initial_state(state):
    owners = set(state.owner.values())
    assert {"DNU", "EDR", "CRL", "BSP", "TAU", "POZ"} <= owners
    assert state.control, "grey zone expected along the front"
    land = [c for c in get_world().cells if get_world().base_terrain(c) not in ("sea", "lake")]
    assert all(c in state.owner for c in land), "every land cell belongs to someone"
    assert "DNU-72MB" in state.entities and "obj-znpp" in state.objectives


def test_ops_are_atomic(world, state):
    cell = next(c for c, o in state.owner.items() if o != "EDR")
    before = state.owner[cell]
    res = apply_ops(state, [SetOwner(op="set_owner", cells=[cell], owner="EDR"),
                            UpdateEntity(op="update_entity", id="NOPE", fields={"name": "x"})], world)
    assert not res.ok and res.state is state
    assert state.owner[cell] == before  # the failed batch left the original untouched


def test_set_owner_terrain_marker(world, state):
    cell = world.cell_of(49.84, 36.69)
    res = apply_ops(state, [
        SetOwner(op="set_owner", cells=[cell], owner="EDR", control="contested"),
        SetTerrain(op="set_terrain", cells=[cell], terrain="forest"),
        AddMarker(op="add_marker", marker=Marker(id="m1", type="fire", label="Depot fire",
                                                 position={"lat": 49.84, "lon": 36.69})),
    ], world)
    assert res.ok, res.errors
    assert res.state.owner[cell] == "EDR" and res.state.control[cell] == "contested"
    assert res.state.terrain[cell] == "forest" and "m1" in res.state.markers


def test_strict_movement_limits(world, state):
    far = MoveEntity(op="move_entity", id="DNU-72MB", position={"lat": 47.0, "lon": 32.0})
    assert not apply_ops(state, [far], world, strict=True).ok
    user = apply_ops(state, [far], world, strict=False)
    assert user.ok and user.warnings
    near = MoveEntity(op="move_entity", id="DNU-72MB", position={"lat": 49.90, "lon": 36.60})
    res = apply_ops(state, [near], world, strict=True)
    assert res.ok, res.errors
    sea = MoveEntity(op="move_entity", id="DNU-9MAR", position={"lat": 46.3, "lon": 36.6})
    assert not apply_ops(state, [sea], world, strict=True).ok


def test_detail_rule_for_ai(world, state):
    det = CreateEntity(op="create_entity", entity={
        "id": "DNU-RECON1", "faction": "DNU", "kind": "detachment", "name": "Recon group",
        "position": {"lat": 49.9, "lon": 36.5}})
    assert not apply_ops(state, [det], world, strict=True).ok
    det.entity.task = "Reconnoitre the bridge at Staryi Saltiv"
    assert apply_ops(state, [det], world, strict=True).ok
