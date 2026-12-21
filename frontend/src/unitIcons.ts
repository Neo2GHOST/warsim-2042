// Pictorial unit icons: simple silhouettes that say at a glance what stands on the map
// (three tanks in echelon = tank brigade, tank + APC = mechanized, soldiers = infantry, ...).
// Drawn white with a dark outline on a badge in the faction colour.

import type { Entity, Faction } from "./types";

export const UNIT_TYPES = [
  "armor", "mechanized", "motorized", "infantry", "marines", "airborne", "artillery", "rocket_artillery",
  "air_defense", "recon", "engineers", "hq", "supply", "partisans", "civilian", "ship", "air", "drone",
] as const;
export type UnitType = (typeof UNIT_TYPES)[number];

/** Unit type from an explicit field, else from the APP-6/2525C SIDC function code, else from kind. */
export function unitTypeOf(e: Entity, factions: Record<string, Faction>): UnitType {
  if (e.unit_type && (UNIT_TYPES as readonly string[]).includes(e.unit_type)) return e.unit_type as UnitType;
  if (e.kind === "ship") return "ship";
  if (e.kind === "air_group") return "air";
  if (e.kind === "drone_group") return "drone";
  if (e.kind === "convoy") return "supply";
  if (e.kind === "civilian_group") return "civilian";
  const s = (e.symbol ?? "").toUpperCase();
  const fn = s.slice(4, 10);
  const hq = s[10] === "A";
  let t: UnitType = "infantry";
  if (s[2] === "S") t = "ship";
  else if (s[2] === "A") t = fn.startsWith("MFQ") ? "drone" : "air";
  else if (hq) t = "hq";
  else if (fn.startsWith("UCA")) t = "armor";
  else if (fn.startsWith("UCIZ")) t = "mechanized";
  else if (fn.startsWith("UCIA")) t = "marines";
  else if (fn.startsWith("UCIL") || fn.startsWith("UCIM")) t = "motorized";
  else if (fn.startsWith("UCIA") || fn.startsWith("UCIO")) t = "airborne";
  else if (fn.startsWith("UCFR")) t = "rocket_artillery";
  else if (fn.startsWith("UCF")) t = "artillery";
  else if (fn.startsWith("UCD")) t = "air_defense";
  else if (fn.startsWith("UCR")) t = "recon";
  else if (fn.startsWith("UCE")) t = "engineers";
  else if (fn.startsWith("US")) t = "supply";
  if (t === "infantry" && factions[e.faction]?.kind === "nonstate") t = "partisans";
  return t;
}

// ------------------------------------------------------------------ primitives (local units, ~22 x 13)
const S = `fill="#fff" stroke="#1b1d21" stroke-width="1.1" stroke-linejoin="round"`;
const D = `fill="#1b1d21"`;

function g(x: number, y: number, k: number, body: string): string {
  return `<g transform="translate(${x} ${y}) scale(${k})">${body}</g>`;
}

const tank = (x: number, y: number, k = 1) => g(x, y, k,
  `<rect x="0" y="8" width="22" height="5.5" rx="2.75" ${S}/>`
  + `<circle cx="3" cy="10.75" r="1" ${D}/><circle cx="7.3" cy="10.75" r="1" ${D}/><circle cx="11.6" cy="10.75" r="1" ${D}/><circle cx="15.9" cy="10.75" r="1" ${D}/><circle cx="19.8" cy="10.75" r="1" ${D}/>`
  + `<path d="M1.5 8 L3.5 4.5 H18.5 L20.5 8 Z" ${S}/>`
  + `<path d="M6.5 4.5 L7.5 1 H14 L15 4.5 Z" ${S}/>`
  + `<rect x="14" y="1.9" width="10" height="1.6" ${S}/>`);

const apc = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M0.5 9.5 V4.5 L3 1.5 H17 L21.5 5 V9.5 Z" ${S}/>`
  + `<rect x="5" y="3" width="3" height="2" ${D}/><rect x="10" y="3" width="3" height="2" ${D}/>`
  + `<circle cx="4" cy="11" r="2.4" ${S}/><circle cx="11" cy="11" r="2.4" ${S}/><circle cx="18" cy="11" r="2.4" ${S}/>`);

