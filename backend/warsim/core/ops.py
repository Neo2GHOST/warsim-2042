"""Map operations: the only way to change the world (design 2.6).

apply_ops() works on a copy and is atomic: if any operation has an error, nothing is applied.
strict=True (AI authors) adds physical checks such as movement speed; user edits (God mode) only get
structural checks plus warnings.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import ValidationError

from .schemas import (CONTROL, TERRAIN, WATER_TERRAIN, AddMarker, CreateEntity, Entity, LatLon, Marker, MergeEntity,
                      MoveEntity, Objective, RemoveEntity, RemoveMarker, SetControl, SetObjective, SetOwner,
                      SetTerrain, SetText, UpdateEntity, UpdateMarker, WorldState)
from .world import WorldBase, haversine_km, interpolate

# Maximum movement in km per day (road-assisted, good weather). Refined by terrain in M2.
SPEED_KM_DAY = {
    "unit": 55, "detachment": 50, "person": 400, "convoy": 150, "ship": 450, "air_group": 2000,
    "drone_group": 600, "civilian_group": 25, "base": 0,
}
WATER_KINDS = {"ship", "air_group", "drone_group", "person"}   # may be over water
LAND_FORBIDDEN = {"ship"}


@dataclass
class OpResult:
    state: WorldState
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _check_cells(world: WorldBase, cells: list[str], i: int, errors: list[str]) -> list[str]:
    bad = [c for c in cells if not world.in_world(c)]
    if bad:
        errors.append(f"op {i}: {len(bad)} cell(s) outside the world, e.g. {bad[0]}")
    return [c for c in cells if world.in_world(c)]


def _path_terrain_issue(world: WorldBase, st: WorldState, kind: str, pts: list[tuple[float, float]]) -> str | None:
    if kind in WATER_KINDS and kind not in LAND_FORBIDDEN:
        return None
    # the start and end cells are exempt: coastal towns can sit in a mostly-sea hex
    ends = {world.cell_of(*pts[0]), world.cell_of(*pts[-1])}
    for a, b in zip(pts, pts[1:]):
        for lat, lon in interpolate(a[0], a[1], b[0], b[1], 4.0):
            if world.cell_of(lat, lon) in ends:
                continue
            t = world.terrain_at(world.cell_of(lat, lon), st.terrain)
            if t is None:
                continue
            if kind in LAND_FORBIDDEN and t not in WATER_TERRAIN and not world.raw["flags"][world.index[world.cell_of(lat, lon)]] & 1:
                return f"ship path crosses land near {lat:.2f},{lon:.2f}"
            if kind not in LAND_FORBIDDEN and t in WATER_TERRAIN:
                return f"path crosses {t} near {lat:.2f},{lon:.2f}"
    return None


def _entity_update(e: Entity, fields: dict) -> Entity:
    data = e.model_dump()
    for k, v in fields.items():
        if k == "id":
            raise ValueError("id cannot change")
        if k == "strength" and isinstance(v, dict):
            data["strength"].update(v)
        else:
            data[k] = v
    return Entity.model_validate(data)


def apply_ops(state: WorldState, ops: list, world: WorldBase, *, strict: bool = False,
              step_days: float = 1.0) -> OpResult:
    st = state.model_copy(deep=True)
    errors: list[str] = []
    warnings: list[str] = []

    for i, op in enumerate(ops):
        try:
            if isinstance(op, MoveEntity):
                e = st.entities.get(op.id)
                if not e:
                    errors.append(f"op {i}: unknown entity {op.id}")
                    continue
                pts = [(e.position.lat, e.position.lon)] + [tuple(p) for p in op.path] + [(op.position.lat, op.position.lon)]
                dist = sum(haversine_km(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:]))
                from ..engine.rules import SPEED, unit_type  # local import: engine depends on core
                limit = max(SPEED_KM_DAY.get(e.kind, 35), SPEED.get(unit_type(e, st), 0)) * step_days * 1.15 + 15
                if dist > limit:
                    (errors if strict else warnings).append(
                        f"op {i}: {e.id} moves {dist:.0f} km, limit {limit:.0f} km for {e.kind} in {step_days:g} day(s)")
                issue = _path_terrain_issue(world, st, e.kind, pts)
                if issue:
                    (errors if strict else warnings).append(f"op {i}: {e.id}: {issue}")
                e.position = op.position
                e.path = [tuple(p) for p in op.path]
                if op.activity:
                    e.activity = op.activity
                if op.destination is not None:
                    e.destination = op.destination
                e.near_anchor = world.describe(op.position.lat, op.position.lon)
                e.off_map_region = None if world.in_extent(op.position.lat, op.position.lon) else (e.off_map_region or "beyond")

            elif isinstance(op, CreateEntity):
                e = op.entity
                if e.id in st.entities:
                    errors.append(f"op {i}: entity {e.id} already exists")
                    continue
                if e.faction not in st.factions:
                    errors.append(f"op {i}: unknown faction {e.faction}")
                    continue
                if e.parent and e.parent not in st.entities:
                    warnings.append(f"op {i}: parent {e.parent} not found")
                if e.symbol and len(e.symbol) != 15:
                    errors.append(f"op {i}: SIDC must have 15 characters")
                    continue
                if strict and e.kind in ("detachment", "convoy", "drone_group") and not e.task:
                    errors.append(f"op {i}: {e.kind} {e.id} needs a significant task (detail rule 2.2)")
                    continue
                e = e.model_copy(update={"near_anchor": world.describe(e.position.lat, e.position.lon)})
                st.entities[e.id] = e

            elif isinstance(op, UpdateEntity):
                e = st.entities.get(op.id)
                if not e:
                    errors.append(f"op {i}: unknown entity {op.id}")
                    continue
                st.entities[op.id] = _entity_update(e, op.fields)

            elif isinstance(op, RemoveEntity):
                if st.entities.pop(op.id, None) is None:
                    errors.append(f"op {i}: unknown entity {op.id}")
                for other in st.entities.values():
                    if other.parent == op.id:
                        other.parent = None

            elif isinstance(op, MergeEntity):
                e, into = st.entities.get(op.id), st.entities.get(op.into)
                if not e or not into:
                    errors.append(f"op {i}: unknown entity in merge {op.id} -> {op.into}")
                    continue
                into.strength.personnel += e.strength.personnel
                into.strength.vehicles += e.strength.vehicles
                del st.entities[op.id]

            elif isinstance(op, SetOwner):
                if op.owner is not None and op.owner not in st.factions:
                    errors.append(f"op {i}: unknown faction {op.owner}")
                    continue
                for c in _check_cells(world, op.cells, i, errors):
                    if op.owner is None:
                        st.owner.pop(c, None)
                    else:
                        st.owner[c] = op.owner
                    if op.control:
                        _set_control(st, c, op.control)
                if strict and len(op.cells) > 60:
                    warnings.append(f"op {i}: large territory change ({len(op.cells)} cells)")

            elif isinstance(op, SetControl):
                if op.control not in CONTROL:
                    errors.append(f"op {i}: bad control {op.control}")
                    continue
                for c in _check_cells(world, op.cells, i, errors):
                    _set_control(st, c, op.control)

            elif isinstance(op, SetTerrain):
                if op.terrain is not None and op.terrain not in TERRAIN:
                    errors.append(f"op {i}: unknown terrain {op.terrain}")
                    continue
                if strict and not op.reason:
                    errors.append(f"op {i}: terrain change by AI needs a reason (event)")
                    continue
                for c in _check_cells(world, op.cells, i, errors):
                    if op.terrain is None or op.terrain == world.base_terrain(c):
                        st.terrain.pop(c, None)
                    else:
                        st.terrain[c] = op.terrain

            elif isinstance(op, AddMarker):
                m = op.marker
                if m.id in st.markers:
                    errors.append(f"op {i}: marker {m.id} already exists")
                    continue
                if m.faction and m.faction not in st.factions:
                    warnings.append(f"op {i}: marker faction {m.faction} unknown")
                st.markers[m.id] = m

            elif isinstance(op, UpdateMarker):
                m = st.markers.get(op.id)
                if not m:
                    errors.append(f"op {i}: unknown marker {op.id}")
                    continue
                if "id" in op.fields:
                    errors.append(f"op {i}: id cannot change")
                    continue
                st.markers[op.id] = Marker.model_validate({**m.model_dump(), **op.fields})

            elif isinstance(op, RemoveMarker):
                if st.markers.pop(op.id, None) is None:
                    errors.append(f"op {i}: unknown marker {op.id}")
                elif op.reason != "faded":
                    st.hazards.pop(f"hz-{op.id}", None)

            elif isinstance(op, SetObjective):
                o = st.objectives.get(op.id)
                if not o:
                    errors.append(f"op {i}: unknown objective {op.id}")
                    continue
                st.objectives[op.id] = Objective.model_validate({**o.model_dump(), **op.fields})

            elif isinstance(op, SetText):
                if op.faction not in st.factions:
                    errors.append(f"op {i}: unknown faction {op.faction}")
                    continue
                target = st.notebooks if op.field == "notebook" else st.intel_reports
                target[op.faction] = op.text[:5000]

            else:
                errors.append(f"op {i}: unsupported operation {type(op).__name__}")
        except (ValidationError, ValueError) as ex:
            errors.append(f"op {i}: {ex}")

    if errors:
        return OpResult(state=state, errors=errors, warnings=warnings)
    return OpResult(state=st, errors=[], warnings=warnings)


def _set_control(st: WorldState, cell: str, control: str) -> None:
    if control == "firm":
        st.control.pop(cell, None)
    else:
        st.control[cell] = control  # type: ignore[assignment]


__all__ = ["apply_ops", "OpResult", "LatLon"]
