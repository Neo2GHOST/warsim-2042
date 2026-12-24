import ms from "milsymbol";
import type { Entity, Faction, Marker, Objective } from "./types";
import { pictorialSvg, UNIT_TYPES } from "./unitIcons";

(window as any).__warsimIcons = { pictorialSvg, UNIT_TYPES }; // debugging aid: icon gallery

const DEFAULT_SIDC: Record<string, string> = {
  unit: "SFGPUCI----H---", detachment: "SFGPUCR----E---", convoy: "SFGPUSS--------", ship: "SFSPCL---------",
  air_group: "SFAPMF---------", drone_group: "SFAPMFQ--------", civilian_group: "SNGPUCI--------",
};

/** Affiliation as seen by the viewer: own = friend, playable enemy = hostile, others neutral. */
export function affiliation(entityFaction: string, viewer: string | null, factions: Record<string, Faction>): string {
  if (!viewer) return "N";
  if (entityFaction === viewer) return "F";
  const f = factions[entityFaction];
  return f && f.playable ? "H" : "N";
}

export type IconStyle = "pictorial" | "app6";

export function entityIcon(e: Entity, viewer: string | null, factions: Record<string, Faction>, size = 26,
                           style: IconStyle = "pictorial"): HTMLElement {
  const el = document.createElement("div");
  el.className = "ent-icon";
  if (e.kind === "person") {
    const color = factions[e.faction]?.color ?? "#777";
    const initials = e.name.split(/\s+/).filter(Boolean).slice(-1)[0]?.[0] ?? "?";
    const ps = Math.round(size * 1.15);
    el.innerHTML = `<svg width="${ps}" height="${ps}" viewBox="0 0 26 26"><circle cx="13" cy="13" r="11" fill="${color}" stroke="#222" stroke-width="1.5"/>`
      + `<circle cx="13" cy="9.5" r="4" fill="#fff"/><path d="M5.5 20.5c1.5-4.5 13.5-4.5 15 0" fill="#fff"/>`
      + `<text x="21" y="25" font-size="8" font-family="sans-serif" fill="#111">${initials}</text></svg>`;
    el.dataset.anchorX = String(ps / 2);
    el.dataset.anchorY = String(ps / 2);
    return el;
  }
  if (style === "pictorial") {
    const w = Math.round(size * 1.75);
    const own = viewer === null ? null : e.faction === viewer;
    el.innerHTML = pictorialSvg(e, factions, w, own);
    const svg = el.firstElementChild as SVGSVGElement;
    el.dataset.anchorX = String(w / 2);
    el.dataset.anchorY = String(Number(svg.getAttribute("height")) / 2);
    return el;
  }
  let sidc = (e.symbol && e.symbol.length === 15 ? e.symbol : DEFAULT_SIDC[e.kind] ?? DEFAULT_SIDC.unit).toUpperCase();
  const aff = affiliation(e.faction, viewer, factions);
  sidc = sidc[0] + aff + sidc.slice(2);
  const opts: Record<string, unknown> = { size, uniqueDesignation: shortName(e.name) };
  if (!viewer) opts.fillColor = factions[e.faction]?.color ?? "#999";
  if (e.activity === "destroyed") opts.fillColor = "#888";
  const sym = new ms.Symbol(sidc, opts);
  el.innerHTML = sym.asSVG();
  const a = sym.getAnchor();
  el.style.transform = "translate(0,0)";
  el.dataset.anchorX = String(a.x);
  el.dataset.anchorY = String(a.y);
  return el;
}

function shortName(name: string): string {
  const m = name.match(/^(\d+\w*)/);
  return m ? m[1] : name.split(/\s+/).map((w) => w[0]).join("").slice(0, 4).toUpperCase();
}