const truck = (x: number, y: number, k = 1) => g(x, y, k,
  `<rect x="0.5" y="1" width="13" height="8.5" ${S}/>`
  + `<path d="M13.5 3.5 H18.5 L21.5 6.5 V9.5 H13.5 Z" ${S}/><rect x="16" y="4.5" width="2.6" height="2" ${D}/>`
  + `<circle cx="4.5" cy="11" r="2.3" ${S}/><circle cx="17.5" cy="11" r="2.3" ${S}/>`);

const soldier = (x: number, y: number, k = 1, rifle = true) => g(x, y, k,
  `<circle cx="4" cy="2.6" r="2.3" ${S}/>`
  + `<path d="M1 14 L1.7 6.5 Q4 5 6.3 6.5 L7 14 Z" ${S}/>`
  + (rifle ? `<path d="M6.8 13 L9.5 2.5" stroke="#1b1d21" stroke-width="1.6" stroke-linecap="round"/>` : ""));

const howitzer = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M3 10 L21.5 2" stroke="#1b1d21" stroke-width="3.6" stroke-linecap="round"/>`
  + `<path d="M3 10 L21.5 2" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>`
  + `<path d="M8 9.5 L1 13.5" stroke="#1b1d21" stroke-width="2.2" stroke-linecap="round"/>`
  + `<rect x="5" y="6.5" width="7" height="4" ${S}/>`
  + `<circle cx="8.5" cy="11" r="3.2" ${S}/><circle cx="8.5" cy="11" r="1" ${D}/>`);

const rocketTruck = (x: number, y: number, k = 1) => g(x, y, k,
  `<rect x="0.5" y="6" width="16" height="3.5" ${S}/>`
  + `<path d="M16.5 4 H20 L22.5 6.5 V9.5 H16.5 Z" ${S}/>`
  + `<path d="M2 6 L13 0.5 L15 3.5 L4 6 Z" ${S}/>`
  + `<path d="M5 4.6 L13.4 0.9 M6.5 5.3 L14.2 2.2" stroke="#1b1d21" stroke-width=".7"/>`
  + `<circle cx="4" cy="11" r="2.2" ${S}/><circle cx="10" cy="11" r="2.2" ${S}/><circle cx="19" cy="11" r="2.2" ${S}/>`);

const binoculars = (x: number, y: number, k = 1) => g(x, y, k,
  `<rect x="7" y="4" width="6" height="4" ${S}/>`
  + `<circle cx="5" cy="9" r="5" ${S}/><circle cx="15" cy="9" r="5" ${S}/>`
  + `<circle cx="5" cy="9" r="2.4" ${D}/><circle cx="15" cy="9" r="2.4" ${D}/>`
  + `<circle cx="4.2" cy="8.2" r=".8" fill="#fff"/><circle cx="14.2" cy="8.2" r=".8" fill="#fff"/>`);

const flag = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M2 15 V0.5" stroke="#1b1d21" stroke-width="1.6" stroke-linecap="round"/>`
  + `<path d="M2.5 1 H14 L11.5 4.5 L14 8 H2.5 Z" ${S}/>`);

const tent = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M0.5 11 L8 1 L15.5 11 Z" ${S}/><path d="M8 11 V5.5 L10.5 11" ${S}/>`);

const anchor = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M7 2.5 V13 M2 9 Q2.5 13.5 7 13.5 Q11.5 13.5 12 9 M4 5 H10" stroke="#fff" stroke-width="3.2" fill="none" stroke-linecap="round"/>`
  + `<path d="M7 2.5 V13 M2 9 Q2.5 13.5 7 13.5 Q11.5 13.5 12 9 M4 5 H10" stroke="#1b1d21" stroke-width="1.2" fill="none" stroke-linecap="round"/>`
  + `<circle cx="7" cy="2" r="1.6" ${S}/>`);

const parachute = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M0.5 6 Q7 -3 13.5 6 Z" ${S}/><path d="M0.5 6 L7 12 L13.5 6 M4.5 6 L7 12 L9.5 6" stroke="#1b1d21" stroke-width=".8" fill="none"/>`);

const radar = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M2 12 Q2 2 14 2" ${S}/><path d="M8 7 L17 1" stroke="#1b1d21" stroke-width="1.4"/><rect x="5" y="11" width="9" height="3" ${S}/>`);

const shovel = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M3 13 L11 3" stroke="#1b1d21" stroke-width="3.4" stroke-linecap="round"/><path d="M3 13 L11 3" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/>`
  + `<path d="M9.5 1.5 L14 0.5 L13 5 L10.5 5.5 Z" ${S}/><path d="M11 13 L3 3" stroke="#1b1d21" stroke-width="1.6"/>`);

