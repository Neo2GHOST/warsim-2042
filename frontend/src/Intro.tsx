import { useEffect, useLayoutEffect, useRef, useState } from "react";
import picture from "../../docs/images/title.png";   // drawn by tools/title_image.py
import { pictorialSvg, UNIT_TYPE_LABEL } from "./unitIcons";

export const SAMPLE = "Campaign 14";   // shipped with the game (samples/)
export const SAMPLE_STEP = 32;         // the day the intro shows and ends on: the last one is only the final report

type Point = { at: string; text: string };   // CSS selector of a control and what it does
export type IntroStep = {
  title: string; text?: string; points?: Point[];
  campaign: boolean;                          // the sample campaign is open, or the start page is shown
  tab?: string; dialog?: "ai" | "run";
  light?: string;                             // areas left bright without an arrow
  split?: boolean;                            // two maps: the defender on the left, the attacker on the right
  picture?: string;                           // the step is only this picture, as large as the window allows; the text describes it
  icons?: string[];                           // unit types shown with their names
};

const SPLIT_TABS = ["view", "inspect", "briefing", "chronicle", "orders", "outcomes", "events", "intel", "entities"];
const TAB = (tab: string, text: string, more: Point[] = []): IntroStep => ({
  title: `Tab: ${tab[0].toUpperCase()}${tab.slice(1)}`, campaign: true, tab, light: tab === "view" ? ".tabbody, .maps" : ".tabbody", split: SPLIT_TABS.includes(tab),
  points: [{ at: `.tabs [data-tab="${tab}"]`, text }, ...more],
});
const AI_ROW = '.settings tr:has([data-tour="ai-url"] input) ';

