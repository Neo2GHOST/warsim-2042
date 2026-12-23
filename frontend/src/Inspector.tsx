import { useEffect, useState } from "react";
import type { Selection } from "./MapView";
import { ACTIVITIES, MARKER_TYPES, type Op, type WorldBase, type WorldState } from "./types";
import { UNIT_TYPES, UNIT_TYPE_LABEL, unitTypeOf } from "./unitIcons";

type Props = {
  state: WorldState; base: WorldBase; selection: Selection;
  onOps: (ops: Op[], note: string) => void; onFly: (lat: number, lon: number) => void; onClose: () => void;
};

export default function Inspector({ state, base, selection, onOps, onFly, onClose }: Props) {
  if (!selection) return <section className="inspector"><h3>Inspector</h3><p className="muted">Nothing selected.</p></section>;
  return (
    <section className="inspector">
      <h3>Inspector <button className="close" onClick={onClose}>×</button></h3>
      {selection.type === "entity" && <EntityForm key={selection.id} state={state} id={selection.id} onOps={onOps} onFly={onFly} />}
      {selection.type === "marker" && <MarkerForm key={selection.id} state={state} id={selection.id} onOps={onOps} onFly={onFly} />}
      {selection.type === "objective" && <ObjectiveForm key={selection.id} state={state} id={selection.id} onOps={onOps} />}
      {selection.type === "cell" && <CellInfo state={state} base={base} cell={selection.id} onOps={onOps} />}
      {selection.type === "contact" && <ContactInfo state={state} id={selection.id} owner={selection.owner} onFly={onFly} />}
    </section>
  );
}

function EntityForm({ state, id, onOps, onFly }: { state: WorldState; id: string; onOps: Props["onOps"]; onFly: Props["onFly"] }) {
  const e = state.entities[id];
  const guests = Object.values(state.entities).filter((x) => x.base === id && x.activity !== "destroyed");
  const [f, setF] = useState(() => e && { name: e.name, unit_type: e.unit_type ?? "", activity: e.activity, task: e.task ?? "", notes: e.notes,
    personnel: e.strength.personnel, vehicles: e.strength.vehicles, morale: e.strength.morale, supply_days: e.strength.supply_days,
    significant: e.significant });
  useEffect(() => {
    if (e) setF({ name: e.name, unit_type: e.unit_type ?? "", activity: e.activity, task: e.task ?? "", notes: e.notes, personnel: e.strength.personnel,
      vehicles: e.strength.vehicles, morale: e.strength.morale, supply_days: e.strength.supply_days, significant: e.significant });
  }, [e]);
  if (!e || !f) return <p className="muted">Entity {id} no longer exists.</p>;
  const save = () => onOps([{ op: "update_entity", id, fields: {
    name: f.name, unit_type: f.unit_type || null, activity: f.activity, task: f.task || null, notes: f.notes, significant: f.significant,
    strength: { personnel: Number(f.personnel), vehicles: Number(f.vehicles), morale: Number(f.morale), supply_days: Number(f.supply_days) },
  } }], `edit ${id}`);
  return (
    <div className="form">
      <div className="kv"><b>{e.id}</b> · {state.factions[e.faction]?.name} · {e.kind} · {e.echelon}</div>
      <div className="kv">{e.near_anchor} <span className="muted">({e.position.lat.toFixed(4)}, {e.position.lon.toFixed(4)})</span></div>
      {e.base && <div className="kv">stationed in <b>{state.entities[e.base]?.name ?? e.base}</b></div>}
      {e.ammo != null && <div className="kv">missiles or sorties ready: {e.ammo}</div>}
      {e.cargo != null && <div className="kv" title="1 = what one brigade uses in a day">supplies {e.kind === "convoy" ? "loaded" : "in stock"}: {Math.round(e.cargo)}</div>}
      {guests.length > 0 && <div className="kv">stationed here:<ul>{guests.map((g) => (
        <li key={g.id}>{g.name} · {UNIT_TYPE_LABEL[unitTypeOf(g, state.factions)]} · {g.strength.personnel} pers · {g.strength.vehicles} veh{g.ammo != null ? ` · ${g.ammo} ready` : ""}</li>))}</ul></div>}
      {e.parent && <div className="kv muted">parent: {e.parent}</div>}
      <label>Name <input value={f.name} onChange={(x) => setF({ ...f, name: x.target.value })} /></label>
      {e.kind !== "person" && <label>Icon <select value={f.unit_type} onChange={(x) => setF({ ...f, unit_type: x.target.value })}>
        <option value="">auto ({UNIT_TYPE_LABEL[unitTypeOf({ ...e, unit_type: null }, state.factions)]})</option>
        {UNIT_TYPES.map((u) => <option key={u} value={u}>{UNIT_TYPE_LABEL[u]}</option>)}</select></label>}
      <label>Activity <select value={f.activity} onChange={(x) => setF({ ...f, activity: x.target.value })}>
        {ACTIVITIES.map((a) => <option key={a}>{a}</option>)}</select></label>
      {e.kind !== "person" && <>
        <label>Personnel <input type="number" value={f.personnel} onChange={(x) => setF({ ...f, personnel: Number(x.target.value) })} /></label>
        <label>Vehicles <input type="number" value={f.vehicles} onChange={(x) => setF({ ...f, vehicles: Number(x.target.value) })} /></label>
        <label>Morale <input type="number" step={0.05} min={0} max={1} value={f.morale} onChange={(x) => setF({ ...f, morale: Number(x.target.value) })} /></label>
        <label>Supply days <input type="number" step={0.5} value={f.supply_days} onChange={(x) => setF({ ...f, supply_days: Number(x.target.value) })} /></label>
      </>}
      <label>Task <input value={f.task} placeholder="significant task (detachments)" onChange={(x) => setF({ ...f, task: x.target.value })} /></label>
      <label>Notes <textarea value={f.notes} onChange={(x) => setF({ ...f, notes: x.target.value })} /></label>
      <label className="check"><input type="checkbox" checked={f.significant} onChange={(x) => setF({ ...f, significant: x.target.checked })} /> significant (own view of the world)</label>
      <div className="row">
        <button onClick={save}>Save</button>
        <button onClick={() => onFly(e.position.lat, e.position.lon)}>Fly to</button>
        <button className="danger" onClick={() => onOps([{ op: "remove_entity", id }], `remove ${id}`)}>Delete</button>
      </div>
    </div>
  );
}

