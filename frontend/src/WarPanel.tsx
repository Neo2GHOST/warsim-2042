import type { WorldState } from "./types";
import { pictorialSvg, UNIT_TYPES, UNIT_TYPE_LABEL } from "./unitIcons";

const LEVELS = ["steady", "hard pressed", "desperate", "fighting for survival"];
const COLORS = ["#2f7d4f", "#c9a21a", "#d9730d", "#b3261e"];

/** Stock of the depots, convoys on the road and units that run out. */
function supply(state: WorldState, f: string) {
  const mine = Object.values(state.entities).filter((e) => e.faction === f && e.activity !== "destroyed");
  const depots = mine.filter((e) => e.kind === "base" && e.cargo != null), convoys = mine.filter((e) => e.kind === "convoy" && e.cargo != null);
  if (!depots.length && !convoys.length) return null;
  const field = mine.filter((e) => e.kind === "unit" && !e.base && e.echelon !== "command"), dry = field.filter((e) => e.strength.supply_days < 1.5).length;
  const sum = (l: typeof mine) => Math.round(l.reduce((a, e) => a + (e.cargo ?? 0), 0));
  return <> · supplies: {sum(depots)} in depots, {sum(convoys)} in {convoys.length} convoy{convoys.length === 1 ? "" : "s"}, {dry} of {field.length} units without</>;
}

/** Total war rules: how hard pressed each side is, its warheads, and where the neighbours stand (God's view). */
export function WarSituation({ state }: { state: WorldState }) {
  const sides = Object.entries(state.pressure ?? {});
  if (!state.extended || !sides.length) return null;
  const atWar = (f: string) => (state.wars ?? []).some((w) => w.includes(f));
  const signed = (v: number) => (v > 0 ? "+" : "") + v.toFixed(2);
  const rivals = sides.map(([f]) => f).filter((f) => Object.values(state.influence ?? {}).some((r) => f in r));
  return (
    <section>
      <h3>War situation</h3>
      {sides.map(([f, p]) => (
        <div key={f} className="kv">
          <b>{state.factions[f]?.name ?? f}</b>{" "}
          {atWar(f) ? <span style={{ color: COLORS[p.level], fontWeight: 600 }}>{LEVELS[p.level]}</span> : <span className="muted">no longer at war</span>}
          <div className="muted small">losses {Math.round(p.losses * 100)}% · ground {p.ground > 0 ? "+" : ""}{p.ground} hexes
            {state.arsenal?.[f] && <> · warheads: {Object.entries(state.arsenal[f]).map(([k, n]) => `${n} ${k}`).join(", ")}</>}{supply(state, f)} · word trusted {Math.round((state.credibility?.[f] ?? 0.6) * 100)}%</div>
        </div>
      ))}
      <table className="grid small" title="Attitude of the neighbours: -1 hostile, +1 obedient">
        <thead><tr><th>neighbour</th>{rivals.map((f) => <th key={f}>{state.factions[f]?.short ?? f}</th>)}</tr></thead>
        <tbody>{Object.entries(state.influence ?? {}).map(([n, row]) => (
          <tr key={n}><td>{state.factions[n]?.name ?? n}</td>{rivals.map((f) => <td key={f}>{signed(row[f] ?? 0)}</td>)}</tr>))}</tbody>
      </table>
    </section>
  );
}

export function UnitLegend() {
  return (
    <details>
      <summary>Unit icons</summary>
      {UNIT_TYPES.map((t) => {
        const e = { id: t, faction: "", kind: "unit", name: "", unit_type: t, echelon: "none", activity: "holding" } as any;
        return <div key={t} className="legend"><span dangerouslySetInnerHTML={{ __html: pictorialSvg(e, { "": { color: "#5b7ea8" } } as any, 40, null) }} /> {UNIT_TYPE_LABEL[t]}</div>;
      })}
    </details>
  );
}