const MARKER_GLYPH: Record<string, { color: string; svg: string }> = {
  missile_strike: { color: "#b3261e", svg: `<path d="M4 18 L16 6 M12 6h4v4" stroke="#fff" stroke-width="2.2" fill="none"/>` },
  artillery_fire: { color: "#a7432b", svg: `<circle cx="10" cy="10" r="3" fill="#fff"/><circle cx="10" cy="10" r="6" stroke="#fff" fill="none"/>` },
  air_sortie: { color: "#3c5aa6", svg: `<path d="M10 3 L11.5 9 L18 11 L11.5 12 L11 17 L13 18 L7 18 L9 17 L8.5 12 L2 11 L8.5 9 Z" fill="#fff"/>` },
  drone_activity: { color: "#5b4ea8", svg: `<circle cx="5" cy="5" r="2.5" fill="#fff"/><circle cx="15" cy="5" r="2.5" fill="#fff"/><circle cx="5" cy="15" r="2.5" fill="#fff"/><circle cx="15" cy="15" r="2.5" fill="#fff"/><rect x="8" y="8" width="4" height="4" fill="#fff"/>` },
  naval_track: { color: "#1f6f8b", svg: `<path d="M3 12 h14 l-3 4 h-8 z M10 4 v8" stroke="#fff" fill="#fff"/>` },
  fire: { color: "#e2561b", svg: `<path d="M10 2 C13 7 16 9 14 14 C13 17 7 17 6 14 C5 11 8 9 8 6 C9 8 10 9 10 2 Z" fill="#ffd36a"/>` },
  destroyed_target: { color: "#444", svg: `<path d="M4 4 L16 16 M16 4 L4 16" stroke="#fff" stroke-width="2.5"/>` },
  military_casualties: { color: "#5a5a5a", svg: `<rect x="8.5" y="3" width="3" height="14" fill="#fff"/><rect x="4" y="7" width="12" height="3" fill="#fff"/>` },
  civilian_casualties: { color: "#7a4b8c", svg: `<rect x="8.5" y="3" width="3" height="14" fill="#fff"/><rect x="4" y="7" width="12" height="3" fill="#fff"/>` },
  battle: { color: "#8b1a1a", svg: `<path d="M4 4 L16 16 M16 4 L4 16 M3 7 L7 3 M13 3 L17 7" stroke="#fff" stroke-width="2"/>` },
  explosion: { color: "#d9822b", svg: `<path d="M10 1 L12 7 L18 5 L14 10 L19 14 L12 13 L10 19 L8 13 L1 14 L6 10 L2 5 L8 7 Z" fill="#fff"/>` },
  accident: { color: "#b08a2e", svg: `<path d="M10 3 L18 17 H2 Z" fill="#fff"/><rect x="9" y="8" width="2" height="5" fill="#b08a2e"/>` },
  epidemic: { color: "#2e7d5b", svg: `<circle cx="10" cy="10" r="4" fill="#fff"/><path d="M10 2v4M10 14v4M2 10h4M14 10h4" stroke="#fff" stroke-width="2"/>` },
  contamination: { color: "#7d7a1f", svg: `<circle cx="10" cy="10" r="2.5" fill="#fff"/><path d="M10 7 L6 1 H14 Z M7.4 11.5 L1 15 L5 19 Z M12.6 11.5 L19 15 L15 19 Z" fill="#fff"/>` },
  refugees: { color: "#6d6d9e", svg: `<path d="M3 10 H14 M10 5 L15 10 L10 15" stroke="#fff" stroke-width="2.5" fill="none"/>` },
  weather: { color: "#4f87b8", svg: `<path d="M5 13 a4 4 0 0 1 2-7 a5 5 0 0 1 9 2 a3 3 0 0 1-1 5 Z" fill="#fff"/>` },
  political: { color: "#9a6b2f", svg: `<rect x="4" y="5" width="12" height="2" fill="#fff"/><rect x="5" y="8" width="2" height="7" fill="#fff"/><rect x="9" y="8" width="2" height="7" fill="#fff"/><rect x="13" y="8" width="2" height="7" fill="#fff"/><rect x="3" y="15" width="14" height="2" fill="#fff"/>` },
  nuclear_strike: { color: "#111", svg: `<path d="M8.5 17 L9 11 H11 L11.5 17 Z" fill="#ffd36a"/><path d="M3 10 C2 6 6 2.5 10 3 C14 2.5 18 6 17 10 C15 12 5 12 3 10 Z" fill="#ffd36a"/><rect x="6" y="16" width="8" height="1.6" fill="#ffd36a"/>` },
  biological_attack: { color: "#3f6b12", svg: `<circle cx="10" cy="6.4" r="3.1" stroke="#fff" stroke-width="1.6" fill="none"/><circle cx="6.8" cy="12" r="3.1" stroke="#fff" stroke-width="1.6" fill="none"/><circle cx="13.2" cy="12" r="3.1" stroke="#fff" stroke-width="1.6" fill="none"/><circle cx="10" cy="10" r="1.5" fill="#fff"/>` },
  sabotage: { color: "#2b2b3a", svg: `<circle cx="9" cy="12" r="4.6" fill="#fff"/><path d="M12 8.5 L14.5 6 M14.5 6 l2 -.5 M14.5 6 l.6 -2" stroke="#fff" stroke-width="1.5"/>` },
  recruitment: { color: "#8a4a1f", svg: `<circle cx="8" cy="7" r="2.6" fill="#fff"/><path d="M3.5 15.5 Q4 10.5 8 10.5 Q12 10.5 12.5 15.5 Z" fill="#fff"/><path d="M15 6 v5 M12.5 8.5 h5" stroke="#fff" stroke-width="1.6"/>` },
  flood: { color: "#1f6fb5", svg: `<path d="M2 8 q2-3 4 0 t4 0 t4 0 t4 0 M2 12.5 q2-3 4 0 t4 0 t4 0 t4 0 M2 17 q2-3 4 0 t4 0 t4 0 t4 0" stroke="#fff" stroke-width="1.8" fill="none"/><path d="M6 6 L10 2 L14 6" stroke="#fff" stroke-width="1.8" fill="none"/>` },
  other: { color: "#666", svg: `<circle cx="10" cy="10" r="4" fill="#fff"/>` },
};

