// Weapons in flight and what they do where they land, drawn on the canvas over the map.
import type { Marker } from "./types";

export type Shot = "medium" | "long" | "nuclear" | "biological" | "shells" | "aircraft" | "drone";
export type Impact = "blast" | "big blast" | "nuclear" | "gas" | "shells" | "stopped" | "missed" | "scan";

const FLYING: Record<string, Shot> = { missile_strike: "medium", nuclear_strike: "nuclear", biological_attack: "biological", artillery_fire: "shells", air_sortie: "aircraft", drone_activity: "drone" };
export const isMissile = (s: Shot) => s === "medium" || s === "long" || s === "nuclear" || s === "biological";

/** What flies along the line of a marker; null = nothing (refugees, ships). */
export function shotOf(m: Marker): Shot | null {
  const s = FLYING[m.type];
  if (!s || !m.path || m.path.length < 2) return null;
  const a = m.path[0], b = m.path[m.path.length - 1];
  const km = Math.hypot((a[0] - b[0]) * 111.2, (a[1] - b[1]) * 111.2 * Math.cos((a[0] * Math.PI) / 180));
  return s === "medium" && km > 450 ? "long" : s;
}

export function impactOf(m: Marker, s: Shot): Impact {
  const t = `${m.label} ${m.description ?? ""}`.toLowerCase();
  if (s === "nuclear") return "nuclear";
  if (s === "biological") return "gas";
  if (/intercept|was stopped|shot down/.test(t)) return "stopped";
  if (/reconnaissance|photograph/.test(t) && !/^attack/i.test(m.label)) return "scan";
  if (/without effect|no target was there|missed/.test(t)) return "missed";
  return s === "shells" ? "shells" : s === "long" ? "big blast" : "blast";
}

type G = CanvasRenderingContext2D;
const TAU = Math.PI * 2;
const rnd = (i: number) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };   // the same at every redraw
const clamp = (x: number) => Math.max(0, Math.min(1, x));

function ball(g: G, x: number, y: number, r: number, stops: [number, string][]) {
  if (r <= 0) return;
  const c = g.createRadialGradient(x, y, 0, x, y, r);
  stops.forEach(([o, s]) => c.addColorStop(o, s));
  g.fillStyle = c; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
}

