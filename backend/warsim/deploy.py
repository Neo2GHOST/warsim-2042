"""Deployment at the start of a campaign: every new game puts units and bases elsewhere, by chance but within military sense.

What a side has never changes, only where it stands. Front brigades cover the whole front with a centre of gravity, guns and
command posts stand behind them, bases lie in the rear near towns, in range of what they have to reach. Every result is
checked (`problems`); a bad one is thrown away and drawn again. The same seed on the same map gives the same deployment."""
from __future__ import annotations

import math
import random
import re

import h3
import numpy as np
from shapely.geometry import LineString, Point

from .core.schemas import WATER_TERRAIN, Entity, LatLon, WorldState
from .core.world import WorldBase, destination, haversine_km
from .engine.rules import BASES, COMBAT_TYPES, DEEP_RANGE, FIRE_RANGE, enemies_of, unit_type

TRIES = 40
HARD = {*WATER_TERRAIN, "marsh", "mountains"}
# distance from the enemy in km: (least, most)
FRONT = {"forward": (28, 55), "normal": (30, 70), "in depth": (42, 90)}
BEHIND = {"artillery": (34, 80), "rocket_artillery": (40, 95), "uav_recon": (40, 120), "uav_strike": (50, 130), "hq": (75, 170)}
RESERVE = (130, 270)
REAR = {"air_base": (110, 460), "missile_base": (210, 560), "army_base": (170, 520)}
MIN_ENEMY_KM = 25
MAX_GAP = 0.38          # share of the front without a brigade
CENTRES = {"even": None, "north": (0.2,), "centre": (0.5,), "south": (0.8,), "two wings": (0.15, 0.85), "north and centre": (0.15, 0.5), "centre and south": (0.5, 0.85)}
BASE_NAME = re.compile(r"^(Air Base|Missile Base|Army Depot) ")


class _Map:
    """Distances on the map of one start state."""

    def __init__(self, world: WorldBase, st: WorldState, line: list):
        self.world, self.st = world, st
        self.cells = list(st.owner)
        self.pos = np.array([h3.cell_to_latlng(c) for c in self.cells])
        self.own = np.array([st.owner[c] for c in self.cells])
        self.k = math.cos(math.radians(49))
        self.line = LineString([(lon * self.k, lat) for lat, lon in line])

    def km_to(self, lat: float, lon: float, mask: np.ndarray) -> float:
        p = self.pos[mask]
        if not len(p):
            return 9999.0
        return float(np.sqrt(((p[:, 0] - lat) * 111.2) ** 2 + ((p[:, 1] - lon) * 111.2 * math.cos(math.radians(lat))) ** 2).min())

    def along(self, lat: float, lon: float) -> float:
        """Place along the front: 0 = north end, 1 = south end."""
        return self.line.project(Point(lon * self.k, lat), normalized=True)

    def enemy_mask(self, f: str) -> np.ndarray:
        return np.isin(self.own, list(enemies_of(self.st, f)))

    def ground(self, f: str) -> list[tuple[float, float, float, float]]:
        """Where the field army of a side may stand: lat, lon, km to the enemy, place along the front."""
        foe, rows = self.enemy_mask(f), []
        for lat, lon in self.pos[self.own == f].tolist():
            d = self.km_to(lat, lon, foe)
            if d <= RESERVE[1] and self.good(lat, lon, f):
                rows.append((lat, lon, d, self.along(lat, lon)))
        return rows

    def good(self, lat: float, lon: float, f: str) -> bool:
        """Firm ground of the state, not in the grey zone."""
        c = self.world.cell_of(lat, lon)
        return self.st.owner.get(c) == f and self.st.control.get(c) != "grey" and self.world.base_terrain(c) not in HARD


def _put(world: WorldBase, e: Entity, lat: float, lon: float) -> None:
    e.position = LatLon(lat=round(lat, 4), lon=round(lon, 4))
    e.near_anchor = world.describe(lat, lon)


