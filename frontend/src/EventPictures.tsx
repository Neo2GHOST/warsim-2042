// Pictures of important events: the large one over the timeline while the day is played, and the small ones in the list of the day.
import { useCallback, useEffect, useRef, useState } from "react";
import { pictureUrl } from "./api";
import { PICTURE_MS } from "./story";
import type { EventPicture, Marker, WorldState } from "./types";

/** A statement has no marker of its own: it gets an icon at the capital, only for the shown day. */
export function withStatements(state: WorldState, pics: EventPicture[], step: number): WorldState {
  const said = pics.filter((p) => !p.marker);
  if (!said.length) return state;
  const extra = said.map((p): [string, Marker] => [p.id, { id: p.id, type: "political", label: p.title, description: p.text, position: { lat: p.lat, lon: p.lon }, path: [],
    radius_km: null, faction: p.faction, step, date: null, ttl_days: null, significance: 0.9, casualties: {}, key_moment: false, visible_to_public: true } as Marker]);
  return { ...state, markers: { ...state.markers, ...Object.fromEntries(extra) } };
}

export const markerOf = (p: EventPicture) => p.marker ?? p.id;

/** The picture of the event that has just happened; when several come at once, one after another. */
export function useScenePicture(day: Map<string, EventPicture>, sceneKey: string, scene: number | null, speed: number) {
  const [shown, setShown] = useState<EventPicture | null>(null);
  const q = useRef<EventPicture[]>([]), until = useRef(0), over = useRef(false), told = useRef(new Set<string>()), timer = useRef(0);
  const next = useCallback(() => {
    window.clearTimeout(timer.current);
    const p = q.current.shift();
    if (p) {
      const ms = PICTURE_MS / speed;
      until.current = performance.now() + ms;
      setShown(p);
      timer.current = window.setTimeout(next, ms);
    } else if (over.current) setShown(null);
  }, [speed]);
  const clear = useCallback(() => { window.clearTimeout(timer.current); q.current = []; until.current = 0; setShown(null); }, []);
  useEffect(() => { told.current.clear(); clear(); return clear; }, [sceneKey, clear]);
  useEffect(() => {
    if (scene === null) { clear(); return; }
    over.current = true;   // the picture of the scene before stays only for its time
    if (performance.now() >= until.current && !q.current.length) setShown(null);
  }, [scene, clear]);
  const onEvent = useCallback((id: string) => {
    const p = day.get(id);
    if (!p || told.current.has(id)) return;
    told.current.add(id);
    over.current = false;
    q.current.push(p);
    if (performance.now() >= until.current) next();
  }, [day, next]);
  return { shown, onEvent };
}

export function BigPicture({ campaign, p, onClose }: { campaign: string; p: EventPicture; onClose?: () => void }) {
  return (
    <figure className="event-picture" role={onClose ? "dialog" : undefined} aria-label={p.title}>
      <img src={pictureUrl(campaign, p)} width={800} height={608} alt={p.caption} />
      <figcaption><b>{p.title}</b>{p.marker ? p.caption : `“${p.text}”`}</figcaption>
      <span className="ep-note">AI-generated fiction</span>
      {onClose && <button onClick={onClose} title="Close (Esc)" aria-label="Close">×</button>}
    </figure>
  );
}

export function Gallery({ campaign, pics, onOpen, onDraw }: { campaign: string; pics: EventPicture[]; onOpen: (p: EventPicture) => void; onDraw?: () => void }) {
  return (
    <div className="day-pics">
      {pics.map((p) => (
        <button key={p.id} className="day-pic" onClick={() => onOpen(p)} title={`${p.title}\n${p.caption}`}><img src={pictureUrl(campaign, p)} width={800} height={608} alt={p.title} /></button>
      ))}
      {onDraw && <button className="day-draw" onClick={onDraw} title="The image model draws the most important events of this day (about half a minute)">{pics.length ? "↻ Draw again" : "🖼 Draw pictures of this day"}</button>}
    </div>
  );
}
