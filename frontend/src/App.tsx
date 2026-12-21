import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "./api";
import MapView, { type CursorInfo, type Layers, type Selection, type Tool } from "./MapView";
import Inspector from "./Inspector";
import ToolsPanel from "./ToolsPanel";
import type { Marker, Op, Place, StepInfo, WorldBase, WorldState } from "./types";
import type { IconStyle } from "./icons";

type Loaded = { base: WorldBase; places: Place[]; geo: Record<string, GeoJSON.FeatureCollection>; info: any };

const DEFAULT_LAYERS: Layers = {
  terrain: true, owners: true, borders: true, grey: true, grid: false, rivers: true, labels: true,
  units: true, objectives: true, markers: true, trajectories: true,
};

const DEFAULT_TOOL: Tool = {
  mode: "select", owner: "DNU", terrain: "forest", control: "grey", radius: 0, markerType: "fire",
  entity: { faction: "DNU", kind: "unit", name: "", echelon: "brigade", symbol: "SFGPUCI----H---", unit_type: "infantry" },
};

function daysBetween(a: string, b: string): number {
  return (Date.parse(b) - Date.parse(a)) / 86400000;
}

export default function App() {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [campaigns, setCampaigns] = useState<string[]>([]);
  const [campaign, setCampaign] = useState<string | null>(null);
  const [meta, setMeta] = useState<any>(null);
  const [steps, setSteps] = useState<StepInfo[]>([]);
  const [trash, setTrash] = useState<{ steps: number; after_step: number | null }>({ steps: 0, after_step: null });
  const [step, setStep] = useState(0);
  const [state, setState] = useState<WorldState | null>(null);
  const [viewer, setViewer] = useState<string | null>(null);
  const [layers, setLayers] = useState<Layers>(DEFAULT_LAYERS);
  const [tool, setTool] = useState<Tool>(DEFAULT_TOOL);
  const [selection, setSelection] = useState<Selection>(null);
  const [cursor, setCursor] = useState<CursorInfo | null>(null);
  const [toast, setToast] = useState<{ text: string; kind: "ok" | "warn" | "err" } | null>(null);
  const [confirm, setConfirm] = useState<{ text: string; run: () => void } | null>(null);
  const [tab, setTab] = useState<"edits" | "entities" | "factions" | "briefing">("briefing");
  const [edits, setEdits] = useState<any[]>([]);
  const [flyTo, setFlyTo] = useState<{ lat: number; lon: number; zoom?: number; seq: number } | null>(null);
  const [showAllMarkers, setShowAllMarkers] = useState(false);
  const [newName, setNewName] = useState("Campaign 1");
  const [iconStyle, setIconStyle] = useState<IconStyle>(() => (localStorage.getItem("warsim.iconStyle") as IconStyle) || "pictorial");
  useEffect(() => { localStorage.setItem("warsim.iconStyle", iconStyle); }, [iconStyle]);

  // ------------------------------------------------------------ boot
  useEffect(() => {
    (async () => {
      try {
        const [info, base, places, land, lakes, rivers] = await Promise.all([
          api.info(), api.world(), api.gazetteer(), api.layer("land"), api.layer("lakes"), api.layer("rivers")]);
        setLoaded({ base, places, geo: { land, lakes, rivers }, info });
        setCampaigns(await api.campaigns());
      } catch (e) {
        setError(`Cannot reach the WARSIM server: ${e}`);
      }
    })();
  }, []);

  const notify = (text: string, kind: "ok" | "warn" | "err" = "ok") => {
    setToast({ text, kind });
    window.setTimeout(() => setToast((t) => (t?.text === text ? null : t)), kind === "err" ? 7000 : 3500);
  };

  const refreshCampaign = useCallback(async (name: string, keepStep?: number) => {
    const c = await api.campaign(name);
    setMeta(c.meta);
    setSteps(c.steps);
    setTrash(c.trash);
    const last = c.steps[c.steps.length - 1]?.step_no ?? 0;
    const s = keepStep !== undefined ? Math.min(keepStep, last) : last;
    setStep(s);
    setState(await api.state(name, s));
    setEdits(await api.edits(name, s));
  }, []);

  const openCampaign = async (name: string) => {
    setCampaign(name);
    setSelection(null);
    await refreshCampaign(name);
    setTab("briefing");
  };

  const createCampaign = async () => {
    try {
      await api.createCampaign(newName.trim(), "catastrophe_F.yaml", "start_dnieper_line.yaml");
      setCampaigns(await api.campaigns());
      await openCampaign(newName.trim());
      notify(`Campaign "${newName.trim()}" created from scenario F and the Dnieper Line map`);
    } catch (e) {
      notify(String((e as Error).message), "err");
    }
  };

  const goStep = async (s: number) => {
    if (!campaign) return;
    setStep(s);
    setState(await api.state(campaign, s));
    setEdits(await api.edits(campaign, s));
  };

  // ------------------------------------------------------------ editing
  const sendOps = useCallback(async (ops: Op[], note: string, confirmDiscard = false) => {
    if (!campaign) return;
    try {
      const r = await api.ops(campaign, step, ops, confirmDiscard, note);
      await refreshCampaign(campaign, step);
      if (r.warnings?.length) notify(r.warnings.join("; "), "warn");
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setConfirm({ text: `Steps after step ${step} (${e.body.later_steps}) will be discarded and must be regenerated. The discarded future can be restored once.`,
          run: () => sendOps(ops, note, true) });
        return;
      }
      notify(String((e as Error).message), "err");
      await refreshCampaign(campaign, step);
    }
  }, [campaign, step, refreshCampaign]);

  const undoRedo = async (kind: "undo" | "redo", confirmDiscard = false) => {
    if (!campaign) return;
    try {
      const r = kind === "undo" ? await api.undo(campaign, step, confirmDiscard) : await api.redo(campaign, step, confirmDiscard);
      if (!r.ok) notify(`Nothing to ${kind}`, "warn");
      await refreshCampaign(campaign, step);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setConfirm({ text: `Steps after step ${step} will be discarded.`, run: () => undoRedo(kind, true) });
        return;
      }
      notify(String((e as Error).message), "err");
    }
  };

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if ((ev.target as HTMLElement)?.closest("input, textarea, select")) return;
      if (ev.ctrlKey && ev.key.toLowerCase() === "z") { ev.preventDefault(); undoRedo("undo"); }
      if (ev.ctrlKey && ev.key.toLowerCase() === "y") { ev.preventDefault(); undoRedo("redo"); }
      if (ev.key === "Escape") setTool((t) => ({ ...t, mode: "select" }));
      if (ev.key === "ArrowLeft" && step > 0) goStep(step - 1);
      if (ev.key === "ArrowRight" && step < steps.length - 1) goStep(step + 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // ------------------------------------------------------------ marker fading (design 2.3)
  const markerOpacity = useMemo(() => {
    const ttlByType: Record<string, number> = loaded?.info?.marker_ttl ?? {};
    const dateOf = (n: number) => steps.find((s) => s.step_no === n)?.date_to ?? state?.date ?? "";
    const now = state?.date ?? "";
    return (m: Marker) => {
      if (showAllMarkers) return 1;
      if (m.step > step) return 0;
      const elapsed = Math.max(0, daysBetween(dateOf(m.step), now));
      const ttl = Math.max(1, (m.ttl_days ?? ttlByType[m.type] ?? 3) * (0.5 + m.significance));
      if (elapsed > ttl) return 0;
      return 1 - 0.6 * (elapsed / ttl);
    };
  }, [loaded, steps, step, state?.date, showAllMarkers]);

  if (error) return <div className="splash err">{error}<br />Start it with: <code>warsim serve</code></div>;
  if (!loaded) return <div className="splash">Loading world…</div>;

  const factions = state ? Object.values(state.factions) : [];
  const offMap = state ? Object.values(state.entities).filter((e) => e.off_map_region) : [];

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">WARSIM 2042</span>
        <select value={campaign ?? ""} onChange={(e) => e.target.value && openCampaign(e.target.value)}>
          <option value="">— campaign —</option>
          {campaigns.map((c) => <option key={c}>{c}</option>)}
        </select>
        {campaign && <>
          <button disabled={step <= 0} onClick={() => goStep(step - 1)}>◀</button>
          <span className="date">{state?.date} · step {step}</span>
          <button disabled={step >= steps.length - 1} onClick={() => goStep(step + 1)}>▶</button>
          <button disabled title="Run arrives in M2 (step loop) and M3 (AI)">▶ Run…</button>
          <button onClick={() => undoRedo("undo")} title="Undo (Ctrl+Z)">↶</button>
          <button onClick={() => undoRedo("redo")} title="Redo (Ctrl+Y)">↷</button>
          {trash.steps > 0 && <button onClick={async () => {
            try { await api.restoreTrash(campaign); await refreshCampaign(campaign); notify("Discarded future restored"); }
            catch (e) { notify(String((e as Error).message), "err"); }
          }}>Restore discarded future ({trash.steps})</button>}
        </>}
        <span className="spacer" />
        <span className="fiction" title={loaded.info.fiction_notice}>AI-generated fiction</span>
      </header>

      <aside className="left">
        {!campaign && (
          <section>
            <h3>New campaign</h3>
            <label>Name <input value={newName} onChange={(e) => setNewName(e.target.value)} /></label>
            <p className="muted">Scenario F “The Cascade”, start map “Dnieper Line”.</p>
            <button onClick={createCampaign}>Create</button>
          </section>
        )}
        {state && <>
          <section>
            <h3>View as</h3>
            <label className="radio"><input type="radio" checked={viewer === null} onChange={() => setViewer(null)} /> Truth (God)</label>
            {factions.filter((f) => f.playable).map((f) => (
              <label key={f.id} className="radio"><input type="radio" checked={viewer === f.id} onChange={() => setViewer(f.id)} />
                <span className="swatch" style={{ background: f.color }} /> {f.name}</label>
            ))}
            <p className="muted small">Faction views show own forces only until knowledge arrives (M4).</p>
          </section>
          <section>
            <h3>Layers</h3>
            {(Object.keys(layers) as (keyof Layers)[]).map((k) => (
              <label key={k} className="check"><input type="checkbox" checked={layers[k]}
                onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} /> {k}</label>
            ))}
            <label>Unit icons <select value={iconStyle} onChange={(e) => setIconStyle(e.target.value as IconStyle)}>
              <option value="pictorial">pictorial</option><option value="app6">military (APP-6)</option></select></label>
            <label className="check"><input type="checkbox" checked={showAllMarkers} onChange={(e) => setShowAllMarkers(e.target.checked)} /> show faded markers</label>
          </section>
          <section>
            <h3>Legend</h3>
            {factions.filter((f) => Object.values(state.owner).includes(f.id)).map((f) => (
              <div key={f.id} className="legend"><span className="swatch" style={{ background: f.color }} /> {f.name}</div>
            ))}
          </section>
          <section>
            <h3>Beyond the map ({offMap.length})</h3>
            {offMap.length === 0 && <p className="muted small">No entities outside the map extent.</p>}
            {offMap.map((e) => <div key={e.id} className="link" onClick={() => setSelection({ type: "entity", id: e.id })}>{e.name} · {e.off_map_region}</div>)}
          </section>
        </>}
      </aside>

      <main className="center">
        {state ? (
          <MapView base={loaded.base} places={loaded.places} geo={loaded.geo} state={state} viewer={viewer} layers={layers}
            tool={tool} markerOpacity={markerOpacity} selection={selection} onSelect={setSelection}
            onOps={(ops, note) => sendOps(ops, note)} onCursor={setCursor} flyTo={flyTo} iconStyle={iconStyle} />
        ) : <div className="splash">Create or open a campaign.</div>}
        <div className="statusbar">
          {cursor ? <>
            <span>{fmtLat(cursor.lat)} {fmtLon(cursor.lon)}</span>
            <span>{cursor.lat.toFixed(4)}, {cursor.lon.toFixed(4)}</span>
            <span>{cursor.near}</span>
            <span>{cursor.terrain}</span>
            <span>{cursor.owner ? state?.factions[cursor.owner]?.name : "no owner"}</span>
            <span className="muted">{cursor.cell}</span>
          </> : <span className="muted">Move the mouse over the map</span>}
        </div>
      </main>

      <aside className="right">
        {state && <>
          <ToolsPanel tool={tool} setTool={setTool} factions={factions} terrainNames={loaded.base.terrain_names} />
          <Inspector state={state} base={loaded.base} selection={selection} onOps={(ops, note) => sendOps(ops, note)}
            onFly={(lat, lon) => setFlyTo({ lat, lon, seq: Date.now() })} onClose={() => setSelection(null)} />
        </>}
      </aside>

      <footer className="bottom">
        <div className="timeline">
          {steps.map((s) => (
            <span key={s.step_no} className={"tick" + (s.step_no === step ? " current" : "")} onClick={() => goStep(s.step_no)}
              title={`step ${s.step_no}: ${s.date_from} → ${s.date_to}, ${s.edits} edit(s)`}>●<small>{s.date_to}</small></span>
          ))}
        </div>
        <div className="tabs">
          {(["briefing", "edits", "entities", "factions"] as const).map((t) => (
            <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>{t}</button>
          ))}
        </div>
        <div className="tabbody">
          {tab === "briefing" && meta?.catastrophe && (
            <div className="briefing">
              <p className="notice">{loaded.info.fiction_notice}</p>
              <h4>{meta.catastrophe.name} · {meta.start_map_name}</h4>
              <p>{meta.catastrophe.summary}</p>
              <ul>{meta.catastrophe.timeline?.map((t: any) => <li key={t.year}><b>{t.year}</b> {t.text}</li>)}</ul>
              <p className="muted small">The full generated briefing arrives with the Briefer agent (M6).</p>
            </div>
          )}
          {tab === "edits" && (
            <table className="grid">
              <thead><tr><th>#</th><th>author</th><th>note</th><th>ops</th><th></th></tr></thead>
              <tbody>{edits.map((e) => (
                <tr key={e.id} className={e.undone ? "undone" : ""}><td>{e.id}</td><td>{e.author}</td><td>{e.note}</td>
                  <td>{e.ops.map((o: Op) => o.op).join(", ")}</td><td>{e.undone ? "undone" : ""}</td></tr>
              ))}</tbody>
            </table>
          )}
          {tab === "entities" && state && (
            <table className="grid">
              <thead><tr><th>id</th><th>name</th><th>faction</th><th>echelon</th><th>activity</th><th>location</th><th>pers</th></tr></thead>
              <tbody>{Object.values(state.entities).map((e) => (
                <tr key={e.id} className="link" onClick={() => { setSelection({ type: "entity", id: e.id }); setFlyTo({ lat: e.position.lat, lon: e.position.lon, seq: Date.now() }); }}>
                  <td>{e.id}</td><td>{e.name}</td><td>{e.faction}</td><td>{e.echelon}</td><td>{e.activity}</td><td>{e.near_anchor}</td><td>{e.strength.personnel}</td></tr>
              ))}</tbody>
            </table>
          )}
          {tab === "factions" && state && (
            <table className="grid">
              <thead><tr><th></th><th>id</th><th>name</th><th>kind</th><th>capital</th><th>cells</th><th>description</th></tr></thead>
              <tbody>{factions.map((f) => (
                <tr key={f.id}><td><span className="swatch" style={{ background: f.color }} /></td><td>{f.id}</td><td>{f.name}</td><td>{f.kind}</td>
                  <td>{f.capital}</td><td>{Object.values(state.owner).filter((o) => o === f.id).length}</td><td>{f.description}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      </footer>

      {toast && <div className={`toast ${toast.kind}`} onClick={() => setToast(null)}>{toast.text}</div>}
      {confirm && (
        <div className="modal-bg">
          <div className="modal">
            <p>{confirm.text}</p>
            <button onClick={() => { const r = confirm.run; setConfirm(null); r(); }}>Discard and apply</button>
            <button onClick={() => setConfirm(null)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

function fmtDms(v: number, pos: string, neg: string): string {
  const s = v >= 0 ? pos : neg;
  v = Math.abs(v);
  const d = Math.floor(v), m = Math.floor((v - d) * 60), sec = Math.round(((v - d) * 60 - m) * 60);
  return `${d}°${String(m).padStart(2, "0")}′${String(sec).padStart(2, "0")}″${s}`;
}
const fmtLat = (v: number) => fmtDms(v, "N", "S");
const fmtLon = (v: number) => fmtDms(v, "E", "W");
