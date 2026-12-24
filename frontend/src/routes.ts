// How the lines of attacks and flights look. The line itself always has the colour of the side that acts; the kind of the action
// shows in the pattern and the width. Black and lime belong to the weapons of mass destruction and are used nowhere else.
import { impactOf, shotOf } from "./effects";
import type { Marker } from "./types";

type G = CanvasRenderingContext2D;
export type Route = { label: string; width: number; dash?: number[]; over?: string; overDash?: number[] };   // lengths in pixels

export const ROUTES = {
  missile: { label: "missile", width: 4 },
  aircraft: { label: "air strike", width: 3, dash: [20, 9] },
  drone: { label: "drones", width: 3.4, dash: [0, 8] },
  shells: { label: "artillery", width: 5, dash: [6, 6] },
  scan: { label: "reconnaissance flight", width: 2.4, dash: [16, 7, 0, 7] },
  nuclear: { label: "nuclear weapon", width: 8, over: "#0b0b0d", overDash: [20, 14] },
  biological: { label: "biological weapon", width: 8, over: "#c8ff1f", overDash: [0, 13] },
  other: { label: "ships, refugees and others", width: 2.4, dash: [7, 7] },
} satisfies Record<string, Route>;

export function routeOf(m: Marker): Route {
  const s = shotOf(m);
  if (!s) return ROUTES.other;
  if (s === "nuclear" || s === "biological") return ROUTES[s];
  if (impactOf(m, s) === "scan") return ROUTES.scan;
  return s === "medium" || s === "long" ? ROUTES.missile : ROUTES[s];
}

/** Draws the line without its arrow heads; run = pixels the pattern has moved. */
export function strokeRoute(g: G, path: Path2D, r: Route, color: string, opacity: number, run: number) {
  const line = (style: string, width: number, dash: number[] = [], alpha = opacity) => {
    g.globalAlpha = alpha; g.setLineDash(dash); g.lineDashOffset = -run;
    g.lineCap = dash.includes(0) ? "round" : "butt";   // dashes of no length are dots
    g.strokeStyle = style; g.lineWidth = width; g.stroke(path);
  };
  g.save();
  g.lineJoin = "round";
  line("#fff", r.width + 3, [], opacity * 0.8);
  line(color, r.width, r.dash);
  if (r.over) {
    if (r.over !== ROUTES.nuclear.over) line("#0b0b0d", r.width * 0.9, r.overDash);   // a dark rim, readable on every colour
    line(r.over, r.width * 0.55, r.overDash);
  }
  g.restore();
}

/** An arrow head at the origin that points towards +x. */
export function arrowHead(g: G, r: Route, color: string) {
  const a = 4.5 + r.width * 1.35;
  g.beginPath(); g.moveTo(a, 0); g.lineTo(-a * 0.8, -a * 0.85); g.lineTo(-a * 0.35, 0); g.lineTo(-a * 0.8, a * 0.85); g.closePath();
  g.lineJoin = "round";
  g.strokeStyle = "#fff"; g.lineWidth = r.over ? 5 : 2.5; g.stroke();
  if (r.over) { g.strokeStyle = "#0b0b0d"; g.lineWidth = 2.5; g.stroke(); }
  g.fillStyle = color; g.fill();
}
