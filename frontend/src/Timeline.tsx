import { useEffect, useState, type ReactNode } from "react";
import type maplibregl from "maplibre-gl";
import type { Place, StepInfo, WorldState } from "./types";

export type DayEvent = { kind: "battle" | "strike" | "change" | "event" | "political" | "covert"; text: string; full: string; lat: number; lon: number; score: number };

const KIND: Record<DayEvent["kind"], { color: string; label: string }> = {
  battle: { color: "#b3261e", label: "Battle" }, strike: { color: "#d9730d", label: "Strike" },
  change: { color: "#1d5fa8", label: "Front" }, event: { color: "#7b3fa0", label: "Event" }, political: { color: "#2f7d4f", label: "Politics" },
  covert: { color: "#2b2b3a", label: "Covert" },
};
/** Marks of the days that stand out (backend/warsim/storage/flags.py). */
const FLAGS: Record<string, { sign: string; color: string; label: string }> = {
  superweapon: { sign: "☢", color: "#111", label: "Nuclear or biological weapon used" },
  capitulation: { sign: "⚑", color: "#6a1b9a", label: "Capitulation, end of a war" },
  war: { sign: "⚔", color: "#8b1a1a", label: "A state entered the war" },
  leader: { sign: "♛", color: "#7a4b8c", label: "A leader was killed" },
  massdeath: { sign: "✝", color: "#b3261e", label: "Mass civilian casualties" },
  losses: { sign: "✖", color: "#c2410c", label: "Heavy military losses" },
  destruction: { sign: "✹", color: "#a35200", label: "Great damage" },
  disaster: { sign: "☣", color: "#2e7d5b", label: "Disaster" },
  missiles: { sign: "➹", color: "#1d5fa8", label: "Missile and air strikes" },
};
export function DayFlags({ flags, max = 9 }: { flags?: StepInfo["flags"]; max?: number }) {
  if (!flags?.length) return null;
  return <span className="day-flags">{flags.slice(0, max).map((f) => FLAGS[f.kind] && (
    <span key={f.kind} className="day-flag" style={{ background: FLAGS[f.kind].color }} title={`${FLAGS[f.kind].label}\n${f.text}`} aria-label={FLAGS[f.kind].label}>{FLAGS[f.kind].sign}</span>))}</span>;
}
const MAX_EVENTS = 6;
const sum = (o: Record<string, number> | undefined) => Object.values(o ?? {}).reduce((a, b) => a + b, 0);