def _km(a: Entity, lat: float, lon: float) -> float:
    return haversine_km(a.position.lat, a.position.lon, lat, lon)


class _Deployment:
    def __init__(self, world: WorldBase, st: WorldState, m: _Map, rng: random.Random, towns: dict, ground: dict):
        self.world, self.st, self.m, self.rng, self.towns, self.ground = world, st, m, rng, towns, ground
        self.placed: list[Entity] = []
        self.missing: list[str] = []

    def near_town(self, f: str, p: dict, lo: float = 4, hi: float = 9) -> tuple[float, float] | None:
        for _ in range(8):
            lat, lon = destination(p["lat"], p["lon"], self.rng.uniform(0, 360), self.rng.uniform(lo, hi))
            if self.m.good(lat, lon, f):
                return lat, lon
        return None

    def base(self, e: Entity) -> None:
        """A base near a town in the rear, apart from the other bases and from the borders."""
        f, kind = e.faction, unit_type(e, self.st)
        tenants = {unit_type(x, self.st) for x in self.st.entities.values() if x.base == e.id}
        lo, hi = REAR[kind] if enemies_of(self.st, f) else (0, 9999)
        if enemies_of(self.st, f):   # weapons at the start must reach the enemy
            hi = min([hi, *(DEEP_RANGE[t] * 0.9 for t in tenants if t in DEEP_RANGE)])
        mates = [x for x in self.placed if x.faction == f and unit_type(x, self.st) in BASES]
        for apart, border, pop in ((70, 40, 20000), (50, 30, 10000), (35, 15, 5000), (20, 8, 0), (9, 0, 0)):
            pool = [t for t in self.towns[f] if t["pop"] >= pop and t["border"] >= border and lo <= t["enemy"] <= hi
                    and all(_km(x, t["lat"], t["lon"]) >= apart for x in mates)]
            self.rng.shuffle(pool)
            for t in pool[:12]:
                spot = self.near_town(f, t)
                if spot:
                    _put(self.world, e, *spot)
                    kind_name = BASE_NAME.match(e.name)
                    if kind_name:
                        e.name = f"{kind_name[1]} {t['name']}"
                    self.placed.append(e)
                    return
        self.missing.append(e.id)

    def staff(self, e: Entity) -> None:
        """Headquarters of a neighbour: in the capital or in another large city."""
        f = e.faction
        cities = sorted(self.towns[f], key=lambda t: -t["pop"])[:5]
        home = [t for t in cities if t["name"] == self.st.factions[f].capital]
        t = home[0] if home and self.rng.random() < 0.4 else self.rng.choice(cities) if cities else None
        if t is None:
            self.missing.append(e.id)
            return
        _put(self.world, e, t["lat"], t["lon"])
        self.placed.append(e)

    def field(self, e: Entity, depth: tuple[float, float], at: float) -> None:
        """A unit in the field: near the wanted place along the front, `depth` km from the enemy."""
        g = self.ground[e.faction]
        far = [i for i in g if depth[0] <= i[2] <= depth[1]]
        for apart in (32, 22, 14):
            free = [i for i in far if all(_km(x, i[0], i[1]) >= apart for x in self.placed)]
            if free:
                free.sort(key=lambda i: abs(i[3] - at))
                lat, lon, *_ = self.rng.choice(free[:5])
                a = destination(lat, lon, self.rng.uniform(0, 360), self.rng.uniform(0, 5))
                _put(self.world, e, *(a if self.m.good(*a, e.faction) else (lat, lon)))
                self.placed.append(e)
                return
        self.missing.append(e.id)

    def army(self, f: str) -> str:
        """The field army of a warring side. Returns its plan in words."""
        st, rng = self.st, self.rng
        mine = [e for e in st.entities.values() if e.faction == f and e.kind == "unit" and not e.base]
        kinds = {e.id: unit_type(e, st) for e in mine}
        reserve = [e for e in mine if kinds[e.id] in COMBAT_TYPES and e.echelon == "division"]
        front = [e for e in mine if kinds[e.id] in COMBAT_TYPES and e not in reserve]
        corps = [e for e in mine if kinds[e.id] == "hq" and e.echelon in ("corps", "army")]
        weight, depth = rng.choice(list(CENTRES)), rng.choice(list(FRONT))
        rng.shuffle(front)
        front.sort(key=lambda e: kinds[e.id] == "marines")   # marines hold the coast in the south
        n = len(front)
        for i, e in enumerate(front):
            at, mids = (i + 0.5) / n, CENTRES[weight]
            if mids:
                at = 0.65 * at + 0.35 * mids[i * len(mids) // n]
            self.field(e, FRONT[depth], at + rng.uniform(-0.04, 0.04))
        self.staffs(corps, front, kinds)
        centre = sum(self.m.along(e.position.lat, e.position.lon) for e in front) / n
        for e in mine:
            if kinds[e.id] in BEHIND and kinds[e.id] != "hq":
                self.field(e, BEHIND[kinds[e.id]], min(0.95, max(0.05, centre + rng.uniform(-0.3, 0.3))))
                boss = min(corps, key=lambda h: _km(h, e.position.lat, e.position.lon), default=None)
                if boss and e.parent in {h.id for h in corps}:
                    e.parent = boss.id
        for e in reserve:
            self.field(e, RESERVE, rng.uniform(0.2, 0.8))
        guarded = [t for t in self.towns[f] if t["name"] == st.factions[f].capital]
        guarded += [{"lat": b.position.lat, "lon": b.position.lon} for b in self.placed if b.faction == f and unit_type(b, st) in BASES]
        for e in mine:
            if kinds[e.id] == "air_defense":
                for t in rng.sample(guarded, len(guarded)):
                    spot = self.near_town(f, t, 8, 18)
                    if spot:
                        _put(self.world, e, *spot)
                        self.placed.append(e)
                        break
                else:
                    self.missing.append(e.id)
        return f"{weight}, {depth}"

    def staffs(self, corps: list[Entity], front: list[Entity], kinds: dict) -> None:
        """Every command post stands behind its part of the front and leads the brigades there."""
        rows = sorted(front, key=lambda e: self.m.along(e.position.lat, e.position.lon))
        corps = sorted(corps, key=lambda e: e.id)
        for i, h in enumerate(corps):
            part = rows[i * len(rows) // len(corps):(i + 1) * len(rows) // len(corps)]
            at = sum(self.m.along(e.position.lat, e.position.lon) for e in part) / max(1, len(part))
            self.field(h, BEHIND["hq"], at)
            for e in part:
                e.parent = h.id

    def run(self) -> dict:
        st, rng = self.st, self.rng
        sides = list(self.ground)
        everyone = list(st.entities.values())
        for e in everyone:
            t = unit_type(e, st)
            if e.faction not in sides and t == "hq":
                self.staff(e)
            elif t == "partisans" and not e.base:
                own = [(a, b) for (a, b), o in zip(self.m.pos, self.m.own) if st.factions[o].kind == "zone" and o != "TAU"]
                if own:
                    _put(self.world, e, *map(float, rng.choice(own)))
            elif t == "ship":
                self.ship(e)
        # bases that must reach the enemy first, they have the least choice
        bases = [e for e in everyone if unit_type(e, st) in BASES]
        armed = {x.base for x in everyone if unit_type(x, st) in ("strike_aircraft", "missile_medium")}
        rng.shuffle(bases)
        for e in sorted(bases, key=lambda e: e.id not in armed):
            self.base(e)
        plans = {f: self.army(f) for f in sides}
        for e in everyone:   # what lives in a base or a headquarters goes with it
            if e.base in st.entities:
                b = st.entities[e.base]
                e.position, e.near_anchor = b.position.model_copy(), b.near_anchor
        return plans

    def ship(self, e: Entity) -> None:
        p = self.world.by_name.get((self.st.factions[e.faction].capital or "").lower())
        if p:
            at = [destination(p["lat"], p["lon"], self.rng.uniform(0, 360), self.rng.uniform(12, 45)) for _ in range(60)]
            at = [a for a in at if self.world.base_terrain(self.world.cell_of(*a)) == "sea"]
            if at:
                _put(self.world, e, *at[0])


def problems(world: WorldBase, st: WorldState, line: list) -> list[str]:
    """What is wrong with a start position; empty = it can be played."""
    m, out = _Map(world, st, line), []
    names = [e.name for e in st.entities.values() if unit_type(e, st) in BASES]
    out += [f"two bases called {n}" for n in {n for n in names if names.count(n) > 1}]
    masks = {f: m.enemy_mask(f) for f in st.factions if enemies_of(st, f)}
    for e in st.entities.values():
        t, lat, lon = unit_type(e, st), e.position.lat, e.position.lon
        cell = world.cell_of(lat, lon)
        if t == "ship":
            out += [f"{e.id} is not at sea"] if world.base_terrain(cell) != "sea" else []
            continue
        if t == "partisans":
            continue
        if st.owner.get(cell) != e.faction:
            out.append(f"{e.id} stands outside its state")
        if e.base and e.base in st.entities and _km(st.entities[e.base], lat, lon) > 1:
            out.append(f"{e.id} is not in its base")
        if e.faction not in masks or e.kind == "person":
            continue
        d = m.km_to(lat, lon, masks[e.faction])
        if d < MIN_ENEMY_KM:
            out.append(f"{e.id} stands {d:.0f} km from the enemy")
        if st.control.get(cell) == "grey":
            out.append(f"{e.id} stands in the grey zone")
        reach = DEEP_RANGE.get(t) if t != "uav_strike" else 140
        if reach and d > reach:
            out.append(f"{e.id} cannot reach the enemy")
        if t in FIRE_RANGE and d > 100:
            out.append(f"{e.id} is too far from the front")
    for f in masks:
        rows = sorted(m.along(e.position.lat, e.position.lon) for e in st.entities.values() if e.faction == f and e.kind == "unit" and not e.base
                      and unit_type(e, st) in COMBAT_TYPES and m.km_to(e.position.lat, e.position.lon, masks[f]) < 110)
        gap = max((b - a for a, b in zip([0.0, *rows], [*rows, 1.0])), default=1.0)
        if gap > MAX_GAP:
            out.append(f"{f} leaves {gap:.0%} of the front open")
    return out


def deploy(world: WorldBase, st: WorldState, line: list, seed: int) -> dict:
    """Puts units and bases of a fresh start state elsewhere. Returns the plans of the sides."""
    m, towns = _Map(world, st, line), {f: [] for f in st.factions}
    for p in world.gazetteer:
        f = st.owner.get(world.cell_of(p["lat"], p["lon"])) if p["type"] in ("city", "town") else None
        if f:
            towns[f].append({"name": p["name"], "lat": p["lat"], "lon": p["lon"], "pop": p.get("pop2025") or 0})
    for f, rows in towns.items():
        foe, other = m.enemy_mask(f), m.own != f
        for t in rows:
            t["enemy"], t["border"] = m.km_to(t["lat"], t["lon"], foe), m.km_to(t["lat"], t["lon"], other)
    ground = {f: m.ground(f) for f in st.factions if enemies_of(st, f)}
    first = {k: e.model_copy(deep=True) for k, e in st.entities.items()}
    wrong: list[str] = []
    for n in range(TRIES):
        st.entities.clear()
        st.entities.update({k: e.model_copy(deep=True) for k, e in first.items()})
        d = _Deployment(world, st, m, random.Random(f"{seed}/{n}"), towns, ground)
        plans = d.run()
        wrong = [f"no place for {i}" for i in d.missing] + problems(world, st, line)
        if not wrong:
            return plans
    raise RuntimeError(f"no sound deployment found: {'; '.join(wrong[:5])}")