export const INTRO: IntroStep[] = [
  { title: "WARSIM 2042", campaign: false, picture,
    text: "A war simulation that plays itself. AI commands both sides, the neighbours and God. God knows the whole truth, gives each side only the reports it could have "
      + "and decides the battles by odds and dice. Step in at any moment: the war goes on from there and the story takes another course." },
  { title: "Welcome to 2042", campaign: false,
    text: "Ten years ago a global catastrophe broke the old order. States fell apart, borders moved, food and fuel ran short. "
      + "New powers now fight over what is left. AI plays every side, the rest of the world and God, who decides the battles. You set the stage, watch, and may rewrite history.\n"
      + "The map is not fixed: borders move as the story unfolds, and you can change the terrain too.\n"
      + "To play fully you need an AI: a local one on your graphics card, or a paid one such as Claude. Without it, only simple rules decide.",
    points: [{ at: '[data-tour="catastrophe"] select', text: "Choose the catastrophe the world went through. Each one left other borders, and every new campaign deploys the units and bases differently." }] },
  { title: "How the war goes", campaign: false,
    text: "Two states are at war along a front east of the Dnieper: the Dnieper Union defends itself, the Eastern Directorate attacks. Their neighbours watch, trade and arm.\n"
      + "Every turn each side gets reports about the enemy. They may be late, imprecise or wrong. Its leader then sets the strategy and its staff gives orders to the units. The sides decide at the same time and do not see each other's plans.\n"
      + "The world adds accidents, weather and unrest. The program works out what is possible and rolls the dice, God decides the battles and writes the chronicle." },
  { title: "Forces on the ground", campaign: false,
    text: "Brigades hold the front and take ground. Artillery fires from behind them, air defence stops aircraft and missiles, headquarters lead. Terrain, morale, supplies and tiredness decide how well a unit fights.",
    icons: ["infantry", "motorized", "mechanized", "armor", "marines", "artillery", "rocket_artillery", "air_defense", "hq"] },
  { title: "Air, missiles and covert groups", campaign: false,
    text: "Aircraft, UAVs and missiles strike far behind the front and look for targets. Saboteurs and collaborators work behind enemy lines. Units waiting in a base have no icon of their own: point at the base to see them.",
    icons: ["air_base", "missile_base", "fighter", "strike_aircraft", "spy_plane", "uav_recon", "uav_strike", "missile_medium", "missile_long", "saboteur", "collaborator"] },
  { title: "Supplies and reserves", campaign: false,
    text: "Troops live from supplies. Convoys bring them from the depots and can be ambushed or bombed on the road. The command decides whether a convoy goes to a unit or the unit to the supplies.\n"
      + "Depots also hold reserve units and recruits, who are called to the front when a side is in trouble.",
    icons: ["army_base", "supply"] },
  { title: "How the war escalates and ends", campaign: false,
    text: "The harder a side is pressed, the harsher it fights: from holding the line or taking ground step by step to general offensives, sabotage and the hunt for the enemy command. "
      + "Nuclear and biological weapons are few and a last resort.\n"
      + "The war ends when one side capitulates, but nobody gives up without a grave reason. A final report then explains who lost and why, counts the losses and says what comes next. You can continue the game after it." },
  { title: "Neighbours, words and disasters", campaign: false,
    text: "The neighbours have their own troops and interests. They guard the power plants, dams and refineries they depend on, can be persuaded, threatened or manipulated into helping, and may enter the war.\n"
      + "Words are weapons too: a side can tell everyone, or one state in confidence, the truth or a lie. An uncovered lie costs it trust.\n"
      + "Strikes and accidents can cause fires, floods, epidemics, poisoned water or fallout. The map shows the area, its phase and the days left until recovery." },
  { title: "Create or open a campaign", campaign: false,
    points: [{ at: '[data-tour="create"]', text: "Name your campaign and create it." },
      { at: '[data-tour="campaign"]', text: `Or open an existing one. Next, we open ${SAMPLE}, a sample played by AI.` }] },
  { title: "The map", campaign: true, light: ".maps",
    text: "Icons are the units, the line behind an icon shows how it got there. Labels in the states show their troops, vehicles, bases and people: what is left and what there was. "
      + "Where something is lost, a small window in the colours of the sides counts it.",
    points: [{ at: '[data-tour="date"]', text: "The day you see. Step through the days with ◀ ▶ or the arrow keys." },
      { at: '[data-tour="present"]', text: "Full map without panels, for watching or recording." },
      { at: '[data-tour="music"]', text: "Music on or off, with its volume next to it." }] },
  { title: "Connect the AI", campaign: true, dialog: "ai", light: ".modal.settings",
    points: [{ at: '[data-tour="ai"]', text: "Opens these settings. Do this once before the first run." },
      { at: '[data-tour="ai-recommended"]', text: "Recommended settings of the model for a GPU with 24 GB." },
      { at: AI_ROW + '[data-tour="ai-url"] input', text: "Address of your local AI server, for example LM Studio." },
      { at: AI_ROW + '[data-tour="ai-model"] input', text: "The model it should use: at least 14B, ideally over 25B." },
      { at: AI_ROW + '[data-tour="ai-exam"]', text: "Finds out whether the model manages the game. Then press Save at the bottom." }] },
  { title: "Generate new days", campaign: true, dialog: "run", light: ".modal.run",
    points: [{ at: '.topbar button.run, .topbar [data-tour="stop"], .topbar [data-tour="regenerate"]',
        text: "On the last day, Run opens this window; during a run you find Stop here. On an older day, as now, you can play the war again from there." },
      { at: '[data-tour="advance"] .advance', text: "How many days to play, or unlimited until you stop it." },
      { at: '[data-tour="size"] select', text: "How much time one step covers." },
      { at: '[data-tour="use-ai"]', text: "On: AI decides. Off: simple rules, fast and without AI." },
      { at: '[data-tour="go"]', text: "Starts the simulation." }] },
  TAB("timeline", "All days, newest first. Under the chosen day are its main events, with lines to the map. Round signs mark days with great weapons, great losses or disasters. The tab blinks when new days are ready.",
    [{ at: ".tabbody .playctl", text: "The day plays scene by scene, with sounds, and the map follows. Move the map to take over. Here you play or skip the day and set the speed, the camera and the sounds." }]),
  { title: "Pictures of events", campaign: true, tab: "timeline", light: ".day-pics, .maps",
    text: "Important events can get a picture: strikes, disasters, epidemics, accidents, riots, propaganda, statements of leaders. It appears while the event is played, and again when you point at its icon on the map.\n"
      + "A small image model draws them on your own graphics card at the end of each turn, while the language model rests. It is a separate download of about 11 GB, described in docs/PICTURES.md. Without it the game runs without pictures. "
      + "You turn the pictures on or off in ⚙ AI.",
    points: [{ at: ".day-pics .day-pic", text: "The pictures of this day. Click one to see it large." },
      { at: ".day-pics .day-draw", text: "Draws the pictures of a day, also in an older campaign. The button is here only when the image generator is installed." }] },
  TAB("view", "See the map as God or as one side knows it, and switch map layers on and off. The tab also has a legend of the unit icons and routes and shows how hard pressed each side is and where the neighbours stand.",
    [{ at: ".mapcell:first-child .maplabel", text: "Split view is on: this map shows what the defender knows..." }, { at: ".mapcell:last-child .maplabel", text: "...and this one what the attacker knows, of the same day." }]),
  TAB("inspect", "Details of whatever you click on the map, and tools to change the world."),
  TAB("briefing", "The story so far: the world, the sides and why they fight."),
  TAB("chronicle", "What happened on the shown day, told as a news report, and what the sides told each other, true or false. You can rewrite the report."),
  TAB("orders", "What each side ordered its units to do. You can change the orders and play the day again."),
  TAB("outcomes", "Results of battles, strikes, covert actions and diplomacy, with the dice behind them."),
  TAB("events", "Weather, accidents and other events of the day. Click one to see it on the map."),
  TAB("intel", "What each side knows, or wrongly believes, about its enemy."),
  TAB("entities", "List of all units and people. Click one to find it on the map."),
  TAB("factions", "All states and groups in the world."),
  TAB("agents", "Every AI call of the shown day.", [{ at: '[data-tour="prompts"]', text: "The full prompts and answers of the whole campaign." }]),
  TAB("edits", "Your changes to the shown day. Undo and redo are in the top bar."),
  { title: "That is all", campaign: true, tab: "timeline",
    text: `Look around in ${SAMPLE}, or create your own campaign. When you close this card, step ${SAMPLE_STEP} of the sample plays. Steps 17, 24 and 32 have pictures.`,
    points: [{ at: '[data-tour="campaign"]', text: "Your campaigns and “new campaign”." }, { at: '[data-tour="intro"]', text: "Opens this intro again." }] },
];