/** The weapon itself in the colour of its side, its nose towards +x. t = seconds, for the flicker of the flame. */
export function drawShot(g: G, s: Shot, x: number, y: number, angle: number, k: number, t: number, side: string) {
  g.save();
  g.translate(x, y); g.rotate(angle);
  g.lineJoin = "round"; g.strokeStyle = "#1b1d21"; g.lineWidth = 1.2;
  if (isMissile(s)) {
    const z = { medium: 0.95, long: 1.25, nuclear: 1.6, biological: 1.35 }[s as "medium"] * (0.85 + 0.35 * Math.sin(Math.PI * k));   // larger high above the ground
    g.scale(z, z);
    const f = 15 + 6 * Math.sin(t * 60) + 4 * Math.sin(t * 97);
    const flame = g.createLinearGradient(-14, 0, -14 - f, 0);
    flame.addColorStop(0, "#fff"); flame.addColorStop(0.3, "#ffe27a"); flame.addColorStop(0.7, "#ff7a1a"); flame.addColorStop(1, "#ff3a0000");
    g.fillStyle = flame; g.beginPath(); g.moveTo(-14, -3.4); g.quadraticCurveTo(-14 - f * 0.5, -5, -14 - f, 0); g.quadraticCurveTo(-14 - f * 0.5, 5, -14, 3.4); g.fill();
    const fin = { medium: side, long: side, nuclear: "#e0a800", biological: "#5e9c00" }[s as "medium"];
    g.fillStyle = fin;
    g.beginPath(); g.moveTo(-7, -3); g.lineTo(-15, -9); g.lineTo(-13.5, -2); g.lineTo(-13.5, 2); g.lineTo(-15, 9); g.lineTo(-7, 3); g.closePath(); g.fill(); g.stroke();
    if (s === "medium") { g.beginPath(); g.moveTo(4, -3); g.lineTo(-1, -7); g.lineTo(-2, 0); g.lineTo(-1, 7); g.lineTo(4, 3); g.closePath(); g.fill(); g.stroke(); }
    const len = s === "long" ? 5 : 0;
    g.fillStyle = s === "nuclear" ? "#2a2d33" : "#eceff3";
    g.beginPath(); g.moveTo(-14, -3.6); g.lineTo(9 + len, -3.6); g.quadraticCurveTo(16 + len, -2.6, 20 + len, 0); g.quadraticCurveTo(16 + len, 2.6, 9 + len, 3.6); g.lineTo(-14, 3.6); g.closePath(); g.fill(); g.stroke();
    g.fillStyle = fin;
    g.beginPath(); g.moveTo(9 + len, -3.6); g.quadraticCurveTo(16 + len, -2.6, 20 + len, 0); g.quadraticCurveTo(16 + len, 2.6, 9 + len, 3.6); g.closePath(); g.fill(); g.stroke();
    g.fillRect(-9, -3, 2.6, 6);
    if (s === "nuclear") for (let i = 0; i < 3; i++) { g.beginPath(); g.moveTo(1, 0); g.arc(1, 0, 3.1, (i * TAU) / 3 - 0.5, (i * TAU) / 3 + 0.5); g.fill(); }
    if (s === "biological") for (let i = 0; i < 3; i++) { g.beginPath(); g.arc(1 + 1.7 * Math.cos((i * TAU) / 3), 1.7 * Math.sin((i * TAU) / 3), 1.3, 0, TAU); g.fill(); }
  } else if (s === "shells") {
    for (let i = 0; i < 3; i++) {
      const d = -i * 13, w = (i - 1) * 4;
      const c = g.createLinearGradient(d, 0, d - 16, 0); c.addColorStop(0, "#fff3b0"); c.addColorStop(1, "#ff8a0000");
      g.strokeStyle = c; g.lineWidth = 4; g.beginPath(); g.moveTo(d, w); g.lineTo(d - 16, w); g.stroke();
      g.fillStyle = "#3a2a10"; g.beginPath(); g.ellipse(d + 1, w, 4.2, 2.3, 0, 0, TAU); g.fill();
    }
  } else if (s === "aircraft") {
    g.scale(1.15, 1.15);
    g.strokeStyle = "#ffffffb0"; g.lineWidth = 1.6;
    for (const q of [-2, 2]) { g.beginPath(); g.moveTo(-13, q); g.lineTo(-38, q); g.stroke(); }
    g.fillStyle = side; g.strokeStyle = "#fff"; g.lineWidth = 1.2;
    g.beginPath(); g.moveTo(17, 0); g.lineTo(9, -2.4); g.lineTo(3, -2.8); g.lineTo(-7, -13); g.lineTo(-10, -13); g.lineTo(-6, -3); g.lineTo(-11, -2.6); g.lineTo(-15, -7); g.lineTo(-17, -7); g.lineTo(-15, 0);
    g.lineTo(-17, 7); g.lineTo(-15, 7); g.lineTo(-11, 2.6); g.lineTo(-6, 3); g.lineTo(-10, 13); g.lineTo(-7, 13); g.lineTo(3, 2.8); g.lineTo(9, 2.4); g.closePath(); g.fill(); g.stroke();
  } else {
    g.fillStyle = side; g.strokeStyle = "#fff";
    g.beginPath(); g.moveTo(12, 0); g.lineTo(4, -2); g.lineTo(3, -14); g.lineTo(-1, -14); g.lineTo(-2, -2); g.lineTo(-9, -1.5); g.lineTo(-10, -5); g.lineTo(-13, -5); g.lineTo(-12, 0);
    g.lineTo(-13, 5); g.lineTo(-10, 5); g.lineTo(-9, 1.5); g.lineTo(-2, 2); g.lineTo(-1, 14); g.lineTo(3, 14); g.lineTo(4, 2); g.closePath(); g.fill(); g.stroke();
    g.strokeStyle = "#1b1d21c0"; g.lineWidth = 1.4; g.beginPath(); g.moveTo(-14, -6 * Math.sin(t * 70)); g.lineTo(-14, 6 * Math.sin(t * 70)); g.stroke();
  }
  g.restore();
}

