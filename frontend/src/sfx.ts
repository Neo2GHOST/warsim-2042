// Short sounds of the scenes. Sources and licence (CC0): assets/sfx/PROVENANCE.md.
const FILES = import.meta.glob("./assets/sfx/*.mp3", { eager: true, query: "?url", import: "default" }) as Record<string, string>;
const KEY = "warsim.sfx";

export type SfxSettings = { on: boolean; volume: number };
let settings: SfxSettings = { on: true, volume: 0.6 };
try {
  const s = JSON.parse(localStorage.getItem(KEY) ?? "null");
  if (s && typeof s.on === "boolean" && s.volume >= 0 && s.volume <= 1) settings = { on: s.on, volume: s.volume };
} catch { /* damaged or blocked storage: use the defaults */ }

let ctx: AudioContext | null = null, master: GainNode | null = null;
const buffers = new Map<string, Promise<AudioBuffer>>();
const live = new Set<{ src: AudioBufferSourceNode; gain: GainNode }>();
let turn = 0;   // sounds that load too late for their scene are not played

export const sfxSettings = () => settings;
export function setSfx(s: SfxSettings) {
  settings = s;
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* blocked storage */ }
  if (master) master.gain.value = s.on ? s.volume : 0;
}

function context(): AudioContext {
  if (!ctx) {
    ctx = new AudioContext();
    master = ctx.createGain();
    master.gain.value = settings.on ? settings.volume : 0;
    const limit = ctx.createDynamicsCompressor();   // several sounds at once must not distort
    master.connect(limit).connect(ctx.destination);
  }
  return ctx;
}
// Browsers refuse sound until the user clicks or presses a key on the page.
for (const e of ["pointerup", "keydown"]) window.addEventListener(e, () => { if (settings.on && ctx?.state !== "running") void context().resume().catch(() => undefined); });

function load(name: string): Promise<AudioBuffer> {
  let b = buffers.get(name);
  if (!b) {
    b = fetch(FILES[`./assets/sfx/${name}.mp3`]).then((r) => r.arrayBuffer()).then((a) => context().decodeAudioData(a));
    b.catch(() => buffers.delete(name));
    buffers.set(name, b);
  }
  return b;
}

export function playSfx(name: string, volume = 1, pitch = 1) {
  if (!settings.on || settings.volume <= 0 || document.hidden || !FILES[`./assets/sfx/${name}.mp3`]) return;
  const c = context(), t = turn;
  if (c.state !== "running") { void c.resume().catch(() => undefined); if (!navigator.userActivation?.hasBeenActive) return; }
  void load(name).then((b) => {
    if (t !== turn) return;
    const src = c.createBufferSource(), gain = c.createGain(), one = { src, gain };
    src.buffer = b; src.playbackRate.value = pitch * (0.96 + Math.random() * 0.08);
    gain.gain.value = volume;
    src.connect(gain).connect(master!);
    src.onended = () => live.delete(one);
    live.add(one);
    src.start();
  }).catch(() => undefined);
}

/** Lets the sounds of the last scene fade away. */
export function fadeSfx(seconds: number) {
  turn++;
  if (!ctx) return;
  for (const { src, gain } of live) {
    gain.gain.setTargetAtTime(0, ctx.currentTime, seconds / 3);
    src.stop(ctx.currentTime + seconds * 1.5);
  }
  live.clear();
}