function MarkerForm({ state, id, onOps, onFly }: { state: WorldState; id: string; onOps: Props["onOps"]; onFly: Props["onFly"] }) {
  const m = state.markers[id];
  const init = () => m && { type: m.type, label: m.label, description: m.description, significance: m.significance,
    ttl_days: m.ttl_days ?? "", kia: m.casualties.kia ?? 0, wia: m.casualties.wia ?? 0, civilian: m.casualties.civilian ?? 0,
    faction: m.faction ?? "", key_moment: m.key_moment, visible_to_public: m.visible_to_public };
  const [f, setF] = useState(init);
  useEffect(() => { setF(init()); }, [m]);
  if (!m || !f) return <p className="muted">Marker {id} no longer exists.</p>;
  const save = () => {
    const cas: Record<string, number> = {};
    if (Number(f.kia)) cas.kia = Number(f.kia);
    if (Number(f.wia)) cas.wia = Number(f.wia);
    if (Number(f.civilian)) cas.civilian = Number(f.civilian);
    onOps([{ op: "update_marker", id, fields: { type: f.type, label: f.label, description: f.description,
      significance: Number(f.significance), ttl_days: f.ttl_days === "" ? null : Number(f.ttl_days), casualties: cas,
      faction: f.faction || null, key_moment: f.key_moment, visible_to_public: f.visible_to_public } }], `edit marker ${id}`);
  };
  return (
    <div className="form">
      <div className="kv"><b>{m.id}</b> · step {m.step}</div>
      <label>Type <select value={f.type} onChange={(x) => setF({ ...f, type: x.target.value })}>
        {MARKER_TYPES.map((t) => <option key={t} value={t}>{t.replace(/_/g, " ")}</option>)}</select></label>
      <label>Label <input value={f.label} onChange={(x) => setF({ ...f, label: x.target.value })} /></label>
      <label>Description <textarea value={f.description} onChange={(x) => setF({ ...f, description: x.target.value })} /></label>
      <label>Caused by <select value={f.faction} onChange={(x) => setF({ ...f, faction: x.target.value })}>
        <option value="">(unknown)</option>{Object.values(state.factions).map((fa) => <option key={fa.id} value={fa.id}>{fa.name}</option>)}</select></label>
      <label>Significance <input type="number" step={0.1} min={0} max={1} value={f.significance} onChange={(x) => setF({ ...f, significance: Number(x.target.value) })} /></label>
      <label>Display days <input type="number" step={1} min={0} value={f.ttl_days} placeholder="default" onChange={(x) => setF({ ...f, ttl_days: x.target.value })} /></label>
      <label>Military killed <input type="number" min={0} value={f.kia} onChange={(x) => setF({ ...f, kia: Number(x.target.value) })} /></label>
      <label>Military wounded <input type="number" min={0} value={f.wia} onChange={(x) => setF({ ...f, wia: Number(x.target.value) })} /></label>
      <label>Civilian casualties <input type="number" min={0} value={f.civilian} onChange={(x) => setF({ ...f, civilian: Number(x.target.value) })} /></label>
      <label className="check"><input type="checkbox" checked={f.key_moment} onChange={(x) => setF({ ...f, key_moment: x.target.checked })} /> key moment</label>
      <label className="check"><input type="checkbox" checked={f.visible_to_public} onChange={(x) => setF({ ...f, visible_to_public: x.target.checked })} /> publicly known</label>
      <div className="row">
        <button onClick={save}>Save</button>
        <button onClick={() => onFly(m.position.lat, m.position.lon)}>Fly to</button>
        <button className="danger" onClick={() => onOps([{ op: "remove_marker", id }], `remove marker ${id}`)}>Delete</button>
      </div>
    </div>
  );
}

