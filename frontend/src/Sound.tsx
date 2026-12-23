import { useEffect, useRef, useState } from "react";
import first from "./assets/soundtrack.mp3";

// The game always starts with soundtrack.mp3; add more music as soundtrack-N.mp3.
const TRACKS = [first, ...Object.values(import.meta.glob("./assets/soundtrack-*.mp3", { eager: true, query: "?url", import: "default" }) as Record<string, string>)];

/** Any track but the one that has just ended. */
function nextTrack(now: string): string {
  const others = TRACKS.filter((t) => t !== now);
  return others[Math.floor(Math.random() * others.length)] ?? now;
}

const KEY = "warsim.sound";

function readSound(): { on: boolean; volume: number } {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? "null");
    if (s && typeof s.on === "boolean" && s.volume >= 0 && s.volume <= 1) return { on: s.on, volume: s.volume };
  } catch { /* damaged or blocked storage: use the defaults */ }
  return { on: true, volume: 0.4 };
}

/** Background music: the main theme first, then the tracks by chance. With a mute button and a volume slider. */
export default function Sound() {
  const [{ on, volume }, setSound] = useState(readSound);
  const [track, setTrack] = useState(first);
  const audio = useRef<HTMLAudioElement>(null);
  const audible = on && volume > 0;

  useEffect(() => { localStorage.setItem(KEY, JSON.stringify({ on, volume })); }, [on, volume]);
  useEffect(() => { if (audio.current) audio.current.volume = volume; }, [volume]);
  useEffect(() => {
    const a = audio.current;
    if (!a) return;
    if (!audible) { a.pause(); return; }
    // Browsers refuse sound until the user clicks or presses a key on the page: try now and again at each such action.
    const events = ["pointerup", "keydown"];
    const stop = () => events.forEach((e) => window.removeEventListener(e, start));
    const start = () => { a.play().then(stop, () => undefined); };
    events.forEach((e) => window.addEventListener(e, start));
    start();
    return stop;
  }, [audible, track]);

  return (
    <span data-tour="music" className="sound">
      <audio ref={audio} src={track} preload="auto" onEnded={() => setTrack(nextTrack)} />
      <button aria-pressed={!audible} aria-label="Mute music" title={audible ? "Turn the music off" : "Turn the music on"}
        onClick={() => setSound({ on: !audible, volume: volume || 0.4 })}>{audible ? "🔊" : "🔇"}</button>
      <input type="range" min={0} max={100} value={on ? Math.round(volume * 100) : 0} aria-label="Music volume" title="Music volume"
        onChange={(e) => { const v = Number(e.target.value) / 100; setSound({ on: v > 0, volume: v }); }} />
    </span>
  );
}