const PAD = 3;   // gap between a control and its frame
type Box = { x: number; y: number; w: number; h: number };
const grow = (b: Box, p: number): Box => ({ x: b.x - p, y: b.y - p, w: b.w + 2 * p, h: b.h + 2 * p });
const common = (a: Box, b: Box) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
const mid = (b: Box): [number, number] => [b.x + b.w / 2, b.y + b.h / 2];

/** Box of an element, or null when it is missing or scrolled out of sight. */
function boxOf(selector: string, area = false): Box | null {
  const el = document.querySelector(selector);
  if (!el) return null;
  const r = el.getBoundingClientRect(), b = { x: r.left, y: r.top, w: r.width, h: r.height };
  if (!r.width || !r.height) return null;
  return area || getComputedStyle(el).pointerEvents === "none" || document.elementsFromPoint(...mid(b)).some((e) => el.contains(e)) ? b : null;
}

/** Where the line from the middle of the box towards a point leaves the box. */
function edge(b: Box, [tx, ty]: [number, number]): [number, number] {
  const [cx, cy] = mid(b), dx = tx - cx, dy = ty - cy;
  const k = Math.min(1, b.w / 2 / Math.max(1e-6, Math.abs(dx)), b.h / 2 / Math.max(1e-6, Math.abs(dy)));
  return [cx + dx * k, cy + dy * k];
}

/** Place for the card: off the described controls, better also off the bright area, close to the controls. */
function place(w: number, h: number, targets: Box[], light: Box | null): [number, number] {
  const W = window.innerWidth, H = window.innerHeight, M = 14;
  let best: [number, number] = [M, M], score = Infinity;
  for (let i = 0; i <= 6; i++) for (let j = 0; j <= 6; j++) {
    const b = { x: M + ((W - w - 2 * M) * i) / 6, y: M + ((H - h - 2 * M) * j) / 6, w, h }, [cx, cy] = mid(b);
    let s = Math.hypot(cx - W / 2, cy - H / 2) * 0.3 + (light && light.w * light.h < W * H * 0.6 ? common(b, light) * 0.4 : 0);
    for (const t of targets) s += common(b, grow(t, 34)) * 10 + Math.hypot(cx - mid(t)[0], cy - mid(t)[1]) / targets.length;
    if (s < score) { score = s; best = [Math.max(0, b.x), Math.max(0, b.y)]; }
  }
  return best;
}