/** The most significant events of a step that have a place on the map. */
export function significantEvents(art: Record<string, any>, state: WorldState | null, places: Place[]): DayEvent[] {
  if (!state) return [];
  const out: DayEvent[] = [];
  const add = (kind: DayEvent["kind"], score: number, text: string, full: string, lat?: number, lon?: number) => {
    if (typeof lat === "number" && typeof lon === "number") out.push({ kind, score, text, full, lat, lon });
  };
  for (const o of art.outcomes ?? []) {
    const short = o.edited ? o.text : o.mechanics ?? o.text;
    if (o.type === "battle") add("battle", 10 + sum(o.losses) / 100 + (o.result === "attacker_won" ? 3 : 0), short, o.text, ...((o.pos ?? []) as [number, number]));
    else if (o.type === "special" && o.kind === "reserve") { if (o.result !== "replacements") add("change", 5, o.text, o.text, ...((o.pos ?? []) as [number, number])); }
    else if (o.type === "disaster") { if (o.result === "start" || o.result === "over") add("event", o.result === "start" ? 6 + 6 * (o.severity ?? 0) : 3, o.text, o.text, ...((o.pos ?? []) as [number, number])); }
    else if (o.type === "special" && o.result !== "secret" && o.result !== "miss" && o.result !== "failed" && o.result !== "empty_position") {
      const s = { nuclear: 60, biological: 45, strike: 7, neutral_hit: 9, sabotage: 7 }[o.kind as string] ?? 4;
      add(["nuclear", "biological", "strike"].includes(o.kind) ? "strike" : o.kind === "neutral_hit" ? "political" : "covert", s, short, o.text, ...((o.pos ?? []) as [number, number]));
    } else if (o.type === "neighbour") add("political", { war_over: 80, declare_war: 50 }[o.result as string] ?? 11, o.text, o.text, ...((o.pos ?? []) as [number, number]));
    else if (o.type === "strike" && o.result === "hit") add("strike", 4 + sum(o.unit_losses) / 20, short, o.text, ...((o.pos ?? []) as [number, number]));
    else if (o.type === "diplomacy" && ["sanctions", "border_closure", "mobilise", "exposed"].includes(o.result) || o.type === "information" && o.result === "exposed") {
      const cap = state.factions[o.factions?.[0]]?.capital;
      const p = cap ? places.find((x) => x.name === cap) : undefined;
      add("political", 4, o.text, o.text, p?.lat, p?.lon);
    }
  }
  for (const k of (art.key_moments ?? []) as string[]) {   // written by the engine: "X passed from A to B", "X (F) is no longer combat-effective"
    const obj = k.includes(" passed from ") && Object.values(state.objectives).find((o) => k.startsWith(o.name + " passed from "));
    const ent = (k.endsWith("no longer combat-effective") || k.includes(") was ")) && Object.values(state.entities).find((e) => k.startsWith(`${e.name} (${e.faction})`));
    const at = obj || ent;
    if (at) add("change", 20, k, k, at.position.lat, at.position.lon);
  }
  for (const ev of art.events ?? []) {
    const text = ev.place && !ev.label.includes(ev.place) ? `${ev.label} (${ev.place})` : ev.label;
    add("event", { high: 8, medium: 6, low: 3 }[ev.severity as string] ?? 5, text, ev.text ?? ev.label, ev.lat, ev.lon);
  }
  return out.sort((a, b) => b.score - a.score).slice(0, MAX_EVENTS);
}

export default function Timeline({ steps, step, unseen, events, hover, onHover, onPick, onFly, onReport, gallery, children }: {
  steps: StepInfo[]; step: number; unseen: Set<number>; events: DayEvent[]; hover: number | null; onHover: (i: number | null) => void;
  onPick: (s: number) => void; onFly: (e: DayEvent) => void; onReport: () => void; gallery?: ReactNode; children?: ReactNode;
}) {
  return (
    <div className="days">
      <div className="days-head">{children}</div>
      {[...steps].reverse().map((s) => (
        <div key={s.step_no} className={"day" + (s.step_no === step ? " current" : unseen.has(s.step_no) ? " unseen" : "")}>
          <button className="day-row" aria-expanded={s.step_no === step} onClick={() => onPick(s.step_no)}
            title={s.key_moments?.length ? "◆ " + s.key_moments.join("\n◆ ") : undefined}>
            <span className={s.key_moments?.length ? "day-key" : "muted"}>{s.key_moments?.length ? "◆" : "●"}</span>
            <b>{s.date_to.replace("T", " ")}</b>
            <span className="muted">{s.step_no === 0 ? "start" : s.final ? "end of the war" : `step ${s.step_no}`}{s.edits ? ` · ✎ ${s.edits}` : ""}</span>
            <DayFlags flags={s.flags} />
            {s.step_no !== step && unseen.has(s.step_no) && <span className="day-new">new</span>}
          </button>
          {s.step_no === step && s.final && <button className="day-ev" style={{ borderLeftColor: "#8a6d1f" }} onClick={onReport}>
            <b style={{ color: "#8a6d1f" }}>Final report</b> {(s.key_moments?.[0] ?? "").replace("Final report: ", "")}</button>}
          {s.step_no === step && !s.final && (events.length ? events.map((e, i) => (
            <button key={i} data-ev={i} className={"day-ev" + (hover === i ? " hover" : "")} style={{ borderLeftColor: KIND[e.kind].color }} title={e.full}
              onMouseEnter={() => onHover(i)} onMouseLeave={() => onHover(null)} onClick={() => onFly(e)}>
              <b style={{ color: KIND[e.kind].color }}>{KIND[e.kind].label}</b> {e.text}</button>
          )) : <p className="muted small day-none">{step === 0 ? "Starting situation." : "No significant events."}</p>)}
          {s.step_no === step && gallery}
        </div>
      ))}
    </div>
  );
}

