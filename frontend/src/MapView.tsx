import { useEffect, useRef } from "react";
import maplibregl, { type GeoJSONSource, type MapMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { cellToBoundary, cellsToMultiPolygon, gridDisk, latLngToCell } from "h3-js";
import { entityIcon, markerColor, markerIcon, objectiveIcon, type IconStyle } from "./icons";
import { contactSvg } from "./unitIcons";
import { type Track, type Tracks, TERRAIN_COLORS, TRAJECTORY_TYPES, type Entity, type KnowledgeItem, type Marker, type Op, type Place, type WorldBase, type WorldState } from "./types";

const PAUSE_MS = 5000;   // rest at the final positions before the movement is shown again
type Way = { pts: [number, number][]; at: number[] };   // [lon, lat] points and the share of the way (0-1) at each

function wayOf(track: [number, number][]): Way {
  const pts = track.map(([la, lo]) => [lo, la] as [number, number]);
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

export type Layers = {
  terrain: boolean; owners: boolean; borders: boolean; grey: boolean; grid: boolean; rivers: boolean;
  labels: boolean; units: boolean; objectives: boolean; markers: boolean; trajectories: boolean; trails: boolean;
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
  animateMs: number;       // how long the units take to walk the way of the shown day
  step: number;
  dayKey: string;          // campaign and day: another one starts the movement from the beginning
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
  const moveStart = useRef<{ key: string; t0: number } | null>(null);
  const anim = useRef<{ frame: number; timer: number }>({ frame: 0, timer: 0 });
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
          hexes: { type: "geojson", data: emptyFC() },
          borders: { type: "geojson", data: emptyFC() },
          brush: { type: "geojson", data: emptyFC() },
          traj: { type: "geojson", data: emptyFC() },
          trails: { type: "geojson", data: emptyFC() },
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
          { id: "extent", type: "line", source: "extent", paint: { "line-color": "#333", "line-dasharray": [4, 3], "line-width": 1 } },
          { id: "uncert-fill", type: "fill", source: "uncert", paint: { "fill-color": ["get", "color"], "fill-opacity": 0.08 } },
          { id: "uncert-line", type: "line", source: "uncert", paint: { "line-color": ["get", "color"], "line-width": 1.2, "line-dasharray": [2, 2], "line-opacity": 0.7 } },
          { id: "trails-casing", type: "line", source: "trails", layout: { "line-join": "round" }, paint: { "line-color": "#fff", "line-width": ["interpolate", ["linear"], ["zoom"], 4, 3.6, 8, 7], "line-opacity": ["*", 0.75, ["get", "opacity"]] } },
          { id: "trails", type: "line", source: "trails", layout: { "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": ["interpolate", ["linear"], ["zoom"], 4, 2, 8, 4], "line-opacity": ["get", "opacity"] } },
          { id: "traj", type: "line", source: "traj", paint: { "line-color": ["get", "color"], "line-width": 2, "line-dasharray": [2, 1.5], "line-opacity": ["get", "opacity"] } },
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
    map.on("mousemove", onMove);
    map.on("mousedown", onDown);
    map.on("mouseup", onUp);
    map.on("click", onClick);
    map.on("mouseout", () => props.current.onCursor(null));
    map.on("move", (e) => {
      if ((e as any).originalEvent && props.current.onCamera) {
        const c = map.getCenter();
        props.current.onCamera({ center: [c.lng, c.lat], zoom: map.getZoom() });
      }
    });
    let lastSize = 0;
    map.on("zoomend", () => { const s = iconSize(); if (s !== lastSize) { lastSize = s; refreshHtml(); } });
    const ro = new ResizeObserver(() => map.resize());
    ro.observe(div.current);
    return () => { ro.disconnect(); props.current.onMap?.(null); map.remove(); mapRef.current = null; ready.current = false; };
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
    vis("traj", L.trajectories && L.markers);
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
    const { state, viewer, layers, tool, selection, tracks, step } = props.current;
    stopMoving();
    const moving: { mk: maplibregl.Marker; way: Way }[] = [];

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
        const el = markerIcon(m, props.current.markerOpacity(m));
        if (selection?.type === "marker" && selection.id === m.id) el.classList.add("selected");
        const cas = Object.entries(m.casualties ?? {}).map(([k, v]) => `${esc(k.toUpperCase())} ${v}`).join(", ");
        el.addEventListener("mouseenter", () => showTooltip([m.position.lon, m.position.lat],
          `<b>${esc(m.label)}</b><br><i>${esc(m.type.replace(/_/g, " "))}</i>${m.faction ? " · " + esc(m.faction) : ""}`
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
          + Object.values(state.entities).filter((x) => x.base === e.id && x.activity !== "destroyed").map((x) =>
            `<br>⌂ ${esc(x.name)} (${x.strength.personnel}${x.ammo != null ? `, ${x.ammo} ready` : ""})`).join("")));
        el.addEventListener("mouseleave", hideTooltip);
        el.addEventListener("click", (ev) => { ev.stopPropagation(); props.current.onSelect({ type: "entity", id: e.id }); });
        const ax = Number(el.dataset.anchorX ?? 13), ay = Number(el.dataset.anchorY ?? 13);
        const mk = new maplibregl.Marker({ element: el, draggable: tool.mode === "move", anchor: "top-left", offset: [-ax, -ay] })
          .setLngLat([e.position.lon, e.position.lat]).addTo(map);
        // the way of this day; not while icons can be dragged, nor when the unit was moved by an edit since
        const pts = tool.mode === "move" ? undefined : tracks?.units[e.id]?.find(([n]) => n === step)?.[1];
        const end = pts?.[pts.length - 1];
        if (pts && end && end[0] === e.position.lat && end[1] === e.position.lon) moving.push({ mk, way: wayOf(pts) });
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

    // trajectories of visible markers
    const feats: GeoJSON.Feature[] = [];
    for (const m of Object.values(state.markers)) {
      if (!visibleMarker(m) || !m.path || m.path.length < 2) continue;
      const coords = ["missile_strike", "artillery_fire", "nuclear_strike", "biological_attack"].includes(m.type)
        ? arc(m.path[0], m.path[m.path.length - 1], 0.18)
        : m.path.map(([la, lo]) => [lo, la] as [number, number]);
      feats.push({ type: "Feature", properties: { color: markerColor(m.type), opacity: props.current.markerOpacity(m) },
        geometry: { type: "LineString", coordinates: coords } });
    }
    (map.getSource("traj") as GeoJSONSource).setData({ type: "FeatureCollection", features: feats });
    if (moveStart.current?.key !== props.current.dayKey) moveStart.current = null;
    if (moving.length) {
      // walk, stay PAUSE_MS at the final positions, walk again; a redraw of the icons goes on where it was
      const start = (moveStart.current ??= { key: props.current.dayKey, t0: performance.now() });
      const tick = () => {
        const dur = props.current.animateMs, at = performance.now() - start.t0;
        if (at >= dur + PAUSE_MS) start.t0 = performance.now();
        const k = at >= dur + PAUSE_MS ? 0 : Math.min(1, at / dur);
        const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
        for (const m of moving) m.mk.setLngLat(along(m.way, e));
        if (k < 1) anim.current.frame = requestAnimationFrame(tick);
        else anim.current.timer = window.setTimeout(tick, Math.max(0, dur + PAUSE_MS - at));
      };
      tick();
    }
  }

  function stopMoving() {
    cancelAnimationFrame(anim.current.frame);
    window.clearTimeout(anim.current.timer);
  }

  /** The way every shown unit (and contact) came, in the colour of its side, fading with age. */
  function refreshTrails() {
    const map = mapRef.current;
    if (!map || !ready.current) return;
    const { state, tracks, trackOpacity, viewer, beliefsOf } = props.current;
    const feats: GeoJSON.Feature[] = [];
    const add = (segs: Track[] | undefined, faction: string | null | undefined) => {
      for (const [step, pts] of segs ?? []) {
        const opacity = trackOpacity(step);
        if (opacity > 0) feats.push({ type: "Feature", properties: { color: state.factions[faction ?? ""]?.color ?? "#777", opacity, step },
          geometry: { type: "LineString", coordinates: pts.map(([la, lo]) => [lo, la]) } });
      }
    };
    if (tracks) {
      for (const e of Object.values(state.entities)) if (visibleEntity(e) && !e.off_map_region) add(tracks.units[e.id], e.faction);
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
    for (const f of [refreshHexes, applyLayerVisibility, refreshHtml, refreshTrails]) {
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
  useEffect(() => { refreshTrails(); }, [p.tracks, p.trackOpacity, p.state.entities, p.state.knowledge, p.state.factions, p.viewer, p.beliefsOf]);
  useEffect(() => { refreshHtml(); }, [p.state.entities, p.state.markers, p.state.objectives, p.viewer, p.layers, p.tool.mode, p.selection, p.markerOpacity, p.iconStyle, p.hiddenMarkerTypes, p.beliefsOf, p.tracks]);
  useEffect(() => stopMoving, []);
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
