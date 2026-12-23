// Losses of an incident: small windows on the map with a line for each side, in its colour: 1 470 − 125 = 1 345.
import type { WorldState } from "./types";
import type { Sees } from "./story";
import { lossIcon, unitTypeOf, vehicleIcon, type LossIcon } from "./unitIcons";

/** A row as the engine writes it (backend/warsim/engine/toll.py). */
export type TollRow = { what: string; faction?: string | null; lost: number; was?: number; unit?: string; objective?: string; marker?: string; now?: string; gone?: boolean };
export type Toll = { pos: [number, number]; rows: TollRow[]; marker?: string };
type Line = { faction: string; icon: LossIcon; lost: number; was: number | null; suffix: string; title: string; text?: string; about?: boolean };
export type Window = { pos: [number, number]; at: number; lines: Line[] };

/** Days of older versions: only the number of the lost is known. */
export function oldRows(o: any, state: WorldState): TollRow[] {
  const rows: TollRow[] = Object.entries((o.unit_losses ?? {}) as Record<string, number>).filter(([, n]) => n > 0)
    .map(([unit, lost]) => ({ what: "men", faction: state.entities[unit]?.faction ?? null, unit, lost }));
  if (o.losses?.military) rows.push({ what: "men", faction: null, lost: o.losses.military });
  if (o.losses?.civilian) rows.push({ what: "civilians", faction: null, lost: o.losses.civilian, marker: o.marker });
  return rows;
}

const TITLE: Record<string, string> = { men: "soldiers", vehicles: "vehicles", supplies: "supplies in stock (1 = one brigade for a day)", days: "days of supplies", condition: "condition of the base", civilians: "civilians", person: "leader", building: "installation" };

function linesOf(rows: TollRow[], state: WorldState, sees: Sees): Line[] {
  const all = new Map<string, { line: Line; units: Map<string, { was: number; lost: number }> }>();
  for (const r of rows) {
    const e = r.unit ? state.entities[r.unit] : undefined, o = r.objective ? state.objectives[r.objective] : undefined;
    const own = !e || sees.unit(e), f = r.faction ?? "";
    const icon: LossIcon = r.what === "men" ? "soldier" : r.what === "civilians" ? "civilian" : r.what === "person" ? "person" : r.what === "building" || r.what === "condition" ? "building"
      : r.what === "vehicles" ? vehicleIcon(e ? unitTypeOf(e, state.factions) : null) : "crate";
    const single = r.what === "person" || r.what === "building" || r.what === "condition" || r.what === "days";   // no sums of these
    const key = `${f}|${r.what}|${icon}|${single ? r.unit ?? r.objective : ""}|${own}`;
    let x = all.get(key);
    if (!x) {
      x = { units: new Map(), line: { faction: f, icon, lost: 0, was: null, suffix: r.what === "condition" ? " %" : r.what === "days" ? " d" : "", title: TITLE[r.what] ?? r.what, about: !own } };
      if (r.what === "person") x.line.text = `${e?.name ?? "A leader"} killed`;
      if (r.what === "building") x.line.text = `${o?.name ?? "Installation"} ${r.now ?? "damaged"}`;
      all.set(key, x);
    }
    x.line.lost += r.lost;
    const id = r.unit ?? "", u = x.units.get(id);
    if (u) u.lost += r.lost;                                             // hit again: from the first number
    else x.units.set(id, { was: own && r.was !== undefined ? r.was : NaN, lost: r.lost });   // a side does not know the numbers of the others
  }
  return [...all.values()].map(({ line, units }) => {
    const was = [...units.values()].reduce((a, u) => a + u.was, 0);
    return { ...line, was: Number.isNaN(was) ? null : was };
  }).filter((l) => l.lost > 0).sort((a, b) => a.faction.localeCompare(b.faction));
}

/** Incidents of a scene at (almost) the same place share one window. */
export function gather(tolls: Toll[], due: (marker: string) => number, state: WorldState, sees: Sees): Window[] {
  const groups: { pos: [number, number]; at: number; rows: TollRow[] }[] = [];
  for (const t of tolls) {
    const at = t.marker ? due(t.marker) : due(""), near = groups.find((g) => Math.hypot(g.pos[0] - t.pos[0], (g.pos[1] - t.pos[1]) * 0.65) * 111 < 9);
    if (near) { near.rows.push(...t.rows); near.at = Math.max(near.at, at); }
    else groups.push({ pos: t.pos, at, rows: [...t.rows] });
  }
  return groups.map((g) => ({ pos: g.pos, at: Math.min(g.at, 1), lines: linesOf(g.rows, state, sees) })).filter((w) => w.lines.length);
}

const num = (n: number) => (n % 1 ? n.toFixed(1) : String(n)).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]!));

export function tollElement(w: Window, state: WorldState): HTMLElement {
  const el = document.createElement("div");
  el.className = "toll";
  const sides = [...new Set(w.lines.map((l) => l.faction))];
  el.innerHTML = `<div class="toll-box">${sides.map((f) => `<div class="toll-side" style="--c:${state.factions[f]?.color ?? "#5c6470"}">${
    w.lines.filter((l) => l.faction === f).map((l) => {
      const lost = l.about && l.lost >= 20 ? Math.round(l.lost / 10) * 10 : l.lost, left = l.was === null ? null : Math.max(0, Math.round((l.was - l.lost) * 10) / 10);
      const sum = l.text ? `<b>${esc(l.text)}</b>` : left === null ? `<b>−${l.about ? "~" : ""}${num(lost)}${l.suffix}</b>` : `${num(l.was!)}<b class="mid">−${num(lost)}</b>= ${num(left)}${l.suffix}`;
      return `<div title="${esc(l.title)}">${lossIcon(l.icon)}<span>${sum}</span></div>`;
    }).join("")}</div>`).join("")}</div>`;
  return el;
}
