"""Draw the title picture docs/images/title.png from the real map, borders and units of the game.

  .venv/Scripts/python tools/title_image.py [--chrome path]     (PYTHONPATH=backend; needs frontend/node_modules and Chrome or Edge)
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import tempfile
from pathlib import Path

import h3

from warsim import PROJECT_ROOT
from warsim.core.world import get_world
from warsim.scenario import build_initial_state, load_yaml

W, H, BAND = 1920, 1080, 806            # picture; the storyline starts at BAND
LON0, LAT0, PX = 24.6, 53.1, 75.8       # north-west corner of the map, pixels per degree of longitude
INK, PAPER, YELLOW, BLUE, RED = "#0d131d", "#f1ecdf", "#ffc83d", "#4a90f0", "#e2564a"
BROWSERS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]


def merc(lat: float) -> float:
    return math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def xy(lat: float, lon: float) -> tuple[float, float]:
    return (lon - LON0) * PX, (merc(LAT0) - merc(lat)) * PX


def mix(a: str, b: str, t: float) -> str:
    p, q = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#%02x%02x%02x" % tuple(round(u + (v - u) * t) for u, v in zip(p, q))


def poly(points: list[tuple[float, float]]) -> str:
    return "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in points)


def map_svg(st, world) -> str:
    """Cells tinted by their state and lit by the height, borders, the front line."""
    cells, front, borders = [], [], []
    raw = json.loads((PROJECT_ROOT / "world" / "world.json").read_text(encoding="utf-8"))
    for cell, elev, terrain in zip(raw["cells"], raw["elev_m"], raw["terrain"]):
        ring = [xy(*p) for p in h3.cell_to_boundary(cell)]
        if all(x < -20 or x > W + 20 or y < -20 or y > BAND + 60 for x, y in ring):
            continue
        owner = st.owner.get(cell)
        if not owner:
            color = "#0c2236"
        else:
            strong = owner in ("DNU", "EDR")
            base = {"DNU": "#2f6fc4", "EDR": "#b93e35"}.get(owner, st.factions[owner].color)
            color = mix("#141c28", base, 0.55 if strong else 0.24)
            color = mix(color, "#ffffff" if elev > 160 else "#000000", min(0.13, abs(elev - 160) / 2600))
            if terrain == 1:
                color = "#0c2236"
        cells.append(f'<path d="{poly(ring)}Z" fill="{color}" stroke="{color}" stroke-width=".6"/>')
        if owner:
            for n in h3.grid_disk(cell, 1):
                other = st.owner.get(n)
                if n <= cell or not other or other == owner:
                    continue
                edge = poly([xy(*p) for p in h3.directed_edge_to_boundary(h3.cells_to_directed_edge(cell, n))])
                (front if {owner, other} == {"DNU", "EDR"} else borders).append(edge)
    f = "".join(front)
    return ("".join(cells) + f'<path d="{"".join(borders)}" stroke="#c9d3e0" stroke-opacity=".38" stroke-width="1.6" fill="none"/>'
            + f'<path d="{f}" stroke="{YELLOW}" stroke-width="13" stroke-opacity=".28" fill="none" stroke-linecap="round" filter="url(#glow)"/>'
            + f'<path d="{f}" stroke="#fff3cf" stroke-width="4" fill="none" stroke-linecap="round"/>')


def units_svg(st, taken: list[tuple[float, float, float, float]]) -> str:
    """Icons of the game for units of the two sides, thinned out so that they do not cover each other or the texts."""
    chosen, spots = [], []
    order = ["armor", "rocket_artillery", "mechanized", "air_defense", "strike_aircraft", "missile_medium", "artillery", "motorized", "infantry", "supply"]
    kind = lambda e: e.unit_type or ("artillery" if "Artillery" in e.name else "infantry")
    units = [e for e in st.entities.values() if e.kind == "unit" and e.faction in ("DNU", "EDR") and kind(e) in order]
    for e in sorted(units, key=lambda e: order.index(kind(e))):
        x, y = xy(e.position.lat, e.position.lon)
        if not 30 < x < W - 30 or not 250 < y < BAND - 70 or any(abs(x - a) < 66 and abs(y - b) < 50 for a, b in spots) or any(l - 34 < x < r + 34 and t - 26 < y < b + 26 for l, t, r, b in taken):
            continue
        spots.append((x, y))
        chosen.append((json.loads(e.model_dump_json()), x, y))
    js = ('import {pictorialSvg} from "./src/unitIcons";'
          f'const f={json.dumps({k: {"color": v} for k, v in (("DNU", "#3b7dd8"), ("EDR", "#d04a3e"))})};'
          f'console.log(JSON.stringify({json.dumps([c[0] for c in chosen])}.map((e:any)=>pictorialSvg({{...e,name:"",echelon:"none"}},f as any,58,null))))')
    front = PROJECT_ROOT / "frontend"
    out = subprocess.run(["node", str(front / "node_modules/esbuild/bin/esbuild"), "--bundle", "--format=esm", "--loader=ts"],
                         input=js, cwd=front, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    icons = json.loads(subprocess.run(["node", "--input-type=module", "-"], input=out, capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    return "".join(f'<g transform="translate({x - 29:.0f} {y - 29:.0f})">{svg}</g>' for svg, (_, x, y) in zip(icons, chosen))


def arrow(points: list[tuple[float, float]], color: str, w0: float, w1: float) -> str:
    """A staff-map arrow along a quadratic curve through three places, widening towards the head."""
    (x0, y0), (cx, cy), (x1, y1) = [xy(*p) for p in points]
    left, right = [], []
    for i in range(25):
        t = i / 24
        x, y = (1 - t) ** 2 * x0 + 2 * t * (1 - t) * cx + t * t * x1, (1 - t) ** 2 * y0 + 2 * t * (1 - t) * cy + t * t * y1
        dx, dy = 2 * (1 - t) * (cx - x0) + 2 * t * (x1 - cx), 2 * (1 - t) * (cy - y0) + 2 * t * (y1 - cy)
        n = math.hypot(dx, dy)
        w = (w0 + (w1 - w0) * t) / 2
        left.append((x - dy / n * w, y + dx / n * w))
        right.append((x + dy / n * w, y - dx / n * w))
    ux, uy = dx / n, dy / n
    head = [(x - uy * w1 * 1.15, y + ux * w1 * 1.15), (x + ux * w1 * 1.7, y + uy * w1 * 1.7), (x + uy * w1 * 1.15, y - ux * w1 * 1.15)]
    return f'<path d="{poly(left + head + right[::-1])}Z" fill="{color}" fill-opacity=".9" stroke="{PAPER}" stroke-width="2.5" stroke-linejoin="round"/>'


def page(st, world) -> str:
    cards = [(56, 306, 436, 604), (1484, 306, 1864, 604), (740, 40, 1280, 236), (40, 30, 700, 236)]
    labels = [(985, 292, "General offensive"), (905, 708, "Counterattack"), (1352, 464, "Strike the rear")]
    cards += [(x - 100, y - 24, x + 100, y + 6) for x, y, _ in labels] + [(640, 360, 730, 455), (730, 345, 900, 405), (880, 300, 1140, 350)]   # texts and the red arrow
    label = lambda x, y, text, a="middle": (f'<text x="{x}" y="{y}" text-anchor="{a}" class="lab">{text}</text>')
    ax, ay = xy(48.75, 34.2)
    bx, by = xy(49.6, 42.4)
    # storyline
    y, fork = 946, 900
    dots = "".join(f'<circle cx="{x}" cy="{y}" r="6" fill="{PAPER}"/>' for x in range(96, fork - 40, 67))
    old = "".join(f'<circle cx="{x}" cy="{y + 62}" r="5" fill="#66728a"/>' for x in range(1090, 1860, 67))
    new = "".join(f'<circle cx="{x}" cy="{y - 62}" r="7" fill="{YELLOW}"/>' for x in range(1090, 1860, 67))
    return f'''<!doctype html><meta charset="utf-8"><style>
*{{margin:0;box-sizing:border-box}} body{{width:{W}px;height:{H}px;background:{INK};color:{PAPER};font-family:"Segoe UI",sans-serif;position:relative;overflow:hidden}}
svg.bg{{position:absolute;inset:0}} .lab{{font:600 25px Bahnschrift;fill:#fff;stroke:{INK};stroke-width:7px;paint-order:stroke;stroke-linejoin:round}}
h1{{position:absolute;left:56px;top:34px;font:700 108px/1 Bahnschrift;font-stretch:condensed;letter-spacing:1px;white-space:nowrap}}
.tag{{position:absolute;left:60px;top:150px;font-size:28px;line-height:1.36;white-space:nowrap}}
.card{{position:absolute;background:{INK}f0;border-radius:10px;padding:20px 24px;font-size:25px;line-height:1.34}}
.card h2{{font:700 34px/1.1 Bahnschrift;margin-bottom:10px}} .card b{{color:#fff}}
.side{{width:380px;top:306px}} .fiction{{position:absolute;right:56px;top:40px;font-size:21px;color:#c6ccd6}}
.you{{position:absolute;left:56px;top:836px;font:700 46px/1.05 Bahnschrift;color:{YELLOW}}}
.what{{position:absolute;left:58px;top:990px;width:800px;font-size:25px;line-height:1.35}}
</style>
<svg class="bg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs><filter id="glow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="7"/></filter>
<linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{INK}" stop-opacity="0"/><stop offset="1" stop-color="{INK}"/></linearGradient>
<linearGradient id="top" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{INK}" stop-opacity=".88"/><stop offset="1" stop-color="{INK}" stop-opacity="0"/></linearGradient>
<marker id="r" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0,0L10,5L0,10z" fill="{PAPER}"/></marker>
<marker id="m" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0,0L10,5L0,10z" fill="#9cc4ff"/></marker>
<marker id="n" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="4" markerHeight="4" orient="auto"><path d="M0,0L10,5L0,10z" fill="{YELLOW}"/></marker></defs>
{map_svg(st, world)}
<rect width="{W}" height="330" fill="url(#top)"/><rect y="{BAND - 90}" width="{W}" height="90" fill="url(#fade)"/><rect y="{BAND - 1}" width="{W}" height="{H - BAND + 1}" fill="{INK}"/>
{arrow([(50.75, 39.6), (50.2, 37.2), (49.75, 34.0)], RED, 16, 40)}
{arrow([(47.75, 35.0), (47.55, 37.2), (48.45, 39.6)], BLUE, 14, 34)}
<path d="M{ax:.0f},{ay:.0f}Q{(ax + bx) / 2 + 60:.0f},{by - 170:.0f} {bx:.0f},{by:.0f}" fill="none" stroke="#9cc4ff" stroke-width="4.5" stroke-dasharray="4 11" stroke-linecap="round" marker-end="url(#m)"/>
{units_svg(st, cards)}
<path d="M800,240Q640,330 452,338" fill="none" stroke="{PAPER}" stroke-width="4" stroke-dasharray="12 9" marker-end="url(#r)"/>
<path d="M1220,240Q1330,330 1468,338" fill="none" stroke="{PAPER}" stroke-width="4" stroke-dasharray="12 9" marker-end="url(#r)"/>
{"".join(label(*l) for l in labels)}
<path d="M56,{y}H{fork}" stroke="{PAPER}" stroke-width="4"/>{dots}
<path d="M{fork},{y}C{fork + 90},{y} {fork + 80},{y + 62} {fork + 190},{y + 62}H1862" fill="none" stroke="#66728a" stroke-width="3.5" stroke-dasharray="3 10" stroke-linecap="round"/>{old}
<path d="M{fork},{y}C{fork + 90},{y} {fork + 80},{y - 62} {fork + 190},{y - 62}H1856" fill="none" stroke="{YELLOW}" stroke-width="6" marker-end="url(#n)"/>{new}
<circle cx="{fork}" cy="{y}" r="31" fill="{YELLOW}"/><text x="{fork}" y="{y + 8}" text-anchor="middle" style="font:700 23px Bahnschrift" fill="{INK}">YOU</text>
<text x="1090" y="{y - 14}" style="font:600 27px Bahnschrift" fill="{YELLOW}">The war you made</text>
<text x="1090" y="{y + 104}" style="font:600 25px Bahnschrift" fill="#9aa5b8">The war that would have been</text>
</svg>
<h1>WARSIM 2042</h1><p class="tag">A war simulation that plays itself.<br>AI commands both sides, the neighbours and God.</p>
<div class="card" style="left:740px;top:40px;width:540px;border:3px solid {PAPER}"><h2>God, played by AI</h2>Knows the whole truth. Gives each side only the reports it could have, then decides the battles by odds and dice.</div>
<div class="card side" style="left:56px;border:3px solid {BLUE}"><h2>Dnieper Union,<br>played by AI</h2><b>Defends.</b> Its leader sets the strategy, its staff orders every unit. It never sees the enemy's plans, and reports can be late or wrong.</div>
<div class="card side" style="left:1484px;border:3px solid {RED}"><h2>Eastern Directorate, played by AI</h2><b>Attacks.</b> Step by step or all at once, with supplies, missiles, saboteurs and lies. The harder it is pressed, the harsher it fights.</div>
<div class="fiction">AI-generated fiction</div>
<div class="you">Step in at any moment</div>
<p class="what">Move units, redraw borders, rewrite orders and events. The war goes on from there and the story takes another course.</p>'''


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default=next((b for b in BROWSERS if Path(b).exists()), "chrome"))
    ap.add_argument("--out", default=str(PROJECT_ROOT / "docs" / "images" / "title.png"))
    a = ap.parse_args()
    world = get_world()
    st = build_initial_state(world, load_yaml("start_total_war.yaml"), load_yaml("catastrophe_B.yaml"), seed=4)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        f = Path(tmp) / "title.html"
        f.write_text(page(st, world), encoding="utf-8")
        subprocess.run([a.chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1", f"--window-size={W},{H}",
                        f"--user-data-dir={tmp}/profile", f"--screenshot={Path(a.out).resolve()}", f.as_uri()], check=True, capture_output=True, timeout=90)
    print(a.out)


if __name__ == "__main__":
    main()