/** The intro: a card with a few sentences, numbered arrows to the controls, everything else dimmed and locked. */
export default function Intro({ index, atStart, onAtStart, onGo, onClose }: {
  index: number; atStart: boolean; onAtStart: (v: boolean) => void; onGo: (i: number) => void; onClose: () => void;
}) {
  const s = INTRO[index], last = index === INTRO.length - 1;
  const card = useRef<HTMLDivElement>(null);
  const next = useRef<HTMLButtonElement>(null);
  const [geo, setGeo] = useState<{ targets: (Box | null)[]; light: Box[]; card: Box; W: number; H: number } | null>(null);

  useLayoutEffect(() => {   // the controls appear and move while campaigns and dialogs load
    const measure = () => {
      if (!card.current) return;
      const targets = (s.points ?? []).map((p) => boxOf(p.at));
      const light = (s.light?.split(", ") ?? []).map((a) => boxOf(a, true)).filter((b): b is Box => !!b);
      const w = card.current.offsetWidth, h = card.current.offsetHeight;
      const [x, y] = place(w, h, targets.filter((t): t is Box => !!t), light.length === 1 ? light[0] : null);
      const g = { targets, light, card: { x, y, w, h }, W: window.innerWidth, H: window.innerHeight };
      setGeo((old) => (JSON.stringify(old) === JSON.stringify(g) ? old : g));
    };
    measure();
    const id = window.setInterval(measure, 150);
    window.addEventListener("resize", measure);
    return () => { window.clearInterval(id); window.removeEventListener("resize", measure); };
  }, [s]);

  useEffect(() => { next.current?.focus(); }, [index]);
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") onClose();
      else if (ev.key === "ArrowRight") { if (!last) onGo(index + 1); }
      else if (ev.key === "ArrowLeft") { if (index) onGo(index - 1); }
      else if (ev.key === "Tab") {   // stay inside the card
        const f = [...(card.current?.querySelectorAll<HTMLElement>("button, input") ?? [])].filter((e) => !(e as HTMLButtonElement).disabled);
        const i = f.indexOf(document.activeElement as HTMLElement);
        f[(i + (ev.shiftKey ? -1 : 1) + f.length) % f.length]?.focus();
      } else if (!ev.ctrlKey) return;
      ev.stopPropagation();
      if (!ev.ctrlKey) ev.preventDefault();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  const hole = (b: Box) => `M${b.x},${b.y}h${b.w}v${b.h}h${-b.w}z`;
  return (
    <div className="intro">
      {geo && (
        <svg width={geo.W} height={geo.H} aria-hidden="true">
          <defs>
            <mask id="intro-dim"><rect width="100%" height="100%" fill="#fff" />
              {[...geo.light, ...geo.targets.map((t) => t && grow(t, PAD))].map((b, i) => b && <path key={i} d={hole(b)} fill="#000" />)}</mask>
            <marker id="intro-head" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="#ffc83d" /></marker>
          </defs>
          <rect width="100%" height="100%" fill="#10141c" opacity={0.55} mask="url(#intro-dim)" />
          {geo.targets.map((t, i) => {
            if (!t) return null;
            const r = grow(t, PAD), by = Math.max(12, r.y), [x1, y1] = edge(geo.card, mid(t)), [x2, y2] = edge(grow(r, 5), [x1, y1]);
            const bend = Math.min(40, Math.hypot(x2 - x1, y2 - y1) * 0.15), d = Math.hypot(x2 - x1, y2 - y1) || 1;
            const path = `M${x1},${y1}Q${(x1 + x2) / 2 - ((y2 - y1) / d) * bend},${(y1 + y2) / 2 + ((x2 - x1) / d) * bend} ${x2},${y2}`;
            return (
              <g key={i} fill="none">
                <path d={path} stroke="#10141c" strokeWidth={6} opacity={0.5} />
                <path d={path} stroke="#ffc83d" strokeWidth={3} markerEnd="url(#intro-head)" />
                <rect x={r.x} y={r.y} width={r.w} height={r.h} rx={6} stroke="#ffc83d" strokeWidth={3} />
                {geo.targets.length > 1 && <><circle cx={r.x} cy={by} r={10} fill="#ffc83d" stroke="#10141c" />
                  <text x={r.x} y={by + 4} textAnchor="middle" fontSize={12} fontWeight={700} fill="#10141c">{i + 1}</text></>}
              </g>
            );
          })}
        </svg>
      )}
      <div ref={card} className={"intro-card" + (s.picture ? " picture" : "")} role="dialog" aria-modal="true" aria-labelledby="intro-title"
        style={geo ? { left: geo.card.x, top: geo.card.y } : { visibility: "hidden" }}>
        <button className="intro-skip" onClick={onClose} title="Close the intro (Esc)">Skip ✕</button>
        <h2 id="intro-title">{s.title}</h2>
        {s.picture ? <img src={s.picture} alt={s.text} width={1920} height={1080} /> : s.text?.split("\n").map((t) => <p key={t}>{t}</p>)}
        {s.icons && <div className="intro-icons">{s.icons.map((t) => <span key={t}>
          <i dangerouslySetInnerHTML={{ __html: pictorialSvg({ id: t, faction: "", kind: "unit", name: "", unit_type: t, echelon: "none", activity: "holding" } as any, { "": { color: "#2f6fb5" } } as any, 46, null) }} />{UNIT_TYPE_LABEL[t as keyof typeof UNIT_TYPE_LABEL]}</span>)}</div>}
        {s.points && (s.points.length > 1
          ? <ol>{s.points.map((p) => <li key={p.at}>{p.text}</li>)}</ol>
          : <p>{s.points[0].text}</p>)}
        <div className="intro-bar" aria-hidden="true"><i style={{ width: `${((index + 1) / INTRO.length) * 100}%` }} /></div>
        <div className="intro-nav">
          <label className="check"><input type="checkbox" checked={!atStart} onChange={(e) => onAtStart(!e.target.checked)} /> don't show at start</label>
          <span className="muted">{index + 1} / {INTRO.length}</span>
          <button disabled={!index} onClick={() => onGo(index - 1)}>Back</button>
          <button ref={next} className="active" onClick={() => (last ? onClose() : onGo(index + 1))}>{last ? "Start" : "Next"}</button>
        </div>
      </div>
    </div>
  );
}
