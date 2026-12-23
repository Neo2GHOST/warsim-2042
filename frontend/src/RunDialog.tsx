import { useState } from "react";

const SIZES: [string, string, number][] = [["6h", "6 hours", 0.25], ["12h", "12 hours", 0.5], ["1d", "1 day", 1],
  ["2d", "2 days", 2], ["3d", "3 days", 3], ["7d", "7 days", 7]];
const PRESETS: [string, number, string][] = [["Detailed", 7, "1d"], ["Campaign", 30, "3d"], ["Fast forward", 90, "7d"], ["Battle", 2, "6h"]];
const PAUSES: [string, string][] = [["key_moment", "key moment"], ["big_battle", "battle with 500+ casualties"],
  ["objective_lost", "objective changes hands"], ["warning", "engine warning"]];

export type RunParams = { advance: number; size: string; pause: string[]; reroll: boolean; useAi?: boolean;
  unlimited?: boolean; pauseUnlimited?: string[] };   // an unlimited run has its own pause list, empty by default

export default function RunDialog({ from, onRun, onClose }: {
  from: string; onRun: (p: RunParams) => void; onClose: () => void;
}) {
  const [p, setP] = useState<RunParams>(() => {
    try { return JSON.parse(localStorage.getItem("warsim.run.v2") ?? "") as RunParams; }
    catch { return { advance: 7, size: "1d", pause: ["key_moment"], reroll: false, useAi: true }; }
  });
  const days = SIZES.find((s) => s[0] === p.size)?.[2] ?? 1;
  const steps = Math.max(1, Math.round(p.advance / days));
  const pauseKey = p.unlimited ? "pauseUnlimited" : "pause";
  const pauses = p[pauseKey] ?? [];
  const go = () => { localStorage.setItem("warsim.run.v2", JSON.stringify(p)); onRun(p); };
  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal run" onClick={(e) => e.stopPropagation()}>
        <h3>Run from {from}</h3>
        <div className="row">{PRESETS.map(([n, adv, size]) => (
          <button key={n} onClick={() => setP({ ...p, advance: adv, size, unlimited: false })}>{n}</button>))}</div>
        <div className="form">
          <label data-tour="advance">Advance by <span className="advance"><input type="number" disabled={p.unlimited} min={0.25} max={3650} step={0.25} value={p.advance}
            onChange={(e) => setP({ ...p, advance: Number(e.target.value) })} style={{ width: 80 }} /> days
            <label className="check"><input type="checkbox" checked={!!p.unlimited} onChange={(e) => setP({ ...p, unlimited: e.target.checked })} /> <b>∞ unlimited</b>, until I stop it</label></span></label>
          <label data-tour="size">Step size <select value={p.size} onChange={(e) => setP({ ...p, size: e.target.value })}>
            {SIZES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        </div>
        <div><b>Pause on</b>
          {PAUSES.map(([k, l]) => (
            <label key={k} className="check"><input type="checkbox" checked={pauses.includes(k)}
              onChange={(e) => setP({ ...p, [pauseKey]: e.target.checked ? [...pauses, k] : pauses.filter((x) => x !== k) })} /> {l}</label>
          ))}
          <label className="check"><input type="checkbox" checked={p.reroll} onChange={(e) => setP({ ...p, reroll: e.target.checked })} /> reroll dice (new random outcomes)</label>
          <label className="check" data-tour="use-ai"><input type="checkbox" checked={!!p.useAi} onChange={(e) => setP({ ...p, useAi: e.target.checked })} /> <b>use AI agents</b> (providers and roles from AI settings)</label>
        </div>
        <p className="muted">{p.unlimited ? "Runs step after step until you press Stop (also with the browser closed); steps" : `${steps} step(s)`} of {SIZES.find((s) => s[0] === p.size)?.[1]}. {p.useAi
          ? "AI decides for the sides, the minor states, the world and God. Local models are free but take one to a few minutes per step; Claude roles cost money (budget in AI settings). If a single agent fails, the rules replace it."
          : "Rule-based stand-ins for all agents: no AI calls, no cost."} When a side capitulates, one more turn writes the final report and the run stops; you can then continue.</p>
        <div className="row">
          <button className="active" data-tour="go" onClick={go}>▶ {p.unlimited ? "Run until stopped" : `Run ${steps} step(s)`}</button>
          <button onClick={onClose}>Cancel</button>
        </div>
      </div>
    </div>
  );
}
