import { useState } from "react";
import type { WorldState } from "./types";

const TYPES = ["hold", "defend", "move", "attack", "strike", "resupply"];
const SPECIAL = ["supply", "load", "fetch_supply", "recon", "patrol", "sabotage", "hide", "recruit", "send_team", "rebase"];   // total war rules
const DIRS = new Set(["N", "NE", "E", "SE", "S", "SW", "W", "NW"]);

export function fmtTarget(o: any): string {
  if (o.target_objective || o.target_base) return o.target_objective ?? o.target_base;
  if (o.target_unit && String(o.target_unit).startsWith("C-")) return o.target_unit;
  const t = o.target;
  if (!t) return o.target_unit ?? "";
  if (t.anchor) return t.km ? `${t.anchor}, ${t.dir} ${t.km}` : t.anchor;
  if (t.lat !== undefined) return `${Number(t.lat).toFixed(4)}, ${Number(t.lon).toFixed(4)}`;
  return "";
}

/** "C-1a2b" -> contact; "49.9, 36.4" -> coordinates; "Chuhuiv" or "Chuhuiv, NE 5" -> anchor point. */
export function parseTarget(s: string): { target: any; target_unit: string | null } | string {
  s = s.trim();
  if (!s) return { target: null, target_unit: null };
  if (/^C-[0-9a-f]{4}$/i.test(s)) return { target: null, target_unit: s };
  const ll = s.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
  if (ll) return { target: { lat: Number(ll[1]), lon: Number(ll[2]) }, target_unit: null };
  const m = s.match(/^(.+?)\s*,\s*([A-Z]{1,2})\s+(\d+(?:\.\d+)?)\s*(?:km)?$/i);
  if (m) {
    if (!DIRS.has(m[2].toUpperCase())) return `unknown direction ${m[2]}`;
    return { target: { anchor: m[1], dir: m[2].toUpperCase(), km: Number(m[3]) }, target_unit: null };
  }
  return { target: { anchor: s }, target_unit: null };
}

type Row = { unit: string; type: string; target: string; objective: string };

export default function OrdersEditor({ faction, od, state, onSave, onCancel }: {
  faction: string; od: any; state: WorldState; onSave: (od: any) => void; onCancel: () => void;
}) {
  const units = Object.values(state.entities).filter((e) => e.faction === faction && e.activity !== "destroyed");
  const byUnit = new Map<string, any>((od?.orders ?? []).map((o: any) => [o.recipients[0], o]));
  const [rows, setRows] = useState<Row[]>(() => units.map((u) => {
    const o = byUnit.get(u.id);
    return { unit: u.id, type: o?.type ?? "hold", target: o ? fmtTarget(o) : "", objective: o?.objective ?? "" };
  }));
  const [error, setError] = useState("");
  const contacts = Object.values(state.knowledge?.[faction] ?? {});
  const set = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  const save = () => {
    const orders: any[] = [];
    for (const [i, r] of rows.entries()) {
      const goal = r.target.trim();
      const site = state.objectives[goal] ? goal : undefined;
      const base = r.type === "rebase" ? goal : undefined;
      const own = r.type === "supply" ? goal : undefined;
      if (own !== undefined && state.entities[own]?.faction !== faction) { setError(`${r.unit}: supply needs the id of a unit of this side`); return; }
      const p = own ? { target: null, target_unit: own } : site || base ? { target: null, target_unit: null } : parseTarget(r.target);
      if (typeof p === "string") { setError(`${r.unit}: ${p}`); return; }
      if ((r.type === "move") && !p.target) { setError(`${r.unit}: a move needs a target place`); return; }
      if ((r.type === "attack" || r.type === "strike") && !site && !p.target_unit && !p.target) { setError(`${r.unit}: ${r.type} needs a contact (C-xxxx) or a place`); return; }
      const old = byUnit.get(r.unit) ?? {};
      orders.push({ ...old, target_objective: site, target_base: base, warhead: r.type === "strike" ? old.warhead : undefined, id: old.id ?? `${faction}-e${i + 1}`, issuer: old.issuer ?? `${faction}-user`, recipients: [r.unit],
        type: r.type, objective: r.objective, target: p.target, target_unit: p.target_unit });
    }
    onSave({ ...(od ?? { faction, communications: [], public_statements: [] }), faction, orders });
  };

  return (
    <div className="orders-editor">
      <table className="grid">
        <thead><tr><th>unit</th><th>order</th><th>target</th><th>objective</th></tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={r.unit}>
            <td>{state.entities[r.unit]?.name ?? r.unit}</td>
            <td><select value={r.type} onChange={(e) => set(i, { type: e.target.value })}>{[...TYPES, ...(state.extended ? SPECIAL : [])].map((t) => <option key={t}>{t}</option>)}</select></td>
            <td><input list={`contacts-${faction}`} value={r.target} placeholder="Chuhuiv, NE 5 · C-1a2b · 49.9, 36.4"
              onChange={(e) => set(i, { target: e.target.value })} style={{ width: 220 }} /></td>
            <td><input value={r.objective} onChange={(e) => set(i, { objective: e.target.value })} style={{ width: "100%", minWidth: 260 }} /></td>
          </tr>
        ))}</tbody>
      </table>
      <datalist id={`contacts-${faction}`}>
        {contacts.map((k) => <option key={k.id} value={k.id}>{k.name} (confidence {Math.round(k.confidence * 100)}%)</option>)}
        {state.extended && Object.values(state.objectives).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        {state.extended && units.filter((u) => u.kind === "unit" && !u.base).map((u) => <option key={u.id} value={u.id}>{u.name} (own unit, for supply)</option>)}
      </datalist>
      <p className="muted small">Target: a place name (optionally “, NE 5” = 5 km north-east of it), coordinates “lat, lon”, or a contact id of this side (C-xxxx). Contacts listed are those known at the end of this step.
        {state.extended && " A convoy with the order supply needs the id of an own unit; load sends it back to a depot. fetch_supply sends a unit to the nearest supplies."}</p>
      {error && <p className="bad">{error}</p>}
      <div className="row"><button className="active" onClick={save}>Save orders</button><button onClick={onCancel}>Cancel</button></div>
    </div>
  );
}