const ship = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M0.5 7.5 H23.5 L20 12.5 H3 Z" ${S}/>`
  + `<rect x="7" y="3.5" width="8" height="4" ${S}/><rect x="10" y="0.5" width="2.5" height="3" ${S}/>`
  + `<path d="M15 5.5 H20.5" stroke="#1b1d21" stroke-width="1.4"/>`);

const jet = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M10 0.5 L11.5 5 L20 9.5 V11 L11.5 9.5 L11 13 L13.5 14.5 V15.5 L10 14.8 L6.5 15.5 V14.5 L9 13 L8.5 9.5 L0 11 V9.5 L8.5 5 Z" ${S}/>`);

const drone = (x: number, y: number, k = 1) => g(x, y, k,
  `<path d="M4 4 L16 12 M16 4 L4 12" stroke="#1b1d21" stroke-width="1.8"/>`
  + `<circle cx="4" cy="4" r="3.3" ${S}/><circle cx="16" cy="4" r="3.3" ${S}/><circle cx="4" cy="12" r="3.3" ${S}/><circle cx="16" cy="12" r="3.3" ${S}/>`
  + `<rect x="7.5" y="5.5" width="5" height="5" rx="1" ${S}/>`);

// ------------------------------------------------------------------ compositions in a 44 x 26 box
const PICTURES: Record<UnitType, () => string> = {
  armor: () => tank(17, 1, 0.78) + tank(10, 5.5, 0.86) + tank(2, 10.5, 0.95),
  mechanized: () => apc(18, 3, 0.9) + tank(3, 9.5, 0.98),
  motorized: () => truck(19, 4, 0.85) + apc(3, 9.5, 0.95),
  infantry: () => soldier(26, 2, 1.2) + soldier(17, 3, 1.25) + soldier(8, 4, 1.3),
  marines: () => soldier(24, 3, 1.25) + soldier(15, 4, 1.3) + anchor(2.5, 5, 1.2),
  airborne: () => parachute(2, 2, 1.2) + soldier(21, 3, 1.25) + soldier(29, 4, 1.25),
  artillery: () => howitzer(5, 0.5, 0.8) + howitzer(17, 8, 0.95),
  rocket_artillery: () => rocketTruck(15, 2, 0.85) + rocketTruck(4, 8.5, 0.95),
  air_defense: () => radar(2, 6, 1.15) + rocketTruck(17, 9, 0.85),
  recon: () => binoculars(3, 3, 1.25) + truck(25, 11, 0.68),
  engineers: () => shovel(4, 6, 1.2) + truck(21, 9, 0.85),
  hq: () => tent(18, 9, 1.4) + flag(6, 3, 1.3),
  supply: () => truck(19, 3, 0.9) + truck(4, 10, 0.95),
  partisans: () => soldier(26, 2, 1.2) + soldier(17, 3, 1.25) + soldier(8, 4, 1.3, false),
  civilian: () => soldier(25, 4, 1.15, false) + soldier(17, 3, 1.25, false) + soldier(9, 5, 1.1, false),
  ship: () => ship(9, 7, 1.15),
  air: () => jet(20, 2, 0.95) + jet(5, 6, 1.05),
  drone: () => drone(3, 2.5, 1.15) + drone(26, 9, 0.75),
};

const UNKNOWN_PICTURE = () =>
  `<text x="22" y="20" text-anchor="middle" font-size="19" font-weight="800" font-family="Segoe UI, sans-serif" fill="#fff" stroke="#1b1d21" stroke-width="1.2">?</text>`;