/** Smoke of the engine: puffs that stay behind, grow and fade. at(q) = point on the way for q = 0-1. */
export function drawSmoke(g: G, at: (q: number) => { x: number; y: number }, k: number, green: boolean) {
  for (let i = 0; i <= 60; i++) {
    const q = i / 60, age = k - q;
    if (age < 0.012 || age > 0.42) continue;
    const p = at(q), a = 1 - age / 0.42;
    g.globalAlpha = 0.5 * a;
    g.fillStyle = green ? "#cfe0a8" : "#e9e9ec";
    g.beginPath(); g.arc(p.x + (rnd(i) - 0.5) * 9 * (1 - a), p.y + (rnd(i + 99) - 0.5) * 9 * (1 - a), 2.5 + 8 * (1 - a), 0, TAU); g.fill();
  }
  g.globalAlpha = 1;
}

function blast(g: G, x: number, y: number, k: number, r: number, seed: number) {
  const out = 1 - Math.pow(1 - k, 3), rest = 1 - k;
  for (let i = 0; i < 9; i++) {   // smoke
    const a = rnd(seed + i) * TAU, d = r * 0.75 * out * (0.4 + 0.6 * rnd(seed + i + 20));
    g.globalAlpha = 0.55 * rest; g.fillStyle = i % 2 ? "#4a4643" : "#7a736c";
    g.beginPath(); g.arc(x + Math.cos(a) * d, y + Math.sin(a) * d - r * 0.5 * k, r * (0.16 + 0.3 * out), 0, TAU); g.fill();
  }
  g.globalAlpha = clamp(1.6 * (1 - k * 1.5));
  ball(g, x, y, r * (0.3 + 0.7 * out), [[0, "#fff"], [0.3, "#ffe98a"], [0.65, "#ff8a1f"], [1, "#d6320000"]]);
  g.globalAlpha = 0.8 * rest; g.strokeStyle = "#fff"; g.lineWidth = 3 * rest + 0.5;
  g.beginPath(); g.arc(x, y, r * 1.55 * out, 0, TAU); g.stroke();
  for (let i = 0; i < 14; i++) {   // splinters
    const a = rnd(seed + i + 40) * TAU, d = r * (0.6 + 1.2 * rnd(seed + i + 60)) * out;
    g.globalAlpha = rest; g.strokeStyle = i % 3 ? "#ffb347" : "#3b2a1a"; g.lineWidth = 2;
    g.beginPath(); g.moveTo(x + Math.cos(a) * d * 0.8, y + Math.sin(a) * d * 0.8); g.lineTo(x + Math.cos(a) * d, y + Math.sin(a) * d); g.stroke();
  }
}

