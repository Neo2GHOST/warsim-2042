// The way of a unit as a smooth line. The program moves units from hexagon to hexagon, so the raw way is a zigzag even where the unit goes straight.
type Pt = [number, number];   // [lat, lon]

const TOLERANCE = 15;   // km: the zigzag of the hexagons (17 km from centre to centre) lies within this strip
const STEP = 3, ROUND = 11;   // km: spacing of the points of the curve, width of the rounding of the turns
const done = new WeakMap<Pt[], Pt[]>();

/** Drops the points that lie within the tolerance of the straight line (Douglas-Peucker). */
function straighten(p: Pt[], tol: number): Pt[] {
  if (p.length < 3) return p;
  const [a, b] = [p[0], p[p.length - 1]], dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
  let far = 0, at = 0;
  for (let i = 1; i < p.length - 1; i++) {
    const t = l2 ? Math.max(0, Math.min(1, ((p[i][0] - a[0]) * dx + (p[i][1] - a[1]) * dy) / l2)) : 0;
    const d = Math.hypot(p[i][0] - a[0] - t * dx, p[i][1] - a[1] - t * dy);
    if (d > far) { far = d; at = i; }
  }
  if (far <= tol) return [a, b];
  return [...straighten(p.slice(0, at + 1), tol).slice(0, -1), ...straighten(p.slice(at), tol)];
}

/** Points at even distances along the line. */
function even(p: Pt[], n: number, total: number): Pt[] {
  const out: Pt[] = [p[0]];
  let i = 1, gone = 0;
  for (let k = 1; k < n; k++) {
    const want = (total * k) / n;
    let d = Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]);
    while (i < p.length - 1 && gone + d < want) { gone += d; i++; d = Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]); }
    const f = d ? Math.min(1, (want - gone) / d) : 0;
    out.push([p[i - 1][0] + (p[i][0] - p[i - 1][0]) * f, p[i - 1][1] + (p[i][1] - p[i - 1][1]) * f]);
  }
  return [...out, p[p.length - 1]];
}

/** First the straight parts are found, then the turns between them are rounded. Both ends stay where they are. */
export function smoothWay(pts: Pt[]): Pt[] {
  if (pts.length < 3) return pts;
  const known = done.get(pts);
  if (known) return known;
  const ky = 111.2, kx = 111.2 * Math.cos((pts[0][0] * Math.PI) / 180);
  const line = straighten(pts.map(([la, lo]): Pt => [la * ky, lo * kx]), TOLERANCE);
  const total = line.slice(1).reduce((s, q, i) => s + Math.hypot(q[0] - line[i][0], q[1] - line[i][1]), 0);
  let out = [pts[0], pts[pts.length - 1]];
  if (line.length > 2 && total > 0) {
    const n = Math.max(32, Math.min(400, Math.round(total / STEP))), p = even(line, n, total);
    const sigma = Math.min(ROUND, total / 5.5) / (total / n), r = Math.min(n, Math.ceil(3 * sigma));
    // beyond the ends the line goes on as its mirror image, so that the ends do not move
    const q = (i: number): Pt => (i < 0 ? [2 * p[0][0] - p[-i][0], 2 * p[0][1] - p[-i][1]] : i > n ? [2 * p[n][0] - p[2 * n - i][0], 2 * p[n][1] - p[2 * n - i][1]] : p[i]);
    out = p.map((_, i): Pt => {
      let x = 0, y = 0, w = 0;
      for (let j = -r; j <= r; j++) { const g = Math.exp(-(j * j) / (2 * sigma * sigma)), c = q(i + j); x += g * c[0]; y += g * c[1]; w += g; }
      return [x / w / ky, y / w / kx];
    });
    out[0] = pts[0]; out[n] = pts[pts.length - 1];
  }
  done.set(pts, out);
  return out;
}
