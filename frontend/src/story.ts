// The shown day as a sequence of scenes: units march, weapons strike, battles are fought, other events follow.
// One scene is one step of one unit, or of the few units and markers that belong together; the camera goes from one to the next.
import type { Entity, Marker, Tracks, WorldState } from "./types";
import { getResolution, latLngToCell } from "h3-js";
import { smoothWay } from "./curves";
import { oldRows, type Toll, type TollRow } from "./toll";

type Pt = [number, number];            // [lat, lon]
type Box = [number, number, number, number];   // west, south, east, north
export type Scene = {
  kind: "move" | "strike" | "battle" | "event"; title: string; units: string[]; markers: string[]; box: Box;
  near: boolean;                       // close to the scene before: the map only shifts
  camMs: number; playMs: number;       // at speed 1
  holdMs: number;                      // time to read the losses, after everything has happened
  tolls: Toll[];                       // what the scene has cost, shown in small windows
};
export type Story = { scenes: Scene[]; unitScene: Map<string, number>; markerScene: Map<string, number>; ways: Map<string, Pt[]> };
export type Sees = { unit: (e: Entity) => boolean; marker: (m: Marker) => boolean };

const STRIKES = new Set(["missile_strike", "artillery_fire", "air_sortie", "drone_activity", "nuclear_strike", "biological_attack"]);
const SUPER = new Set(["nuclear_strike", "biological_attack"]);
const SIGN_MS = 1600;                  // each event has its sign for so long
export const PICTURE_MS = 2100;        // each picture of an event is shown at least so long
export const INCIDENTS = new Set(["epidemic", "flood", "contamination", "fire", "accident", "nuclear_strike", "biological_attack"]);   // have a sign also outside the scenes of events
const HOLD_MS = 1700;
const LIMIT = { move: 9, strike: 6, battle: 8, event: 5 };   // scenes of each kind
const BUDGET_MS = 60000;               // the next turn is computed in about a minute and waits for the end of the scenes

const km = (a: Pt, b: Pt) => Math.hypot((a[0] - b[0]) * 111.2, (a[1] - b[1]) * 111.2 * Math.cos((a[0] * Math.PI) / 180));
const boxOf = (pts: Pt[]): Box => [Math.min(...pts.map((p) => p[1])), Math.min(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1])), Math.max(...pts.map((p) => p[0]))];
const mid = (b: Box): Pt => [(b[1] + b[3]) / 2, (b[0] + b[2]) / 2];
const span = (b: Box) => km([b[1], b[0]], [b[3], b[2]]);

type Part = { units: string[]; markers: string[]; pts: Pt[]; titles: string[]; key: string; tolls: Toll[] };

/** Puts parts together until there are at most `limit`; only parts with the same key and close to each other. */
function cluster(parts: Part[], limit: number, km0: number): Part[] {
  let out: Part[] = [];
  for (let max = km0; ; max *= 1.7) {
    out = [];
    for (const p of parts) {
      let best: Part | null = null, bs = max;
      for (const c of out) {
        if (c.key !== p.key && max < 2000) continue;
        const s = span(boxOf([...c.pts, ...p.pts]));
        if (s < bs) { bs = s; best = c; }
      }
      if (best) {
        best.units.push(...p.units); best.markers.push(...p.markers); best.pts.push(...p.pts); best.titles.push(...p.titles); best.tolls.push(...p.tolls);
      } else out.push({ units: [...p.units], markers: [...p.markers], pts: [...p.pts], titles: [...p.titles], key: p.key, tolls: [...p.tolls] });
    }
    if (out.length <= limit || max > 20000) return out;
  }
}

/** The nearest next scene first, so that the map does not jump about. */
function route(parts: Part[], from: Pt | null): Part[] {
  const left = [...parts], out: Part[] = [];
  let at = from;
  while (left.length) {
    let i = 0;
    if (at) left.forEach((p, j) => { if (km(mid(boxOf(p.pts)), at!) < km(mid(boxOf(left[i].pts)), at!)) i = j; });
    const [p] = left.splice(i, 1);
    out.push(p);
    at = mid(boxOf(p.pts));
  }
  return out;
}

const list = (t: string[]) => { const u = [...new Set(t)]; return u.length > 3 ? `${u.slice(0, 2).join(", ")} and ${u.length - 2} more` : u.join(", "); };