export const glyph = (type: string, size: number, color?: string) => {
  const g = MARKER_GLYPH[type] ?? MARKER_GLYPH.other;
  return `<svg width="${size}" height="${size}" viewBox="0 0 20 20"><circle cx="10" cy="10" r="9.5" fill="${color ?? g.color}" stroke="#fff" stroke-width="1"/>${g.svg}</svg>`;
};

const BASE_PX: Record<string, number> = { nuclear_strike: 46, biological_attack: 38, missile_strike: 24, destroyed_target: 22, flood: 24, epidemic: 22, contamination: 24 };
const QUIET = new Set(["accident", "weather", "refugees", "recruitment", "other"]);

/** Size of a marker in pixels: by the kind of the event, its significance and the losses. */
export function markerSize(m: Marker): number {
  const lost = Object.values(m.casualties ?? {}).reduce((a, b) => a + b, 0);
  return Math.round(Math.min(64, (BASE_PX[m.type] ?? (QUIET.has(m.type) ? 16 : 19)) + 12 * Math.max(0, m.significance - 0.3) + (lost > 20 ? 5 * Math.log10(lost / 20) : 0)));
}

/** color = the side that attacked, for ordinary weapons. */
export function markerIcon(m: Marker, opacity = 1, zoom = 1, color?: string): HTMLElement {
  const g = MARKER_GLYPH[m.type] ?? MARKER_GLYPH.other;
  const el = document.createElement("div");
  const px = Math.round(markerSize(m) * zoom);
  el.className = "mk-icon" + (m.type === "nuclear_strike" || m.type === "biological_attack" ? " super" : px >= 34 ? " big" : "");
  el.style.setProperty("--c", color ?? g.color);
  el.style.opacity = String(opacity);
  const n = Object.values(m.casualties ?? {}).reduce((a, b) => a + b, 0);
  el.innerHTML = glyph(m.type, px, color)
    + (n ? `<span class="mk-count" style="left:${Math.round(px * 0.72)}px">${n}</span>` : "");
  return el;
}

const OBJ_LETTER: Record<string, string> = { resource: "R", energy: "E", dam: "D", port: "P", rail_hub: "J", silo: "S", strait: "K", city: "C", refinery: "F", water: "W", factory: "M", other: "O" };

export function objectiveIcon(o: Objective): HTMLElement {
  const el = document.createElement("div");
  el.className = "obj-icon";
  const fill = o.status === "destroyed" ? "#777" : o.status === "damaged" ? "#d9822b" : "#f2c230";
  el.innerHTML = `<svg width="18" height="18" viewBox="0 0 18 18"><path d="M9 1 L17 9 L9 17 L1 9 Z" fill="${fill}" stroke="#333" stroke-width="1.2"/>`
    + `<text x="9" y="12.5" text-anchor="middle" font-size="8" font-weight="bold" font-family="sans-serif" fill="#222">${OBJ_LETTER[o.kind] ?? "O"}</text></svg>`;
  return el;
}