/** The effect of a hit; k = 0-1. area = radius of the contaminated ground in pixels. */
export function drawImpact(g: G, kind: Impact, x: number, y: number, k: number, area: number, seed: number, calm: boolean, side: string) {
  if (k <= 0 || k >= 1) return;
  g.save();
  const rest = 1 - k, out = 1 - Math.pow(1 - k, 3);
  if (kind === "blast") blast(g, x, y, k, 34, seed);
  else if (kind === "big blast") { blast(g, x, y, k, 50, seed); if (k > 0.12) blast(g, x + 20, y - 12, (k - 0.12) / 0.88, 28, seed + 7); }
  else if (kind === "shells") for (let i = 0; i < 6; i++) {
    const q = (k - i * 0.1) / 0.45;
    if (q > 0 && q < 1) blast(g, x + (rnd(seed + i) - 0.5) * 62, y + (rnd(seed + i + 9) - 0.5) * 46, q, 17, seed + i * 5);
  } else if (kind === "missed") {   // only earth is thrown up
    for (let i = 0; i < 12; i++) {
      const a = -Math.PI / 2 + (rnd(seed + i) - 0.5) * 2.2, d = 34 * out * (0.4 + 0.6 * rnd(seed + i + 5));
      g.globalAlpha = 0.7 * rest; g.fillStyle = i % 2 ? "#8a7457" : "#a8967c";
      g.beginPath(); g.arc(x + Math.cos(a) * d, y + Math.sin(a) * d + 26 * k * k, 3 + 7 * out, 0, TAU); g.fill();
    }
  } else if (kind === "stopped") {   // burst in the air
    g.globalAlpha = clamp(1.5 * rest); ball(g, x, y, 24 * out, [[0, "#fff"], [0.5, "#fff2b0"], [1, "#ffb34700"]]);
    for (let i = 0; i < 10; i++) {
      const a = rnd(seed + i) * TAU, d = 40 * out * (0.4 + 0.6 * rnd(seed + i + 3));
      g.globalAlpha = rest; g.fillStyle = "#4a4643"; g.fillRect(x + Math.cos(a) * d - 1.5, y + Math.sin(a) * d + 30 * k * k, 3.5, 3.5);
    }
  } else if (kind === "scan") {
    for (const d of [0, 0.25]) {
      const q = clamp((k - d) / 0.75);
      g.globalAlpha = 0.9 * (1 - q); g.strokeStyle = side; g.lineWidth = 3; g.setLineDash([7, 5]);
      if (q > 0) { g.beginPath(); g.arc(x, y, 12 + 44 * q, 0, TAU); g.stroke(); }
    }
  } else if (kind === "gas") {
    if (k < 0.3) blast(g, x, y, k / 0.3, 20, seed);
    const r = Math.max(46, Math.min(170, area));
    for (let i = 0; i < 26; i++) {
      const a = rnd(seed + i) * TAU + k * 0.8, d = r * 0.8 * out * Math.sqrt(rnd(seed + i + 30));
      g.globalAlpha = 0.34 * clamp(k * 6) * clamp(rest * 2.2);
      ball(g, x + Math.cos(a) * d, y + Math.sin(a) * d, r * (0.14 + 0.26 * out), [[0, i % 2 ? "#a6d51c" : "#6fa800"], [1, "#7ab80000"]]);
    }
  } else {   // nuclear: flash, shock wave, fireball that rises into a mushroom cloud, fallout
    const r = Math.max(60, Math.min(190, area)), f = clamp(k / 0.5), up = r * 0.95 * (1 - Math.pow(1 - f, 2)), fade = clamp(rest * 3);
    if (!calm && k < 0.16) { g.globalAlpha = 0.9 * (1 - k / 0.16); ball(g, x, y, r * 4, [[0, "#fff"], [0.4, "#fffbe0"], [1, "#fff6c000"]]); }
    g.globalAlpha = 0.35 * fade * f; ball(g, x, y, r * 1.1, [[0, "#e0a800"], [0.7, "#e0a80090"], [1, "#e0a80000"]]);
    for (const [d, w] of [[0, 6], [0.1, 3]]) { const q = clamp((k - d) / 0.6); if (q > 0 && q < 1) { g.globalAlpha = 0.85 * (1 - q); g.strokeStyle = "#fff"; g.lineWidth = w; g.beginPath(); g.ellipse(x, y, r * 2.1 * q, r * 1.5 * q, 0, 0, TAU); g.stroke(); } }
    g.globalAlpha = fade;
    const s = r * 0.13, stem = g.createLinearGradient(x, y, x, y - up);
    stem.addColorStop(0, "#6b4a35"); stem.addColorStop(0.5, "#b0602c"); stem.addColorStop(1, "#ffb04a");
    g.fillStyle = stem; g.beginPath(); g.moveTo(x - s * 2, y); g.quadraticCurveTo(x - s * 0.5, y - up * 0.3, x - s, y - up); g.lineTo(x + s, y - up); g.quadraticCurveTo(x + s * 0.5, y - up * 0.3, x + s * 2, y); g.fill();
    const cap = r * (0.2 + 0.32 * f), hot = clamp(1 - k * 1.5);
    for (let i = 0; i < 16; i++) {
      const a = (i / 16) * TAU, cx = x + Math.cos(a) * cap * 0.85, cy = y - up + Math.sin(a) * cap * 0.36;
      ball(g, cx, cy, cap * (0.42 + 0.1 * rnd(seed + i)), [[0, hot > 0.4 ? "#ffd27a" : "#c98a5a"], [0.6, hot > 0.4 ? "#e8672a" : "#8c6a55"], [1, "#5a453900"]]);
    }
    ball(g, x, y - up, cap * 0.8, [[0, hot > 0.15 ? "#fffbe0" : "#d9a27a"], [0.6, "#ff9a3c"], [1, "#e8672a00"]]);
    for (let i = 0; i < 12; i++) { const a = (i / 12) * TAU; ball(g, x + Math.cos(a) * r * 0.55 * out, y + Math.sin(a) * r * 0.16 * out, r * 0.17, [[0, "#9a8470c0"], [1, "#9a847000"]]); }
  }
  g.restore();
}
