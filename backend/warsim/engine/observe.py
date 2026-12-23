"""P6 observations and knowledge (design 2.5, 4.1): who could see whom, with what quality, and what each side
therefore believes. Code computes the physics and the dice; agents only ever receive their own knowledge."""
from __future__ import annotations

import hashlib
import math
import random

from ..core.schemas import Entity, KnowledgeItem, LatLon, WorldState
from ..core.world import WorldBase, destination, haversine_km
from .rules import BASES, COVERT, enemies_of, unit_type

# sensor ranges in km by unit type: (visual, drone, radio intercept)
SENSORS = {
    "recon": (12, 35, 40), "armor": (8, 15, 0), "mechanized": (8, 20, 0), "motorized": (8, 15, 0),
    "infantry": (7, 15, 0), "marines": (8, 15, 0), "airborne": (8, 15, 0), "artillery": (6, 25, 0),
    "rocket_artillery": (6, 30, 0), "air_defense": (10, 0, 60), "engineers": (6, 10, 0), "hq": (5, 15, 80),
    "supply": (4, 0, 0), "partisans": (10, 8, 0), "ship": (25, 0, 60), "air": (60, 0, 0), "drone": (0, 50, 0),
    "civilian": (3, 0, 0), "person": (2, 0, 0),
    "air_base": (10, 0, 0), "missile_base": (8, 0, 0), "army_base": (8, 0, 0), "uav_recon": (3, 60, 0), "uav_strike": (3, 30, 0), "missile_medium": (4, 0, 0),
    "missile_long": (4, 0, 0), "saboteur": (12, 0, 0), "collaborator": (10, 0, 0),
}
CONCEAL = {"forest": 0.55, "urban": 0.7, "marsh": 0.75, "mountains": 0.65, "hills": 0.85, "plains": 1.0,
           "farmland": 1.0, "sea": 1.1, "lake": 1.1}
WEATHER_SEE = {"clear": 1.0, "rain": 0.8, "storm": 0.5, "frost": 0.95, "snow": 0.7, "mud": 0.9}
ACTIVITY_SEE = {"hiding": 0.4, "defending": 0.85, "holding": 1.0, "resupplying": 1.0, "moving": 1.25,
                "advancing": 1.3, "attacking": 1.4, "retreating": 1.3, "patrolling": 1.1}
SIZE_SEE = {"none": 0.7, "battalion": 0.8, "regiment": 0.9, "brigade": 1.0, "division": 1.2, "corps": 1.3,
            "army": 1.4, "command": 0.6, "fleet": 1.2}
HQ_ECHELONS = {"command", "corps", "army", "army_group"}
REPORT_RANGE_KM = 160      # observations reach the faction picture if an own HQ is within this distance
REPORT_P_PER_DAY = 0.3     # chance per day that a unit near the front is reported by informants or long-range recon
REPORT_RANGE_FRONT_KM = 120
DECAY_PER_DAY = 0.12
FIND_COMMAND, FIND_SEARCHING, FIND_COVERT, COVERT_EAR_KM = 0.12, 0.35, 0.15, 80   # chance per week to locate a hidden enemy command
MAX_AGE_DAYS = 21


def contact_id(observer: str, target: str) -> str:
    return "C-" + hashlib.sha1(f"{observer}:{target}".encode()).hexdigest()[:4]


def _days(a: str, b: str) -> float:
    from .step import parse_date
    return (parse_date(b) - parse_date(a)).total_seconds() / 86400


def _observers(st: WorldState, faction: str) -> list[Entity]:
    return [e for e in st.entities.values() if e.faction == faction and e.activity != "destroyed" and not e.off_map_region
            and not e.base]


