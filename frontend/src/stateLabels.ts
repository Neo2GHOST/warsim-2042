// Labels of the states on the map: short name and what is left of the forces, placed where the state has free space.
import { cellToLatLng, gridDisk } from "h3-js";
import type { WorldState } from "./types";

const BASES = new Set(["air_base", "missile_base", "army_base"]);
const CELL_KM = 15;
export type Spot = { lat: number; lon: number; freeKm: number };

let depthOf: { owner: WorldState["owner"]; depth: Map<string, number> } | null = null;
const centre = new Map<string, [number, number]>();
const at = (c: string) => { let p = centre.get(c); if (!p) centre.set(c, (p = cellToLatLng(c) as [number, number])); return p; };

/** Number of hexes from every owned hex to the border of its state. */
function depths(owner: WorldState["owner"]): Map<string, number> {
  if (depthOf?.owner === owner) return depthOf.depth;
  const depth = new Map<string, number>();
  let edge = Object.keys(owner).filter((c) => gridDisk(c, 1).some((n) => owner[n] !== owner[c]));
  for (let d = 0; edge.length; d++) {
    edge.forEach((c) => depth.set(c, d));
    const next = new Set<string>();
    for (const c of edge) for (const n of gridDisk(c, 1)) if (owner[n] && !depth.has(n)) next.add(n);
    edge = [...next];
  }
  depthOf = { owner, depth };
  return depth;
}

/** The place of each state that is furthest from icons and borders; stays where it was while that is nearly as good. */
export function findSpots(state: WorldState, before: Map<string, Spot & { cell: string }>): Map<string, Spot & { cell: string }> {
  const depth = depths(state.owner);
  const icons: [number, number][] = [
    ...Object.values(state.entities).filter((e) => !e.base && !e.off_map_region).map((e): [number, number] => [e.position.lat, e.position.lon]),
    ...Object.values(state.objectives).map((o): [number, number] => [o.position.lat, o.position.lon])];
  const free = (c: string) => {
    const [la, lo] = at(c), kx = Math.cos((la * Math.PI) / 180);
    let d = (depth.get(c)! + 0.6) * CELL_KM * 1.4;
    for (const [y, x] of icons) { const q = Math.hypot(y - la, (x - lo) * kx) * 111.2; if (q < d) d = q; }
    return d;
  };
  const out = new Map<string, Spot & { cell: string }>(), count = new Map<string, number>();
  for (const [c, f] of Object.entries(state.owner)) {
    count.set(f, (count.get(f) ?? 0) + 1);
    const v = free(c), b = out.get(f);
    if (!b || v > b.freeKm) out.set(f, { lat: at(c)[0], lon: at(c)[1], freeKm: v, cell: c });
  }
  for (const [f, b] of out) {
    if (count.get(f)! < 12) { out.delete(f); continue; }
    const old = before.get(f);
    if (old && state.owner[old.cell] === f) { const v = free(old.cell); if (v > 0.65 * b.freeKm) out.set(f, { ...old, freeKm: v }); }
  }
  return out;
}

const short = (n: number) => n >= 1e6 ? `${(n / 1e6).toFixed(2)}M` : n >= 1e4 ? `${(n / 1e3).toFixed(1)}k` : String(Math.round(n));
const icon = (d: string) => `<svg width="13" height="13" viewBox="0 0 14 14" fill="currentColor">${d}</svg>`;
const ICONS = {
  men: icon(`<circle cx="7" cy="3" r="2.4"/><path d="M2.6 13 Q2.8 6 7 6 Q11.2 6 11.4 13 Z"/>`),
  vehicles: icon(`<path d="M1 9 h12 l-1.4 3.2 h-9.2 Z"/><path d="M3.5 5 h5.5 l1 3 h-7 Z"/><rect x="8" y="5.6" width="5.6" height="1.3"/>`),
  bases: icon(`<path d="M1 13 V6 Q7 0.5 13 6 V13 H10 V8 H4 V13 Z"/>`),
  super: icon(`<circle cx="7" cy="7" r="1.6"/><path d="M7 5 L4.2 .6 H9.8 Z M5.3 8 L0.6 10.5 L3.6 13.4 Z M8.7 8 L13.4 10.5 L10.4 13.4 Z"/>`),
  civil: icon(`<path d="M1 13 V7 L4.5 4 L8 7 V13 Z"/><path d="M8.6 13 V6 L7 4.6 V2 H13 V13 Z"/>`),
};

export type StateCount = { icon: string; now: number; total: number | null; tip: string };

/** What is left and how much there was over the whole game. Older campaigns know only a part of the totals. */
export function countState(state: WorldState, f: string): StateCount[] {
  let men = 0, veh = 0, bases = 0;
  for (const e of Object.values(state.entities)) {
    if (e.faction !== f || e.kind === "person" || e.activity === "destroyed") continue;
    men += e.strength.personnel;
    if (BASES.has(e.unit_type ?? "")) bases++; else veh += e.strength.vehicles;
  }
  const t = state.totals?.[f], base = state.baseline?.[f];
  const heads = Object.values(state.arsenal?.[f] ?? {}).reduce((a, b) => a + b, 0);
  const rows: StateCount[] = [
    { icon: ICONS.men, now: men, total: t?.personnel ?? base?.personnel ?? null, tip: "Troops fit for combat / all who served in this game" },
    { icon: ICONS.vehicles, now: veh, total: t?.vehicles ?? base?.vehicles ?? null, tip: "Vehicles in use / all" },
    { icon: ICONS.bases, now: bases, total: t?.bases ?? null, tip: "Bases in use / all" },
  ];
  if (heads || t?.warheads) rows.push({ icon: ICONS.super, now: heads, total: t?.warheads ?? null, tip: "Nuclear and biological warheads left / at the start" });
  if (t?.civilians) rows.push({ icon: ICONS.civil, now: t.civilians - t.civilians_lost, total: t.civilians, tip: `Civilians unharmed / at the start (casualties: ${t.civilians_lost.toLocaleString("en-GB")})` });
  return rows.filter((r) => r.now || r.total);
}

export function labelElement(name: string, full: string, color: string, rows: StateCount[], compact: boolean): HTMLElement {
  const el = document.createElement("div");
  el.className = "state-label" + (compact ? " compact" : "");
  el.style.setProperty("--c", color);
  const b = document.createElement("b");
  b.textContent = name;
  b.title = full;
  const box = document.createElement("div");
  box.className = "sl-rows";
  box.innerHTML = rows.map((r) => `<div title="${r.tip}">${r.icon}<span>${short(r.now)}${r.total ? `<i>/${short(r.total)}</i>` : ""}</span></div>`).join("");
  el.append(b, box);
  return el;
}
