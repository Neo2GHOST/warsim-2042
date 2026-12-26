import { useEffect, useState } from "react";
import { api, type ExamStatus } from "./api";
import ModelExam from "./ModelExam";

const ROLES = ["faction.leader", "faction.staff", "faction.minor", "world.events", "god.judge", "god.adjudicator", "god.intel", "god.chronicler", "god.briefer", "god.illustrator", "default"];
const ROLE_HELP: Record<string, string> = {
  "faction.leader": "Head of state of each side: strategy, statements, notebook",
  "faction.staff": "General staff of each side: one order per unit",
  "faction.minor": "States outside the war: trade, aid, diplomacy, pressure",
  "world.events": "The world: nature, civilians, accidents, chance",
  "god.judge": "God: decides who wins each battle, within limits set by the engine",
  "god.adjudicator": "God: friction, damage and narrative for each active sector",
  "god.intel": "God: intelligence report for each side from its observations",
  "god.chronicler": "God: chronicle and public news of the step",
  "god.briefer": "God: opening briefing for the player",
  "god.illustrator": "God: describes the most important events for the image model",
  default: "Any other role",
};

/** Settings of the model the game was tuned with: Gemma 26B in LM Studio (Bionic) on a GPU with 24 GB. */
const RECOMMENDED: [string, string, string][] = [
  ["Model", "google/gemma-4-26b-a4b-qat", "quantization Q4_0, a 15.6 GB file"],
  ["Context length", "60160", "shared by all tasks, about 15k tokens for each"],
  ["Parallel tasks (max concurrent predictions)", "4", "the same number as parallel in the table below"],
  ["GPU offload", "all layers", "the whole model in GPU memory"],
  ["KV cache in GPU memory", "on", ""],
  ["Unified KV cache", "on", "tasks share the context, so a long one can take more than its part"],
  ["K and V cache type", "F16", "not quantized"],
  ["Flash attention", "on", ""],
  ["Evaluation batch size", "1024", ""],
  ["Physical batch size", "1120", ""],
  ["Keep model in memory, mmap", "on", ""],
  ["CPU threads", "12", "depends on your processor"],
  ["Speculative decoding", "off", ""],
  ["Thinking (effort below)", "none", "set by the game; thinking is 3 to 5 times slower with little gain. A model that cannot stop thinking gets its lowest effort"],
];