export function buildStory(art: Record<string, any>, state: WorldState, tracks: Tracks | null, step: number, sees: Sees, pictured: Set<string> = new Set()): Story {
  const ways = new Map<string, Pt[]>();
  for (const e of Object.values(state.entities)) {
    const pts = tracks?.units[e.id]?.find(([n]) => n === step)?.[1];
    const end = pts?.[pts.length - 1];
    // not when the unit was moved by an edit since
    if (pts && end && end[0] === e.position.lat && end[1] === e.position.lon && !e.base && !e.off_map_region && sees.unit(e)) ways.set(e.id, smoothWay(pts));
  }
  const fresh = new Map(Object.values(state.markers).filter((m) => m.step === step && sees.marker(m)).map((m) => [m.id, m]));
  const at = (m: Marker): Pt => [m.position.lat, m.position.lon];
  // what each incident has cost; an incident with a marker shows it together with the marker
  const byMarker = new Map<string, Toll>(), loose: (Toll & { title: string })[] = [], counted = new Set<string>();
  const some = Object.keys(state.owner)[0], holder = (p: Pt) => (some ? state.owner[latLngToCell(p[0], p[1], getResolution(some))] ?? null : null);
  const enter = (rows: TollRow[], pos: Pt | undefined, marker: string | undefined, title: string, units: string[]) => {
    rows.forEach((r) => { if (r.marker) counted.add(r.marker); });
    const m = marker ? fresh.get(marker) : undefined, at0 = m ? at(m) : pos;
    if (!rows.length || !at0) return;
    if (!m && ![...units, ...rows.map((r) => r.unit ?? "")].some((u) => state.entities[u] && sees.unit(state.entities[u]))) return;   // hidden from this side
    rows = rows.map((r) => (r.what === "civilians" && !r.faction ? { ...r, faction: holder(at0) } : r));
    if (m) byMarker.set(m.id, { pos: at0, rows, marker: m.id });
    else loose.push({ pos: at0, rows, title });
  };
  for (const o of (art.outcomes ?? []) as any[]) {
    enter(o.toll ?? oldRows(o, state), o.pos, o.marker, o.type === "disaster" ? `Losses: ${String(o.kind).replace("_", " ")} near ${o.place}` : `Losses near ${o.place}`, o.units ?? []);
  }
  for (const e of (art.events ?? []) as any[]) if (e.toll) enter(e.toll, [e.lat, e.lon], e.marker_id, e.label, e.unit ? [e.unit] : []);
  for (const m of fresh.values()) {
    const n = m.casualties?.civilian;   // civilians whom no other incident has counted
    if (!n || counted.has(m.id) || byMarker.has(m.id)) continue;
    byMarker.set(m.id, { pos: at(m), rows: [{ what: "civilians", faction: holder(at(m)), lost: n }], marker: m.id });
  }
  const tollOf = (m?: Marker) => (m && byMarker.has(m.id) ? [byMarker.get(m.id)!] : []);
  const usedU = new Set<string>(), usedM = new Set<string>();
  const parts: Record<Scene["kind"], Part[]> = { move: [], strike: [], battle: [], event: [] };

  for (const o of (art.outcomes ?? []) as any[]) {
    if (o.type !== "battle" && o.type !== "skirmish") continue;
    const units = ((o.units ?? []) as string[]).filter((u) => state.entities[u] && sees.unit(state.entities[u]));
    const m = fresh.get(o.marker);
    if (!units.length && !m) continue;
    const walk = units.filter((u) => ways.has(u) && !usedU.has(u));
    if (o.type === "skirmish" && !walk.length) continue;   // units that only exchange fire where they stand
    walk.forEach((u) => usedU.add(u));
    if (m) usedM.add(m.id);
    const pts: Pt[] = [...walk.flatMap((u) => ways.get(u)!), ...units.map((u): Pt => [state.entities[u].position.lat, state.entities[u].position.lon])];
    if (o.pos) pts.push(o.pos);
    parts.battle.push({ units: walk, markers: m ? [m.id] : [], pts, titles: [o.place ?? state.entities[units[0]]?.near_anchor ?? "the front"], key: "battle", tolls: tollOf(m) });
  }
  for (const m of fresh.values()) {
    if (usedM.has(m.id) || !STRIKES.has(m.type) || (m.path?.length ?? 0) < 2) continue;
    usedM.add(m.id);
    parts.strike.push({ units: [], markers: [m.id], pts: [...m.path, at(m)], titles: [m.label], key: SUPER.has(m.type) ? m.id : `${m.faction}`, tolls: tollOf(m) });
  }
  for (const [id, pts] of ways) {
    if (!usedU.has(id)) parts.move.push({ units: [id], markers: [], pts: [...pts], titles: [state.entities[id].name], key: state.entities[id].faction, tolls: [] });
  }
  for (const m of fresh.values()) {
    if (usedM.has(m.id)) continue;
    const host = [...parts.battle, ...parts.strike].find((p) => p.pts.some((q) => km(q, at(m)) < 12));   // losses and fires of a fight
    if (host && !["political", "refugees", "epidemic", "weather"].includes(m.type)) { host.markers.push(m.id); host.tolls.push(...tollOf(m)); }
    else parts.event.push({ units: [], markers: [m.id], pts: [...(m.path ?? []), at(m)], titles: [m.label], key: "event", tolls: tollOf(m) });
  }
  for (const { title, ...t } of loose) {
    const host = [...parts.battle, ...parts.strike, ...parts.event].find((p) => p.pts.some((q) => km(q, t.pos) < 12));
    if (host) host.tolls.push(t);
    else parts.event.push({ units: [], markers: [], pts: [t.pos], titles: [title], key: "event", tolls: [t] });
  }

  const scenes: Scene[] = [];
  let last: Box | null = null;
  const size = { move: 140, strike: 220, battle: 45, event: 90 };
  const shows = parts.event.filter((p) => p.markers.some((i) => pictured.has(i))).length;   // each picture at its own place
  for (const kind of ["move", "strike", "battle", "event"] as const) {
    const limit = kind === "event" ? Math.min(12, LIMIT.event + shows) : LIMIT[kind];
    for (const p of route(cluster(parts[kind], limit, size[kind]), last && mid(last))) {
      const box = boxOf(p.pts), n = p.units.length;
      const big = p.markers.some((i) => SUPER.has(fresh.get(i)!.type));
      const near = !!last && km(mid(box), mid(last)) < Math.max(120, 1.3 * span(last));
      const title = { move: "", strike: "", battle: "Fighting near ", event: "" }[kind] + list(p.titles);
      scenes.push({ kind, title, units: p.units, markers: p.markers, box, near, camMs: near ? 600 : 1300,
        playMs: kind === "move" ? Math.min(3200, 900 + 500 * (n - 1)) : kind === "strike" ? (big ? 7500 : 3000 + 300 * Math.min(4, p.markers.length - 1)) : kind === "battle" ? 2400 : Math.max(SIGN_MS, eventMs(p.markers, pictured).reduce((a, b) => a + b, 0)),
        holdMs: Math.max(p.tolls.length ? HOLD_MS : 0, kind === "event" ? 0 : PICTURE_MS * p.markers.filter((i) => pictured.has(i)).length), tolls: p.tolls });
      if (kind !== "event" && !big && p.markers.some((i) => INCIDENTS.has(fresh.get(i)!.type))) scenes[scenes.length - 1].playMs += 1200;   // time to read the sign
      last = box;
    }
  }
  const total = scenes.reduce((a, s) => a + s.camMs + s.playMs, 0), f = Math.max(0.55, Math.min(1, BUDGET_MS / (total || 1)));
  const unitScene = new Map<string, number>(), markerScene = new Map<string, number>();
  scenes.forEach((s, i) => {
    s.camMs *= f; if (s.kind !== "event") s.playMs *= f;
    s.units.forEach((u) => unitScene.set(u, i));
    s.markers.forEach((m) => markerScene.set(m, i));
  });
  return { scenes, unitScene, markerScene, ways };
}

