import type { WorldState } from "./types";

type Loss = { name: string; role: string; date: string };
type Side = { id: string; name: string; result: string; start: number; now: number; military: number; vehicles: number; civilian: number;
  ground: number; destroyed: Loss[]; leaders: Loss[] };
export type FinalReportData = {
  author: string; title: string; sections: { id: string; heading: string; text: string }[]; others: { id: string; name: string; text: string }[];
  date_from: string; date_to: string; days: number; names: Record<string, string>; sides: Side[]; weapon_names: Record<string, string>;
  weapons: { side: string; weapon: string; used: number; hit: number; stopped: number; victims: number }[];
  uses: { step: number; date: string; side: string; weapon: string; text: string }[]; uses_total: number;
  objectives: { name: string; status: string; from: string | null; to: string | null }[];
};

const num = (n: number) => n.toLocaleString("en-GB");
const day = (d: string) => d.replace("T", " ");

/** Window over the map of the last day: who lost the war, why, and what it cost. */
export default function FinalReport({ data: d, state, canContinue, onContinue, onClose }: {
  data: FinalReportData; state: WorldState; canContinue: boolean; onContinue: () => void; onClose: () => void;
}) {
  const side = (f: string | null) => f ? <><span className="swatch" style={{ background: state.factions[f]?.color }} /> {d.names[f] ?? f}</> : "nobody";
  const text = (id: string) => d.sections.filter((s) => s.id === id).map((s) => (
    <section key={id}><h3>{s.heading}</h3>{s.text.split(/\n\s*\n/).map((p, i) => <p key={i}>{p}</p>)}</section>));
  const lost = d.sides.filter((s) => s.destroyed.length || s.leaders.length);
  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal report" role="dialog" aria-label="Final report of the war" onClick={(e) => e.stopPropagation()}>
        <header>
          <div><small>Final report · {day(d.date_from)} to {day(d.date_to)} · {d.days} days</small><h2>{d.title}</h2></div>
          <button className="report-close" aria-label="Close the final report" title="Close (Esc). Click the last day to open it again." onClick={onClose}>✕</button>
        </header>
        <div className="report-body">
          {text("how_it_ended")}{text("why_lost")}{text("road")}{text("why_won")}{text("losses")}
          <table>
            <thead><tr><th>Side</th><th>Troops at the start</th><th>Troops now</th><th>Military losses</th><th>Vehicles lost</th><th>Civilian casualties on its territory</th><th>Ground (hexes)</th></tr></thead>
            <tbody>{d.sides.map((s) => <tr key={s.id}><td>{side(s.id)}{s.result && <small className={s.result === "defeated" ? "bad" : "ok"}> {s.result}</small>}</td>
              <td>{num(s.start)}</td><td>{num(s.now)}</td><td><b>{num(s.military)}</b></td><td>{num(s.vehicles)}</td><td>{num(s.civilian)}</td><td>{s.ground > 0 ? "+" : ""}{s.ground}</td></tr>)}</tbody>
          </table>
          <p className="muted small">Military losses are killed, wounded and missing. Reinforcements and new groups can make them larger than the difference in troops.</p>
          {lost.map((s) => <details key={s.id}><summary>{side(s.id)}: {s.destroyed.length} unit(s) destroyed{s.leaders.length ? `, ${s.leaders.length} leader(s) killed` : ""}</summary>
            <ul>{[...s.leaders, ...s.destroyed].map((x, i) => <li key={i}><span className="muted">{day(x.date)}</span> {x.name}{x.role && `, ${x.role}`}</li>)}</ul></details>)}
          {d.objectives.length > 0 && <details><summary>{d.objectives.length} installation(s) damaged, destroyed or taken</summary>
            <ul>{d.objectives.map((o) => <li key={o.name}>{o.name}: {o.status}{o.from !== o.to && <>, from {side(o.from)} to {side(o.to)}</>}</li>)}</ul></details>}
          {text("weapons")}
          {d.weapons.length > 0 && <table className="arms">
            <thead><tr><th>Side</th><th>Weapon</th><th>Used</th><th>Hits</th><th>Stopped by air defence</th><th>Military casualties</th></tr></thead>
            <tbody>{d.weapons.map((w, i) => <tr key={i} className={w.weapon === "nuclear" || w.weapon === "biological" ? "bad" : undefined}><td>{side(w.side)}</td><td>{d.weapon_names[w.weapon] ?? w.weapon}</td>
              <td>{w.used}</td><td>{w.hit}</td><td>{w.stopped}</td><td>{num(w.victims)}</td></tr>)}</tbody>
          </table>}
          {d.uses.length > 0 && <details><summary>The most important strikes ({d.uses.length}{d.uses_total > d.uses.length ? ` of ${d.uses_total}` : ""})</summary>
            <ul>{d.uses.map((u, i) => <li key={i}><span className="muted">{day(u.date)}</span> <b>{d.weapon_names[u.weapon] ?? u.weapon}</b>: {u.text}</li>)}</ul></details>}
          {text("aftermath")}
          {d.others.length > 0 && <section><h3>The other states</h3><dl>{d.others.map((o) => <div key={o.id}><dt>{side(o.id)}</dt><dd>{o.text}</dd></div>)}</dl></section>}
          <p className="muted small">AI-generated fiction. Numbers counted by the game; text written by {d.author === "ai" ? "the AI historian" : "the rules (no AI)"}.</p>
        </div>
        <footer className="row">
          {canContinue && <button onClick={onContinue}>▶ Continue the game…</button>}
          <button className="active" onClick={onClose}>Close and look at the map</button>
        </footer>
      </div>
    </div>
  );
}