def _detect(world: WorldBase, st: WorldState, o: Entity, t: Entity, weather: str, rng: random.Random,
            boost: float = 1.0) -> tuple[float, str] | None:
    """Return (quality, method) if o sees t this step, else None."""
    d = haversine_km(o.position.lat, o.position.lon, t.position.lat, t.position.lon)
    vis, drone, radio = SENSORS.get(unit_type(o, st), (5, 0, 0))
    vis, drone, radio = vis * boost, drone * boost, radio * boost
    terr = world.terrain_at(world.cell_of(t.position.lat, t.position.lon), st.terrain) or "plains"
    k = CONCEAL.get(terr, 1.0) * ACTIVITY_SEE.get(t.activity, 1.0) * SIZE_SEE.get(t.echelon, 0.8)
    if t.kind == "person":
        k *= 0.3
    if unit_type(t, st) in COVERT:
        k *= 0.3
    best = None
    for p, method in (
        (0.9 * (1 - d / vis) if vis and d < vis else 0, "visual"),
        (0.75 * (1 - d / drone) * WEATHER_SEE.get(weather, 1.0) if drone and d < drone else 0, "drone"),
        (0.35 * (1 - d / radio) if radio and d < radio and (t.echelon in HQ_ECHELONS or t.activity == "attacking") else 0,
         "radio_intercept"),
    ):
        p = min(0.98, p * k * (1.0 if method == "radio_intercept" else WEATHER_SEE.get(weather, 1.0) ** 0.5))
        if p <= 0:
            continue
        r = rng.random()
        if r < p:
            q = max(0.15, min(1.0, 0.35 + 0.65 * p + rng.uniform(-0.15, 0.1)))
            if method == "radio_intercept":
                q = min(q, 0.55)
            if not best or q > best[0]:
                best = (q, method)
    return best


def _belief(t: Entity, st: WorldState, q: float, rng: random.Random, prev: KnowledgeItem | None, date: str,
            method: str, cid: str, observer: str) -> KnowledgeItem:
    err = (1 - q) * 10
    brg, dist = rng.uniform(0, 360), rng.uniform(0, err)
    lat, lon = destination(t.position.lat, t.position.lon, brg, dist)
    spread = (1 - q) * 0.4
    est_p = int(round(t.strength.personnel * (1 + rng.uniform(-spread, spread)), -2)) if t.kind != "person" else None
    est_v = int(round(t.strength.vehicles * (1 + rng.uniform(-spread, spread)))) if t.kind != "person" else None
    utype = unit_type(t, st) if q > 0.5 else (prev.unit_type if prev else None)
    if q > 0.75 or (prev and prev.name == t.name):
        name = t.name
    else:
        name = (prev.name if prev and prev.name != "unidentified unit" else
                f"{(utype or 'unidentified').replace('_', ' ')} {t.echelon if q > 0.5 and t.echelon != 'none' else 'unit'}")
    sources = sorted(set((prev.sources if prev else []) + [observer]))[-6:]
    return KnowledgeItem(id=cid, about=t.id, faction=t.faction, kind=t.kind, unit_type=utype, name=name,
                         echelon=t.echelon if q > 0.5 else (prev.echelon if prev else "none"),
                         position=LatLon(lat=round(lat, 4), lon=round(lon, 4)), error_km=round(max(1.5, err * 1.2), 1),
                         est_personnel=est_p, est_vehicles=est_v, activity=t.activity if q > 0.6 else None,
                         confidence=round(q, 2), first_seen=prev.first_seen if prev else date, last_seen=date,
                         method=method, sources=sources)


