import type { EventPicture, Op, Place, StepInfo, Tracks, WorldBase, WorldState } from "./types";

export type ExamResult = {
  verdict: "good" | "limited" | "bad"; model: string; size_b: number | null; seconds: number; calls: number; step_seconds: number | null;
  samples: Record<string, string>;
  tasks: { key: string; label: string; grade: "good" | "weak" | "bad"; important: boolean; answers: [number, number]; checks: [number, number];
    seconds: number | null; problems: string[] }[];
};
export type ExamStatus = { running: boolean; provider?: string; done?: number; total?: number; stopping?: boolean; error?: string;
  result?: ExamResult | null; min_b: number; good_b: number };

export type RunStatus = {
  running: boolean; phase: string; done_steps: number; total_steps: number; last_step: number | null;
  message: string; stop_reason: string; error: string; started: number; log: string[]; use_ai?: boolean; cost_usd?: number;
  progress?: number; eta_s?: number | null; stopping?: boolean; picture_note?: string; only_pictures?: boolean;
};

export class ApiError extends Error {
  constructor(public status: number, public body: any) {
    super(typeof body?.detail === "string" ? body.detail : (body?.errors?.join("; ") ?? `HTTP ${status}`));
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  const text = await r.text();
  const body = text ? JSON.parse(text) : null;
  if (!r.ok) throw new ApiError(r.status, body);
  return body as T;
}

export const pictureUrl = (name: string, p: EventPicture) => `/api/campaigns/${encodeURIComponent(name)}/pictures/${p.img}`;

export const api = {
  pictures: (name: string) => req<EventPicture[]>(`/api/campaigns/${encodeURIComponent(name)}/pictures`),
  makePictures: (name: string, step: number) => req<RunStatus>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/pictures`, { method: "POST" }),
  info: () => req<{ fiction_notice: string; attribution: string; marker_ttl: Record<string, number>; can_draw?: boolean }>("/api/info"),
  world: () => req<WorldBase>("/api/world"),
  gazetteer: () => req<Place[]>("/api/gazetteer"),
  layer: (name: string) => req<GeoJSON.FeatureCollection>(`/api/layers/${name}`),
  scenarios: () => req<{ catastrophes: any[]; start_maps: any[] }>("/api/scenarios"),
  campaigns: () => req<string[]>("/api/campaigns"),
  createCampaign: (name: string, catastrophe: string) =>
    req<{ name: string }>("/api/campaigns", { method: "POST", body: JSON.stringify({ name, catastrophe }) }),
  campaign: (name: string) =>
    req<{ name: string; meta: any; steps: StepInfo[]; trash: { steps: number; after_step: number | null }; run?: RunStatus }>(
      `/api/campaigns/${encodeURIComponent(name)}`),
  state: (name: string, step: number) => req<WorldState>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/state`),
  tracks: (name: string) => req<Tracks>(`/api/campaigns/${encodeURIComponent(name)}/tracks`),
  edits: (name: string, step: number) => req<any[]>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/edits`),
  ops: (name: string, step: number, ops: Op[], confirm_discard = false, note = "") =>
    req<{ ok: boolean; warnings: string[] }>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/ops`, {
      method: "POST", body: JSON.stringify({ ops, author: "user", confirm_discard, note }),
    }),
  undo: (name: string, step: number, confirm_discard = false) =>
    req<{ ok: boolean }>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/undo`, {
      method: "POST", body: JSON.stringify({ confirm_discard }) }),
  redo: (name: string, step: number, confirm_discard = false) =>
    req<{ ok: boolean }>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/redo`, {
      method: "POST", body: JSON.stringify({ confirm_discard }) }),
  artifacts: (name: string, step: number) => req<Record<string, any>>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/artifacts`),
  truncate: (name: string, step: number, confirm_discard = false) =>
    req<{ discarded: number }>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/truncate`, {
      method: "POST", body: JSON.stringify({ confirm_discard }) }),
  run: (name: string, advance_days: number | null, step_size: string, pause_on: string[], reroll = false, use_ai = false) =>
    req<RunStatus>(`/api/campaigns/${encodeURIComponent(name)}/run`, {
      method: "POST", body: JSON.stringify({ advance_days, step_size, pause_on, reroll, use_ai }) }),
  aiConfig: () => req<{ config: any; has_key: Record<string, boolean>; pictures?: { mode: string; max_per_step: number; missing: string[] } }>("/api/ai/config"),
  aiSave: (config: any) => req<{ config: any; has_key: Record<string, boolean> }>("/api/ai/config", { method: "PUT", body: JSON.stringify({ config }) }),
  aiSecret: (provider: string, key: string | null) => req<{ ok: boolean }>("/api/ai/secret", { method: "POST", body: JSON.stringify({ provider, key }) }),
  aiTest: (provider: string, config: any) => req<any>("/api/ai/test", { method: "POST", body: JSON.stringify({ provider, config }) }),
  aiExam: () => req<ExamStatus>("/api/ai/exam"),
  aiExamStart: (provider: string, config: any) => req<ExamStatus>("/api/ai/exam", { method: "POST", body: JSON.stringify({ provider, config }) }),
  aiExamStop: () => req<ExamStatus>("/api/ai/exam/stop", { method: "POST" }),
  calls: (name: string, step: number) => req<any[]>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/calls`),
  callsAll: (name: string, f: { step?: number; role?: string; ok?: boolean; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (f.step !== undefined) q.set("step", String(f.step));
    if (f.role) q.set("role", f.role);
    if (f.ok !== undefined) q.set("ok", String(f.ok));
    q.set("limit", String(f.limit ?? 500));
    return req<{ total: number; calls: any[] }>(`/api/campaigns/${encodeURIComponent(name)}/calls?${q}`);
  },
  call: (name: string, id: number) => req<any>(`/api/campaigns/${encodeURIComponent(name)}/calls/${id}`),
  runStatus: (name: string) => req<RunStatus>(`/api/campaigns/${encodeURIComponent(name)}/run`),
  runStop: (name: string) => req<RunStatus>(`/api/campaigns/${encodeURIComponent(name)}/run/stop`, { method: "POST" }),
  editArtifact: (name: string, step: number, kind: string, data: unknown, confirm_discard = false, note = "") =>
    req<{ ok: boolean }>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/artifacts/${kind}`, {
      method: "PUT", body: JSON.stringify({ data, confirm_discard, note }) }),
  rerun: (name: string, step: number, use_ai = false, confirm_discard = false, reroll = false) =>
    req<RunStatus>(`/api/campaigns/${encodeURIComponent(name)}/steps/${step}/rerun`, {
      method: "POST", body: JSON.stringify({ use_ai, confirm_discard, reroll }) }),
  briefingGenerate: (name: string, confirm_discard = false) =>
    req<{ briefing: any }>(`/api/campaigns/${encodeURIComponent(name)}/briefing/generate`, {
      method: "POST", body: JSON.stringify({ confirm_discard }) }),
  restoreTrash: (name: string) => req<{ restored: number }>(`/api/campaigns/${encodeURIComponent(name)}/trash/restore`, { method: "POST" }),
};
