import { useEffect, useMemo, useState } from "react";
import { api } from "./api";

type Call = {
  id: number; step_no: number; role: string; provider: string; model: string; ok: number; error: string;
  usage: Record<string, number>; cost_usd: number; latency_s: number; attempts: number; created: number;
};

/** History of every agent call in the campaign; selecting one shows the full prompt and the full answer. */
export default function PromptsView({ campaign, running, onClose }: { campaign: string; running: boolean; onClose: () => void }) {
  const [calls, setCalls] = useState<Call[]>([]);
  const [total, setTotal] = useState(0);
  const [role, setRole] = useState("");
  const [step, setStep] = useState("");
  const [onlyFailed, setOnlyFailed] = useState(false);
  const [sel, setSel] = useState<number | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const [view, setView] = useState<"all" | "system" | "prompt" | "answer" | "json" | "attempts">("all");

  const load = () => api.callsAll(campaign, {
    role: role || undefined, step: step === "" ? undefined : Number(step), ok: onlyFailed ? false : undefined, limit: 1000,
  }).then((r) => { setCalls(r.calls); setTotal(r.total); });

  useEffect(() => { load(); }, [campaign, role, step, onlyFailed]);
  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(load, 3000);
    return () => window.clearInterval(id);
  }, [running, role, step, onlyFailed]);
  useEffect(() => {
    if (sel === null) { setDetail(null); return; }
    api.call(campaign, sel).then(setDetail);
  }, [sel, campaign]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (!calls.length || (e.target as HTMLElement)?.closest("input, select")) return;
      const i = calls.findIndex((c) => c.id === sel);
      if (e.key === "ArrowDown" && i < calls.length - 1) { e.preventDefault(); setSel(calls[i + 1].id); }
      if (e.key === "ArrowUp" && i > 0) { e.preventDefault(); setSel(calls[i - 1].id); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const roles = useMemo(() => Array.from(new Set(calls.map((c) => c.role.split(":")[0]))).sort(), [calls]);
  const sum = useMemo(() => calls.reduce((a, c) => ({ inp: a.inp + (c.usage.input || 0), out: a.out + (c.usage.output || 0),
    cost: a.cost + (c.cost_usd || 0) }), { inp: 0, out: 0, cost: 0 }), [calls]);
  const answerJson = detail?.data ? JSON.stringify(detail.data, null, 2) : null;

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal prompts" onClick={(e) => e.stopPropagation()}>
        <h3>Agent prompts · {campaign} <button className="close" onClick={onClose}>×</button></h3>
        <div className="prompts-body">
          <div className="prompts-list">
            <div className="row">
              <select value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="">all roles</option>
                {roles.map((r) => <option key={r}>{r}</option>)}
              </select>
              <input placeholder="step" value={step} onChange={(e) => setStep(e.target.value.replace(/\D/g, ""))} style={{ width: 50 }} />
              <label className="check"><input type="checkbox" checked={onlyFailed} onChange={(e) => setOnlyFailed(e.target.checked)} /> failed only</label>
              <button onClick={load} title="Reload">⟳</button>
            </div>
            <p className="muted small">{calls.length} of {total} call(s) · tokens {sum.inp.toLocaleString()} in / {sum.out.toLocaleString()} out · ${sum.cost.toFixed(4)}{running ? " · live" : ""}</p>
            <div className="prompts-table">
              <table className="grid">
                <thead><tr><th>#</th><th>step</th><th>role</th><th>model</th><th></th><th>in/out</th><th>s</th></tr></thead>
                <tbody>{calls.map((c) => (
                  <tr key={c.id} className={"link" + (c.id === sel ? " sel" : "")} onClick={() => setSel(c.id)}>
                    <td>{c.id}</td><td>{c.step_no}</td><td>{c.role}</td><td className="small">{c.provider} · {c.model}</td>
                    <td className={c.ok ? "ok" : "bad"} title={c.error}>{c.ok ? "✓" : "✗"}{c.attempts > 1 ? ` ×${c.attempts}` : ""}</td>
                    <td className="small">{c.usage.input}/{c.usage.output}</td><td className="small">{c.latency_s}</td>
                  </tr>
                ))}</tbody>
              </table>
              {!calls.length && <p className="muted">No AI calls yet. Run steps with “use AI agents”.</p>}
            </div>
          </div>
          <div className="prompts-detail">
            {!detail ? <p className="muted">Select a call on the left (↑/↓ to move).</p> : <>
              <div className="kv"><b>#{detail.id}</b> · step {detail.step_no} · <b>{detail.role}</b> · {detail.provider} · {detail.model}
                · {detail.ok ? <span className="ok">ok</span> : <span className="bad">failed</span>} · {detail.attempts} attempt(s)
                · {detail.latency_s} s · stop: {detail.stop_reason || "—"}</div>
              {detail.error && <p className="bad small">{detail.error}</p>}
              <div className="row">
                {(["all", "system", "prompt", "answer", "json", "attempts"] as const).filter((v) => v !== "attempts" || (detail.history?.length ?? 0) > 1).map((v) => (
                  <button key={v} className={view === v ? "active" : ""} onClick={() => setView(v)}>{v}</button>))}
              </div>
              {(view === "all" || view === "system") && <Block title="System prompt" text={detail.system} />}
              {(view === "all" || view === "prompt") && <Block title="User prompt (last attempt)" text={detail.prompt} />}
              {(view === "all" || view === "answer") && <Block title="Raw answer" text={detail.text || "(empty)"} />}
              {(view === "all" || view === "json") && answerJson && <Block title="Parsed answer (JSON)" text={answerJson} />}
              {(view === "all" || view === "attempts") && (detail.history?.length ?? 0) > 1 && detail.history.map((h: any) => (
                <div key={h.attempt} className="attempt">
                  <h4>Attempt {h.attempt}{h.problems?.length ? <span className="bad small"> · rejected: {h.problems.join("; ")}</span> : null}</h4>
                  {h.attempt > 1 && <Block title="Repair prompt" text={h.prompt} />}
                  <Block title="Answer" text={h.text || "(empty)"} />
                </div>
              ))}
            </>}
          </div>
        </div>
      </div>
    </div>
  );
}

function Block({ title, text }: { title: string; text: string }) {
  return (
    <div className="pblock">
      <div className="pblock-head"><b>{title}</b> <span className="muted small">{(text ?? "").length.toLocaleString()} chars</span>
        <button onClick={() => navigator.clipboard?.writeText(text ?? "")}>copy</button></div>
      <pre>{text}</pre>
    </div>
  );
}
