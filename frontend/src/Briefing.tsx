import { useState } from "react";
import type { WorldState } from "./types";

export type BriefingData = { notice: string; world: string; factions: { id: string; title: string; text: string }[]; why_war: string; author?: string };

/** Opening briefing (design 1.4): read, edit, or have the Briefer agent rewrite it. */
export default function Briefing({ data, meta, state, busy, onSave, onGenerate }: {
  data: BriefingData | null; meta: any; state: WorldState | null; busy: boolean;
  onSave: (b: BriefingData) => void; onGenerate: () => void;
}) {
  const [edit, setEdit] = useState<BriefingData | null>(null);
  if (edit) {
    return (
      <div className="briefing">
        <h4>The World in 2042</h4>
        <textarea className="bigtext" value={edit.world} onChange={(e) => setEdit({ ...edit, world: e.target.value })} style={{ minHeight: 140 }} />
        <h4>States and groups</h4>
        {edit.factions.map((c, i) => (
          <label key={c.id} className="bcard-edit"><b>{c.title}</b>
            <textarea className="bigtext" value={c.text}
              onChange={(e) => setEdit({ ...edit, factions: edit.factions.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)) })} /></label>
        ))}
        <h4>Why war, why now</h4>
        <textarea className="bigtext" value={edit.why_war} onChange={(e) => setEdit({ ...edit, why_war: e.target.value })} />
        <div className="row"><button className="active" onClick={() => { onSave({ ...edit, author: "user" }); setEdit(null); }}>Save briefing</button>
          <button onClick={() => setEdit(null)}>Cancel</button>
          <span className="muted small">The faction agents read the world text, the reasons for the war and their own card.</span></div>
      </div>
    );
  }
  return (
    <div className="briefing">
      <p className="notice">{data?.notice ?? "WARSIM 2042 is an AI-generated work of fiction."}</p>
      <h4>{meta?.catastrophe?.name} · {meta?.start_map_name} <span className="muted small">{data?.author ? `(${data.author})` : ""}</span>
        {data && <button className="tiny" disabled={busy} onClick={() => setEdit(data)}>✎ edit</button>}
        <button className="tiny" disabled={busy} onClick={onGenerate}>{busy ? "Briefer agent writing…" : "✨ Rewrite with the Briefer agent"}</button></h4>
      {data ? <>
        <h4>The World in 2042</h4>
        {data.world.split(/\n\n+/).map((p, i) => <p key={i}>{p}</p>)}
        <h4>States and groups</h4>
        <div className="bcards">
          {data.factions.map((c) => (
            <div key={c.id} className="bcard" style={{ borderLeftColor: state?.factions[c.id]?.color ?? "#999" }}>
              <b>{c.title}</b><p>{c.text}</p>
            </div>
          ))}
        </div>
        <h4>Why war, why now</h4>
        <p>{data.why_war}</p>
      </> : <>
        <p>{meta?.catastrophe?.summary}</p>
        <ul>{meta?.catastrophe?.timeline?.map((t: any) => <li key={t.year}><b>{t.year}</b> {t.text}</li>)}</ul>
        <p className="muted small">This campaign was created before briefings existed: use “Rewrite with the Briefer agent”.</p>
      </>}
    </div>
  );
}