/** Time for each event of a scene of events: signs are short, pictures need longer. */
export function eventMs(markers: string[], pictured: Set<string>): number[] {
  const signs = markers.filter((i) => !pictured.has(i)).length, sign = signs > 6 ? (6 * SIGN_MS) / signs : SIGN_MS;
  return markers.map((i) => (pictured.has(i) ? PICTURE_MS : sign));
}

const cut = (s: string, n: number) => { const t = s.replace(/[.\s]+$/, ""); return t.length <= n ? t : `${t.slice(0, n).replace(/\s+\S*$/, "")}…`; };

/** Short sign over the icon of an incident at the moment it happens: what it is, and under it where or which. */
export function callout(m: Marker): { head: string; sub: string } {
  const text = `${m.label} ${m.description ?? ""}`;
  const ill = /cholera|typhoid|typhus|dysentery|influenza|plague|measles|anthrax|tuberculosis|hepatitis|malaria|smallpox/i.exec(m.label)?.[0];
  const head = {
    epidemic: ill ? `${ill} outbreak` : "Epidemic", flood: "Flood", fire: "Fire", explosion: "Explosion", accident: "Accident", sabotage: "Sabotage", recruitment: "Recruitment",
    contamination: /radiat|radioact|fallout|nuclear/i.test(text) ? "Radiation" : /water/i.test(m.label) ? "Poisoned water" : "Contamination", refugees: "Refugees",
    nuclear_strike: "Nuclear strike", biological_attack: /spreads/i.test(m.label) ? "The disease spreads" : "Biological attack", civilian_casualties: "Civilian casualties",
  }[m.type];
  if (!head) return { head: cut(m.label, 38), sub: "" };
  const said = m.label.toLowerCase().startsWith(head.toLowerCase()) ? m.label.slice(head.length).replace(/^[\s:,.–-]+/, "") : m.label;
  return { head, sub: cut(said, 44) };
}

/** What a side (or a unit of it) can follow; everything in the truth view. */
export function seesAs(viewer: string | null, state: WorldState): Sees {
  const f = viewer && (state.factions[viewer] ? viewer : state.entities[viewer]?.faction);
  if (!f) return { unit: () => true, marker: () => true };
  const known = new Set(state.known_markers?.[f] ?? []);
  return { unit: (e) => e.faction === f, marker: (m) => m.faction === f || m.visible_to_public || known.has(m.id) };
}
