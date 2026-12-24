// Mirrors backend/warsim/core/schemas.py

export type LatLon = { lat: number; lon: number };

export type Faction = {
  id: string; name: string; short: string; kind: "state" | "nonstate" | "external" | "zone";
  color: string; capital?: string | null; playable: boolean; description: string;
};

export type Strength = { personnel: number; vehicles: number; morale: number; fatigue: number; supply_days: number };

export type Entity = {
  id: string; faction: string; kind: string; name: string; symbol?: string | null; unit_type?: string | null; echelon: string;
  parent?: string | null; position: LatLon; near_anchor?: string | null; heading?: number | null;
  path: [number, number][]; destination?: LatLon | null; activity: string; strength: Strength;
  role?: string | null; significant: boolean; task?: string | null; merge_into?: string | null;
  off_map_region?: string | null; notes: string;
  base?: string | null; ammo?: number | null; cargo?: number | null;   // total war rules
};

export type Marker = {
  id: string; type: string; label: string; description: string; position: LatLon;
  path: [number, number][]; radius_km?: number | null; faction?: string | null; step: number;
  ttl_days?: number | null; significance: number; casualties: Record<string, number>;
  key_moment: boolean; visible_to_public: boolean;
};

export type Objective = {
  id: string; name: string; kind: string; resource?: string | null; position: LatLon;
  importance: number; status: "intact" | "damaged" | "destroyed"; description: string; feeds?: string[];
};

export type KnowledgeItem = {
  id: string; about?: string | null; is_false: boolean; faction?: string | null; kind: string; unit_type?: string | null;
  name: string; echelon: string; position: LatLon; error_km: number; est_personnel?: number | null; est_vehicles?: number | null;
  activity?: string | null; confidence: number; first_seen: string; last_seen: string; method: string; sources: string[];
};

export type Hazard = {
  id: string; type: string; label: string; position: LatLon; severity: number; start: string; days: number; age: number;
  phase: string; intensity: number; max_radius_km: number; radius_km: number; civilians: number;
};

export type WorldState = {
  date: string;
  knowledge?: Record<string, Record<string, KnowledgeItem>>;
  known_markers?: Record<string, string[]>;
  intel_reports?: Record<string, string>;
  notebooks?: Record<string, string>;
  owner: Record<string, string>;
  control: Record<string, "contested" | "grey">;
  terrain: Record<string, string>;
  factions: Record<string, Faction>;
  entities: Record<string, Entity>;
  markers: Record<string, Marker>;
  objectives: Record<string, Objective>;
  extended?: boolean;
  wars?: string[][];
  pressure?: Record<string, { level: number; score: number; losses: number; ground: number }>;
  arsenal?: Record<string, Record<string, number>>;
  credibility?: Record<string, number>;   // how far the word of each warring side is trusted
  influence?: Record<string, Record<string, number>>;
  baseline?: Record<string, { personnel?: number; vehicles?: number }>;
  hazards?: Record<string, Hazard>;      // disaster areas with their schedule
  totals?: Record<string, { personnel: number; vehicles: number; bases: number; warheads: number; civilians: number; civilians_lost: number }>;
};

export type WorldBase = {
  extent: [number, number, number, number];
  h3_res: number;
  terrain_names: string[];
  cells: string[];
  terrain: number[];
  elev_m: number[];
  rough_m: number[];
  flags: number[];
};

export type Place = { id: string; name: string; type: string; lat: number; lon: number; importance: number; pop2025?: number };

/** Movement per step: [step, [[lat, lon], ...]] by unit id, and by observer and contact id. */
export type Track = [number, [number, number][]];
export type Tracks = { units: Record<string, Track[]>; contacts: Record<string, Record<string, Track[]>> };

/** A picture of an event drawn by the image model (backend/warsim/ai/pictures.py); marker null: a statement, propaganda, or victims of an older disaster. */
export type EventPicture = { id: string; marker: string | null; type: string; faction: string | null; lat: number; lon: number; title: string; text: string; caption: string; img: string };

export type StepInfo = { step_no: number; date_from: string; date_to: string; days: number; status: string; edits: number; key_moments: string[]; final?: boolean; flags?: { kind: string; text: string }[] };   // final: the report after a war

export const MARKER_GROUPS: Record<string, string[]> = {
  "strikes": ["missile_strike", "artillery_fire"],
  "nuclear & biological": ["nuclear_strike", "biological_attack"],
  "covert actions": ["sabotage", "recruitment"],
  "air & drones": ["air_sortie", "drone_activity"],
  "naval": ["naval_track"],
  "fires & explosions": ["fire", "explosion", "accident"],
  "destroyed targets": ["destroyed_target"],
  "battles": ["battle"],
  "military casualties": ["military_casualties"],
  "civilian casualties": ["civilian_casualties"],
  "refugees": ["refugees"],
  "epidemics, floods & contamination": ["epidemic", "contamination", "flood"],
  "weather": ["weather"],
  "political & other": ["political", "other"],
};

export type Op = Record<string, unknown> & { op: string };

export const TERRAIN_COLORS: Record<string, string> = {
  sea: "#a9c9dc", lake: "#9cc3d9", plains: "#ebe6cf", farmland: "#e6dba8", forest: "#a9c79b",
  marsh: "#b9cdb4", hills: "#d9c7a2", mountains: "#b8a183", urban: "#cdbcbc",
};

export const MARKER_TYPES = [
  "missile_strike", "artillery_fire", "air_sortie", "drone_activity", "naval_track", "fire", "destroyed_target",
  "military_casualties", "civilian_casualties", "battle", "explosion", "accident", "epidemic", "contamination",
  "refugees", "weather", "political", "other", "nuclear_strike", "biological_attack", "sabotage", "recruitment", "flood",
] as const;

export const TRAJECTORY_TYPES = new Set(["nuclear_strike", "biological_attack", "missile_strike", "artillery_fire", "air_sortie", "drone_activity", "naval_track", "refugees"]);

export const ACTIVITIES = ["holding", "moving", "advancing", "attacking", "defending", "retreating", "resupplying",
  "hiding", "patrolling", "negotiating", "destroyed"];

export const ENTITY_KINDS = ["unit", "detachment", "person", "convoy", "ship", "air_group", "drone_group", "civilian_group", "base"];
export const ECHELONS = ["none", "battalion", "regiment", "brigade", "division", "corps", "army", "army_group", "fleet", "command"];
