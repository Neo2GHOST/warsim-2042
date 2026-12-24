/** Timers and frames that keep their pace while the window is minimised or covered. There the browser draws no frames
 *  and lets the timers of the page fire once a second or even once a minute; the timers of a worker are not slowed down. */
const HIDDEN_FRAME_MS = 100;   // nobody sees these frames: often enough for the sounds and the course of a scene

const jobs = new Map<number, () => void>();
let last = 0, worker: Worker | null = null;

function run(id: number) {
  const fn = jobs.get(id);
  jobs.delete(id);
  fn?.();
}

try {
  const code = "const t=new Map();onmessage=({data:[id,ms]})=>{clearTimeout(t.get(id));t.delete(id);if(ms>=0)t.set(id,setTimeout(()=>{t.delete(id);postMessage(id)},ms))}";
  worker = new Worker(URL.createObjectURL(new Blob([code], { type: "text/javascript" })));
  worker.onmessage = (e: MessageEvent<number>) => run(e.data);
  worker.onerror = () => { worker = null; [...jobs.keys()].forEach((id) => window.setTimeout(run, 0, id)); };
} catch { /* no workers here: the timers of the page must do */ }

const start = (id: number, ms: number) => { if (worker) worker.postMessage([id, ms]); else window.setTimeout(run, ms, id); };

/** Like setTimeout. */
export function later(fn: () => void, ms: number): number {
  jobs.set(++last, fn);
  start(last, Math.max(0, ms));
  return last;
}

/** Cancels later() and nextFrame(). */
export function cancel(id: number | undefined) {
  if (id !== undefined && jobs.delete(id)) worker?.postMessage([id, -1]);
}

const frames = new Set<number>();   // waiting for a frame that never comes once the page is hidden
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) return;
  frames.forEach((id) => start(id, 0));
  frames.clear();
});

/** Like requestAnimationFrame. */
export function nextFrame(fn: () => void): number {
  if (document.hidden) return later(fn, HIDDEN_FRAME_MS);
  const id = ++last;
  jobs.set(id, fn);
  frames.add(id);
  requestAnimationFrame(() => { if (frames.delete(id)) run(id); });
  return id;
}