/** Icon of a contact (what a side believes): faded by confidence, dashed, "?" when the type is unknown. */
export function contactSvg(k: { name: string; unit_type?: string | null; echelon: string; faction?: string | null; confidence: number; is_false?: boolean },
                           factions: Record<string, Faction>, size: number, opts: { label: string; godView?: boolean }): string {
  const known = k.unit_type && (UNIT_TYPES as readonly string[]).includes(k.unit_type);
  const color = (k.faction && factions[k.faction]?.color) || "#888";
  const ech = ECHELON_MARK[k.echelon] ?? "";
  const w = 44, h = 26, top = 9, bottom = 9;
  const W = size, H = Math.round((size * (h + top + bottom)) / w);
  const pic = known ? PICTURES[k.unit_type as UnitType]() : UNKNOWN_PICTURE();
  const falseMark = opts.godView && k.is_false
    ? `<path d="M3 ${top + 2} L41 ${top + h - 2} M41 ${top + 2} L3 ${top + h - 2}" stroke="#b3261e" stroke-width="2"/>` : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${w} ${h + top + bottom}" opacity="${(0.35 + 0.6 * k.confidence).toFixed(2)}">`
    + (ech ? `<text x="22" y="7.5" text-anchor="middle" font-size="8" font-weight="700" font-family="Segoe UI, sans-serif" fill="#1b1d21" stroke="#fff" stroke-width="2.4" paint-order="stroke">${ech}</text>` : "")
    + `<rect x="1" y="${top + 0.5}" width="${w - 2}" height="${h - 1}" rx="5" fill="${color}" fill-opacity="0.75" stroke="#1b1d21" stroke-width="1.4" stroke-dasharray="3 2"/>`
    + `<g transform="translate(0 ${top})">${pic}</g>` + falseMark
    + `<text x="22" y="${top + h + 7.8}" text-anchor="middle" font-size="7" font-weight="700" font-family="Segoe UI, sans-serif" fill="#1b1d21" stroke="#fff" stroke-width="2.4" paint-order="stroke">${opts.label}</text>`
    + `</svg>`;
}

const ECHELON_MARK: Record<string, string> = {
  battalion: "II", regiment: "III", brigade: "X", division: "XX", corps: "XXX", army: "XXXX",
  army_group: "XXXXX", command: "★", fleet: "⚓",
};

function designation(name: string): string {
  const m = name.match(/^(\d+)/);
  if (m) return m[1];
  return name.split(/\s+/).filter((w) => /^[A-Z]/.test(w)).map((w) => w[0]).join("").slice(0, 3);
}

/** Pictorial icon as an SVG string. Badge 44 x 26 units plus echelon mark above and designation below. */
export function pictorialSvg(e: Entity, factions: Record<string, Faction>, size: number, own: boolean | null): string {
  const t = unitTypeOf(e, factions);
  const color = factions[e.faction]?.color ?? "#888";
  const destroyed = e.activity === "destroyed";
  const fill = destroyed ? "#8d8d8d" : color;
  // own forces: solid border; hostile/other forces in a faction view: dashed border
  const dash = own === false ? `stroke-dasharray="3 2"` : "";
  const ech = ECHELON_MARK[e.echelon] ?? "";
  const des = designation(e.name);
  const w = 44, h = 26, top = 9, bottom = 9;
  const W = size, H = Math.round((size * (h + top + bottom)) / w);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${w} ${h + top + bottom}">`
    + (ech ? `<text x="22" y="7.5" text-anchor="middle" font-size="8" font-weight="700" font-family="Segoe UI, sans-serif" fill="#1b1d21" stroke="#fff" stroke-width="2.4" paint-order="stroke">${ech}</text>` : "")
    + `<rect x="1" y="${top + 0.5}" width="${w - 2}" height="${h - 1}" rx="5" fill="${fill}" stroke="#1b1d21" stroke-width="1.4" ${dash}/>`
    + `<g transform="translate(0 ${top})">${PICTURES[t]()}</g>`
    + (destroyed ? `<path d="M3 ${top + 2} L41 ${top + h - 2}" stroke="#b3261e" stroke-width="2.4"/>` : "")
    + (des ? `<text x="22" y="${top + h + 7.8}" text-anchor="middle" font-size="7.5" font-weight="700" font-family="Segoe UI, sans-serif" fill="#1b1d21" stroke="#fff" stroke-width="2.4" paint-order="stroke">${des}</text>` : "")
    + `</svg>`;
}

export const UNIT_TYPE_LABEL: Record<UnitType, string> = {
  armor: "Tank / armour", mechanized: "Mechanized (tanks + APCs)", motorized: "Motorized (trucks + APCs)",
  infantry: "Infantry", marines: "Marines", airborne: "Airborne", artillery: "Artillery", rocket_artillery: "Rocket artillery",
  air_defense: "Air defence", recon: "Reconnaissance", engineers: "Engineers", hq: "Headquarters", supply: "Supply / convoy",
  partisans: "Partisans", civilian: "Civilians", ship: "Naval", air: "Aircraft", drone: "Drones",
};