def observe(world: WorldBase, st: WorldState, date: str, days: float, weather: str, rng: random.Random,
            engaged: list[tuple[str, str, float]] | None = None, initial: bool = False,
            flights: list[dict] | None = None, searching: set[str] = frozenset()) -> dict:
    """Update st.knowledge, st.known_markers in place. engaged: (observer entity, target entity, quality) pairs
    from combat this step. Returns a log of observations per faction (step artifact)."""
    log: dict[str, list[dict]] = {}
    playable = [f.id for f in st.factions.values() if f.playable]
    weather_type = "clear" if initial else weather
    for f in playable:
        obs = _observers(st, f)
        hqs = [e for e in obs if e.echelon in HQ_ECHELONS]
        targets = [e for e in st.entities.values() if e.faction != f and e.activity != "destroyed" and not e.off_map_region and not e.base
                   and (e.faction in enemies_of(st, f) or e.kind != "person")]
        best: dict[str, tuple[float, str, Entity, bool]] = {}
        for o in obs:
            if o.kind == "person" and not o.significant:
                continue
            reaches = (not hqs) or unit_type(o, st) in COVERT or o.echelon in HQ_ECHELONS or any(
                haversine_km(o.position.lat, o.position.lon, h.position.lat, h.position.lon) <= REPORT_RANGE_KM for h in hqs)
            for t in targets:
                if abs(t.position.lat - o.position.lat) > 1.2 or abs(t.position.lon - o.position.lon) > 1.8:
                    continue
                det = _detect(world, st, o, t, weather_type, rng, boost=1.5 if initial else 1.0)
                if det and (t.id not in best or det[0] > best[t.id][0]):
                    best[t.id] = (det[0], det[1], o, reaches)
        # long-range reporting: informants, civilians, deserters, long-range recon flights (low precision)
        p_rep = 0.9 if initial else min(0.6, REPORT_P_PER_DAY * days) * WEATHER_SEE.get(weather_type, 1.0) ** 0.5
        ground = [o for o in obs if o.kind != "person"]
        for t in targets:
            if t.kind == "person" or t.id in best:
                continue
            near = min((haversine_km(t.position.lat, t.position.lon, o.position.lat, o.position.lon) for o in ground), default=1e9)
            if near > REPORT_RANGE_FRONT_KM:
                continue
            if rng.random() < p_rep * SIZE_SEE.get(t.echelon, 0.8) * (0.5 if t.activity == "hiding" else 1.0):
                best[t.id] = (rng.uniform(0.3, 0.55), "report", ground[0], True)
        for x in flights or []:   # reconnaissance flights of the total war rules
            if x["faction"] != f or x["by"] not in st.entities:
                continue
            for t in targets:
                if haversine_km(t.position.lat, t.position.lon, *x["pos"]) > x["radius"]:
                    continue
                p = 0.8 * ((0.7 if f in searching else 0.4) if t.kind == "person" else 0.15 if unit_type(t, st) in COVERT else 1.0) * WEATHER_SEE.get(weather_type, 1.0)
                q = rng.uniform(0.55, 0.9)
                if rng.random() < p and (t.id not in best or q > best[t.id][0]):
                    best[t.id] = (q, x["method"], st.entities[x["by"]], True)
        if initial and st.extended:   # places nobody can hide: bases, capitals
            for t in targets:
                if t.faction in enemies_of(st, f) and (unit_type(t, st) in BASES or t.echelon == "command" or t.kind == "person"):
                    best[t.id] = (0.7, "report", obs[0], True)
        if not initial and st.extended:   # radio intercepts and informants look for the enemy command wherever it is
            ears = [o for o in st.entities.values() if o.faction == f and o.activity != "destroyed" and unit_type(o, st) in COVERT]
            for t in targets:
                if t.id in best or t.faction not in enemies_of(st, f) or not (t.echelon == "command" or t.kind == "person"):
                    continue
                p = (FIND_SEARCHING if f in searching else FIND_COMMAND) + FIND_COVERT * sum(
                    haversine_km(o.position.lat, o.position.lon, t.position.lat, t.position.lon) <= COVERT_EAR_KM for o in ears)
                if rng.random() < min(0.8, p) * min(days, 14) / 7:
                    best[t.id] = (rng.uniform(0.4, 0.65), "report" if t.kind == "person" else "radio_intercept", obs[0], True)
        for a, b, q in engaged or []:
            if b in st.entities and st.entities[b].base in st.entities:   # the enemy traces an attack back to the base
                b = st.entities[b].base
            if a in st.entities and b in st.entities and st.entities[a].faction == f and st.entities[b].faction != f:
                if b not in best or q > best[b][0]:
                    best[b] = (q, "combat", st.entities[a], True)
        kn = st.knowledge.setdefault(f, {})
        seen_ids = set()
        flog = []
        for tid, (q, method, o, reaches) in best.items():
            t = st.entities[tid]
            cid = contact_id(f, tid)
            if not reaches:
                flog.append({"observer": o.id, "contact": cid, "about": tid, "quality": round(q, 2), "method": method,
                             "delivered": False})
                continue
            kn[cid] = _belief(t, st, q, rng, kn.get(cid), date, method, cid, o.id)
            seen_ids.add(cid)
            flog.append({"observer": o.id, "contact": cid, "about": tid, "quality": round(q, 2), "method": method, "delivered": True})
            # significant entities keep their own picture of what they personally saw
            if o.significant and o.echelon not in HQ_ECHELONS and o.kind != "person":
                ok = st.knowledge.setdefault(o.id, {})
                ok[cid] = kn[cid].model_copy()
        # decay of everything not seen this step; drop stale or dead contacts
        for cid in list(kn):
            if cid in seen_ids:
                continue
            k = kn[cid]
            still = st.extended and (k.unit_type in BASES or k.echelon == "command" or k.kind == "person")   # they rarely move
            k.confidence = round(max(0.0, k.confidence - DECAY_PER_DAY * days * (0.25 if still else 1)), 2)
            k.error_km = round(min(60.0, k.error_km + (0.5 if still else 4) * days), 1)
            age = _days(k.last_seen, date)
            if k.confidence < 0.05 or age > MAX_AGE_DAYS * (2 if still else 1) or (
                    st.extended and k.about and (k.about not in st.entities or st.entities[k.about].activity == "destroyed")):
                del kn[cid]
        # false contacts (design 2.5: phantoms look like real contacts to the side)
        if not initial and rng.random() < min(0.5, 0.12 * days):
            front = [o for o in obs if o.kind != "person" and o.echelon not in HQ_ECHELONS]
            real = [k for k in kn.values() if not k.is_false]
            if front:
                o = rng.choice(front)
                toward = rng.choice(real).position if real else None
                brg = (math.degrees(math.atan2(toward.lon - o.position.lon, toward.lat - o.position.lat)) % 360
                       if toward else rng.uniform(0, 360)) + rng.uniform(-40, 40)
                lat, lon = destination(o.position.lat, o.position.lon, brg, rng.uniform(12, 30))
                cid = "C-" + hashlib.sha1(f"{f}:phantom:{date}:{rng.random()}".encode()).hexdigest()[:4]
                ut = rng.choice(["armor", "mechanized", "infantry", "artillery"])
                enemy = sorted(enemies_of(st, f))
                kn[cid] = KnowledgeItem(id=cid, about=None, is_false=True, faction=enemy[0] if enemy else None,
                                        unit_type=ut, name=f"{ut.replace('_', ' ')} unit", position=LatLon(lat=round(lat, 4), lon=round(lon, 4)),
                                        error_km=8.0, est_personnel=rng.randrange(1200, 3600, 100),
                                        confidence=round(rng.uniform(0.25, 0.45), 2), first_seen=date, last_seen=date,
                                        method=rng.choice(["visual", "drone", "report"]), sources=[o.id])
                flog.append({"observer": o.id, "contact": cid, "about": None, "quality": kn[cid].confidence,
                             "method": kn[cid].method, "delivered": True, "false": True})
        # markers this side knows about
        km = []
        for m in st.markers.values():
            if m.faction == f or m.visible_to_public or any(
                    haversine_km(m.position.lat, m.position.lon, o.position.lat, o.position.lon) <= 25 for o in obs if o.kind != "person"):
                km.append(m.id)
        st.known_markers[f] = km
        log[f] = flog
    return log


def engaged_pairs(outcomes: list[dict]) -> list[tuple[str, str, float]]:
    """Both sides of a battle or skirmish see each other well; the target of a strike learns little about the shooter."""
    pairs = []
    for o in outcomes:
        u = o.get("units", [])
        if o["type"] in ("battle", "skirmish") and len(u) >= 2:
            for a in u:
                for b in u:
                    if a != b:
                        pairs.append((a, b, 0.85))
        elif o["type"] == "strike" and o.get("result") == "hit" and len(u) == 2:
            pairs.append((u[1], u[0], 0.35))
    return pairs
