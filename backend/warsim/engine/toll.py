"""The losses of one incident: what there was, what was lost. Counted before and after, so the map can show 1470 - 125 = 1345.

Usage: was = count(c); ... the incident ...; c.outcomes.append({..., "toll": toll(c, was)})
A row: {"what", "faction", "lost", "was" (missing for civilians, nobody has counted them), "unit" | "objective" | "marker", "gone"}
what: men, vehicles (also aircraft and launchers), condition (of a base, percent), supplies (of a depot or a convoy, unit days),
      days (supplies of a unit), civilians, person, building ("now" = its status)."""
from __future__ import annotations

from dataclasses import dataclass

from .rules import BASES, unit_type


@dataclass
class Count:
    markers: int
    units: dict[str, tuple]
    objectives: dict[str, str]
    owner: dict[str, str]


def _numbers(e) -> tuple:
    s = e.strength
    return s.personnel, s.vehicles, e.cargo or 0, s.supply_days, e.activity == "destroyed"


def count(c) -> Count:
    st = c.st
    return Count(c.mk_n, {i: _numbers(e) for i, e in st.entities.items()}, {i: o.status for i, o in st.objectives.items()}, dict(st.owner))


def toll(c, was: Count, days: tuple[str, ...] = (), civilians: int = 0, pos=None) -> list[dict]:
    """days: units whose supplies were the target; civilians at pos: those without a marker of their own."""
    st, rows = c.st, []
    for i, a in was.units.items():
        e = st.entities.get(i)
        if not e or a[4]:
            continue
        b = _numbers(e)
        if e.kind == "person":
            if b[4]:
                rows.append({"what": "person", "faction": e.faction, "unit": i, "lost": 1, "was": 1, "gone": True})
            continue
        kinds = [("men", 0), ("condition" if unit_type(e, st) in BASES else "vehicles", 1), ("supplies", 2)] + ([("days", 3)] if i in days else [])
        own = [{"what": what, "faction": e.faction, "unit": i, "was": round(a[n], 1), "lost": round(a[n] - b[n], 1)}
               for what, n in kinds if a[n] - b[n] > 0.05]
        if own and b[4]:
            own[0]["gone"] = True   # what is left is no unit any more
        rows += own
    for i, status in was.objectives.items():
        o = st.objectives.get(i)
        if o and o.status != status:
            rows.append({"what": "building", "faction": was.owner.get(c.world.cell_of(o.position.lat, o.position.lon)), "objective": i, "lost": 1, "now": o.status})
    for n in range(was.markers + 1, c.mk_n + 1):
        m = st.markers.get(f"s{c.step_no}-m{n}")
        if m and m.casualties.get("civilian"):
            rows.append({"what": "civilians", "faction": was.owner.get(c.world.cell_of(m.position.lat, m.position.lon)), "marker": m.id, "lost": m.casualties["civilian"]})
    if civilians and pos:
        rows.append({"what": "civilians", "faction": was.owner.get(c.world.cell_of(*pos)), "lost": civilians})
    return rows


def correct(c, outcome: dict, unit: str, what: str, more: int) -> None:
    """God has changed a loss afterwards (more or less than 0); the later incidents of the step begin with other numbers then."""
    if not more:
        return
    i = next((n for n, o in enumerate(c.outcomes) if o is outcome), len(c.outcomes))
    mine = next((r for r in outcome.get("toll") or [] if r.get("unit") == unit and r["what"] == what), None)
    if mine:
        mine["lost"] = max(0, mine["lost"] + more)
    for o in c.outcomes[i + 1:]:
        for r in o.get("toll") or []:
            if r.get("unit") == unit and r["what"] == what and "was" in r:
                r["was"] = max(r["lost"], r["was"] - more)
