"""Movement on the hex grid: A* path over terrain, cut at the distance a unit can cover in a step."""
from __future__ import annotations

import heapq

import h3

from ..core.world import WorldBase, haversine_km
from .rules import MOVE_FACTOR

NAVAL = {"ship"}
FLYING = {"air", "drone", "person", "fighter", "strike_aircraft", "spy_plane"}


def cell_cost_km(world: WorldBase, overrides: dict[str, str], cell: str, utype: str) -> float | None:
    """Effective km for crossing one cell (edge-to-edge ~ 2 x edge length), None if impassable."""
    t = world.terrain_at(cell, overrides)
    if t is None:
        return None
    if utype in FLYING:
        return 1.0
    if utype in NAVAL:
        coastal = bool(world.flags[world.index[cell]] & 1)
        return 1.0 if t in ("sea", "lake") or coastal else None
    f = MOVE_FACTOR.get(t, 1.0)
    if f <= 0:
        return None
    return 1.0 / f


def find_path(world: WorldBase, overrides: dict[str, str], start: tuple[float, float], goal: tuple[float, float],
              utype: str, max_expand: int = 6000) -> list[str] | None:
    s, g = world.cell_of(*start), world.cell_of(*goal)
    if s == g:
        return [s]
    if not world.in_world(s) or not world.in_world(g):
        return None
    edge = h3.average_hexagon_edge_length(world.res, unit="km") * 1.732
    glat, glon = h3.cell_to_latlng(g)
    openq = [(0.0, 0.0, s)]
    came: dict[str, str | None] = {s: None}
    cost: dict[str, float] = {s: 0.0}
    n = 0
    while openq and n < max_expand:
        _, c_cost, cur = heapq.heappop(openq)
        n += 1
        if cur == g:
            break
        for nb in h3.grid_disk(cur, 1):
            if nb == cur or not world.in_world(nb):
                continue
            k = cell_cost_km(world, overrides, nb, utype)
            if k is None and nb != g:
                continue
            nc = c_cost + edge * (k or 1.0)
            if nc < cost.get(nb, 1e18):
                cost[nb] = nc
                came[nb] = cur
                lat, lon = h3.cell_to_latlng(nb)
                heapq.heappush(openq, (nc + haversine_km(lat, lon, glat, glon), nc, nb))
    if g not in came:
        return None
    path = [g]
    while came[path[-1]] is not None:
        path.append(came[path[-1]])
    return path[::-1]


def _clear(world: WorldBase, overrides: dict[str, str], a: tuple[float, float], b: tuple[float, float], utype: str) -> bool:
    """True if the straight way from a to b crosses no impassable cell (the cells of both ends are allowed)."""
    ends = {world.cell_of(*a), world.cell_of(*b)}
    n = max(1, int(haversine_km(*a, *b) / 1.5))
    for i in range(1, n):
        c = world.cell_of(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
        if c not in ends and (not world.in_world(c) or cell_cost_km(world, overrides, c, utype) is None):
            return False
    return True


def advance(world: WorldBase, overrides: dict[str, str], start: tuple[float, float], goal: tuple[float, float],
            utype: str, budget_km: float) -> tuple[tuple[float, float], list[tuple[float, float]], bool]:
    """Move from start towards goal spending at most budget_km of effective (terrain-weighted) distance. The way leads
    through hex centres; when the budget runs out between two of them the unit stops there and goes on next step.
    Returns (final position, waypoints, reached)."""
    if budget_km <= 0:
        return start, [], False
    cells = find_path(world, overrides, start, goal, utype)
    if not cells:
        return start, [], False
    pos, left = start, budget_km
    pts: list[tuple[float, float]] = []
    for c in cells[1:] or cells:
        aim = goal if c == cells[-1] else h3.cell_to_latlng(c)
        legs = [aim]
        if not _clear(world, overrides, pos, aim, utype):   # do not cut the corner of a lake: go through the middle of the own hex
            legs.insert(0, h3.cell_to_latlng(world.cell_of(*pos)))
        k = cell_cost_km(world, overrides, c, utype) or 1.0
        for leg in legs:
            cost = haversine_km(*pos, *leg) * k
            if cost > left:
                f = left / cost
                pos = (pos[0] + (leg[0] - pos[0]) * f, pos[1] + (leg[1] - pos[1]) * f)
                pts.append((round(pos[0], 4), round(pos[1], 4)))
                return pos, pts, False
            left -= cost
            pos = leg
            pts.append((round(pos[0], 4), round(pos[1], 4)))
    return goal, pts, True
