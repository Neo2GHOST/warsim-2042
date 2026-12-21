"""Static world base (hex cells, terrain, gazetteer) and geometry helpers (design 2.1)."""
from __future__ import annotations

import json
import math
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path

import h3
import numpy as np

from .. import WORLD_DIR
from .schemas import TERRAIN

EARTH_R_KM = 6371.0088
DIRS = {"N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
        "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R_KM * math.asin(math.sqrt(a))


def destination(lat: float, lon: float, bearing_deg: float, km: float) -> tuple[float, float]:
    d = km / EARTH_R_KM
    b = math.radians(bearing_deg)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540) % 360 - 180


def interpolate(lat1, lon1, lat2, lon2, step_km: float = 4.0):
    """Points along the segment, about every step_km (simple linear interpolation; fine at this scale)."""
    n = max(1, int(haversine_km(lat1, lon1, lat2, lon2) / step_km))
    return [(lat1 + (lat2 - lat1) * i / n, lon1 + (lon2 - lon1) * i / n) for i in range(n + 1)]


class LocationError(ValueError):
    pass


class WorldBase:
    def __init__(self, world_dir: Path = WORLD_DIR):
        w = json.loads((world_dir / "world.json").read_text(encoding="utf-8"))
        self.raw = w
        self.res: int = w["h3_res"]
        self.extent = tuple(w["extent"])
        self.cells: list[str] = w["cells"]
        self.index = {c: i for i, c in enumerate(self.cells)}
        self.terrain_codes: list[int] = w["terrain"]
        self.elev: list[int] = w["elev_m"]
        self.flags: list[int] = w["flags"]
        self.gazetteer: list[dict] = json.loads((world_dir / "gazetteer.json").read_text(encoding="utf-8"))
        self.by_name = {p["name"].lower(): p for p in self.gazetteer}
        self._names = [p["name"] for p in self.gazetteer]
        self._g_lat = np.array([p["lat"] for p in self.gazetteer])
        self._g_lon = np.array([p["lon"] for p in self.gazetteer])
        self._g_imp = np.array([p.get("importance", 0.2) for p in self.gazetteer])

    # -------------------------------------------------- cells
    def cell_of(self, lat: float, lon: float) -> str:
        return h3.latlng_to_cell(lat, lon, self.res)

    def in_world(self, cell: str) -> bool:
        return cell in self.index

    def base_terrain(self, cell: str) -> str | None:
        i = self.index.get(cell)
        return None if i is None else TERRAIN[self.terrain_codes[i]]

    def terrain_at(self, cell: str, overrides: dict[str, str] | None = None) -> str | None:
        if overrides and cell in overrides:
            return overrides[cell]
        return self.base_terrain(cell)

    def in_extent(self, lat: float, lon: float) -> bool:
        lon0, lat0, lon1, lat1 = self.extent
        return lon0 <= lon <= lon1 and lat0 <= lat <= lat1

    # -------------------------------------------------- gazetteer
    def place(self, name: str) -> dict:
        p = self.by_name.get(name.strip().lower())
        if p:
            return p
        close = get_close_matches(name, self._names, n=3, cutoff=0.85)
        raise LocationError(f"unknown anchor {name!r}" + (f"; did you mean {close}?" if close else ""))

    def nearest_anchor(self, lat: float, lon: float, min_importance: float = 0.2,
                       prefer_important: bool = True) -> tuple[str, float]:
        """Nearest anchor point. With prefer_important, distance is weighted so that a large city slightly
        farther away wins over a small village ("10 km E of Kharkiv" rather than "3 km N of a hamlet")."""
        dlat = self._g_lat - lat
        dlon = (self._g_lon - lon) * math.cos(math.radians(lat))
        d = np.sqrt(dlat * dlat + dlon * dlon)
        score = d * (1.6 - self._g_imp) if prefer_important else d
        score = np.where(self._g_imp >= min_importance, score, np.inf)
        i = int(np.argmin(score))
        p = self.gazetteer[i]
        return p["name"], haversine_km(lat, lon, p["lat"], p["lon"])

    def describe(self, lat: float, lon: float) -> str:
        """Human-readable location: 'Chuhuiv' or '7 km NE of Chuhuiv'."""
        name, km = self.nearest_anchor(lat, lon)
        if km < 2:
            return name
        p = self.by_name[name.lower()]
        brg = math.degrees(math.atan2(
            math.radians(lon - p["lon"]) * math.cos(math.radians(lat)), math.radians(lat - p["lat"])
        )) % 360
        d = min(DIRS, key=lambda k: min(abs(DIRS[k] - brg), 360 - abs(DIRS[k] - brg)))
        return f"{km:.0f} km {d} of {name}"

    def resolve(self, spec: dict) -> tuple[float, float]:
        """Resolve a location spec used by faction agents (design 2.1) to (lat, lon).

        {"anchor": name} | {"anchor": name, "dir": "NE", "km": 5} | {"between": [a, b], "t": 0.5}
        | {"lat": .., "lon": ..} | {"along": river, "from": a, "to": b}  (approximated as between a and b)
        """
        if "lat" in spec and "lon" in spec:
            return float(spec["lat"]), float(spec["lon"])
        if "anchor" in spec:
            p = self.place(spec["anchor"])
            lat, lon = p["lat"], p["lon"]
            if spec.get("dir") is not None or spec.get("km") is not None:
                d = str(spec.get("dir", "N")).upper()
                if d not in DIRS:
                    raise LocationError(f"unknown direction {d!r}")
                lat, lon = destination(lat, lon, DIRS[d], float(spec.get("km", 0)))
            return lat, lon
        if "between" in spec:
            a, b = (self.place(n) for n in spec["between"])
            t = float(spec.get("t", 0.5))
            return a["lat"] + (b["lat"] - a["lat"]) * t, a["lon"] + (b["lon"] - a["lon"]) * t
        if "along" in spec:
            return self.resolve({"between": [spec["from"], spec["to"]], "t": spec.get("t", 0.5)})
        raise LocationError(f"cannot resolve location {spec!r}")


@lru_cache(maxsize=1)
def get_world() -> WorldBase:
    return WorldBase()
