import { useEffect, useRef } from "react";
import maplibregl, { type GeoJSONSource, type MapMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { cellToBoundary, cellsToMultiPolygon, gridDisk, latLngToCell } from "h3-js";
import { entityIcon, glyph, markerIcon, objectiveIcon, type IconStyle } from "./icons";
import { countState, findSpots, labelElement, type Spot } from "./stateLabels";
import { smoothWay } from "./curves";
import { arrowHead, routeOf, strokeRoute, type Route } from "./routes";
import { drawImpact, drawShot, drawSmoke, impactOf, isMissile, shotOf, type Impact, type Shot } from "./effects";
import { cancel, nextFrame } from "./clock";
import { fadeSfx, playSfx } from "./sfx";
import { callout, eventMs, INCIDENTS, seesAs, type Story } from "./story";
import { gather, tollElement } from "./toll";
import { contactSvg, unitTypeOf } from "./unitIcons";
import { type Track, type Tracks, TERRAIN_COLORS, TRAJECTORY_TYPES, type Entity, type KnowledgeItem, type Marker, type Op, type Place, type WorldBase, type WorldState } from "./types";

const IMPACT = 0.6;      // share of a scene at which a weapon hits and a battle breaks out
const ZONES: Record<string, { color: string; glyph: string }> = {   // disaster areas
  nuclear: { color: "#e0a800", glyph: "nuclear_strike" }, radiation: { color: "#e0a800", glyph: "contamination" },
  biological: { color: "#7ab800", glyph: "biological_attack" }, epidemic: { color: "#1f9d68", glyph: "epidemic" },
  poisoning: { color: "#a020c0", glyph: "contamination" }, flood: { color: "#1470d8", glyph: "flood" }, fire: { color: "#f04a00", glyph: "fire" },
};
const ZONE_OF_MARKER: Record<string, string> = { nuclear_strike: "nuclear", biological_attack: "biological", epidemic: "epidemic", contamination: "poisoning", flood: "flood" };
const ZONE_NAME: Record<string, string> = { nuclear: "Nuclear fallout", radiation: "Radioactive contamination", biological: "Weapon-borne epidemic", epidemic: "Epidemic", poisoning: "Poisoned water and soil", flood: "Flood", fire: "Large fire" };
/** Sound of a unit on the march, and of an event. */
const MARCH: Record<string, string> = {
  armor: "tanks", mechanized: "halftrack", artillery: "halftrack", infantry: "march", marines: "march", airborne: "helicopter", partisans: "march", supply: "convoy", civilian: "refugees", saboteur: "march", collaborator: "march",
  air: "jet", fighter: "jet", strike_aircraft: "jet", spy_plane: "plane", drone: "drone", uav_recon: "drone", uav_strike: "drone", ship: "ship",
};
const EVENT_SOUND: Record<string, string> = {
  epidemic: "cough", flood: "flood", contamination: "poison", fire: "fire", explosion: "collapse", accident: "accident", refugees: "refugees", civilian_casualties: "panic", weather: "storm",
  political: "propaganda", recruitment: "recruitment", sabotage: "sabotage", battle: "battle", destroyed_target: "collapse", military_casualties: "skirmish", biological_attack: "cough", nuclear_strike: "nuclear", naval_track: "ship", other: "radio",
};
const eventSound = (m: Marker) => /ambush/i.test(m.label) ? "ambush" : m.type === "contamination" && callout(m).head === "Radiation" ? "geiger"
  : m.type === "political" && /riot|protest|unrest|demonstrat|strike/i.test(m.label) ? "crowd" : EVENT_SOUND[m.type] ?? "radio";
const IMPACT_SOUND: Record<Impact, string> = { blast: "explosion", "big blast": "bigblast", nuclear: "nuclear", gas: "gas", shells: "shells", stopped: "intercept", missed: "miss", scan: "scan" };
const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
const ease = (k: number) => (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2);
const unit = (x: number) => Math.max(0, Math.min(1, x));
type Way = { pts: [number, number][]; at: number[] };   // [lon, lat] points and the share of the way (0-1) at each

const wayOf = (track: [number, number][]) => pathWay(track.map(([la, lo]) => [lo, la] as [number, number]));

function pathWay(pts: [number, number][]): Way {
  const at = [0];
  for (let i = 1; i < pts.length; i++) {
    const kx = Math.cos((pts[i][1] * Math.PI) / 180);
    at.push(at[i - 1] + Math.hypot((pts[i][0] - pts[i - 1][0]) * kx, pts[i][1] - pts[i - 1][1]));
  }
  const total = at[at.length - 1] || 1;
  return { pts, at: at.map((x) => x / total) };
}

function along({ pts, at }: Way, k: number): [number, number] {
  if (k >= 1) return pts[pts.length - 1];
  let i = 1;
  while (i < pts.length - 1 && at[i] < k) i++;
  const f = (k - at[i - 1]) / (at[i] - at[i - 1] || 1);
  return [pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * f, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * f];
}

/** Ordinary weapons: their icon has the colour of the side that used them. */
const ATTACKS = new Set(["missile_strike", "artillery_fire", "air_sortie", "drone_activity", "naval_track"]);

export type Layers = {
  terrain: boolean; owners: boolean; borders: boolean; grey: boolean; grid: boolean; rivers: boolean;
  labels: boolean; units: boolean; objectives: boolean; markers: boolean; trajectories: boolean; trails: boolean; "disaster areas": boolean; "state labels": boolean;
};

export type Tool = {
  mode: "select" | "move" | "owner" | "terrain" | "control" | "add_entity" | "add_marker";
  owner: string | null; terrain: string; control: "firm" | "contested" | "grey"; radius: number;
  markerType: string;
  entity: { faction: string; kind: string; name: string; echelon: string; symbol: string; unit_type: string };
};

export type Selection = { type: "entity" | "marker" | "objective" | "cell" | "contact"; id: string; owner?: string } | null;

export type CursorInfo = { lat: number; lon: number; cell: string; terrain: string; owner: string | null; near: string };

type Props = {
  base: WorldBase;
  places: Place[];
  geo: Record<string, GeoJSON.FeatureCollection>;
  state: WorldState;
  viewer: string | null;              // null = truth, a faction id, or a significant entity id
  beliefsOf: string | null;           // truth view: overlay what this side believes
  camera?: { center: [number, number]; zoom: number; seq: number } | null;
  onCamera?: (c: { center: [number, number]; zoom: number }) => void;
  onMap?: (map: maplibregl.Map | null) => void;
  layers: Layers;
  tool: Tool;
  markerOpacity: (m: Marker) => number;
  selection: Selection;
  onSelect: (s: Selection) => void;
  onOps: (ops: Op[], note: string) => void;
  onCursor: (c: CursorInfo | null) => void;
  flyTo: { lat: number; lon: number; zoom?: number; seq: number } | null;
  iconStyle: IconStyle;
  hiddenMarkerTypes: Set<string>;
  step: number;
  story: Story | null;     // the shown day as scenes (story.ts)
  scene: number | null;    // the running scene; null = the whole day is shown
  sceneKey: string;        // another one starts the scene from the beginning
  speed: number;
  sounds: boolean;         // only one of two maps plays them
  onEvent?: (marker: string) => void;    // an event of the running scene has just happened
  pictures?: Map<string, { url: string }>;   // pictures of events by marker, for the tooltip
  onSceneEnd?: (key: string) => void;   // everything in the running scene has been drawn
  autoCamera: boolean;     // the map follows the scenes
  onUserCamera?: () => void;
  tracks: Tracks | null;
  trackOpacity: (step: number) => number;   // 0 = not shown (later than the shown day, or too old)
};

const PAINT_MODES = new Set(["owner", "terrain", "control"]);

function emptyFC(): GeoJSON.FeatureCollection {
  return { type: "FeatureCollection", features: [] };
}

function arc(a: [number, number], b: [number, number], bulge: number): [number, number][] {
  // quadratic bezier in lon/lat, control point offset perpendicular to the chord
  const [la1, lo1] = a, [la2, lo2] = b;
  const mx = (lo1 + lo2) / 2, my = (la1 + la2) / 2;
  const dx = lo2 - lo1, dy = la2 - la1;
  const cx = mx - dy * bulge, cy = my + dx * bulge;
  const pts: [number, number][] = [];
  for (let i = 0; i <= 24; i++) {
    const t = i / 24;
    const x = (1 - t) * (1 - t) * lo1 + 2 * (1 - t) * t * cx + t * t * lo2;
    const y = (1 - t) * (1 - t) * la1 + 2 * (1 - t) * t * cy + t * t * la2;
    pts.push([x, y]);
  }
  return pts;
}

export default function MapView(p: Props) {
  const div = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const ready = useRef(false);
  const htmlMarkers = useRef<maplibregl.Marker[]>([]);
  const popup = useRef<maplibregl.Popup | null>(null);
  const hexGeom = useRef<GeoJSON.Polygon[]>([]);
  const cellIndex = useRef<Map<string, number>>(new Map());
  const painting = useRef<Set<string> | null>(null);
  const pendingStart = useRef<[number, number] | null>(null);
  const sceneStart = useRef<{ key: string; t0: number; heard: Set<number>; counted: Set<number>; ended: boolean } | null>(null);
  const shots = useRef<{ kind: Shot; way: Way; k: number; color: string }[]>([]);          // weapons in the air
  const impacts = useRef<{ kind: Impact; at: [number, number]; k: number; km: number; seed: number; color: string }[]>([]);
  const anim = useRef(0);
  const unitMks = useRef<Map<string, maplibregl.Marker>>(new Map());
  const markerEls = useRef<Map<string, HTMLElement>>(new Map());
  const zoneEls = useRef<Map<string, HTMLElement>>(new Map());
  const waiting = useRef<Set<string>>(new Set());   // markers of the running and the later scenes that have not happened yet
  const labelMks = useRef<maplibregl.Marker[]>([]);
  const tollMks = useRef<maplibregl.Marker[]>([]);   // windows with the losses of the running scene
  const spots = useRef<Map<string, Spot & { cell: string }>>(new Map());
  const home = useRef<{ center: maplibregl.LngLat; zoom: number } | null>(null);   // the user's view, shown again after the scenes
  const trajCanvas = useRef<HTMLCanvasElement | null>(null);
  const fxCanvas = useRef<HTMLCanvasElement | null>(null);   // weapons and explosions, over the icons
  const trajLines = useRef<{ pts: [number, number][]; color: string; route: Route; opacity: number }[]>([]);
  const props = useRef(p);
  props.current = p;

  // ------------------------------------------------------------ init map once
  useEffect(() => {
    if (!div.current) return;
    const [lon0, lat0, lon1, lat1] = p.base.extent;
    hexGeom.current = p.base.cells.map((c) => ({ type: "Polygon", coordinates: [cellToBoundary(c, true)] }));
    p.base.cells.forEach((c, i) => cellIndex.current.set(c, i));
    const placeFC: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: p.places.filter((x) => x.type === "town" || x.type === "city").map((x) => ({
        type: "Feature", geometry: { type: "Point", coordinates: [x.lon, x.lat] },
        properties: { name: x.name, imp: x.importance },
      })),
    };
    const map = new maplibregl.Map({
      container: div.current,
      style: {
        version: 8,
        glyphs: `${window.location.origin}/fonts/{fontstack}/{range}.pbf`,
        sources: {
          land: { type: "geojson", data: p.geo.land },
          lakes: { type: "geojson", data: p.geo.lakes },
          rivers: { type: "geojson", data: p.geo.rivers },
          hexes: { type: "geojson", data: emptyFC(), maxzoom: 6 },
          borders: { type: "geojson", data: emptyFC(), maxzoom: 7 },
          brush: { type: "geojson", data: emptyFC() },
          trails: { type: "geojson", data: emptyFC() },
          zones: { type: "geojson", data: emptyFC() },
          uncert: { type: "geojson", data: emptyFC() },
          pending: { type: "geojson", data: emptyFC() },
          places: { type: "geojson", data: placeFC },
          extent: { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]] } } },
        },
        layers: [
          { id: "bg", type: "background", paint: { "background-color": "#a9c9dc" } },
          { id: "land", type: "fill", source: "land", paint: { "fill-color": "#efeadb" } },
          { id: "hex-terrain", type: "fill", source: "hexes", paint: { "fill-color": ["get", "tcolor"], "fill-opacity": 0.9, "fill-antialias": false } },
          { id: "hex-owner", type: "fill", source: "hexes", filter: ["has", "ocolor"], paint: { "fill-color": ["get", "ocolor"], "fill-opacity": 0.32, "fill-antialias": false } },
          { id: "hex-grey", type: "fill", source: "hexes", filter: ["==", ["get", "control"], "grey"], paint: { "fill-color": "#555", "fill-opacity": 0.28, "fill-antialias": false } },
          { id: "hex-contested", type: "fill", source: "hexes", filter: ["==", ["get", "control"], "contested"], paint: { "fill-color": "#c0392b", "fill-opacity": 0.22, "fill-antialias": false } },
          { id: "hex-fog", type: "fill", source: "hexes", filter: ["==", ["get", "fog"], 1], paint: { "fill-color": "#3d4148", "fill-opacity": 0.3, "fill-antialias": false } },
          { id: "hex-grid", type: "line", source: "hexes", paint: { "line-color": "#000", "line-opacity": 0.08, "line-width": 0.5 } },
          { id: "lakes", type: "fill", source: "lakes", paint: { "fill-color": "#9cc3d9" } },
          { id: "rivers", type: "line", source: "rivers", paint: { "line-color": "#5b8fb9", "line-width": ["interpolate", ["linear"], ["zoom"], 4, 0.6, 8, 1.8] } },
          { id: "borders", type: "line", source: "borders", paint: { "line-color": ["get", "color"], "line-width": ["interpolate", ["linear"], ["zoom"], 4, 1.4, 8, 3] } },
          { id: "zones-fill", type: "fill", source: "zones", paint: { "fill-color": ["get", "color"], "fill-opacity": ["get", "fill"] } },
          { id: "zones-casing", type: "line", source: "zones", paint: { "line-color": "#fff", "line-width": 5, "line-opacity": 0.75 } },
          { id: "zones-line", type: "line", source: "zones", paint: { "line-color": ["get", "color"], "line-width": 3, "line-dasharray": [2, 1] } },
          { id: "extent", type: "line", source: "extent", paint: { "line-color": "#333", "line-dasharray": [4, 3], "line-width": 1 } },
          { id: "uncert-fill", type: "fill", source: "uncert", paint: { "fill-color": ["get", "color"], "fill-opacity": 0.08 } },
          { id: "uncert-line", type: "line", source: "uncert", paint: { "line-color": ["get", "color"], "line-width": 1.2, "line-dasharray": [2, 2], "line-opacity": 0.7 } },
          { id: "trails-casing", type: "line", source: "trails", layout: { "line-join": "round" }, paint: { "line-color": "#fff", "line-width": ["interpolate", ["linear"], ["zoom"], 4, 3.6, 8, 7], "line-opacity": ["*", 0.75, ["get", "opacity"]] } },
          { id: "trails", type: "line", source: "trails", layout: { "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": ["interpolate", ["linear"], ["zoom"], 4, 2, 8, 4], "line-opacity": ["get", "opacity"] } },
          { id: "pending", type: "line", source: "pending", paint: { "line-color": "#b3261e", "line-width": 2, "line-dasharray": [1, 1] } },
          { id: "brush", type: "fill", source: "brush", paint: { "fill-color": "#ff0", "fill-opacity": 0.45 } },
          ...[[0.8, 4, 13], [0.6, 6, 12], [0.4, 7.5, 11], [0.0, 9, 10]].map(([imp, minzoom, size], i) => ({
            id: `places-${i}`, type: "symbol" as const, source: "places", minzoom,
            filter: ["all", [">=", ["get", "imp"], imp], ["<", ["get", "imp"], i === 0 ? 99 : [0.8, 0.6, 0.4][i - 1]]] as any,
            layout: { "text-field": ["get", "name"] as any, "text-font": ["Open Sans Semibold"], "text-size": size, "text-offset": [0, 0.8] as [number, number], "text-anchor": "top" as const, "text-optional": true },
            paint: { "text-color": "#222", "text-halo-color": "#fff", "text-halo-width": 1.2 },
          })),
          ...[[0.8, 4], [0.6, 6], [0.4, 7.5], [0.0, 9]].map(([imp, minzoom], i) => ({
            id: `place-dots-${i}`, type: "circle" as const, source: "places", minzoom,
            filter: ["all", [">=", ["get", "imp"], imp], ["<", ["get", "imp"], i === 0 ? 99 : [0.8, 0.6, 0.4][i - 1]]] as any,
            paint: { "circle-radius": 2.2, "circle-color": "#222" },
          })),
        ],
      },
      bounds: [[lon0, lat0], [lon1, lat1]],
      attributionControl: { compact: true, customAttribution: "Natural Earth · GeoNames (CC BY 4.0) · NOAA ETOPO1" },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
    map.doubleClickZoom.disable();
    map.on("error", (e) => console.error("map error", e.error ?? e));
    mapRef.current = map;
    (window as any).__warsimMap = map; // debugging aid
    props.current.onMap?.(map);

    map.on("load", () => {
      ready.current = true;
      refreshAll();
    });
    // the weapon lines have a canvas of their own: their dashes move without redrawing the map
    const lines = document.createElement("canvas");
    lines.className = "traj-canvas";
    map.getCanvas().after(lines);
    trajCanvas.current = lines;
    const fx = document.createElement("canvas");
    fx.className = "traj-canvas fx";
    lines.after(fx);
    fxCanvas.current = fx;
    const dashes = window.setInterval(() => { if (trajLines.current.length && !document.hidden) drawTraj(); }, 50);
    map.on("move", drawTraj);
    map.on("resize", drawTraj);
    map.on("mousemove", onMove);
    map.on("mousedown", onDown);
    map.on("mouseup", onUp);
    map.on("click", onClick);
    map.on("mouseout", () => props.current.onCursor(null));
    map.on("move", (e) => {
      if (!(e as any).originalEvent) return;
      home.current = null;
      props.current.onUserCamera?.();
      if (props.current.onCamera) {
        const c = map.getCenter();
        props.current.onCamera({ center: [c.lng, c.lat], zoom: map.getZoom() });
      }
    });
    let lastSize = 0;
    map.on("zoomend", () => { const s = iconSize(); if (s !== lastSize) { lastSize = s; refreshHtml(); } refreshLabels(); });
    const ro = new ResizeObserver(() => map.resize());
    ro.observe(div.current);
    return () => { window.clearInterval(dashes); cancel(anim.current); ro.disconnect(); props.current.onMap?.(null); map.remove(); mapRef.current = null; ready.current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ------------------------------------------------------------ helpers
  function ownerColor(cell: string): string | undefined {
    const { state } = props.current;
    const o = state.owner[cell];
    return o ? state.factions[o]?.color : undefined;
  }

  function terrainOf(i: number, cell: string): string {
    const { state, base } = props.current;
    return state.terrain[cell] ?? base.terrain_names[base.terrain[i]];
  }

  function refreshHexes() {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    const { base, state } = props.current;
    const seen = seenCells();
    const feats: GeoJSON.Feature[] = base.cells.map((c, i) => {
      const t = terrainOf(i, c);
      const props: Record<string, unknown> = { cell: c, tcolor: TERRAIN_COLORS[t] ?? "#ccc" };
      const oc = ownerColor(c);
      if (oc && t !== "sea" && t !== "lake") props.ocolor = oc;
      const ctl = state.control[c];
      if (ctl) props.control = ctl;
      if (seen && !seen.has(c)) props.fog = 1;
      return { type: "Feature", geometry: hexGeom.current[i], properties: props };
    });
    (map.getSource("hexes") as GeoJSONSource).setData({ type: "FeatureCollection", features: feats });

    const byOwner = new Map<string, string[]>();
    for (const [c, o] of Object.entries(state.owner)) {
      if (!byOwner.has(o)) byOwner.set(o, []);
      byOwner.get(o)!.push(c);
    }
    const borderFeats: GeoJSON.Feature[] = [];
    for (const [o, cells] of byOwner) {
      const mp = cellsToMultiPolygon(cells, true);
      borderFeats.push({ type: "Feature", properties: { owner: o, color: state.factions[o]?.color ?? "#333" },
        geometry: { type: "MultiPolygon", coordinates: mp } });
    }
    (map.getSource("borders") as GeoJSONSource).setData({ type: "FeatureCollection", features: borderFeats });
  }

  function applyLayerVisibility() {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    const L = props.current.layers;
    const vis = (id: string, on: boolean) => map.getLayer(id) && map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    vis("hex-terrain", L.terrain);
    vis("hex-owner", L.owners);
    vis("borders", L.borders);
    vis("hex-grey", L.grey);
    vis("hex-contested", L.grey);
    vis("hex-grid", L.grid);
    vis("rivers", L.rivers);
    vis("lakes", L.rivers);
    refreshTraj();
    for (const id of ["zones-fill", "zones-casing", "zones-line"]) vis(id, L["disaster areas"]);
    vis("trails-casing", L.trails && L.units);
    vis("trails", L.trails && L.units);
    for (let i = 0; i < 4; i++) { vis(`places-${i}`, L.labels); vis(`place-dots-${i}`, L.labels); }
  }

  /** Faction of the viewer: the faction itself, or the faction of a viewed entity; null in the truth view. */
  function viewFaction(): string | null {
    const { viewer, state } = props.current;
    if (!viewer) return null;
    if (state.factions[viewer]) return viewer;
    return state.entities[viewer]?.faction ?? null;
  }

  function viewEntity(): Entity | null {
    const { viewer, state } = props.current;
    return viewer && state.entities[viewer] ? state.entities[viewer] : null;
  }

  /** Contacts to draw: the viewer's knowledge, or in the truth view the beliefs of the chosen side. */
  function shownKnowledge(): Record<string, KnowledgeItem> {
    const { viewer, beliefsOf, state } = props.current;
    const kn = state.knowledge ?? {};
    if (!viewer) return beliefsOf ? kn[beliefsOf] ?? {} : {};
    if (state.factions[viewer]) return kn[viewer] ?? {};
    const e = state.entities[viewer];
    if (!e) return {};
    // headquarters and persons share the faction picture; other significant units only know what they saw
    if (kn[viewer]) return kn[viewer];
    return ["command", "corps", "army", "army_group"].includes(e.echelon) || e.kind === "person" ? kn[e.faction] ?? {} : {};
  }

  function seenCells(): Set<string> | null {
    const { state, base } = props.current;
    const f = viewFaction();
    if (!f) return null;
    const ent = viewEntity();
    const observers = ent && !["command", "corps", "army", "army_group"].includes(ent.echelon) && ent.kind !== "person"
      ? [ent] : Object.values(state.entities).filter((e) => e.faction === f && e.activity !== "destroyed" && e.kind !== "person");
    const seen = new Set<string>();
    for (const o of observers) {
      for (const c of gridDisk(latLngToCell(o.position.lat, o.position.lon, base.h3_res), 3)) seen.add(c);
    }
    return seen;
  }

  function visibleEntity(e: Entity): boolean {
    const f = viewFaction();
    if (!f) return true;
    const ent = viewEntity();
    if (ent && !["command", "corps", "army", "army_group"].includes(ent.echelon) && ent.kind !== "person") return e.id === ent.id;
    return e.faction === f;
  }

  function visibleMarker(m: Marker): boolean {
    const { markerOpacity, state } = props.current;
    if (markerOpacity(m) <= 0 || props.current.hiddenMarkerTypes.has(m.type)) return false;
    const f = viewFaction();
    if (!f) return true;
    const ent = viewEntity();
    if (ent && !["command", "corps", "army", "army_group"].includes(ent.echelon) && ent.kind !== "person") {
      return m.faction === f && Math.abs(m.position.lat - ent.position.lat) < 0.3 && Math.abs(m.position.lon - ent.position.lon) < 0.45;
    }
    return m.faction === f || m.visible_to_public || (state.known_markers?.[f] ?? []).includes(m.id);
  }

  function showTooltip(lngLat: [number, number], html: string) {
    const map = mapRef.current!;
    popup.current?.remove();
    popup.current = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 14, className: "tip" })
      .setLngLat(lngLat).setHTML(html).addTo(map);
  }

  function hideTooltip() {
    popup.current?.remove();
    popup.current = null;
  }

  function refreshHtml() {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    for (const m of htmlMarkers.current) m.remove();
    htmlMarkers.current = [];
    hideTooltip();
    const { state, viewer, layers, tool, selection } = props.current;
    unitMks.current = new Map();
    markerEls.current = new Map();
    zoneEls.current = new Map();
    const zoom = Math.max(0.75, Math.min(1.25, iconSize() / 22));

    if (layers.objectives) {
      for (const o of Object.values(state.objectives)) {
        const el = objectiveIcon(o);
        el.addEventListener("mouseenter", () => showTooltip([o.position.lon, o.position.lat],
          `<b>${esc(o.name)}</b><br>${esc(o.kind)}${o.resource ? ": " + esc(o.resource) : ""} · ${esc(o.status)}`
          + (o.feeds?.length ? `<br>supplies ${o.feeds.map((f) => esc(state.factions[f]?.name ?? f)).join(", ")}` : "")));
        el.addEventListener("mouseleave", hideTooltip);
        el.addEventListener("click", (ev) => { ev.stopPropagation(); props.current.onSelect({ type: "objective", id: o.id }); });
        htmlMarkers.current.push(new maplibregl.Marker({ element: el }).setLngLat([o.position.lon, o.position.lat]).addTo(map));
      }
    }

    if (layers.markers) {
      for (const m of Object.values(state.markers)) {
        if (!visibleMarker(m)) continue;
        if (layers["disaster areas"] && state.hazards?.[`hz-${m.id}`] && !m.path?.length && m.step !== props.current.step) continue;   // its area has a label of its own
        const el = markerIcon(m, props.current.markerOpacity(m), zoom, ATTACKS.has(m.type) && m.path?.length > 1 && m.faction ? sideColor(m) : undefined);
        markerEls.current.set(m.id, el);
        if (selection?.type === "marker" && selection.id === m.id) el.classList.add("selected");
        const cas = Object.entries(m.casualties ?? {}).map(([k, v]) => `${esc(k.toUpperCase())} ${v}`).join(", ");
        el.addEventListener("mouseenter", () => showTooltip([m.position.lon, m.position.lat],
          (props.current.pictures?.has(m.id) ? `<img class="tip-pic" src="${esc(props.current.pictures.get(m.id)!.url)}" width="300" height="228" alt="">` : "")
          + `<b>${esc(m.label)}</b><br><i>${esc(m.type.replace(/_/g, " "))}</i>${m.faction ? " · " + esc(m.faction) : ""}`
          + `${cas ? "<br>" + cas : ""}${m.description ? "<br>" + esc(m.description) : ""}`));
        el.addEventListener("mouseleave", hideTooltip);
        el.addEventListener("click", (ev) => { ev.stopPropagation(); props.current.onSelect({ type: "marker", id: m.id }); });
        const mk = new maplibregl.Marker({ element: el, draggable: tool.mode === "move" })
          .setLngLat([m.position.lon, m.position.lat]).addTo(map);
        mk.on("dragend", () => {
          const ll = mk.getLngLat();
          props.current.onOps([{ op: "update_marker", id: m.id, fields: { position: { lat: round(ll.lat), lon: round(ll.lng) } } }], `move marker ${m.id}`);
        });
        htmlMarkers.current.push(mk);
      }
    }

    if (layers.units) {
      for (const e of Object.values(state.entities)) {
        if (!visibleEntity(e) || e.off_map_region || e.base) continue;   // units inside a base or headquarters: see its tooltip
        const el = entityIcon(e, viewer, state.factions, iconSize(), props.current.iconStyle);
        if (selection?.type === "entity" && selection.id === e.id) el.classList.add("selected");
        el.addEventListener("mouseenter", () => showTooltip(mk.getLngLat().toArray(),
          `<b>${esc(e.name)}</b><br>${esc(state.factions[e.faction]?.name ?? e.faction)} · ${esc(e.echelon)} · ${esc(e.activity)}`
          + `<br>${esc(e.near_anchor ?? "")}` + (e.kind !== "person" ? `<br>${e.strength.personnel} pers · ${e.strength.vehicles} veh · morale ${Math.round(e.strength.morale * 100)}%` : `<br>${esc(e.role ?? "")}`)
          + (e.ammo != null ? `<br>${e.ammo} ready` : "")
          + (e.cargo != null ? `<br>supplies ${Math.round(e.cargo)}` : e.kind === "unit" && state.extended ? `<br>supplies for ${Math.round(e.strength.supply_days)} days` : "")
          + Object.values(state.entities).filter((x) => x.base === e.id && x.activity !== "destroyed").map((x) =>
            `<br>⌂ ${esc(x.name)} (${x.strength.personnel}${x.ammo != null ? `, ${x.ammo} ready` : ""})`).join("")));
        el.addEventListener("mouseleave", hideTooltip);
        el.addEventListener("click", (ev) => { ev.stopPropagation(); props.current.onSelect({ type: "entity", id: e.id }); });
        const ax = Number(el.dataset.anchorX ?? 13), ay = Number(el.dataset.anchorY ?? 13);
        const mk = new maplibregl.Marker({ element: el, draggable: tool.mode === "move", anchor: "top-left", offset: [-ax, -ay] })
          .setLngLat([e.position.lon, e.position.lat]).addTo(map);
        unitMks.current.set(e.id, mk);
        mk.on("dragend", () => {
          const ll = mk.getLngLat();
          props.current.onOps([{ op: "move_entity", id: e.id, position: { lat: round(ll.lat), lon: round(ll.lng) } }], `move ${e.id}`);
        });
        htmlMarkers.current.push(mk);
      }
    }

    // contacts: what the viewer (or the overlaid side) believes, with an uncertainty circle
    const uncert: GeoJSON.Feature[] = [];
    if (layers.units) {
      const god = !viewer;
      const today = state.date;
      for (const k of Object.values(shownKnowledge())) {
        if (k.confidence < 0.05) continue;
        const el = document.createElement("div");
        el.className = "ent-icon contact";
        const label = k.last_seen === today ? k.id : `${k.id} · ${k.last_seen.slice(5)}`;
        const w = Math.round(iconSize() * 1.6);
        el.innerHTML = contactSvg(k, state.factions, w, { label, godView: god });
        if (selection?.type === "contact" && selection.id === k.id) el.classList.add("selected");
        const h = Number((el.firstElementChild as SVGSVGElement).getAttribute("height"));
        const truth = god && k.about ? state.entities[k.about] : null;
        el.addEventListener("mouseenter", () => showTooltip([k.position.lon, k.position.lat],
          `<b>${esc(k.name)}</b> <span class="muted">(${esc(k.id)})</span><br>${esc(state.factions[k.faction ?? ""]?.name ?? "unknown side")}`
          + ` · ${esc(k.unit_type ?? "type unknown")}<br>confidence ${Math.round(k.confidence * 100)}% · ±${k.error_km} km · ${esc(k.method)}`
          + `<br>last seen ${esc(k.last_seen)}${k.est_personnel ? ` · ~${k.est_personnel} personnel` : ""}`
          + (god ? (k.is_false ? `<br><b style="color:#b3261e">false contact</b>` : truth ? `<br>truth: ${esc(truth.name)}` : "") : "")));
        el.addEventListener("mouseleave", hideTooltip);
        el.addEventListener("click", (ev) => { ev.stopPropagation(); props.current.onSelect({ type: "contact", id: k.id, owner: props.current.viewer ?? props.current.beliefsOf ?? undefined }); });
        htmlMarkers.current.push(new maplibregl.Marker({ element: el, anchor: "top-left", offset: [-w / 2, -h / 2] })
          .setLngLat([k.position.lon, k.position.lat]).addTo(map));
        uncert.push(circle(k.position.lat, k.position.lon, k.error_km, (k.faction && state.factions[k.faction]?.color) || "#888"));
      }
    }
    (map.getSource("uncert") as GeoJSONSource).setData({ type: "FeatureCollection", features: uncert });

    for (const z of layers["disaster areas"] ? shownZones() : []) {
      const el = document.createElement("div");
      el.className = "zone-label";
      el.style.setProperty("--c", z.color);
      const big = iconSize() >= 18;
      el.innerHTML = glyph(z.glyph, big ? 24 : 19) + (big && z.phase ? `<span>${esc(z.phase)} · ${Math.max(1, Math.round(z.left))} d</span>` : "");
      zoneEls.current.set(z.marker, el);
      const top: [number, number] = [z.lon, z.lat + z.km / 110.57];
      el.addEventListener("mouseenter", () => showTooltip(top, z.tip));
      el.addEventListener("mouseleave", hideTooltip);
      htmlMarkers.current.push(new maplibregl.Marker({ element: el }).setLngLat(top).addTo(map));
    }
    playScene();
  }

  /** Areas of lasting disasters; in campaigns of older versions the areas of the shown markers. */
  function shownZones() {
    const { state, markerOpacity } = props.current;
    if (state.hazards && Object.keys(state.hazards).length) return Object.values(state.hazards).map((h) => {
      const left = h.days - h.age, z = ZONES[h.type] ?? ZONES.epidemic;
      return { ...z, marker: h.id.replace(/^hz-/, ""), lat: h.position.lat, lon: h.position.lon, km: h.radius_km, strength: h.intensity, phase: h.phase, left,
        tip: `<b>${esc(h.label)}</b><br><i>${esc(ZONE_NAME[h.type] ?? h.type)}</i><br>${esc(h.phase)} · day ${Math.round(h.age)} of about ${Math.round(h.days)}`
          + `<br>recovery in about ${Math.max(1, Math.round(left))} days · radius ${Math.round(h.radius_km)} km${h.civilians ? `<br>civilian casualties so far: ${h.civilians}` : ""}` };
    });
    return Object.values(state.markers).filter((m) => ZONE_OF_MARKER[m.type] && visibleMarker(m)).map((m) => {
      const type = ZONE_OF_MARKER[m.type], km = m.radius_km || 15;
      return { ...ZONES[type], marker: m.id, lat: m.position.lat, lon: m.position.lon, km, strength: markerOpacity(m) * 0.7, phase: "", left: 0,
        tip: `<b>${esc(m.label)}</b><br><i>${ZONE_NAME[type]}</i> · radius ${Math.round(km)} km` };
    });
  }

  function refreshZones() {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    (map.getSource("zones") as GeoJSONSource).setData({ type: "FeatureCollection", features: shownZones().filter((z) => !waiting.current.has(z.marker)).map((z) => {
      const f = circle(z.lat, z.lon, z.km, z.color);
      f.properties!.fill = 0.16 + 0.26 * z.strength;
      return f;
    }) });
  }

  /** Short name and forces of every state in its free space; only the name where the space is narrow (the rest on hover). */
  function refreshLabels(anew = false) {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    for (const m of labelMks.current) m.remove();
    labelMks.current = [];
    const { state, layers } = props.current;
    if (!layers["state labels"]) return;
    if (anew || !spots.current.size) spots.current = findSpots(state, spots.current);
    const own = viewFaction();
    for (const [f, s] of spots.current) {
      const fac = state.factions[f];
      if (!fac) continue;
      const px = (s.freeKm * 512 * 2 ** map.getZoom()) / (40075 * Math.cos((s.lat * Math.PI) / 180));
      const el = labelElement(fac.short || f, fac.name, fac.color, own && own !== f ? [] : countState(state, f), px < 42);
      labelMks.current.push(new maplibregl.Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(map));
    }
  }

  /** Colour of the side that acts; grey when nobody knows who it was. */
  const sideColor = (m: Marker) => props.current.state.factions[m.faction ?? ""]?.color ?? "#6b7280";

  /** Lines of the weapons. In the running scene they grow (k = 0-1), those of later scenes are not shown yet. */
  function refreshTraj(shown?: Map<string, number>) {
    const { state, story, scene, layers } = props.current;
    const out: typeof trajLines.current = [];
    if (layers.trajectories && layers.markers) for (const m of Object.values(state.markers)) {
      const sc = scene === null ? -1 : story?.markerScene.get(m.id) ?? -1;
      if (!visibleMarker(m) || !m.path || m.path.length < 2 || sc > (scene ?? 0)) continue;
      let coords = lineOf(m);
      const k = sc >= 0 && sc === scene ? shown?.get(m.id) ?? 1 : 1, flying = k < 1 && !!shotOf(m);
      if (k <= 0) continue;
      if (k < 1) {
        const way = pathWay(coords);
        coords = [...coords.filter((_, i) => way.at[i] < k), along(way, k)];
        if (coords.length < 2) continue;
      }
      out.push({ pts: coords, color: sideColor(m), opacity: props.current.markerOpacity(m) * (flying ? 0.35 : 1), route: routeOf(m) });
    }
    trajLines.current = out;
    drawTraj();
  }

  /** The weapons in the air and the effects where they hit; drawn over the lines. */
  function drawEffects(w: number, h: number, r: number) {
    const map = mapRef.current!, cv = fxCanvas.current, t = performance.now() / 1000, any = shots.current.length + impacts.current.length > 0;
    if (!cv || (!any && cv.style.display === "none")) return;
    cv.style.display = any ? "" : "none";
    if (cv.width !== Math.round(w * r) || cv.height !== Math.round(h * r)) {
      cv.width = Math.round(w * r); cv.height = Math.round(h * r);
      cv.style.width = `${w}px`; cv.style.height = `${h}px`;
    }
    const g = cv.getContext("2d")!;
    g.setTransform(r, 0, 0, r, 0, 0);
    g.clearRect(0, 0, w, h);
    const px = (at: [number, number], km: number) => (km * 512 * 2 ** map.getZoom()) / (40075 * Math.cos((at[1] * Math.PI) / 180));
    for (const s of shots.current) {
      const at = (q: number) => map.project(along(s.way, unit(q)));
      if (isMissile(s.kind)) drawSmoke(g, at, s.k, s.kind === "biological");
      const p = at(s.k), a = at(s.k - 0.015), b = at(s.k + 0.015);
      drawShot(g, s.kind, p.x, p.y, Math.atan2(b.y - a.y, b.x - a.x), s.k, t, s.color);
    }
    for (const i of impacts.current) { const p = map.project(i.at); drawImpact(g, i.kind, p.x, p.y, i.k, px(i.at, i.km), i.seed, calm, i.color); }
  }

  /** Lines with patterns and arrow heads that run from the weapon to the target. */
  function drawTraj() {
    const map = mapRef.current, cv = trajCanvas.current;
    if (!map || !cv) return;
    const w = map.getCanvas().clientWidth, h = map.getCanvas().clientHeight, r = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(w * r) || cv.height !== Math.round(h * r)) {
      cv.width = Math.round(w * r); cv.height = Math.round(h * r);
      cv.style.width = `${w}px`; cv.style.height = `${h}px`;
    }
    const g = cv.getContext("2d")!;
    g.setTransform(r, 0, 0, r, 0, 0);
    g.clearRect(0, 0, w, h);
    const run = performance.now() * 0.04;   // pixels moved so far
    for (const l of trajLines.current) {
      const p = l.pts.map((q) => map.project(q));
      if (p.every((q) => q.x < 0) || p.every((q) => q.x > w) || p.every((q) => q.y < 0) || p.every((q) => q.y > h)) continue;
      const path = new Path2D();
      p.forEach((q, i) => (i ? path.lineTo(q.x, q.y) : path.moveTo(q.x, q.y)));
      strokeRoute(g, path, l.route, l.color, l.opacity, run);
      g.globalAlpha = l.opacity;
      const step = 80;
      let next = run % step, gone = 0;
      for (let i = 1; i < p.length; i++) {
        const dx = p[i].x - p[i - 1].x, dy = p[i].y - p[i - 1].y, d = Math.hypot(dx, dy);
        for (; next <= gone + d && d > 0; next += step) {
          const f = (next - gone) / d;
          g.save();
          g.translate(p[i - 1].x + dx * f, p[i - 1].y + dy * f);
          g.rotate(Math.atan2(dy, dx));
          arrowHead(g, l.route, l.color);
          g.restore();
        }
        gone += d;
      }
    }
    g.globalAlpha = 1;
    drawEffects(w, h, r);
  }

  /** An exchange of fire, a battle with tanks, or any other. */
  function fightSound(sc: Story["scenes"][number]): string {
    const { state } = props.current, marks = sc.markers.map((id) => state.markers[id]).filter((m) => m?.type === "battle");
    if (marks.length && marks.every((m) => m.label === "Skirmish")) return "skirmish";
    const tanks = sc.units.some((id) => state.entities[id] && ["armor", "mechanized"].includes(unitTypeOf(state.entities[id], state.factions)));
    return tanks && Math.random() < 0.7 ? "armour" : "battle";
  }

  /** Puts units and markers where they are in the running scene and lets the scene run. */
  function playScene() {
    cancel(anim.current);
    if (!ready.current) return;
    const { story, scene, sceneKey, speed, tool } = props.current;
    const key = `${sceneKey}:${scene}`, sc = scene === null || tool.mode === "move" ? null : story?.scenes[scene] ?? null;
    const now = scene === null || !sc ? Infinity : scene;
    if (sceneStart.current?.key !== key) {
      if (sceneStart.current && props.current.sounds) fadeSfx(sc ? 1.2 : 2);
      sceneStart.current = { key, t0: performance.now() + (sc ? sc.camMs / speed : 0), heard: new Set(), counted: new Set(), ended: false };
    }
    const run = sceneStart.current;
    shots.current = []; impacts.current = [];
    tollMks.current.forEach((m) => m.remove()); tollMks.current = [];
    const cues: { at: number; name: string; volume: number }[] = [];   // sounds
    const cue = (at: number, name: string, volume = 1) => { if (!cues.some((c) => c.name === name && Math.abs(c.at - at) < 0.12)) cues.push({ at, name, volume }); };
    const walking: { mk: maplibregl.Marker; way: Way; from: number; to: number }[] = [];
    for (const [id, pts] of story?.ways ?? []) {
      const mk = unitMks.current.get(id), n = story!.unitScene.get(id) ?? -1;
      if (!mk) continue;
      const p = n > now ? pts[0] : pts[pts.length - 1];
      mk.setLngLat([p[1], p[0]]);
      if (n === now && sc) {
        // units of a battle go together, otherwise one after another
        const i = sc.units.indexOf(id), w = sc.kind === "battle" ? IMPACT : 1 / (1 + (sc.units.length - 1) * 0.75);
        const from = sc.kind === "battle" ? 0 : i * 0.75 * w;
        walking.push({ mk, way: wayOf(pts), from, to: from + w });
        const e = props.current.state.entities[id];
        if (e) cue(from, MARCH[unitTypeOf(e, props.current.state.factions)] ?? "trucks", sc.kind === "battle" ? 0.45 : 0.8);
      }
    }
    // when each marker of the scene appears: weapons land one after another, events come one by one
    const { state } = props.current, due = new Map<string, number>(), flights: { m: Marker; kind: Shot; hit: Impact; way: Way; from: number; to: number }[] = [];
    const news = !sc ? [] : sc.markers.filter((id) => !shotOf(state.markers[id]) && state.markers[id]);
    const armed = !sc ? [] : sc.markers.filter((id) => state.markers[id] && shotOf(state.markers[id]) && visibleMarker(state.markers[id]) && props.current.layers.markers);
    const span = IMPACT / (1 + (armed.length - 1) * 0.35);
    armed.forEach((id, i) => {
      const m = state.markers[id], kind = shotOf(m)!, hit = impactOf(m, kind), from = i * 0.35 * span, to = from + span;
      due.set(id, to + (hit === "nuclear" ? 0.2 : hit === "gas" ? 0.12 : 0.05));   // the icon comes out of the explosion
      flights.push({ m, kind, hit, way: pathWay(lineOf(m)), from, to });
      cue(from, kind === "long" || kind === "nuclear" ? "heavylaunch" : isMissile(kind) ? "launch" : kind === "shells" ? "cannon" : kind === "drone" ? "drone" : hit === "scan" ? "plane" : "jet", 0.9);
      if (isMissile(kind)) cue(from + span * 0.55, "whoosh", 0.7);
      cue(to, IMPACT_SOUND[hit], hit === "stopped" || hit === "missed" ? 0.5 : hit === "scan" ? 0.6 : 1);
      if (hit === "nuclear") cue(Math.max(0, to - 0.3), "siren", 0.5);
      if (hit === "big blast") cue(Math.max(0, to - 0.25), "alarm", 0.35);
    });
    const times = eventMs(news, new Set(props.current.pictures?.keys())), all = times.reduce((a, b) => a + b, 0);
    news.forEach((id, i) => {
      const m = state.markers[id], at = sc!.kind === "event" ? times.slice(0, i).reduce((a, b) => a + b, 0) / all : IMPACT;
      due.set(id, at);
      if (sc!.kind === "event" && visibleMarker(m)) cue(at, eventSound(m), 0.8);
    });
    if (sc?.kind === "battle") cue(news.length || armed.length ? IMPACT * 0.75 : 0.3, fightSound(sc));
    const hits: [string, HTMLElement][] = [];
    waiting.current = new Set([...(story?.markerScene ?? [])].filter(([, n]) => n >= now).map(([id]) => id));
    for (const els of [markerEls.current, zoneEls.current]) for (const [id, el] of els) {
      el.style.display = waiting.current.has(id) ? "none" : "";
      el.querySelector(".mk-callout")?.remove();
      el.classList.remove("told");
      if (story?.markerScene.get(id) === now) hits.push([id, el]);
    }
    refreshZones();
    if (!sc) { refreshTraj(); return; }
    const t0 = run.t0, dur = sc.playMs / speed, open = new Set(sc.markers);
    const tolls = gather(sc.tolls, (id) => due.get(id) ?? (sc.kind === "event" ? 0 : IMPACT), state, seesAs(props.current.viewer, state)), told = new Set<number>();
    let settled = false;
    const tick = () => {
      const k = unit((performance.now() - t0) / dur);
      for (const m of walking) m.mk.setLngLat(along(m.way, ease(unit((k - m.from) / (m.to - m.from)))));
      const begun = performance.now() >= t0;
      if (begun && props.current.sounds) cues.forEach((c, i) => {
        if (k < c.at || run.heard.has(i)) return;
        run.heard.add(i);
        if (k < c.at + 0.25 || k * dur < c.at * dur + 400) playSfx(c.name, c.volume);   // not what was missed when the computer was busy or asleep
      });
      if (flights.length) {
        const part = new Map(flights.map((f): [string, number] => [f.m.id, begun ? unit((k - f.from) / (f.to - f.from)) : 0]));
        shots.current = flights.filter((f) => { const q = part.get(f.m.id)!; return begun && q > 0 && q < (f.hit === "stopped" ? 0.86 : 1); }).map((f) => ({ kind: f.kind, color: sideColor(f.m), way: f.way, k: isMissile(f.kind) ? fly(part.get(f.m.id)!) : part.get(f.m.id)! }));
        impacts.current = flights.filter((f) => k > (f.hit === "stopped" ? f.from + 0.86 * (f.to - f.from) : f.to)).map((f, i) => {
          const from = f.hit === "stopped" ? f.from + 0.86 * (f.to - f.from) : f.to;
          return { kind: f.hit, color: sideColor(f.m), at: f.hit === "stopped" ? along(f.way, isMissile(f.kind) ? fly(0.86) : 0.86) : f.way.pts[f.way.pts.length - 1], k: unit((k - from) / Math.min(1 - from, f.hit === "nuclear" || f.hit === "gas" ? 1 : 0.45)), km: f.m.radius_km || 15, seed: i * 31 + 5 };
        });
        refreshTraj(new Map(flights.map((f): [string, number] => [f.m.id, isMissile(f.kind) ? fly(part.get(f.m.id)!) : part.get(f.m.id)!])));
      } else if (!settled) { settled = true; refreshTraj(); }
      if (begun) for (const id of [...open]) {
        if (k < (due.get(id) ?? 0)) continue;
        open.delete(id);
        waiting.current.delete(id);
        props.current.onEvent?.(id);
        if (zoneEls.current.has(id)) refreshZones();
        for (const [i, el] of hits) if (i === id) { el.style.display = ""; el.classList.add("hit"); }
        const m = state.markers[id], el = markerEls.current.get(id) ?? zoneEls.current.get(id);
        if (m && el && (sc.kind === "event" || INCIDENTS.has(m.type))) {
          for (const [, o] of hits) o.classList.replace("told", "said");   // the sign before makes room
          const { head, sub } = callout(m), sign = document.createElement("div");
          sign.className = "mk-callout";
          sign.innerHTML = `<b>${esc(head)}</b>${sub ? `<span>${esc(sub)}</span>` : ""}`;
          el.append(sign);
          el.classList.remove("said"); el.classList.add("told");
        }
      }
      if (begun) tolls.forEach((t, i) => {
        if (k < t.at || told.has(i)) return;
        told.add(i);
        const el = tollElement(t, state);
        if (!run.counted.has(i)) el.classList.add("new");
        run.counted.add(i);
        tollMks.current.push(new maplibregl.Marker({ element: el, anchor: "top", offset: [0, 24] }).setLngLat([t.pos[1], t.pos[0]]).addTo(mapRef.current!));
      });
      if (k < 1 || performance.now() < t0 + dur + sc.holdMs / speed) anim.current = nextFrame(tick);
      else if (!run.ended) { run.ended = true; shots.current = []; impacts.current = []; drawTraj(); props.current.onSceneEnd?.(key); }
    };
    tick();
  }

  /** The camera of the running scene: shifts for a near one, zooms out and in for a distant one, and goes home at the end. */
  function moveCamera() {
    const map = mapRef.current;
    const { story, scene, speed, autoCamera } = props.current;
    if (!map || !autoCamera) return;
    if (scene === null) {
      if (home.current) { if (document.hidden) map.jumpTo(home.current); else map.easeTo({ ...home.current, duration: 900 / speed }); }
      return;
    }
    const s = story?.scenes[scene];
    if (!s) return;
    home.current ??= { center: map.getCenter(), zoom: map.getZoom() };
    const box = map.getContainer(), pad = Math.min(110, box.clientWidth * 0.16, box.clientHeight * 0.16);
    const under = s.markers.some((i) => props.current.pictures?.has(i)) ? Math.min(150, box.clientWidth * 0.14) : 0;   // the picture of the event covers the edge
    const cam = map.cameraForBounds([[s.box[0], s.box[1]], [s.box[2], s.box[3]]], { padding: { top: pad, bottom: pad, left: pad + under * 0.5, right: pad + under }, maxZoom: 8.3 });
    if (!cam?.center || cam.zoom === undefined) return;
    const duration = s.camMs / speed, z = map.getZoom();
    if (document.hidden) map.jumpTo({ center: cam.center, zoom: cam.zoom });   // the map is not drawn now: be there when the window comes back
    else if (s.near && scene > 0) map.easeTo({ center: cam.center, zoom: cam.zoom < z ? cam.zoom : Math.max(z, cam.zoom - 1), duration });
    else map.flyTo({ center: cam.center, zoom: cam.zoom, duration });
  }

  /** The way every shown unit (and contact) came, in the colour of its side, fading with age. */
  function refreshTrails() {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    const { state, tracks, trackOpacity, viewer, beliefsOf, story, scene, step: today } = props.current;
    const feats: GeoJSON.Feature[] = [];
    const add = (segs: Track[] | undefined, faction: string | null | undefined, id?: string) => {
      for (const [step, pts] of segs ?? []) {
        if (id && scene !== null && step === today && (story?.unitScene.get(id) ?? -1) > scene) continue;   // comes in a later scene
        const opacity = trackOpacity(step);
        if (opacity > 0) feats.push({ type: "Feature", properties: { color: state.factions[faction ?? ""]?.color ?? "#777", opacity, step },
          geometry: { type: "LineString", coordinates: smoothWay(pts).map(([la, lo]) => [lo, la]) } });
      }
    };
    if (tracks) {
      for (const e of Object.values(state.entities)) if (visibleEntity(e) && !e.off_map_region) add(tracks.units[e.id], e.faction, e.id);
      const known = shownKnowledge();
      const observer = viewer ? (state.knowledge?.[viewer] ? viewer : state.entities[viewer]?.faction) : beliefsOf;
      for (const k of Object.values(known)) if (observer && k.confidence >= 0.05) add(tracks.contacts[observer]?.[k.id], k.faction);
    }
    feats.sort((a, b) => a.properties!.step - b.properties!.step);   // newest on top
    (map.getSource("trails") as GeoJSONSource).setData({ type: "FeatureCollection", features: feats });
  }

  function iconSize(): number {
    const z = mapRef.current?.getZoom() ?? 5;
    return Math.round(Math.max(13, Math.min(34, 13 + (z - 4.5) * 4)));
  }

  function refreshAll() {
    for (const f of [refreshHexes, applyLayerVisibility, refreshHtml, refreshTrails, refreshZones, () => refreshLabels(true)]) {
      try { f(); } catch (e) { console.error(`${f.name} failed`, e); }
    }
  }

  // ------------------------------------------------------------ painting and clicks
  function cellsAround(lat: number, lon: number): string[] {
    const c = latLngToCell(lat, lon, props.current.base.h3_res);
    return gridDisk(c, props.current.tool.radius).filter((x) => cellIndex.current.has(x));
  }

  function showBrush(cells: Iterable<string>) {
    const map = mapRef.current!;
    const feats: GeoJSON.Feature[] = [];
    for (const c of cells) {
      const i = cellIndex.current.get(c);
      if (i !== undefined) feats.push({ type: "Feature", properties: {}, geometry: hexGeom.current[i] });
    }
    (map.getSource("brush") as GeoJSONSource).setData({ type: "FeatureCollection", features: feats });
  }

  function onMove(ev: MapMouseEvent) {
    const { lat, lng } = ev.lngLat;
    const P = props.current;
    const cell = latLngToCell(lat, lng, P.base.h3_res);
    const i = cellIndex.current.get(cell);
    P.onCursor({ lat, lon: lng, cell, terrain: i === undefined ? "outside" : terrainOf(i, cell),
      owner: P.state.owner[cell] ?? null, near: nearestPlace(P.places, lat, lng) });
    if (painting.current) {
      for (const c of cellsAround(lat, lng)) painting.current.add(c);
      showBrush(painting.current);
    } else if (PAINT_MODES.has(P.tool.mode)) {
      showBrush(cellsAround(lat, lng));
    }
    if (pendingStart.current) {
      const [la, lo] = pendingStart.current;
      (mapRef.current!.getSource("pending") as GeoJSONSource).setData({ type: "Feature", properties: {},
        geometry: { type: "LineString", coordinates: [[lo, la], [lng, lat]] } });
    }
  }

  function onDown(ev: MapMouseEvent) {
    if (!PAINT_MODES.has(props.current.tool.mode)) return;
    ev.preventDefault();
    mapRef.current!.dragPan.disable();
    painting.current = new Set(cellsAround(ev.lngLat.lat, ev.lngLat.lng));
    showBrush(painting.current);
  }

  function onUp() {
    const map = mapRef.current!;
    if (!painting.current) return;
    const cells = [...painting.current];
    painting.current = null;
    map.dragPan.enable();
    showBrush([]);
    const T = props.current.tool;
    if (!cells.length) return;
    if (T.mode === "owner") props.current.onOps([{ op: "set_owner", cells: cells.filter((c) => !isWater(c)), owner: T.owner }], `paint owner ${T.owner ?? "none"}`);
    if (T.mode === "terrain") props.current.onOps([{ op: "set_terrain", cells, terrain: T.terrain }], `paint terrain ${T.terrain}`);
    if (T.mode === "control") props.current.onOps([{ op: "set_control", cells, control: T.control }], `paint control ${T.control}`);
  }

  function isWater(c: string): boolean {
    const i = cellIndex.current.get(c);
    if (i === undefined) return true;
    const t = terrainOf(i, c);
    return t === "sea" || t === "lake";
  }

  function onClick(ev: MapMouseEvent) {
    const P = props.current;
    const { lat, lng } = ev.lngLat;
    const T = P.tool;
    if (T.mode === "select" || T.mode === "move") {
      const cell = latLngToCell(lat, lng, P.base.h3_res);
      if (cellIndex.current.has(cell)) P.onSelect({ type: "cell", id: cell });
      return;
    }
    if (T.mode === "add_entity") {
      const id = `${T.entity.faction}-${Date.now().toString(36).toUpperCase()}`;
      P.onOps([{ op: "create_entity", entity: { id, faction: T.entity.faction, kind: T.entity.kind, name: T.entity.name || id,
        echelon: T.entity.echelon, symbol: T.entity.kind === "person" ? null : (T.entity.symbol || null),
        unit_type: T.entity.kind === "unit" || T.entity.kind === "detachment" ? T.entity.unit_type : null,
        position: { lat: round(lat), lon: round(lng) } } }], `add ${id}`);
      return;
    }
    if (T.mode === "add_marker") {
      const id = `mk-${Date.now().toString(36)}`;
      if (TRAJECTORY_TYPES.has(T.markerType)) {
        if (!pendingStart.current) { pendingStart.current = [lat, lng]; return; }
        const start = pendingStart.current;
        pendingStart.current = null;
        (mapRef.current!.getSource("pending") as GeoJSONSource).setData(emptyFC());
        P.onOps([{ op: "add_marker", marker: { id, type: T.markerType, label: T.markerType.replace(/_/g, " "),
          position: { lat: round(lat), lon: round(lng) }, path: [[round(start[0]), round(start[1])], [round(lat), round(lng)]],
          faction: P.viewer } }], `add ${T.markerType}`);
      } else {
        P.onOps([{ op: "add_marker", marker: { id, type: T.markerType, label: T.markerType.replace(/_/g, " "),
          position: { lat: round(lat), lon: round(lng) }, faction: P.viewer } }], `add ${T.markerType}`);
      }
    }
  }

  // ------------------------------------------------------------ react to prop changes
  useEffect(() => { refreshHexes(); }, [p.state.owner, p.state.terrain, p.state.control, p.state.factions, p.viewer, p.state.entities]);
  useEffect(() => { applyLayerVisibility(); }, [p.layers]);
  useEffect(() => { refreshTrails(); }, [p.tracks, p.trackOpacity, p.state.entities, p.state.knowledge, p.state.factions, p.viewer, p.beliefsOf, p.scene, p.story]);
  useEffect(() => { refreshZones(); }, [p.state.hazards, p.state.markers, p.markerOpacity, p.viewer, p.hiddenMarkerTypes]);
  useEffect(() => { refreshLabels(true); }, [p.state.entities, p.state.owner, p.state.objectives, p.state.totals, p.state.factions, p.viewer, p.layers]);
  useEffect(() => { refreshHtml(); }, [p.state.entities, p.state.markers, p.state.objectives, p.viewer, p.layers, p.tool.mode, p.selection, p.markerOpacity, p.iconStyle, p.hiddenMarkerTypes, p.beliefsOf]);
  useEffect(() => { playScene(); }, [p.scene, p.sceneKey, p.story, p.speed]);
  useEffect(() => { moveCamera(); }, [p.scene, p.sceneKey, p.autoCamera]);
  useEffect(() => {
    if (!PAINT_MODES.has(p.tool.mode) && mapRef.current && ready.current) showBrush([]);
    if (p.tool.mode !== "add_marker" && pendingStart.current && mapRef.current) {
      pendingStart.current = null;
      (mapRef.current.getSource("pending") as GeoJSONSource).setData(emptyFC());
    }
    if (mapRef.current) mapRef.current.getCanvas().style.cursor = p.tool.mode === "select" ? "" : "crosshair";
  }, [p.tool]);
  useEffect(() => {
    if (p.camera && mapRef.current) mapRef.current.jumpTo({ center: p.camera.center, zoom: p.camera.zoom });
  }, [p.camera?.seq]);
  useEffect(() => {
    if (p.flyTo && mapRef.current) mapRef.current.flyTo({ center: [p.flyTo.lon, p.flyTo.lat], zoom: p.flyTo.zoom ?? 8 });
  }, [p.flyTo?.seq]);

  return <div ref={div} className="map" />;
}

