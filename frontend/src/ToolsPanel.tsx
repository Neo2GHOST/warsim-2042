import type { Tool } from "./MapView";
import { ECHELONS, ENTITY_KINDS, MARKER_TYPES, type Faction } from "./types";
import { UNIT_TYPES, UNIT_TYPE_LABEL } from "./unitIcons";

const MODES: [Tool["mode"], string, string][] = [
  ["select", "Select", "Click units, markers, objectives or hex cells to inspect them"],
  ["move", "Move", "Drag units and markers"],
  ["owner", "Border", "Paint hex ownership (drag)"],
  ["terrain", "Terrain", "Paint terrain (drag)"],
  ["control", "Control", "Paint firm / contested / grey zone (drag)"],
  ["add_entity", "+ Unit", "Click the map to place a new unit or person"],
  ["add_marker", "+ Marker", "Click to place a marker; trajectories: click start, then target"],
];

const SIDC_PRESETS: [string, string][] = [
  ["SFGPUCI----H---", "Infantry brigade"], ["SFGPUCIZ---H---", "Mechanized brigade"], ["SFGPUCA----H---", "Tank brigade"],
  ["SFGPUCF----H---", "Artillery brigade"], ["SFGPUCFR---H---", "Rocket artillery brigade"], ["SFGPUCR----E---", "Recon detachment"],
  ["SFGPUCI----I---", "Infantry division"], ["SFGPUCI---AJ---", "Corps HQ"], ["SFGPUSS--------", "Supply convoy"],
  ["SFSPCL---------", "Warship / flotilla"], ["SFAPMF---------", "Air group"], ["SFAPMFQ--------", "Drone group"],
];

export default function ToolsPanel({ tool, setTool, factions, terrainNames }: {
  tool: Tool; setTool: (t: Tool) => void; factions: Faction[]; terrainNames: string[];
}) {
  const set = (patch: Partial<Tool>) => setTool({ ...tool, ...patch });
  const paint = tool.mode === "owner" || tool.mode === "terrain" || tool.mode === "control";
  return (
    <section className="tools">
      <h3>Edit tools (God)</h3>
      <div className="modes">
        {MODES.map(([m, label, tip]) => (
          <button key={m} title={tip} className={tool.mode === m ? "active" : ""} onClick={() => set({ mode: m })}>{label}</button>
        ))}
      </div>
      {tool.mode === "owner" && (
        <label>Owner <select value={tool.owner ?? ""} onChange={(e) => set({ owner: e.target.value || null })}>
          <option value="">(no owner)</option>
          {factions.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select></label>
      )}
      {tool.mode === "terrain" && (
        <label>Terrain <select value={tool.terrain} onChange={(e) => set({ terrain: e.target.value })}>
          {terrainNames.map((t) => <option key={t}>{t}</option>)}
        </select></label>
      )}
      {tool.mode === "control" && (
        <label>Control <select value={tool.control} onChange={(e) => set({ control: e.target.value as Tool["control"] })}>
          <option>firm</option><option>contested</option><option>grey</option>
        </select></label>
      )}
      {paint && (
        <label>Brush radius <input type="range" min={0} max={4} value={tool.radius}
          onChange={(e) => set({ radius: Number(e.target.value) })} /> {tool.radius}</label>
      )}
      {tool.mode === "add_marker" && (
        <label>Marker <select value={tool.markerType} onChange={(e) => set({ markerType: e.target.value })}>
          {MARKER_TYPES.map((t) => <option key={t} value={t}>{t.replace(/_/g, " ")}</option>)}
        </select></label>
      )}
      {tool.mode === "add_entity" && (
        <div className="form">
          <label>Faction <select value={tool.entity.faction} onChange={(e) => set({ entity: { ...tool.entity, faction: e.target.value } })}>
            {factions.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select></label>
          <label>Kind <select value={tool.entity.kind} onChange={(e) => set({ entity: { ...tool.entity, kind: e.target.value } })}>
            {ENTITY_KINDS.map((k) => <option key={k}>{k}</option>)}
          </select></label>
          <label>Name <input value={tool.entity.name} placeholder="e.g. 41st Mechanized Brigade"
            onChange={(e) => set({ entity: { ...tool.entity, name: e.target.value } })} /></label>
          <label>Echelon <select value={tool.entity.echelon} onChange={(e) => set({ entity: { ...tool.entity, echelon: e.target.value } })}>
            {ECHELONS.map((k) => <option key={k}>{k}</option>)}
          </select></label>
          {(tool.entity.kind === "unit" || tool.entity.kind === "detachment") && (
            <label>Icon <select value={tool.entity.unit_type} onChange={(e) => set({ entity: { ...tool.entity, unit_type: e.target.value } })}>
              {UNIT_TYPES.map((u) => <option key={u} value={u}>{UNIT_TYPE_LABEL[u]}</option>)}
            </select></label>
          )}
          {tool.entity.kind !== "person" && (
            <label>APP-6 <select value={tool.entity.symbol} onChange={(e) => set({ entity: { ...tool.entity, symbol: e.target.value } })}>
              {SIDC_PRESETS.map(([s, n]) => <option key={s} value={s}>{n}</option>)}
            </select></label>
          )}
        </div>
      )}
      <p className="muted small">Esc = select · Ctrl+Z / Ctrl+Y = undo / redo</p>
    </section>
  );
}
