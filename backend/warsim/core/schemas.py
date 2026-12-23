"""Data model of the game world (design sections 2.1-2.6)."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

TERRAIN = ["sea", "lake", "plains", "farmland", "forest", "marsh", "hills", "mountains", "urban"]
WATER_TERRAIN = {"sea", "lake"}
CONTROL = ["firm", "contested", "grey"]

EntityKind = Literal["unit", "detachment", "person", "convoy", "ship", "air_group", "drone_group", "civilian_group", "base"]
Echelon = Literal["none", "battalion", "regiment", "brigade", "division", "corps", "army", "army_group", "fleet", "command"]
Activity = Literal["holding", "moving", "advancing", "attacking", "defending", "retreating", "resupplying",
                   "hiding", "patrolling", "negotiating", "destroyed"]
UnitType = Literal["armor", "mechanized", "motorized", "infantry", "marines", "airborne", "artillery",
                   "rocket_artillery", "air_defense", "recon", "engineers", "hq", "supply", "partisans", "civilian",
                   "ship", "air", "drone",
                   # total war rules (docs/TOTAL_WAR.md)
                   "air_base", "missile_base", "army_base", "fighter", "strike_aircraft", "spy_plane", "uav_recon", "uav_strike",
                   "missile_medium", "missile_long", "saboteur", "collaborator"]
MarkerType = Literal["missile_strike", "artillery_fire", "air_sortie", "drone_activity", "naval_track", "fire",
                     "destroyed_target", "military_casualties", "civilian_casualties", "battle", "explosion",
                     "accident", "epidemic", "contamination", "refugees", "weather", "political", "other",
                     "nuclear_strike", "biological_attack", "sabotage", "recruitment", "flood"]

# Default display time in days per marker type (design 2.3).
MARKER_TTL = {
    "missile_strike": 2, "artillery_fire": 1, "air_sortie": 1, "drone_activity": 1, "naval_track": 3, "fire": 2,
    "destroyed_target": 7, "military_casualties": 3, "civilian_casualties": 5, "battle": 3, "explosion": 2,
    "accident": 2, "epidemic": 30, "contamination": 30, "refugees": 3, "weather": 2, "political": 3, "other": 3,
    "nuclear_strike": 60, "biological_attack": 20, "sabotage": 3, "recruitment": 4, "flood": 10,
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LatLon(Strict):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Faction(Strict):
    id: str
    name: str
    short: str
    kind: Literal["state", "nonstate", "external", "zone"] = "state"
    color: str
    capital: str | None = None          # gazetteer name
    playable: bool = False              # has an AI pipeline (M3)
    war_role: Literal["attacker", "defender", "ally"] | None = None   # total war rules: how the side escalates
    description: str = ""


class Strength(Strict):
    personnel: int = 0
    vehicles: int = 0
    morale: float = Field(0.7, ge=0, le=1)
    fatigue: float = Field(0.0, ge=0, le=1)
    supply_days: float = 5


class Entity(Strict):
    id: str
    faction: str
    kind: EntityKind = "unit"
    name: str
    symbol: str | None = None           # APP-6 / MIL-STD-2525C SIDC (15 chars)
    unit_type: UnitType | None = None   # pictorial icon; None = derived from symbol / kind
    echelon: Echelon = "none"
    parent: str | None = None
    position: LatLon
    near_anchor: str | None = None
    heading: float | None = None
    path: list[tuple[float, float]] = []
    destination: LatLon | None = None
    activity: Activity = "holding"
    strength: Strength = Strength()
    role: str | None = None             # persons: president, general, envoy...
    significant: bool = False
    task: str | None = None
    merge_into: str | None = None
    off_map_region: str | None = None
    base: str | None = None             # host (base or HQ) the unit is stationed in; then it has no icon of its own
    ammo: int | None = None             # missiles, or sorties an air or UAV unit can fly now
    cargo: float | None = None          # supplies in a convoy or a depot, 1 = one brigade for one day (engine/logistics.py)
    notes: str = ""


class Marker(Strict):
    id: str
    type: MarkerType
    label: str
    description: str = ""
    position: LatLon
    path: list[tuple[float, float]] = []    # trajectory (lat, lon) for strikes, sorties, tracks
    radius_km: float | None = None
    faction: str | None = None              # who caused it, if known
    step: int = 0                           # step in which it appeared
    date: str | None = None                 # game date/time it happened
    ttl_days: float | None = None           # None = default for type
    significance: float = Field(0.5, ge=0, le=1)
    casualties: dict[str, int] = {}         # e.g. {"kia": 12, "wia": 30}
    key_moment: bool = False
    visible_to_public: bool = False


class Objective(Strict):
    id: str
    name: str
    kind: Literal["resource", "energy", "dam", "port", "rail_hub", "silo", "strait", "city", "refinery", "water", "factory", "other"]
    resource: str | None = None
    position: LatLon
    importance: float = Field(0.5, ge=0, le=1)
    status: Literal["intact", "damaged", "destroyed"] = "intact"
    repair_days: float | None = None    # days of undisturbed work until its status gets one step better; None = nobody repairs it
    feeds: list[str] = []               # other states that live from it and may defend it
    description: str = ""


class Hazard(Strict):
    """A disaster that keeps hold of an area and fades by a simple schedule (engine/disasters.py)."""
    id: str
    type: Literal["nuclear", "radiation", "biological", "epidemic", "poisoning", "flood", "fire"]
    label: str
    position: LatLon
    severity: int = Field(1, ge=0, le=2)
    start: str                          # date
    days: float                         # length of the whole schedule
    age: float = 0                      # days of the schedule that are over; fighting nearby slows it down
    phase: str = ""
    intensity: float = 1.0              # 0..1 now
    max_radius_km: float = 20
    radius_km: float = 20               # now
    civilians: int = 0                  # civilian casualties so far


class KnowledgeItem(Strict):
    """What one observer (a faction or a significant entity) believes about one contact (design 2.5)."""
    id: str                                  # contact id shown to the observer, e.g. C-3f2a
    about: str | None = None                 # true entity id; None for a false contact (seen only by God)
    is_false: bool = False
    faction: str | None = None               # believed affiliation
    kind: str = "unit"
    unit_type: str | None = None
    name: str = "unidentified unit"          # what the observer calls it
    echelon: str = "none"
    position: LatLon
    error_km: float = 5.0                    # uncertainty radius
    est_personnel: int | None = None
    est_vehicles: int | None = None
    activity: str | None = None
    confidence: float = Field(0.5, ge=0, le=1)
    first_seen: str
    last_seen: str
    method: str = "visual"                   # visual | drone | radio_intercept | combat | report
    sources: list[str] = []                  # observer entity ids


class WorldState(Strict):
    """Full truth of the world at the end of a step. Cells not listed have no owner / firm control /
    base terrain."""
    date: str
    owner: dict[str, str] = {}              # h3 cell -> faction id
    control: dict[str, Literal["contested", "grey"]] = {}
    terrain: dict[str, str] = {}            # h3 cell -> terrain override
    factions: dict[str, Faction] = {}
    wars: list[list[str]] = []              # pairs of faction ids at war
    notebooks: dict[str, str] = {}          # faction id -> long-term plan kept by its agent
    knowledge: dict[str, dict[str, KnowledgeItem]] = {}   # observer (faction or entity id) -> contacts
    known_markers: dict[str, list[str]] = {}               # faction -> marker ids it knows about
    intel_reports: dict[str, str] = {}                     # faction -> latest intelligence summary
    messages: list[dict] = []                              # diplomatic messages: date, from, to, channel, text
    recent_events: list[dict] = []                         # memory of the world agent: date, theme, title
    entities: dict[str, Entity] = {}
    markers: dict[str, Marker] = {}
    objectives: dict[str, Objective] = {}
    # total war rules (docs/TOTAL_WAR.md); unused on classic start maps
    extended: bool = False
    baseline: dict[str, dict] = {}                         # side -> personnel, cells and date at the start of its war
    pressure: dict[str, dict] = {}                         # side -> level 0..3, score and what it comes from
    arsenal: dict[str, dict[str, int]] = {}                # side -> nuclear and biological warheads left
    influence: dict[str, dict[str, float]] = {}            # neighbour -> warring side -> -1..1
    credibility: dict[str, float] = {}                     # warring side -> how far its word is trusted, 0.1..0.9
    hazards: dict[str, Hazard] = {}                        # areas held by a disaster
    totals: dict[str, dict] = {}                           # state -> people and equipment over the whole game (engine/census.py)
    incidents: list[dict] = []                             # date, by, against, kind, text: reasons to enter the war


# ---------------------------------------------------------------- map operations (design 2.6)

class OpBase(Strict):
    reason: str = ""


class MoveEntity(OpBase):
    op: Literal["move_entity"]
    id: str
    position: LatLon
    path: list[tuple[float, float]] = []
    activity: Activity | None = None
    destination: LatLon | None = None


class CreateEntity(OpBase):
    op: Literal["create_entity"]
    entity: Entity


class UpdateEntity(OpBase):
    op: Literal["update_entity"]
    id: str
    fields: dict


class RemoveEntity(OpBase):
    op: Literal["remove_entity"]
    id: str


class MergeEntity(OpBase):
    op: Literal["merge_entity"]
    id: str
    into: str


class SetOwner(OpBase):
    op: Literal["set_owner"]
    cells: list[str]
    owner: str | None
    control: Literal["firm", "contested", "grey"] | None = None


class SetControl(OpBase):
    op: Literal["set_control"]
    cells: list[str]
    control: Literal["firm", "contested", "grey"]


class SetTerrain(OpBase):
    op: Literal["set_terrain"]
    cells: list[str]
    terrain: str | None                     # None = back to base terrain


class AddMarker(OpBase):
    op: Literal["add_marker"]
    marker: Marker


class UpdateMarker(OpBase):
    op: Literal["update_marker"]
    id: str
    fields: dict


class RemoveMarker(OpBase):
    op: Literal["remove_marker"]
    id: str


class SetObjective(OpBase):
    op: Literal["set_objective"]
    id: str
    fields: dict


class SetText(OpBase):
    """Edit a text that lives in the world state and feeds the agents (design 3.2)."""
    op: Literal["set_text"]
    field: Literal["notebook", "intel_report"]
    faction: str
    text: str


MapOp = Annotated[
    MoveEntity | CreateEntity | UpdateEntity | RemoveEntity | MergeEntity | SetOwner | SetControl | SetTerrain
    | AddMarker | UpdateMarker | RemoveMarker | SetObjective | SetText,
    Field(discriminator="op"),
]


class OpBatch(Strict):
    ops: list[MapOp]
    author: str = "user"
    confirm_discard: bool = False
    note: str = ""