/** The line of a weapon, and of anything else that moves along a path. */
function lineOf(m: Marker): [number, number][] {
  const p = m.path!;
  return ["missile_strike", "artillery_fire", "nuclear_strike", "biological_attack"].includes(m.type)
    ? arc(p[0], p[p.length - 1], 0.18) : smoothWay(p).map(([la, lo]) => [lo, la] as [number, number]);
}

/** A missile starts slowly and gets faster. */
const fly = (k: number) => Math.pow(k, 1.45);

function circle(lat: number, lon: number, km: number, color: string): GeoJSON.Feature {
  const pts: [number, number][] = [];
  for (let i = 0; i <= 32; i++) {
    const a = (i / 32) * 2 * Math.PI;
    pts.push([lon + (km / (111.32 * Math.cos((lat * Math.PI) / 180))) * Math.sin(a), lat + (km / 110.57) * Math.cos(a)]);
  }
  return { type: "Feature", properties: { color }, geometry: { type: "Polygon", coordinates: [pts] } };
}

function round(x: number): number {
  return Math.round(x * 10000) / 10000;
}

function esc(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));
}

function nearestPlace(places: Place[], lat: number, lon: number): string {
  let best = "", bs = Infinity, bd = 0;
  const k = Math.cos((lat * Math.PI) / 180);
  for (const pl of places) {
    const dy = pl.lat - lat, dx = (pl.lon - lon) * k;
    const d = Math.sqrt(dx * dx + dy * dy);
    const s = d * (1.6 - (pl.importance ?? 0.2));
    if (s < bs) { bs = s; best = pl.name; bd = d * 111.2; }
  }
  return bd < 2 ? best : `${bd.toFixed(0)} km from ${best}`;
}