export default function AISettings({ onClose, notify }: { onClose: () => void; notify: (t: string, k?: "ok" | "warn" | "err") => void }) {
  const [cfg, setCfg] = useState<any>(null);
  const [hasKey, setHasKey] = useState<Record<string, boolean>>({});
  const [pics, setPics] = useState<{ mode: string; max_per_step: number; missing: string[] } | null>(null);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [tests, setTests] = useState<Record<string, any>>({});
  const [newProv, setNewProv] = useState("");
  const [exam, setExam] = useState<ExamStatus | null>(null);
  useEffect(() => {   // an exam goes on when this window is closed
    api.aiExam().then(setExam).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (!exam?.running) return;
    const id = window.setInterval(() => api.aiExam().then(setExam).catch(() => undefined), 1000);
    return () => window.clearInterval(id);
  }, [exam?.running]);
  const startExam = async (n: string) => {
    try { setExam(await api.aiExamStart(n, cfg)); } catch (e) { notify(String((e as Error).message), "err"); }
  };

  useEffect(() => { api.aiConfig().then((r) => { setCfg(r.config); setHasKey(r.has_key); setPics(r.pictures ?? null); }); }, []);
  if (!cfg) return null;

  const setProv = (n: string, k: string, v: any) => setCfg({ ...cfg, providers: { ...cfg.providers, [n]: { ...cfg.providers[n], [k]: v } } });
  const setRoute = (r: string, k: string, v: any) => setCfg({ ...cfg, routing: { ...cfg.routing, [r]: { ...(cfg.routing[r] ?? { provider: Object.keys(cfg.providers)[0] }), [k]: v } } });
  const save = async () => {
    try {
      const r = await api.aiSave(cfg);
      setCfg(r.config); setHasKey(r.has_key);
      notify("AI settings saved");
    } catch (e) { notify(String((e as Error).message), "err"); }
  };
  const saveKey = async (n: string) => {
    await api.aiSecret(n, keys[n] || null);
    setKeys({ ...keys, [n]: "" });
    const r = await api.aiConfig();
    setHasKey(r.has_key);
    notify(keys[n] ? `Key for ${n} stored locally (config/secrets.local.yaml, not in git)` : `Key for ${n} removed`);
  };
  const test = async (n: string) => {
    setTests({ ...tests, [n]: { running: true } });
    try { setTests({ ...tests, [n]: await api.aiTest(n, cfg) }); }
    catch (e) { setTests({ ...tests, [n]: { ok: false, error: String((e as Error).message) } }); }
  };

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal settings" onClick={(e) => e.stopPropagation()}>
        <h3>AI settings <button className="close" onClick={onClose}>×</button></h3>
        <div className="ai-size">
          <b>Which model is enough?</b> At least 14B (billion parameters), ideally more than 25B. Smaller models often give orders
          that make no sense or answers the game cannot use.
          <p><b>Bigger is also slower.</b> On a local GPU, large models can slow the game down considerably, so the speed of the GPU and the size of its
            memory (VRAM) matter too. The whole model has to fit into VRAM; if it does not, the game will be very slow. A 26B model with the settings below needs a GPU with 24 GB.</p>
          Test only checks the connection; <b>Can it play?</b> tries the model on every task of the game (one to several minutes) and estimates how long one step will take.
          <details>
            <summary data-tour="ai-recommended"><b>Recommended settings for a GPU with 24 GB:</b> 4 parallel tasks, context 60k tokens in total (15k per task)</summary>
            <table className="grid">
              <tbody>{RECOMMENDED.map(([k, v, note]) => <tr key={k}><td>{k}</td><td><b>{v}</b></td><td className="muted small">{note}</td></tr>)}</tbody>
            </table>
            <p>Set these values when you load the model in LM Studio (Bionic); the names there can differ slightly. If no model is loaded, the game loads it
              with the context and parallel tasks from the table below. A model that is already loaded stays as it is. With less GPU memory, lower
              the number of tasks and the context together, and keep about 15k tokens per task.</p>
          </details>
        </div>
        <h4>Providers</h4>
        <table className="grid">
          <thead><tr><th>name</th><th>type</th><th>base URL</th><th>model</th><th>key env</th><th>JSON</th><th title="none: no thinking; a model in LM Studio that cannot stop thinking gets its lowest effort">effort</th><th>parallel</th><th title="Tokens shared by all parallel tasks; used when the game loads the model in LM Studio">context</th><th>key</th><th></th></tr></thead>
          <tbody>{Object.entries(cfg.providers as Record<string, any>).map(([n, p]) => (
            <tr key={n}>
              <td><b>{n}</b></td>
              <td><select value={p.type} onChange={(e) => setProv(n, "type", e.target.value)}>
                <option value="anthropic">anthropic</option><option value="openai_compatible">openai_compatible</option></select></td>
              <td data-tour="ai-url">{p.type !== "anthropic" && <input value={p.base_url ?? ""} onChange={(e) => setProv(n, "base_url", e.target.value)} style={{ width: 210 }} />}</td>
              <td data-tour="ai-model"><input value={p.model ?? ""} placeholder={p.type === "anthropic" ? "per role" : "auto"} onChange={(e) => setProv(n, "model", e.target.value)} style={{ width: 110 }} /></td>
              <td><input value={p.api_key_env ?? ""} placeholder={p.type === "anthropic" ? "ANTHROPIC_API_KEY" : ""} onChange={(e) => setProv(n, "api_key_env", e.target.value)} style={{ width: 120 }} /></td>
              <td>{p.type !== "anthropic" && <select value={p.json_mode ?? "json_schema"} onChange={(e) => setProv(n, "json_mode", e.target.value)}>
                <option>json_schema</option><option>json_object</option><option>none</option></select>}</td>
              <td>{p.type !== "anthropic" && <select value={p.reasoning_effort ?? ""} onChange={(e) => setProv(n, "reasoning_effort", e.target.value || undefined)}>
                <option value="">-</option><option>none</option><option>low</option><option>medium</option><option>high</option></select>}</td>
              <td><input type="number" min={1} max={16} value={p.max_concurrency ?? 2} onChange={(e) => setProv(n, "max_concurrency", Number(e.target.value))} style={{ width: 46 }} /></td>
              <td>{p.engine === "lmstudio" && <input type="number" min={4096} step={64} value={p.context_length ?? 60160} onChange={(e) => setProv(n, "context_length", Number(e.target.value))} style={{ width: 70 }} />}</td>
              <td>{p.type === "anthropic" ? <span className="muted small">env / ant login</span> : <span className="nowrap">
                <input type="password" placeholder={hasKey[n] ? "•••• set" : "none"} value={keys[n] ?? ""} onChange={(e) => setKeys({ ...keys, [n]: e.target.value })} style={{ width: 80 }} />
                <button onClick={() => saveKey(n)}>set</button></span>}</td>
              <td className="nowrap" data-tour="ai-test"><button onClick={() => test(n)} title="Is the server there and does it answer?">Test</button> {p.type !== "anthropic" &&
                <button disabled={exam?.running} data-tour="ai-exam" onClick={() => startExam(n)} title="Try the model on every task of the game and evaluate it">Can it play?</button>} {tests[n] && (tests[n].running ? "…" :
                <span className={tests[n].ok ? "ok" : "bad"} title={tests[n].error ?? JSON.stringify(tests[n].answer)}>
                  {tests[n].ok ? `ok ${tests[n].latency_s}s ${tests[n].model}` : `failed: ${String(tests[n].error).slice(0, 80)}`}</span>)}</td>
            </tr>
          ))}</tbody>
        </table>
        <div className="row">
          <input placeholder="new provider name, e.g. gpu2" value={newProv} onChange={(e) => setNewProv(e.target.value.replace(/[^a-z0-9_]/gi, ""))} />
          <button disabled={!newProv || cfg.providers[newProv]} onClick={() => {
            setCfg({ ...cfg, providers: { ...cfg.providers, [newProv]: { type: "openai_compatible", base_url: "http://127.0.0.1:8080/v1", model: "auto", json_mode: "json_schema", max_concurrency: 1 } } });
            setNewProv("");
          }}>Add provider</button>
        </div>
        {exam && <ModelExam exam={exam} onStop={() => api.aiExamStop().then(setExam)} />}
        <h4>Roles</h4>
        <table className="grid">
          <thead><tr><th>role</th><th>provider</th><th>model</th><th>effort</th><th>max tokens</th><th></th></tr></thead>
          <tbody>{ROLES.map((r) => {
            const x = cfg.routing[r] ?? {};
            const prov = cfg.providers[x.provider];
            return (
              <tr key={r}>
                <td><b>{r}</b></td>
                <td><select value={x.provider ?? ""} onChange={(e) => setRoute(r, "provider", e.target.value)}>
                  {Object.keys(cfg.providers).map((n) => <option key={n}>{n}</option>)}</select></td>
                <td><input value={x.model ?? ""} placeholder={prov?.type === "anthropic" ? "claude-opus-5-5" : "provider default"}
                  onChange={(e) => setRoute(r, "model", e.target.value || undefined)} style={{ width: 140 }} /></td>
                <td>{prov?.type === "anthropic"
                  ? <select value={x.effort ?? "medium"} onChange={(e) => setRoute(r, "effort", e.target.value)}>
                      <option>low</option><option>medium</option><option>high</option><option>xhigh</option></select>
                  : <select value={x.reasoning_effort ?? ""} onChange={(e) => setRoute(r, "reasoning_effort", e.target.value || undefined)}>
                      <option value="">-</option><option>none</option><option>low</option><option>medium</option><option>high</option></select>}</td>
                <td><input type="number" min={500} max={64000} step={500} value={x.max_tokens ?? 8000} onChange={(e) => setRoute(r, "max_tokens", Number(e.target.value))} style={{ width: 70 }} /></td>
                <td className="muted small">{ROLE_HELP[r]}</td>
              </tr>
            );
          })}</tbody>
        </table>
        <h4>Pictures of events</h4>
        <div className="row">
          <label>Draw <select value={cfg.pictures?.mode ?? pics?.mode ?? "step"} onChange={(e) => setCfg({ ...cfg, pictures: { ...cfg.pictures, mode: e.target.value } })}>
            <option value="step">after every turn</option><option value="off">never</option></select></label>
          <label>at most <input type="number" min={1} max={30} value={cfg.pictures?.max_per_step ?? pics?.max_per_step ?? 12}
            onChange={(e) => setCfg({ ...cfg, pictures: { ...cfg.pictures, max_per_step: Number(e.target.value) } })} style={{ width: 46 }} /> pictures per turn</label>
          {pics && <span className={pics.missing.length ? "bad" : "ok"}>{pics.missing.length ? "image generator not installed" : "image generator ready"}</span>}
        </div>
        <p className="muted small">A small image model on the same GPU draws the important events: strikes that hit, weapons of mass destruction, disasters and their victims, epidemics, accidents, unrest, sabotage,
          propaganda, statements of leaders, capitulation. The two models never work at the same time: the language model is unloaded meanwhile and loaded again, which makes a turn half a minute to a minute longer.
          {pics && pics.missing.length > 0 && <> Install it (about 11 GB) with <code>.venv\Scripts\python tools\get_image_generator.py</code>; without it the game runs without pictures.</>}</p>
        <h4>Budget</h4>
        <div className="row">
          <label>per step $ <input type="number" step={0.5} min={0} value={cfg.budget?.max_usd_per_step ?? 5} onChange={(e) => setCfg({ ...cfg, budget: { ...cfg.budget, max_usd_per_step: Number(e.target.value) } })} style={{ width: 70 }} /></label>
          <label>per run $ <input type="number" step={1} min={0} value={cfg.budget?.max_usd_per_run ?? 50} onChange={(e) => setCfg({ ...cfg, budget: { ...cfg.budget, max_usd_per_run: Number(e.target.value) } })} style={{ width: 70 }} /></label>
          <label className="check"><input type="checkbox" checked={cfg.fallback_to_rules !== false} onChange={(e) => setCfg({ ...cfg, fallback_to_rules: e.target.checked })} /> fall back to rules when an agent fails</label>
        </div>
        <p className="muted small">Claude: sign in on this computer with <code>ant auth login</code> (or set ANTHROPIC_API_KEY) and restart the server. Without credentials the God roles fall back to the rule engine.</p>
        <div className="row"><button className="active" onClick={save}>Save</button><button onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}
