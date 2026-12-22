import type { ExamStatus } from "./api";

const VERDICT = {
  good: ["Suitable", "The model manages every task of the game."],
  limited: ["Usable with limits", "The war will work, but some tasks are weak. Failed answers are replaced by simple rules."],
  bad: ["Not suitable", "The model fails at tasks that decide the war. Choose a larger one."],
} as const;
const GRADE = { good: "✓ good", weak: "~ weak", bad: "✕ fails" } as const;

function sizeNote(b: number | null, min: number, good: number): string {
  if (b === null) return "size unknown";
  return `${b}B: ${b < min ? `below the minimum of ${min}B` : b <= good ? `above the minimum, over ${good}B is better` : "recommended size"}`;
}

/** Progress and result of the exam of a model. */
export default function ModelExam({ exam, onStop }: { exam: ExamStatus; onStop: () => void }) {
  const r = exam.result;
  if (exam.running) {
    const share = exam.total ? exam.done! / exam.total : 0;
    return (
      <div className="exam" role="status">
        <b>{exam.provider}</b> {exam.stopping ? "stopping after the current answers…" : exam.total ? `plays the tasks of the game: ${exam.done} / ${exam.total}` : "is being loaded and the tasks prepared…"}
        <span className="exam-bar"><i style={{ width: `${share * 100}%` }} /></span>
        <button disabled={exam.stopping} onClick={onStop}>Stop</button>
      </div>
    );
  }
  if (exam.error) return <div className="exam"><b>{exam.provider}</b>: {exam.error === "stopped" ? "exam stopped" : <span className="bad">exam failed: {exam.error}</span>}</div>;
  if (!r) return null;
  const [title, text] = VERDICT[r.verdict];
  return (
    <div className={`exam verdict-${r.verdict}`} role="status">
      <h4>{title}: {r.model}</h4>
      <p>{text} <span className="muted">({sizeNote(r.size_b, exam.min_b, exam.good_b)})</span></p>
      {r.step_seconds !== null && <p>One step of the simulation will take about {r.step_seconds < 90 ? `${r.step_seconds} seconds` : `${Math.round(r.step_seconds / 60)} minutes`}.</p>}
      <table className="grid">
        <thead><tr><th>task</th><th>result</th><th>usable answers</th><th>correct</th><th>s per answer</th><th>problems found</th></tr></thead>
        <tbody>{r.tasks.map((t) => (
          <tr key={t.key}>
            <td>{t.label}{t.important && <b title="Decides the course of the war"> ★</b>}</td><td className={`grade-${t.grade}`}>{GRADE[t.grade]}</td>
            <td>{t.answers.join(" / ")}</td><td>{t.checks.join(" / ")}</td><td>{t.seconds ?? "–"}</td>
            <td className="exam-problems" title={t.problems.join("\n")}>{t.problems[0] ?? ""}{t.problems.length > 1 ? ` (+${t.problems.length - 1})` : ""}</td>
          </tr>))}</tbody>
      </table>
      <p className="muted small">★ decides the course of the war. The game checks facts and rules: valid answers, orders a unit can carry out, winners of clear battles,
        no invented numbers. It cannot judge style or how clever a strategy is; read the samples yourself.</p>
      {Object.entries(r.samples).map(([k, v]) => <details key={k}><summary>Sample: {k}</summary><p>{v}</p></details>)}
    </div>
  );
}