/** Lines from the events listed in the timeline to their places on the (first) map. */
export function EventLines({ map, events, hover }: { map: maplibregl.Map | null; events: DayEvent[]; hover: number | null }) {
  const [geo, setGeo] = useState<{ lines: { i: number; x1: number; y1: number; x2: number; y2: number }[]; clip: number[] } | null>(null);
  useEffect(() => {
    const body = document.querySelector(".tabbody");
    if (!map || !body) return;
    let frame = 0;
    const measure = () => {
      frame = 0;
      const m = map.getContainer().getBoundingClientRect(), b = body.getBoundingClientRect();
      const lines = [];
      for (const el of body.querySelectorAll<HTMLElement>("[data-ev]")) {
        const e = events[Number(el.dataset.ev)];
        const r = el.getBoundingClientRect(), y1 = r.top + r.height / 2;
        if (!e || y1 < b.top || y1 > b.bottom) continue;   // scrolled out of the list
        const p = map.project([e.lon, e.lat]);
        if (p.x > m.width) continue;                        // would end under the panel or in the second map
        lines.push({ i: Number(el.dataset.ev), x1: r.left, y1, x2: m.left + p.x, y2: m.top + p.y });
      }
      setGeo({ lines, clip: [m.left, m.top, b.right - m.left, m.height] });
    };
    const update = () => { if (!frame) frame = requestAnimationFrame(measure); };
    update();
    map.on("move", update);
    map.on("resize", update);
    body.addEventListener("scroll", update);
    const ro = new ResizeObserver(update);
    ro.observe(body);
    ro.observe(body.firstElementChild ?? body);
    return () => {
      cancelAnimationFrame(frame);
      map.off("move", update);
      map.off("resize", update);
      body.removeEventListener("scroll", update);
      ro.disconnect();
    };
  }, [map, events]);
  if (!geo) return null;
  const [cx, cy, cw, ch] = geo.clip;
  return (
    <svg className="event-lines" aria-hidden="true">
      <clipPath id="event-clip"><rect x={cx} y={cy} width={cw} height={ch + 40} /></clipPath>
      <g clipPath="url(#event-clip)">
        {geo.lines.filter((l) => events[l.i]).map(({ i, x1, y1, x2, y2 }) => {
          const d = Math.hypot(x2 - x1, y2 - y1) || 1, R = 7;
          const ex = x2 + ((x1 - x2) / d) * R, ey = y2 + ((y1 - y2) / d) * R;   // stop at the ring
          const color = KIND[events[i].kind].color;
          return (
            <g key={i} opacity={hover === null ? 0.85 : hover === i ? 1 : 0.2}>
              <line x1={x1} y1={y1} x2={ex} y2={ey} stroke="#fff" strokeWidth={hover === i ? 5 : 3.5} opacity={0.7} />
              <line x1={x1} y1={y1} x2={ex} y2={ey} stroke={color} strokeWidth={hover === i ? 2.6 : 1.4} />
              <circle cx={x2} cy={y2} r={R} fill="none" stroke="#fff" strokeWidth={4} opacity={0.8} />
              <circle cx={x2} cy={y2} r={R} fill="none" stroke={color} strokeWidth={hover === i ? 3 : 2} />
            </g>
          );
        })}
      </g>
    </svg>
  );
}