function ObjectiveForm({ state, id, onOps }: { state: WorldState; id: string; onOps: Props["onOps"] }) {
  const o = state.objectives[id];
  if (!o) return <p className="muted">Objective {id} no longer exists.</p>;
  return (
    <div className="form">
      <div className="kv"><b>{o.name}</b></div>
      <div className="kv">{o.kind}{o.resource ? ` · ${o.resource}` : ""} · importance {o.importance}</div>
      {!!o.feeds?.length && <div className="kv">supplies {o.feeds.map((f) => state.factions[f]?.name ?? f).join(", ")}</div>}
      <label>Status <select value={o.status} onChange={(x) => onOps([{ op: "set_objective", id, fields: { status: x.target.value } }], `objective ${id} ${x.target.value}`)}>
        <option>intact</option><option>damaged</option><option>destroyed</option></select></label>
    </div>
  );
}

function ContactInfo({ state, id, owner, onFly }: { state: WorldState; id: string; owner?: string; onFly: Props["onFly"] }) {
  const kn = state.knowledge ?? {};
  const holder = owner && kn[owner]?.[id] ? owner : Object.keys(kn).find((o) => kn[o][id]);
  const k = holder ? kn[holder][id] : undefined;
  if (!k) return <p className="muted">Contact {id} is no longer on record.</p>;
  const truth = k.about ? state.entities[k.about] : undefined;
  return (
    <div className="form">
      <div className="kv"><b>{k.name}</b> <span className="muted">({k.id})</span></div>
      <div className="kv">believed by: {state.factions[holder!]?.name ?? state.entities[holder!]?.name ?? holder}</div>
      <div className="kv">side: {state.factions[k.faction ?? ""]?.name ?? "unknown"} · type: {k.unit_type ?? "unknown"} · {k.echelon}</div>
      <div className="kv">position: {k.position.lat.toFixed(3)}, {k.position.lon.toFixed(3)} ± {k.error_km} km</div>
      <div className="kv">estimate: {k.est_personnel ?? "?"} personnel, {k.est_vehicles ?? "?"} vehicles{k.activity ? `, ${k.activity}` : ""}</div>
      <div className="kv">confidence {Math.round(k.confidence * 100)}% · {k.method} · first seen {k.first_seen} · last seen {k.last_seen}</div>
      <div className="kv muted small">sources: {k.sources.map((s) => state.entities[s]?.name ?? s).join(", ") || "—"}</div>
      <div className="kv god">God's view: {k.is_false ? <b className="bad">false contact (nothing is there)</b>
        : truth ? <>{truth.name}, really at {truth.position.lat.toFixed(3)}, {truth.position.lon.toFixed(3)}, {truth.strength.personnel} personnel</> : "unit no longer exists"}</div>
      <div className="row"><button onClick={() => onFly(k.position.lat, k.position.lon)}>Fly to</button>
        {truth && <button onClick={() => onFly(truth.position.lat, truth.position.lon)}>Fly to truth</button>}</div>
    </div>
  );
}

function CellInfo({ state, base, cell, onOps }: { state: WorldState; base: WorldBase; cell: string; onOps: Props["onOps"] }) {
  const i = base.cells.indexOf(cell);
  const terrain = state.terrain[cell] ?? (i >= 0 ? base.terrain_names[base.terrain[i]] : "?");
  const owner = state.owner[cell];
  return (
    <div className="form">
      <div className="kv"><b>Hex {cell}</b></div>
      <div className="kv">terrain: {terrain}{state.terrain[cell] ? " (edited)" : ""}</div>
      <div className="kv">elevation: {i >= 0 ? base.elev_m[i] : "?"} m · roughness {i >= 0 ? base.rough_m[i] : "?"} m</div>
      <div className="kv">coastal: {i >= 0 && base.flags[i] & 1 ? "yes" : "no"}</div>
      <label>Owner <select value={owner ?? ""} onChange={(x) => onOps([{ op: "set_owner", cells: [cell], owner: x.target.value || null }], `owner ${cell}`)}>
        <option value="">(no owner)</option>{Object.values(state.factions).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
      <label>Control <select value={state.control[cell] ?? "firm"} onChange={(x) => onOps([{ op: "set_control", cells: [cell], control: x.target.value }], `control ${cell}`)}>
        <option>firm</option><option>contested</option><option>grey</option></select></label>
    </div>
  );
}
