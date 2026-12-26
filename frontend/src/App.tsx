import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, pictureUrl, type RunStatus } from "./api";
import { BigPicture, Gallery, markerOf, useScenePicture, withStatements } from "./EventPictures";
import FinalReport from "./FinalReport";
import { cancel, later } from "./clock";
import RunDialog, { type RunParams } from "./RunDialog";
import AISettings from "./AISettings";
import PromptsView from "./PromptsView";
import OrdersEditor from "./OrdersEditor";
import { RouteLegend, UnitLegend, WarSituation } from "./WarPanel";
import Briefing, { type BriefingData } from "./Briefing";
import { buildStory, seesAs } from "./story";
import MapView, { type CursorInfo, type Layers, type Selection, type Tool } from "./MapView";
import Timeline, { DayFlags, EventLines, significantEvents } from "./Timeline";
import Intro, { INTRO, SAMPLE, SAMPLE_STEP } from "./Intro";
import type maplibregl from "maplibre-gl";
import Inspector from "./Inspector";
import Sound from "./Sound";
import { setSfx, sfxSettings } from "./sfx";
import ToolsPanel from "./ToolsPanel";
import { MARKER_GROUPS, type EventPicture, type Marker, type Op, type Place, type StepInfo, type Tracks, type WorldBase, type WorldState } from "./types";
import type { IconStyle } from "./icons";

type Loaded = { base: WorldBase; places: Place[]; geo: Record<string, GeoJSON.FeatureCollection>; info: any };

const DEFAULT_LAYERS: Layers = {
  terrain: true, owners: true, borders: true, grey: true, grid: false, rivers: true, labels: true,
  units: true, objectives: true, markers: true, trajectories: true, trails: true, "disaster areas": true, "state labels": true,
};

const DEFAULT_TOOL: Tool = {
  mode: "select", owner: "DNU", terrain: "forest", control: "grey", radius: 0, markerType: "fire",
  entity: { faction: "DNU", kind: "unit", name: "", echelon: "brigade", symbol: "SFGPUCI----H---", unit_type: "infantry" },
};

/** Days the user has not shown yet, kept per campaign: `last` = newest day known here, later ones are new. */
const seenKey = (campaign: string) => `warsim.days.${campaign}`;
function readDays(campaign: string): { last: number; unseen: number[] } | null {
  try { return JSON.parse(localStorage.getItem(seenKey(campaign)) ?? "null"); } catch { return null; }
}

type Tab = "timeline" | "view" | "inspect" | "briefing" | "chronicle" | "orders" | "outcomes" | "events" | "intel" | "agents" | "edits" | "entities" | "factions";

const TABS: [Tab, string][] = [
  ["timeline", "Generated days with their significant events"],
  ["view", "Who sees what, map layers, legend"], ["inspect", "Edit tools and the selected unit, marker or hex"],
  ["briefing", ""], ["chronicle", ""], ["orders", ""], ["outcomes", ""], ["events", ""], ["intel", ""],
  ["entities", ""], ["factions", ""], ["agents", "Calls of AI agents in this step"], ["edits", "Changes made by hand"],
];

function daysBetween(a: string, b: string): number {
  return (Date.parse(b) - Date.parse(a)) / 86400000;
}

export default function App() {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [campaigns, setCampaigns] = useState<string[]>([]);
  const [campaign, setCampaign] = useState<string | null>(null);
  const [meta, setMeta] = useState<any>(null);
  const [steps, setSteps] = useState<StepInfo[]>([]);
  const [trash, setTrash] = useState<{ steps: number; after_step: number | null }>({ steps: 0, after_step: null });
  const [step, setStep] = useState(0);
  const [state, setState] = useState<WorldState | null>(null);
  const [viewer, setViewer] = useState<string | null>(null);
  const [layers, setLayers] = useState<Layers>(DEFAULT_LAYERS);
  const [tool, setTool] = useState<Tool>(DEFAULT_TOOL);
  const [selection, setSelection] = useState<Selection>(null);
  const [cursor, setCursor] = useState<CursorInfo | null>(null);
  const [toast, setToast] = useState<{ text: string; kind: "ok" | "warn" | "err" } | null>(null);
  const [confirm, setConfirm] = useState<{ text: string; run: () => void } | null>(null);
  const [tab, setTab] = useState<Tab>("briefing");
  const [artifacts, setArtifacts] = useState<Record<string, any>>({});
  const [runOpen, setRunOpen] = useState(false);
  const [run, setRun] = useState<RunStatus | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  // the shown day is played scene by scene (story.ts); null = the whole day is shown
  const [scene, setScene] = useState<number | null>(null);
  const [sceneSeq, setSceneSeq] = useState(0);
  const [follow, setFollow] = useState(() => localStorage.getItem("warsim.camera") !== "off");   // the map follows the scenes
  const [ownCamera, setOwnCamera] = useState(false);   // the user moved the map: it stays theirs until the next day
  const storyBusy = useRef(false);
  const loadingDay = useRef(false);   // a chosen day is on its way; its scenes have not begun
  const [sfx, setSfxState] = useState(sfxSettings);
  const liveFollow = useRef(false);   // days made by the running simulation meanwhile are shown one after another
  storyBusy.current = scene !== null;
  useEffect(() => { localStorage.setItem("warsim.camera", follow ? "on" : "off"); }, [follow]);
  const startStory = () => { setSceneSeq((n) => n + 1); setOwnCamera(false); setScene(0); };
  const [unseen, setUnseen] = useState<Set<number>>(new Set());
  const [blink, setBlink] = useState(false);
  const target = useRef(0);      // day shown or being loaded
  const newest = useRef(0);
  const navSeq = useRef(0);      // a later choice of a day wins over one still loading
  const timelineShown = useRef(false);
  const [hiddenMarkers, setHiddenMarkers] = useState<Set<string>>(new Set());
  const [beliefsOf, setBeliefsOf] = useState<string | null>(null);
  const [split, setSplit] = useState(false);
  const [viewer2, setViewer2] = useState<string | null>("DNU");
  const [cam1, setCam1] = useState<{ center: [number, number]; zoom: number; seq: number } | null>(null);
  const [cam2, setCam2] = useState<{ center: [number, number]; zoom: number; seq: number } | null>(null);
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [tracks, setTracks] = useState<Tracks | null>(null);
  const [trailDays, setTrailDays] = useState(() => Number(localStorage.getItem("warsim.trailDays")) || 14);
  useEffect(() => { localStorage.setItem("warsim.trailDays", String(trailDays)); }, [trailDays]);
  useEffect(() => {   // the steps change after every generated day and every edit
    let live = true;
    if (campaign) api.tracks(campaign).then((t) => live && setTracks(t)).catch(() => live && setTracks(null));
    else setTracks(null);
    return () => { live = false; };
  }, [campaign, steps]);
  const [intro, setIntro] = useState<number | null>(null);
  const [introAtStart, setIntroAtStart] = useState(() => localStorage.getItem("warsim.intro") !== "off");
  const introFrom = useRef<string | null>(null);
  const introOpen = useRef<{ name: string; done: Promise<void> } | null>(null);
  const [hoverEvent, setHoverEvent] = useState<number | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);   // window with the final report; shown only on a day that has one
  const [promptsOpen, setPromptsOpen] = useState(false);
  // M5: editing texts and orders of a step
  const [editOrders, setEditOrders] = useState<string | null>(null);
  const [editText, setEditText] = useState<{ key: string; text: string } | null>(null);
  const [rerunAI, setRerunAI] = useState(true);
  const [briefing, setBriefing] = useState<BriefingData | null>(null);
  const [briefingBusy, setBriefingBusy] = useState(false);
  const [present, setPresent] = useState(false);
  const [calls, setCalls] = useState<any[]>([]);
  const [callDetail, setCallDetail] = useState<any>(null);
  useEffect(() => {
    if (campaign && tab === "agents") api.calls(campaign, step).then(setCalls).catch(() => setCalls([]));
  }, [campaign, step, tab, run?.last_step]);
  const [edits, setEdits] = useState<any[]>([]);
  const [flyTo, setFlyTo] = useState<{ lat: number; lon: number; zoom?: number; seq: number } | null>(null);
  const [showAllMarkers, setShowAllMarkers] = useState(false);
  const [newName, setNewName] = useState("Campaign 1");
  const [scenarios, setScenarios] = useState<{ catastrophes: any[]; start_maps: any[] }>({ catastrophes: [], start_maps: [] });
  const [newCat, setNewCat] = useState("catastrophe_F.yaml");
  const [iconStyle, setIconStyle] = useState<IconStyle>(() => (localStorage.getItem("warsim.iconStyle") as IconStyle) || "pictorial");
  useEffect(() => { localStorage.setItem("warsim.iconStyle", iconStyle); }, [iconStyle]);

  // ------------------------------------------------------------ boot
  useEffect(() => {
    (async () => {
      try {
        const [info, base, places, land, lakes, rivers] = await Promise.all([
          api.info(), api.world(), api.gazetteer(), api.layer("land"), api.layer("lakes"), api.layer("rivers")]);
        setLoaded({ base, places, geo: { land, lakes, rivers }, info });
        setCampaigns(await api.campaigns());
        setScenarios(await api.scenarios());
        if (localStorage.getItem("warsim.intro") !== "off") setIntro(0);   // at every start until the user turns it off
      } catch (e) {
        setError(`Cannot reach the WARSIM server: ${e}`);
      }
    })();
  }, []);

  const notify = (text: string, kind: "ok" | "warn" | "err" = "ok") => {
    setToast({ text, kind });
    window.setTimeout(() => setToast((t) => (t?.text === text ? null : t)), kind === "err" ? 7000 : 3500);
  };

  /** Remember which days are new; the shown one is not. `fresh` = generated again under a known number. */
  const noteDays = useCallback((name: string, last: number, shown: number, fresh: number[] = []) => {
    const old = readDays(name);
    const list = new Set([...(old?.unseen ?? []), ...fresh]);
    for (let n = (old?.last ?? last) + 1; n <= last; n++) list.add(n);
    const left = [...list].filter((n) => n <= last && n !== shown);
    localStorage.setItem(seenKey(name), JSON.stringify({ last, unseen: left }));
    setUnseen(new Set(left));
  }, []);

  const refreshCampaign = useCallback(async (name: string, keepStep?: number) => {
    const c = await api.campaign(name);
    setMeta(c.meta);
    setSteps(c.steps);
    setTrash(c.trash);
    const last = c.steps[c.steps.length - 1]?.step_no ?? 0;
    const s = keepStep !== undefined ? Math.min(keepStep, last) : last;
    navSeq.current++;
    newest.current = last;
    target.current = s;
    noteDays(name, last, s);
    setScene(null);
    setStep(s);
    setState(await api.state(name, s));
    api.artifacts(name, 0).then((a) => setBriefing(a.briefing ?? null)).catch(() => setBriefing(null));
    setEdits(await api.edits(name, s));
    setArtifacts(await api.artifacts(name, s));
    if (c.run) setRun(c.run);
  }, [noteDays]);

  const closeCampaign = () => {
    navSeq.current++;
    introOpen.current = null;
    setCampaign(null); setState(null); setSteps([]); setMeta(null); setPresent(false); setPlaying(false); setRun(null);
  };

  const openCampaign = async (name: string, step?: number) => {
    setCampaign(name);
    setSelection(null);
    await refreshCampaign(name, step);
    setReportOpen(true);
    const days = (await api.campaign(name)).steps.length > 1;
    setTab(days ? "timeline" : "briefing");
    if (!days || introOpen.current?.name === name) return;
    const seq = navSeq.current;
    await api.tracks(name).then(setTracks).catch(() => undefined);   // the scenes need the routes
    if (seq === navSeq.current) startStory();                        // the opened day is played like every other one
  };

  // The second map opens on the same place as the first one.
  useEffect(() => {
    if (split && map) setCam2({ center: [map.getCenter().lng, map.getCenter().lat], zoom: map.getZoom(), seq: Date.now() });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [split]);

  // ------------------------------------------------------------ intro: each step shows its part of the real GUI
  const openIntro = () => { introFrom.current = campaign; setPlaying(false); setPresent(false); setIntro(0); };
  useEffect(() => {
    if (intro === null) return;
    const s = INTRO[intro];
    const sample = campaigns.includes(SAMPLE) ? SAMPLE : campaigns[0];
    let live = true;
    setSettingsOpen(s.dialog === "ai");
    setRunOpen(s.dialog === "run");
    setSplit(!!s.split);
    if (s.split) { setViewer("DNU"); setViewer2("EDR"); } else setViewer(null);
    (async () => {
      if (!s.campaign) {
        await introOpen.current?.done.catch(() => undefined);
        if (live) closeCampaign();
        return;
      }
      if (sample && introOpen.current?.name !== sample) introOpen.current = { name: sample, done: openCampaign(sample, sample === SAMPLE ? SAMPLE_STEP : undefined) };
      await introOpen.current?.done.catch((e) => notify(String((e as Error).message), "err"));   // it ends by choosing a tab
      if (live && s.tab) setTab(s.tab as Tab);
    })();
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [intro]);
  const closeIntro = async () => {
    setIntro(null);
    setSettingsOpen(false);
    setRunOpen(false);
    setSplit(false);
    setViewer(null);
    const shown = introOpen.current;
    await shown?.done.catch(() => undefined);
    introOpen.current = null;
    const from = introFrom.current;
    introFrom.current = null;
    if (from && from !== SAMPLE) { openCampaign(from); return; }   // back to the campaign the intro was opened from
    if (!campaigns.includes(SAMPLE)) return;
    if (!shown) await openCampaign(SAMPLE, SAMPLE_STEP);            // skipped before the sample was opened
    const seq = navSeq.current;
    await api.tracks(SAMPLE).catch(() => undefined);                // the scenes need the routes
    if (seq !== navSeq.current) return;                             // another day or campaign was chosen meanwhile
    setTab("timeline");
    startStory();
  };

  // A click on the map shows the inspector, unless a text or orders are being edited in the panel.
  const selectOnMap = (sel: Selection) => {
    const said = sel?.type === "marker" ? dayPics.find((x) => !x.marker && x.id === sel.id) : undefined;
    if (said) { setOpenPic(said); return; }   // a statement is no marker of the state, there is nothing to inspect
    setSelection(sel);
    if (sel && !editOrders && !document.querySelector(".tabbody textarea")) setTab("inspect");
  };

  // keep the shown day visible in the list (and in the strip of the presentation mode)
  useEffect(() => {
    document.querySelectorAll(".day.current, .tick.current").forEach((el) => el.scrollIntoView({ block: "nearest", inline: "nearest" }));
  }, [step, tab, present]);

  timelineShown.current = tab === "timeline" || present;   // the presentation mode has its own strip of days
  useEffect(() => { if (tab === "timeline") setBlink(false); }, [tab, campaign]);

  const createCampaign = async () => {
    try {
      await api.createCampaign(newName.trim(), newCat);
      localStorage.removeItem(seenKey(newName.trim()));
      setCampaigns(await api.campaigns());
      await openCampaign(newName.trim());
      notify(`Campaign "${newName.trim()}" created`);
    } catch (e) {
      notify(String((e as Error).message), "err");
    }
  };

  const goStep = async (s: number) => {
    if (!campaign) return;
    const seq = ++navSeq.current;
    target.current = s;
    setHoverEvent(null);
    setScene(null);
    let st, ed, art;
    loadingDay.current = true;
    try {
      [st, ed, art] = await Promise.all([api.state(campaign, s), api.edits(campaign, s), api.artifacts(campaign, s)]);
    } catch (e) {
      if (seq === navSeq.current) { loadingDay.current = false; target.current = step; setPlaying(false); notify(String((e as Error).message), "err"); }
      return;
    }
    if (seq !== navSeq.current) return;
    loadingDay.current = false;
    noteDays(campaign, newest.current, s);
    setStep(s);
    setState(st);
    setEdits(ed);
    setArtifacts(art);
    setReportOpen(true);
    startStory();
  };
  /** The user chooses a day: stops the playback and the following of new days. */
  const pickStep = (s: number) => { setPlaying(false); liveFollow.current = false; goStep(s); };

  // ------------------------------------------------------------ runs (design 3.3)
  const startRun = async (p: RunParams) => {
    if (!campaign) return;
    setRunOpen(false);
    try {
      setTab("timeline");
      setRun(await api.run(campaign, p.unlimited ? null : p.advance, p.size, (p.unlimited ? p.pauseUnlimited : p.pause) ?? [], p.reroll, !!p.useAi));
    } catch (e) {
      notify(String((e as Error).message), "err");
    }
  };

  useEffect(() => {
    if (!campaign || !run?.running) return;
    let lastSeen = run.last_step, busy = false, live = true;
    const poll = async () => {
      const s = await api.runStatus(campaign);
      if (!live) return;
      if (s.running) setRun(s);   // the end is set last: it stops this polling
      if (s.last_step !== lastSeen || !s.running) {
        const isNew = s.last_step !== lastSeen, seenBefore = lastSeen;
        const c = await api.campaign(campaign);
        if (!live) return;
        lastSeen = s.last_step;
        setSteps(c.steps);
        setTrash(c.trash);
        const before = newest.current;
        newest.current = c.steps[c.steps.length - 1]?.step_no ?? 0;
        const made = s.last_step;
        if (made !== null && isNew) {
          // go on to the new day only from the newest one with the timeline open; otherwise the user picks the days.
          // The shown day itself was generated again: load it anew.
          const again = target.current === made;
          const wants = timelineShown.current && target.current === before && !document.querySelector("textarea.bigtext, .orders-editor");
          const busyDay = storyBusy.current || loadingDay.current || made > before + 1;   // several days at once: they are played one after another
          if (wants && busyDay) liveFollow.current = true;   // the shown day is still being played: this one comes after it
          if (again || (wants && !busyDay)) {
            const seq = ++navSeq.current;
            target.current = made;
            try {
              const [st, art, tr] = await Promise.all([api.state(campaign, made), api.artifacts(campaign, made), api.tracks(campaign)]);
              if (!live) return;
              if (seq === navSeq.current) {
                noteDays(campaign, newest.current, made);
                setTracks(tr);
                setHoverEvent(null);
                setEdits([]);
                setStep(made);
                setState(st);
                setArtifacts(art);
                setReportOpen(true);
                startStory();
              } else noteDays(campaign, newest.current, target.current, [made]);
            } catch (e) {
              if (seq === navSeq.current) target.current = before;
              newest.current = before;   // the next poll tries again
              lastSeen = seenBefore;
              throw e;
            }
          } else {
            noteDays(campaign, newest.current, target.current, [made]);
            if (!timelineShown.current) setBlink(true);
          }
        }
      }
      if (!s.running) {
        setRun(s);
        cancel(id);
        if (s.last_step === lastSeen && !storyBusy.current && !document.querySelector("textarea.bigtext, .orders-editor")) {   // pictures drawn after the steps
          const n = target.current, seq = navSeq.current, art = await api.artifacts(campaign, n);
          if (live && seq === navSeq.current && n === target.current) { setArtifacts(art); if (s.only_pictures && !s.error && timelineShown.current) startStory(); }
        }
        if (s.only_pictures && !s.error) notify(s.picture_note || "Pictures finished", s.picture_note ? "err" : "ok");
        else notify(s.error ? `Run failed: ${s.error}` : `Run ${s.stop_reason}: ${s.done_steps} step(s)`, s.error ? "err" : "ok");
      }
    };
    let id = 0;
    const again = () => {
      id = later(again, 700);
      if (busy) return;
      busy = true;
      poll().catch(() => undefined /* the server did not answer: try again next time */).finally(() => { busy = false; });
    };
    id = later(again, 700);
    return () => { live = false; cancel(id); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [campaign, run?.running]);

  // ------------------------------------------------------------ playback
  useEffect(() => {
    if (!playing) return;
    const last = steps[steps.length - 1]?.step_no ?? 0;
    if (step >= last) { setPlaying(false); liveFollow.current = !!run?.running; return; }
    if (scene !== null) return;
    const id = later(() => goStep(step + 1), 1100 / speed);
    return () => cancel(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, step, speed, steps, scene]);

  const lastStep = steps[steps.length - 1]?.step_no ?? 0;
  useEffect(() => {   // new days wait until the shown one has been played
    if (!liveFollow.current || scene !== null || playing) return;
    if (step >= lastStep) { liveFollow.current = false; return; }
    if (!timelineShown.current || document.querySelector("textarea.bigtext, .orders-editor")) return;
    const id = later(() => goStep(step + 1), 700);
    return () => cancel(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene, step, lastStep, playing]);

  // pictures of events: those of the shown day are played with its scenes, those of earlier days are in the tooltips
  const dayPics = useMemo(() => ((artifacts.pictures ?? []) as EventPicture[]).filter((x) => x.img), [artifacts]);
  const mapState = useMemo(() => state && withStatements(state, dayPics, step), [state, dayPics, step]);
  const dayPicOf = useMemo(() => new Map(dayPics.map((x) => [markerOf(x), x])), [dayPics]);
  const [allPics, setAllPics] = useState<EventPicture[]>([]);
  useEffect(() => {
    let live = true;
    setAllPics([]);
    if (campaign) api.pictures(campaign).then((x) => live && setAllPics(x)).catch(() => undefined);
    return () => { live = false; };
  }, [campaign, steps, artifacts.pictures]);
  const tipPics = useMemo(() => new Map([...allPics.filter((x) => x.marker), ...dayPics].map((x) => [markerOf(x), { url: pictureUrl(campaign ?? "", x) }])), [allPics, dayPics, campaign]);
  useEffect(() => { if (campaign) dayPics.forEach((x) => { new Image().src = pictureUrl(campaign, x); }); }, [dayPics, campaign]);
  const seenPics = useMemo(() => {
    if (!state) return [];
    const a = seesAs(viewer, state), b = split ? seesAs(viewer2, state) : a;
    return dayPics.filter((x) => !x.marker || (state.markers[x.marker] && (a.marker(state.markers[x.marker]) || b.marker(state.markers[x.marker]))));
  }, [dayPics, state, viewer, viewer2, split]);
  const [openPic, setOpenPic] = useState<EventPicture | null>(null);
  useEffect(() => { setOpenPic(null); }, [campaign, step, sceneSeq]);
  useEffect(() => {
    if (!openPic) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setOpenPic(null); } };
    window.addEventListener("keydown", esc, true);
    return () => window.removeEventListener("keydown", esc, true);
  }, [openPic]);
  const drawPictures = async () => {
    if (!campaign) return;
    try { setRun(await api.makePictures(campaign, step)); } catch (e) { notify(String((e as Error).message), "err"); }
  };

  const story = useMemo(() => {
    if (!mapState || step === 0) return null;
    const state = mapState, a = seesAs(viewer, state), b = split ? seesAs(viewer2, state) : a;
    const shown = (m: Marker) => !hiddenMarkers.has(m.type);
    return buildStory(artifacts, state, tracks, step, { unit: (e) => a.unit(e) || b.unit(e), marker: (m) => shown(m) && (a.marker(m) || b.marker(m)) }, new Set(dayPicOf.keys()));
  }, [artifacts, mapState, dayPicOf, tracks, step, viewer, viewer2, split, hiddenMarkers]);
  const storyRef = useRef(story);
  storyRef.current = story;
  const behind = useRef(lastStep);
  behind.current = lastStep;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const storySpeed = useMemo(() => speed * (liveFollow.current ? 1 + Math.max(0, behind.current - step - 1) * 0.5 : 1), [scene, sceneSeq, speed, step]);   // catches up with the simulation, never within a scene
  const sceneKey = `${campaign}:${step}:${sceneSeq}`;
  const scenePic = useScenePicture(dayPicOf, sceneKey, scene, storySpeed);
  const nextScene = useRef<number | undefined>(undefined);
  /** The map has drawn the whole scene: only now comes the next one, and after the last one the next day. */
  const sceneEnd = (key: string) => {
    if (scene === null || key !== `${sceneKey}:${scene}`) return;
    cancel(nextScene.current);
    nextScene.current = later(() => setScene(scene + 1), 200 / storySpeed);
  };
  useEffect(() => {
    if (scene === null) return;
    const s = storyRef.current?.scenes[scene];
    // the map reports the end of a scene (sceneEnd); this is only for the case that it does not
    nextScene.current = later(() => setScene(s ? scene + 1 : null), s ? (1.5 * (s.camMs + s.playMs + s.holdMs)) / storySpeed + 4000 : 500 / storySpeed);
    return () => cancel(nextScene.current);
  }, [scene, sceneSeq, storySpeed]);

  const saveArtifact = async (kind: string, data: unknown, confirmDiscard = false, atStep?: number): Promise<boolean> => {
    if (!campaign) return false;
    const st = atStep ?? step;
    try {
      await api.editArtifact(campaign, st, kind, data, confirmDiscard);
      await refreshCampaign(campaign, step);
      notify(`${kind} of step ${st} saved (edited by you)`);
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.body?.code === "discard_required") {
        return await new Promise<boolean>((resolve) => setConfirm({
          text: `The ${e.body.later_steps} step(s) after step ${st} were generated from the old text and will be discarded. The discarded future can be restored once.`,
          run: async () => resolve(await saveArtifact(kind, data, true, atStep)),
        }));
      }
      notify(String((e as Error).message), "err");
      return false;
    }
  };

  const generateBriefing = async (confirmDiscard = false) => {
    if (!campaign) return;
    setBriefingBusy(true);
    try {
      const r = await api.briefingGenerate(campaign, confirmDiscard);
      setBriefing(r.briefing);
      await refreshCampaign(campaign, step);
      notify("Briefing rewritten by the Briefer agent");
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.body?.code === "discard_required") {
        setConfirm({ text: `The agents read the briefing: the ${e.body.later_steps} step(s) already played will be discarded. The discarded future can be restored once.`,
          run: () => generateBriefing(true) });
      } else notify(String((e as Error).message), "err");
    } finally { setBriefingBusy(false); }
  };

  const rerunStep = async (confirmDiscard = false) => {
    if (!campaign) return;
    try {
      setRun(await api.rerun(campaign, step, rerunAI, confirmDiscard));
      notify(`Re-running step ${step}${rerunAI ? " with AI agents" : ""}…`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.body?.code === "discard_required") {
        setConfirm({ text: `Re-running step ${step} discards it and the ${e.body.later_steps} step(s) after it. The discarded future can be restored once.`,
          run: () => rerunStep(true) });
        return;
      }
      notify(String((e as Error).message), "err");
    }
  };

  const regenerateFromHere = () => {
    if (!campaign) return;
    const later = (steps[steps.length - 1]?.step_no ?? 0) - step;
    setConfirm({
      text: `Discard the ${later} step(s) after step ${step} and continue from here? The discarded future can be restored once.`,
      run: async () => {
        try {
          await api.truncate(campaign, step, true);
          await refreshCampaign(campaign, step);
          setRunOpen(true);
        } catch (e) { notify(String((e as Error).message), "err"); }
      },
    });
  };

  // ------------------------------------------------------------ editing
  const sendOps = useCallback(async (ops: Op[], note: string, confirmDiscard = false) => {
    if (!campaign) return;
    try {
      const r = await api.ops(campaign, step, ops, confirmDiscard, note);
      await refreshCampaign(campaign, step);
      if (r.warnings?.length) notify(r.warnings.join("; "), "warn");
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.body?.code === "discard_required") {
        setConfirm({ text: `Steps after step ${step} (${e.body.later_steps}) will be discarded and must be regenerated. The discarded future can be restored once.`,
          run: () => sendOps(ops, note, true) });
        return;
      }
      notify(String((e as Error).message), "err");
      await refreshCampaign(campaign, step);
    }
  }, [campaign, step, refreshCampaign]);

  const undoRedo = async (kind: "undo" | "redo", confirmDiscard = false) => {
    if (!campaign) return;
    try {
      const r = kind === "undo" ? await api.undo(campaign, step, confirmDiscard) : await api.redo(campaign, step, confirmDiscard);
      if (!r.ok) notify(`Nothing to ${kind}`, "warn");
      await refreshCampaign(campaign, step);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.body?.code === "discard_required") {
        setConfirm({ text: `Steps after step ${step} will be discarded.`, run: () => undoRedo(kind, true) });
        return;
      }
      notify(String((e as Error).message), "err");
    }
  };

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if ((ev.target as HTMLElement)?.closest("input, textarea, select")) return;
      if (ev.ctrlKey && ev.key.toLowerCase() === "z") { ev.preventDefault(); undoRedo("undo"); }
      if (ev.ctrlKey && ev.key.toLowerCase() === "y") { ev.preventDefault(); undoRedo("redo"); }
      if (ev.key === "Escape") { setTool((t) => ({ ...t, mode: "select" })); if (reportOpen && artifacts.final_report) setReportOpen(false); else setPresent(false); }
      if (ev.key === "ArrowLeft" && step > 0) pickStep(step - 1);
      if (ev.key === "ArrowRight" && step < steps.length - 1) pickStep(step + 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const trackOpacity = useMemo(() => {
    const dates = new Map(steps.map((s) => [s.step_no, s.date_to]));
    const now = state?.date ?? "";
    return (n: number) => {
      const d = dates.get(n);
      if (n > step || !d || !now) return 0;
      const age = daysBetween(d, now);
      return age >= trailDays ? 0 : 1 - 0.88 * (age / trailDays);
    };
  }, [steps, step, state?.date, trailDays]);

  const dayEvents = useMemo(() => significantEvents(artifacts, state, loaded?.places ?? []), [artifacts, state, loaded]);

  // ------------------------------------------------------------ marker fading (design 2.3)
  const markerOpacity = useMemo(() => {
    const ttlByType: Record<string, number> = loaded?.info?.marker_ttl ?? {};
    const dateOf = (n: number) => steps.find((s) => s.step_no === n)?.date_to ?? state?.date ?? "";
    const now = state?.date ?? "";
    return (m: Marker) => {
      if (showAllMarkers) return 1;
      if (m.step > step) return 0;
      const elapsed = Math.max(0, daysBetween(dateOf(m.step), now));
      const ttl = Math.max(1, (m.ttl_days ?? ttlByType[m.type] ?? 3) * (0.5 + m.significance));
      if (elapsed > ttl) return 0;
      return 1 - 0.6 * (elapsed / ttl);
    };
  }, [loaded, steps, step, state?.date, showAllMarkers]);

  if (error) return <div className="splash err">{error}<br />Start it with: <code>warsim serve</code></div>;
  if (!loaded) return <div className="splash">Loading world…</div>;

  const factions = state ? Object.values(state.factions) : [];
  const offMap = state ? Object.values(state.entities).filter((e) => e.off_map_region) : [];

  const playControls = (
    <div className="playctl">
      <button onClick={() => pickStep(0)} disabled={step === 0} title="First step">⏮</button>
      <button onClick={() => setPlaying(!playing)} disabled={steps.length < 2} title={playing ? "Pause" : "Play the days one after another"}>{playing ? "⏸" : "▶"}</button>
      <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} title="Playback speed">
        {[0.5, 1, 2, 4, 8, 16].map((s) => <option key={s} value={s}>×{s}</option>)}
      </select>
      <button onClick={() => (scene === null ? startStory() : setScene(null))} disabled={step === 0} title={scene === null ? "Play the shown day again, scene by scene" : "Show the end of the day at once"}>{scene === null ? "↻ day" : "⏭ skip"}</button>
      <label className="check" title="The map moves and zooms to every scene of the day. Moving the map yourself stops it until the next day."><input type="checkbox" checked={follow} onChange={(e) => { setFollow(e.target.checked); setOwnCamera(false); }} /> camera</label>
      <label className="check sfx" title="Sounds of the scenes: marches, weapons, battles and events"><input type="checkbox" checked={sfx.on} onChange={(e) => { const s = { on: e.target.checked, volume: sfx.volume || 0.6 }; setSfx(s); setSfxState(s); }} /> sounds</label>
      <input className="sfx-volume" type="range" min={0} max={100} value={sfx.on ? Math.round(sfx.volume * 100) : 0} aria-label="Volume of the sounds" title="Volume of the sounds"
        onChange={(e) => { const v = Number(e.target.value) / 100, s = { on: v > 0, volume: v }; setSfx(s); setSfxState(s); }} />
    </div>
  );

  return (
    <div className={"app" + (present ? " present" : "")}>
      <header className="topbar">
        <span className="brand">WARSIM 2042</span>
        <select className="hide-present" data-tour="campaign" value={campaign ?? ""} onChange={(e) => {
          if (e.target.value) openCampaign(e.target.value);
          else closeCampaign();
        }}>
          <option value="">{campaign ? "+ new campaign…" : "— campaign —"}</option>
          {campaigns.map((c) => <option key={c}>{c}</option>)}
        </select>
        {campaign && <>
          <button disabled={step <= 0} onClick={() => pickStep(step - 1)}>◀</button>
          <span className="date" data-tour="date">{state?.date?.replace("T", " ")} · step {step}</span>
          <button disabled={step >= steps.length - 1} onClick={() => pickStep(step + 1)}>▶</button>
          {run?.running ? (
            <>
              <RunProgress run={run} />
              <button data-tour="stop" disabled={run.stopping} title="Finish the current step and stop" onClick={() => api.runStop(campaign).then(setRun)}>{run.stopping ? "Stopping…" : "■ Stop"}</button>
            </>
          ) : step < (steps[steps.length - 1]?.step_no ?? 0) ? (
            <button data-tour="regenerate" onClick={regenerateFromHere} title="Discard later steps and run again from this step">⟳ Regenerate from here…</button>
          ) : (
            <button className="run" onClick={() => setRunOpen(true)}>▶ Run…</button>
          )}
          {!run?.running && <><button className="hide-present" onClick={() => undoRedo("undo")} title="Undo (Ctrl+Z)">↶</button>
          <button className="hide-present" onClick={() => undoRedo("redo")} title="Redo (Ctrl+Y)">↷</button></>}
          {trash.steps > 0 && trash.after_step === (steps[steps.length - 1]?.step_no ?? -1) && !run?.running && <button onClick={async () => {
            try { await api.restoreTrash(campaign); localStorage.removeItem(seenKey(campaign)); await refreshCampaign(campaign); notify("Discarded future restored"); }
            catch (e) { notify(String((e as Error).message), "err"); }
          }}>Restore discarded future ({trash.steps})</button>}
        </>}
        <span className="spacer" />
        {run?.use_ai && (run.cost_usd ?? 0) > 0 && <span className="runinfo" title="AI cost of the current run">${(run.cost_usd ?? 0).toFixed(2)}</span>}
        <Sound />
        <button data-tour="present" disabled={!state} onClick={() => setPresent(!present)} title="Presentation mode for screen recording (OBS): full map, captions, playback only. Esc to leave.">{present ? "✕ Exit presentation" : "🎥 Present"}</button>
        <button className="hide-present" data-tour="ai" onClick={() => setSettingsOpen(true)} title="AI providers, roles and budget">⚙ AI</button>
        <button className="hide-present" data-tour="prompts" disabled={!campaign} onClick={() => setPromptsOpen(true)} title="History of agent calls: full prompts and answers">Prompts</button>
        <button className="hide-present" data-tour="intro" onClick={openIntro} title="Short intro to the game" aria-label="Intro">?</button>
        <span className="fiction" title={loaded.info.fiction_notice}>AI-generated fiction</span>
      </header>

      <main className="center">
        {state ? (
          <div className={"maps" + (split ? " split" : "")}>
            <div className="mapcell">
              <MapView base={loaded.base} places={loaded.places} geo={loaded.geo} state={mapState ?? state} pictures={tipPics} onEvent={scenePic.onEvent} viewer={viewer} beliefsOf={beliefsOf}
                layers={layers} tool={tool} markerOpacity={markerOpacity} selection={selection} onSelect={selectOnMap}
                onOps={(ops, note) => sendOps(ops, note)} onCursor={setCursor} flyTo={flyTo} iconStyle={iconStyle}
                hiddenMarkerTypes={hiddenMarkers} step={step} story={story} scene={scene} sceneKey={`${campaign}:${step}:${sceneSeq}`} speed={storySpeed} sounds onSceneEnd={sceneEnd} autoCamera={follow && !ownCamera} onUserCamera={() => { if (storyBusy.current) setOwnCamera(true); }} tracks={tracks} trackOpacity={trackOpacity} camera={cam1} onMap={setMap}
                onCamera={split ? (c) => setCam2({ ...c, seq: Date.now() }) : undefined} />
              {split && <div className="maplabel">{viewer ? (state.factions[viewer]?.name ?? state.entities[viewer]?.name) : "Truth (God)"}</div>}
            </div>
            {split && (
              <div className="mapcell">
                <MapView base={loaded.base} places={loaded.places} geo={loaded.geo} state={mapState ?? state} pictures={tipPics} viewer={viewer2} beliefsOf={null}
                  layers={layers} tool={{ ...tool, mode: "select" }} markerOpacity={markerOpacity} selection={selection} onSelect={selectOnMap}
                  onOps={() => notify("Edit on the left map", "warn")} onCursor={setCursor} flyTo={flyTo} iconStyle={iconStyle}
                  hiddenMarkerTypes={hiddenMarkers} step={step} story={story} scene={scene} sceneKey={`${campaign}:${step}:${sceneSeq}`} speed={storySpeed} sounds={false} autoCamera={follow && !ownCamera} onUserCamera={() => { if (storyBusy.current) setOwnCamera(true); }} tracks={tracks} trackOpacity={trackOpacity} camera={cam2}
                  onCamera={(c) => setCam1({ ...c, seq: Date.now() })} />
                <div className="maplabel">{viewer2 ? state.factions[viewer2]?.name : "Truth (God)"}</div>
              </div>
            )}
          </div>
        ) : <div className="splash">Create or open a campaign.</div>}
        {scene !== null && story?.scenes[scene] && (
          <div className={`storybar ${story.scenes[scene].kind}`}>
            <span>{story.scenes[scene].title}</span><small>{scene + 1}/{story.scenes.length}</small>
            <button onClick={() => setScene(null)} title="Show the end of the day at once" aria-label="Skip">⏭</button>
          </div>
        )}
        {present && state && (
          <div className="present-overlay">
            <div className="present-date">
              <div className="pd-date">{new Date(Date.parse(state.date.length > 10 ? state.date : state.date + "T00:00")).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" })}{state.date.includes("T") ? ` ${state.date.slice(11)}` : ""}</div>
              <div className="pd-sub">{meta?.catastrophe?.name} · step {step}{viewer ? ` · as seen by ${state.factions[viewer]?.name ?? state.entities[viewer]?.name}` : ""}</div>
            </div>
            <div className="present-legend">
              {factions.filter((f) => f.playable || f.kind === "state").map((f) => (
                <div key={f.id}><span className="swatch" style={{ background: f.color }} /> {f.short}</div>))}
            </div>
            {step > 0 && scene === null && (artifacts.key_moments?.[0] || artifacts.chronicle) && (
              <div className="present-caption">{artifacts.key_moments?.[0] ? `◆ ${artifacts.key_moments[0]}` : String(artifacts.chronicle).split(/(?<=\.)\s/).slice(0, 2).join(" ")}</div>
            )}
            <div className="present-fiction">AI-generated fiction</div>
          </div>
        )}
        <div className="statusbar">
          {cursor ? <>
            <span>{fmtLat(cursor.lat)} {fmtLon(cursor.lon)}</span>
            <span>{cursor.lat.toFixed(4)}, {cursor.lon.toFixed(4)}</span>
            <span>{cursor.near}</span>
            <span>{cursor.terrain}</span>
            <span>{cursor.owner ? state?.factions[cursor.owner]?.name : "no owner"}</span>
            <span className="muted">{cursor.cell}</span>
          </> : <span className="muted">Move the mouse over the map</span>}
          <span className="author">by Neo2GHOST</span>
        </div>
      </main>

      {present && <div className="timeline">
        {playControls}
        <div className="ticks">
          {steps.map((s) => (
            <span key={s.step_no} className={"tick" + (s.step_no === step ? " current" : "") + (s.key_moments?.length ? " key" : "") + (unseen.has(s.step_no) ? " unseen" : "")}
              onClick={() => pickStep(s.step_no)}
              title={`step ${s.step_no}: ${s.date_from} → ${s.date_to}${s.edits ? `, ${s.edits} edit(s)` : ""}`
                + (s.key_moments?.length ? "\n◆ " + s.key_moments.join("\n◆ ") : "")}>
              {s.flags?.length ? <DayFlags flags={s.flags} max={1} /> : s.key_moments?.length ? "◆" : "●"}<small>{s.date_to.slice(5).replace("T", " ")}</small></span>
          ))}
        </div>
      </div>}

      <aside className="panel">
        {!campaign && (
          <section>
            <h3>New campaign</h3>
            <label data-tour="name">Name <input value={newName} onChange={(e) => setNewName(e.target.value)} /></label>
            <label data-tour="catastrophe">Catastrophe <select value={newCat} onChange={(e) => setNewCat(e.target.value)}>
              {scenarios.catastrophes.map((s: any) => <option key={s.file} value={s.file}>{s.id}: {s.name}</option>)}
            </select></label>
            <p className="muted small">Each catastrophe has its own borders. Units and bases are deployed differently in every new campaign.</p>
            <button data-tour="create" onClick={createCampaign}>Create</button>
          </section>
        )}
        {campaign && <div className="tabs" role="tablist">
          {TABS.map(([t, tip]) => (
            <button key={t} data-tab={t} role="tab" aria-selected={tab === t} title={tip || undefined} className={tab === t ? "active" : t === "timeline" && blink ? "blink" : ""} onClick={() => setTab(t)}>{t}</button>
          ))}
        </div>}
        {campaign && <div className="tabbody">
            {tab === "timeline" && state && (
              <Timeline steps={steps} step={step} unseen={unseen} events={dayEvents} hover={hoverEvent} onHover={setHoverEvent}
                onPick={pickStep} onFly={(e) => { setOwnCamera(true); setFlyTo({ lat: e.lat, lon: e.lon, seq: Date.now() }); }} onReport={() => setReportOpen(true)}
                gallery={campaign && step > 0 && (seenPics.length > 0 || loaded.info.can_draw) ? <Gallery campaign={campaign} pics={seenPics} onOpen={setOpenPic}
                  onDraw={loaded.info.can_draw && !run?.running && !steps.find((x) => x.step_no === step)?.final ? drawPictures : undefined} /> : undefined}>
                {playControls}
              </Timeline>
            )}
            {tab === "view" && state && <>
            <section>
              <h3>View as</h3>
              <label className="radio"><input type="radio" checked={viewer === null} onChange={() => setViewer(null)} /> Truth (God)</label>
              {factions.filter((f) => f.playable).map((f) => (
                <label key={f.id} className="radio"><input type="radio" checked={viewer === f.id} onChange={() => setViewer(f.id)} />
                  <span className="swatch" style={{ background: f.color }} /> {f.name}</label>
              ))}
              <label>Unit or person <select value={viewer && state.entities[viewer] ? viewer : ""}
                onChange={(e) => e.target.value && setViewer(e.target.value)}>
                <option value="">— significant entity —</option>
                {Object.values(state.entities).filter((e) => e.significant).map((e) => <option key={e.id} value={e.id}>{e.name} ({e.faction})</option>)}
              </select></label>
              {viewer === null && <label>Overlay beliefs of <select value={beliefsOf ?? ""} onChange={(e) => setBeliefsOf(e.target.value || null)}>
                <option value="">(none)</option>
                {factions.filter((f) => f.playable).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </select></label>}
              <label className="check"><input type="checkbox" checked={split} onChange={(e) => setSplit(e.target.checked)} /> split view</label>
              {split && <label>Second map <select value={viewer2 ?? ""} onChange={(e) => setViewer2(e.target.value || null)}>
                <option value="">Truth (God)</option>
                {factions.filter((f) => f.playable).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </select></label>}
              <p className="muted small">A side sees its own forces exactly and the enemy only as contacts (dashed, faded by confidence, circle = uncertainty). Grey hexes are outside its sight.</p>
            </section>
            {!viewer && <WarSituation state={state} />}
            <section>
              <h3>Layers</h3>
              {(Object.keys(layers) as (keyof Layers)[]).map((k) => (
                <label key={k} className="check"><input type="checkbox" checked={layers[k]}
                  onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} /> {k === "trails" ? "trails (how units came)" : k}</label>
              ))}
              <label className="trail-age">Oldest trail <input type="range" min={1} max={90} value={Math.min(90, trailDays)} disabled={!layers.trails}
              aria-label="Maximum age of trails in days" onChange={(e) => setTrailDays(Number(e.target.value))} />
              <input type="number" min={1} max={3650} value={trailDays} disabled={!layers.trails}
                onChange={(e) => setTrailDays(Math.max(1, Math.min(3650, Math.round(Number(e.target.value)) || 1)))} /> days</label>
              <label>Unit icons <select value={iconStyle} onChange={(e) => setIconStyle(e.target.value as IconStyle)}>
                <option value="pictorial">pictorial</option><option value="app6">military (APP-6)</option></select></label>
              <label className="check"><input type="checkbox" checked={showAllMarkers} onChange={(e) => setShowAllMarkers(e.target.checked)} /> show faded markers</label>
            </section>
            <section>
              <h3>Marker types</h3>
              {Object.entries(MARKER_GROUPS).map(([g, types]) => (
                <label key={g} className="check"><input type="checkbox" checked={!types.some((t) => hiddenMarkers.has(t))}
                  onChange={(e) => {
                    const n = new Set(hiddenMarkers);
                    types.forEach((t) => (e.target.checked ? n.delete(t) : n.add(t)));
                    setHiddenMarkers(n);
                  }} /> {g}</label>
              ))}
            </section>
            <section>
              <h3>Legend</h3>
              {factions.filter((f) => Object.values(state.owner).includes(f.id)).map((f) => (
                <div key={f.id} className="legend"><span className="swatch" style={{ background: f.color }} /> {f.name}</div>
              ))}
              <RouteLegend colors={factions.filter((f) => f.playable && f.kind === "state").map((f) => f.color)} />
              <UnitLegend />
            </section>
            <section>
              <h3>Beyond the map ({offMap.length})</h3>
              {offMap.length === 0 && <p className="muted small">No entities outside the map extent.</p>}
              {offMap.map((e) => <div key={e.id} className="link" onClick={() => { setSelection({ type: "entity", id: e.id }); setTab("inspect"); }}>{e.name} · {e.off_map_region}</div>)}
            </section>
          </>}
          {tab === "inspect" && state && <>
            <ToolsPanel tool={tool} setTool={setTool} factions={factions} terrainNames={loaded.base.terrain_names} />
            <Inspector state={state} base={loaded.base} selection={selection} onOps={(ops, note) => sendOps(ops, note)}
              onFly={(lat, lon) => setFlyTo({ lat, lon, seq: Date.now() })} onClose={() => setSelection(null)} />
          </>}
          {tab === "chronicle" && (
            <div className="briefing">
              {artifacts.final_report && <button className="active" onClick={() => setReportOpen(true)}>Open the final report</button>}
              {step === 0 ? <p className="muted">Step 0 is the starting situation. Run the game to write the chronicle.</p> : <>
                {editText?.key === "chronicle" ? (
                  <div>
                    <textarea className="bigtext" value={editText.text} onChange={(e) => setEditText({ key: "chronicle", text: e.target.value })} />
                    <div className="row">
                      <button className="active" onClick={async () => { if (await saveArtifact("chronicle", editText.text)) setEditText(null); }}>Save chronicle</button>
                      <button onClick={() => setEditText(null)}>Cancel</button>
                      <span className="muted small">The next step's agents read this chronicle as “last turn”.</span>
                    </div>
                  </div>
                ) : (
                  <p>{artifacts.chronicle ?? "No chronicle for this step."}{" "}
                    {artifacts._meta?.chronicle?.locked && <span className="badge">✎ edited</span>}{" "}
                    <button className="tiny" disabled={run?.running} onClick={() => setEditText({ key: "chronicle", text: artifacts.chronicle ?? "" })}>✎ edit</button></p>
                )}
                {artifacts.key_moments?.length ? <ul>{artifacts.key_moments.map((k: string, i: number) => <li key={i}>◆ {k}</li>)}</ul> : null}
                {artifacts.public_news?.length ? <><h4>Public news</h4><ul>{artifacts.public_news.map((k: string, i: number) => <li key={i}>{k}</li>)}</ul></> : null}
                {artifacts.orders && Object.values(artifacts.orders as Record<string, any>).some((od: any) => od.public_statements?.length) && <>
                  <h4>Statements by the sides</h4>
                  <ul>{Object.values(artifacts.orders as Record<string, any>).flatMap((od: any) => (od.public_statements ?? []).map((s: any, i: number) =>
                    <li key={od.faction + i}><b>{state?.factions[od.faction]?.name}</b> ({s.medium}): {s.text}</li>))}</ul></>}
                {artifacts.orders && Object.values(artifacts.orders as Record<string, any>).some((od: any) => od.information?.length) && <>
                  <h4>Information war</h4>
                  <ul>{Object.values(artifacts.orders as Record<string, any>).flatMap((od: any) => (od.information ?? []).map((x: any, i: number) =>
                    <li key={od.faction + i}><b>{state?.factions[od.faction]?.name}</b> → {x.to === "ALL" ? "everyone" : state?.factions[x.to]?.name ?? x.to}{" "}
                      <b style={{ color: x.true ? "#22683f" : "#b3261e" }}>{x.true ? "true" : "false"}</b>
                      <span className="muted"> ({x.topic.replace("_", " ")}{x.result && `, ${x.result}`})</span>: {x.text}</li>))}</ul></>}
                {artifacts.warnings?.length ? <p className="muted small">Engine warnings: {artifacts.warnings.join("; ")}</p> : null}
              </>}
            </div>
          )}
          {tab === "orders" && artifacts._meta?.orders?.locked && (
            <div className="rerunbar">
              ✎ Orders of this step were edited ({Object.entries(artifacts.orders ?? {}).filter(([, od]: any) => od.edited).map(([f]) => state?.factions[f]?.short ?? f).join(", ") || "—"}).
              Re-run the step so the edited orders take effect:
              <button className="active" disabled={run?.running} onClick={() => rerunStep()}>⟳ Re-run step {step}</button>
              <label className="check"><input type="checkbox" checked={rerunAI} onChange={(e) => setRerunAI(e.target.checked)} /> AI agents for the other sides</label>
            </div>
          )}
          {tab === "orders" && (
            artifacts.orders ? Object.entries(artifacts.orders as Record<string, any>).map(([f, od]) => (
              <div key={f}>
                <h4><span className="swatch" style={{ background: state?.factions[f]?.color }} /> {state?.factions[f]?.name ?? f} <span className="muted small">({od.author})</span>
                  {od.edited && <span className="badge">✎ edited</span>}
                  {editOrders !== f && <button className="tiny" disabled={run?.running} onClick={() => setEditOrders(f)}>✎ edit orders</button>}</h4>
                {editOrders === f && state && (
                  <OrdersEditor faction={f} od={od} state={state} onCancel={() => setEditOrders(null)}
                    onSave={async (nod) => { if (await saveArtifact("orders", { ...artifacts.orders, [f]: nod })) setEditOrders(null); }} />
                )}
                <div className="small notebook"><b>Notebook after this step:</b>{" "}
                  {editText?.key === `nb:${f}` ? (
                    <span>
                      <textarea className="bigtext" value={editText.text} onChange={(e) => setEditText({ key: `nb:${f}`, text: e.target.value })} />
                      <button className="active" onClick={() => { sendOps([{ op: "set_text", field: "notebook", faction: f, text: editText.text }], `notebook ${f}`); setEditText(null); }}>Save notebook</button>
                      <button onClick={() => setEditText(null)}>Cancel</button>
                    </span>
                  ) : <>{state?.notebooks?.[f] || <span className="muted">(empty)</span>}{" "}
                    <button className="tiny" disabled={run?.running} onClick={() => setEditText({ key: `nb:${f}`, text: state?.notebooks?.[f] ?? "" })}>✎</button></>}
                </div>
                {od.assessment && <p className="small"><b>Assessment:</b> {od.assessment}</p>}
                {od.directives?.length ? <ul className="small">{od.directives.map((d: string, i: number) => <li key={i}>{d}</li>)}</ul> : null}
                <table className="grid">
                  <thead><tr><th>id</th><th>unit</th><th>type</th><th>objective</th><th>target</th></tr></thead>
                  <tbody>{od.orders.map((o: any) => (
                    <tr key={o.id}><td className="nowrap">{o.id}</td><td>{o.recipients.map((r: string) => state?.entities[r]?.name ?? r).join(", ")}</td><td>{o.type}</td>
                      <td>{o.objective}</td><td>{fmtLoc(o.target)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            )) : <p className="muted">No orders for this step.</p>
          )}
          {tab === "outcomes" && (
            artifacts.outcomes?.length ? (
              <table className="grid">
                <thead><tr><th>type</th><th>result</th><th>what happened {artifacts._meta?.outcomes?.locked && <span className="badge">✎ edited</span>}</th><th>dice</th><th></th></tr></thead>
                <tbody>{artifacts.outcomes.map((o: any, i: number) => (
                  <tr key={i}><td>{o.type}</td><td>{o.result}</td>
                    <td>{editText?.key === `out:${i}` ? (
                      <span><textarea className="bigtext" value={editText.text} onChange={(e) => setEditText({ key: `out:${i}`, text: e.target.value })} />
                        <button className="active" onClick={async () => {
                          const outs = artifacts.outcomes.map((x: any, j: number) => (j === i ? { ...x, text: editText.text, edited: true } : x));
                          if (await saveArtifact("outcomes", outs)) setEditText(null);
                        }}>Save</button><button onClick={() => setEditText(null)}>Cancel</button></span>
                    ) : <>{o.text}{o.edited && <span className="badge">✎</span>}</>}</td>
                    <td className="muted">{o.p !== undefined ? `p=${o.p}${o.R !== undefined ? ` R=${o.R}` : ""}` : ""}{o.decided_by === "god" && <div title={o.reason}>God{o.against_dice ? " (against the dice)" : ""}: {o.reason}</div>}</td>
                    <td>{editText?.key !== `out:${i}` && <button className="tiny" disabled={run?.running} onClick={() => setEditText({ key: `out:${i}`, text: o.text })}>✎</button>}</td></tr>
                ))}</tbody>
              </table>
            ) : <p className="muted">No outcomes for this step.</p>
          )}
          {tab === "intel" && state && (
            <div className="intel">
              {(viewer && state.factions[viewer] ? [viewer] : factions.filter((f) => f.playable).map((f) => f.id)).map((f) => {
                const kn = Object.values(state.knowledge?.[f] ?? {}).sort((a, b) => b.confidence - a.confidence);
                return (
                  <div key={f}>
                    <h4><span className="swatch" style={{ background: state.factions[f]?.color }} /> {state.factions[f]?.name}: {kn.length} contact(s)</h4>
                    {editText?.key === `intel:${f}` ? (
                      <div>
                        <textarea className="bigtext" value={editText.text} onChange={(e) => setEditText({ key: `intel:${f}`, text: e.target.value })} />
                        <button className="active" onClick={() => { sendOps([{ op: "set_text", field: "intel_report", faction: f, text: editText.text }], `intel report ${f}`); setEditText(null); }}>Save report</button>
                        <button onClick={() => setEditText(null)}>Cancel</button>
                        <span className="muted small"> The side's agents read this report in the next step.</span>
                      </div>
                    ) : (
                      <p className="small">{state.intel_reports?.[f] ?? "No report."}{" "}
                        <button className="tiny" disabled={run?.running} onClick={() => setEditText({ key: `intel:${f}`, text: state.intel_reports?.[f] ?? "" })}>✎</button></p>
                    )}
                    {kn.length > 0 && (
                      <table className="grid">
                        <thead><tr><th>contact</th><th>believed</th><th>type</th><th>location</th><th>±km</th><th>personnel</th><th>conf.</th><th>last seen</th><th>source</th>{!viewer && <th>truth (God)</th>}</tr></thead>
                        <tbody>{kn.map((k) => (
                          <tr key={k.id} className="link" onClick={() => { setSelection({ type: "contact", id: k.id, owner: f }); setFlyTo({ lat: k.position.lat, lon: k.position.lon, seq: Date.now() }); }}>
                            <td>{k.id}</td><td>{k.name}</td><td>{k.unit_type ?? "?"}</td><td>{k.position.lat.toFixed(2)}, {k.position.lon.toFixed(2)}</td>
                            <td>{k.error_km}</td><td>{k.est_personnel ?? "?"}</td><td>{Math.round(k.confidence * 100)}%</td><td>{k.last_seen}</td><td>{k.method}</td>
                            {!viewer && <td className={k.is_false ? "bad" : ""}>{k.is_false ? "false contact" : state.entities[k.about ?? ""]?.name ?? "—"}</td>}
                          </tr>
                        ))}</tbody>
                      </table>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          {tab === "agents" && run?.log?.length ? <p className="muted small" title={run.log.join("\n")}>Last run: {run.log[run.log.length - 1]}</p> : null}
          {tab === "agents" && (
            calls.length ? (
              <div className="agents">
                <table className="grid">
                  <thead><tr><th>#</th><th>role</th><th>provider · model</th><th>ok</th><th>tries</th><th>tokens in/out</th><th>cache read</th><th>s</th><th>$</th><th>error</th></tr></thead>
                  <tbody>{calls.map((x) => (
                    <tr key={x.id} className="link" onClick={() => campaign && api.call(campaign, x.id).then(setCallDetail)}>
                      <td>{x.id}</td><td>{x.role}</td><td>{x.provider} · {x.model}</td><td className={x.ok ? "ok" : "bad"}>{x.ok ? "ok" : "failed"}</td>
                      <td>{x.attempts}</td><td>{x.usage.input}/{x.usage.output}</td><td>{x.usage.cache_read}</td><td>{x.latency_s}</td>
                      <td>{x.cost_usd ? x.cost_usd.toFixed(4) : "0"}</td><td className="small">{x.error?.slice(0, 120)}</td></tr>
                  ))}</tbody>
                </table>
                <p className="muted small">Step total: ${calls.reduce((a, x) => a + (x.cost_usd || 0), 0).toFixed(4)} · click a row for the prompt and the answer</p>
              </div>
            ) : <p className="muted">No AI calls in this step (rule-based step, or step 0).</p>
          )}
          {tab === "events" && (
            <div>
              {artifacts.weather && <p><b>Weather:</b> {artifacts.weather.type} ({artifacts.weather.season}), movement ×{artifacts.weather.move}, fire ×{artifacts.weather.fire}</p>}
              {artifacts.events?.length ? (
                <table className="grid">
                  <thead><tr><th>event</th><th>text</th><th>source</th></tr></thead>
                  <tbody>{artifacts.events.map((ev: any, i: number) => (
                    <tr key={i} className="link" onClick={() => setFlyTo({ lat: ev.lat, lon: ev.lon, seq: Date.now() })}>
                      <td>{ev.label}</td><td>{ev.text}</td><td className="muted">{ev.author === "ai" ? `AI, ${ev.severity}${ev.unit ? `, affects ${state?.entities[ev.unit]?.name ?? ev.unit}` : ""}` : `${ev.roll} / ${ev.p}`}</td></tr>
                  ))}</tbody>
                </table>
              ) : <p className="muted">No random events in this step.</p>}
              {Object.keys(artifacts.minor_states ?? {}).length > 0 && <>
                <h4>States outside the war</h4>
                {Object.entries(artifacts.minor_states as Record<string, any>).map(([f, d]) => (
                  <div key={f} className="small">
                    <p><span className="swatch" style={{ background: state?.factions[f]?.color }} /> <b>{state?.factions[f]?.name ?? f}</b> <span className="muted">({d.author})</span>: {d.intent}</p>
                    <ul>{d.actions.map((a: any, i: number) => <li key={i}><b>{a.type.replace("_", " ")}</b>{a.toward && ` → ${state?.factions[a.toward]?.name ?? a.toward}`}{a.exposed && " (uncovered)"}: {a.description}</li>)}
                      {d.public_statements.map((s: any, i: number) => <li key={`s${i}`}>Statement: “{s.text}”</li>)}</ul>
                  </div>
                ))}</>}
            </div>
          )}
          {tab === "briefing" && meta && (
            <Briefing data={briefing} meta={meta} state={state} busy={briefingBusy}
              onSave={(b) => saveArtifact("briefing", b, false, 0).then((ok) => ok && setBriefing(b))}
              onGenerate={() => generateBriefing()} />
          )}
          {tab === "edits" && (
            <table className="grid">
              <thead><tr><th>#</th><th>author</th><th>note</th><th>ops</th><th></th></tr></thead>
              <tbody>{edits.map((e) => (
                <tr key={e.id} className={e.undone ? "undone" : ""}><td>{e.id}</td><td>{e.author}</td><td>{e.note}</td>
                  <td>{e.ops.map((o: Op) => o.op).join(", ")}</td><td>{e.undone ? "undone" : ""}</td></tr>
              ))}</tbody>
            </table>
          )}
          {tab === "entities" && state && (
            <table className="grid">
              <thead><tr><th>id</th><th>name</th><th>faction</th><th>echelon</th><th>activity</th><th>location</th><th>pers</th></tr></thead>
              <tbody>{Object.values(state.entities).map((e) => (
                <tr key={e.id} className="link" onClick={() => { setSelection({ type: "entity", id: e.id }); setFlyTo({ lat: e.position.lat, lon: e.position.lon, seq: Date.now() }); }}>
                  <td>{e.id}</td><td>{e.name}</td><td>{e.faction}</td><td>{e.echelon}</td><td>{e.activity}</td><td>{e.near_anchor}</td><td>{e.strength.personnel}</td></tr>
              ))}</tbody>
            </table>
          )}
          {tab === "factions" && state && (
            <table className="grid">
              <thead><tr><th></th><th>id</th><th>name</th><th>kind</th><th>capital</th><th>cells</th><th>description</th></tr></thead>
              <tbody>{factions.map((f) => (
                <tr key={f.id}><td><span className="swatch" style={{ background: f.color }} /></td><td>{f.id}</td><td>{f.name}</td><td>{f.kind}</td>
                  <td>{f.capital}</td><td>{Object.values(state.owner).filter((o) => o === f.id).length}</td><td>{f.description}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>}
      </aside>

      {tab === "timeline" && !present && state && scene === null && <EventLines map={map} events={dayEvents} hover={hoverEvent} />}
      {campaign && (openPic ?? (scene !== null ? scenePic.shown : null)) && <BigPicture campaign={campaign} p={(openPic ?? scenePic.shown)!} onClose={openPic ? () => setOpenPic(null) : undefined} />}
      {intro !== null && <Intro index={intro} atStart={introAtStart} onGo={setIntro} onClose={closeIntro}
        onAtStart={(v) => { setIntroAtStart(v); localStorage.setItem("warsim.intro", v ? "on" : "off"); }} />}
      {settingsOpen && <AISettings onClose={() => setSettingsOpen(false)} notify={notify} />}
      {promptsOpen && campaign && <PromptsView campaign={campaign} running={!!run?.running} onClose={() => setPromptsOpen(false)} />}
      {callDetail && (
        <div className="modal-bg" onClick={() => setCallDetail(null)}>
          <div className="modal calldetail" onClick={(e) => e.stopPropagation()}>
            <h3>{callDetail.role} · {callDetail.provider} · {callDetail.model} <button className="close" onClick={() => setCallDetail(null)}>×</button></h3>
            {callDetail.error && <p className="bad">{callDetail.error}</p>}
            <h4>System</h4><pre>{callDetail.system}</pre>
            <h4>Prompt</h4><pre>{callDetail.prompt}</pre>
            <h4>Answer</h4><pre>{callDetail.data ? JSON.stringify(callDetail.data, null, 2) : callDetail.text}</pre>
          </div>
        </div>
      )}
      {reportOpen && state && artifacts.final_report && intro === null && <FinalReport data={artifacts.final_report} state={state}
        canContinue={step === steps[steps.length - 1]?.step_no && !run?.running} onClose={() => setReportOpen(false)}
        onContinue={() => { setReportOpen(false); setPresent(false); setRunOpen(true); }} />}
      {runOpen && state && <RunDialog from={`${state.date.replace("T", " ")} (step ${step})`} onRun={startRun} onClose={() => setRunOpen(false)} />}
      {toast && <div className={`toast ${toast.kind}`} onClick={() => setToast(null)}>{toast.text}</div>}
      {confirm && (
        <div className="modal-bg">
          <div className="modal">
            <p>{confirm.text}</p>
            <button onClick={() => { const r = confirm.run; setConfirm(null); r(); }}>Discard and apply</button>
            <button onClick={() => setConfirm(null)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Progress of the whole run; one segment of the bar is one step. */
function RunProgress({ run }: { run: RunStatus }) {
  const pct = Math.round((run.progress ?? 0) * 100);
  const eta = run.eta_s == null ? "" : run.eta_s < 90 ? ` · ~${Math.max(1, Math.round(run.eta_s))} s` : ` · ~${Math.round(run.eta_s / 60)} min`;
  const endless = run.total_steps === 0;
  const now = endless ? run.done_steps + 1 : Math.min(run.done_steps + 1, run.total_steps);
  const count = `${now}/${endless ? "∞" : run.total_steps}`;
  const phase = (run.phase || "running").replace(/^step \d+: (P\d )?/, "");
  return (
    <div className="runprogress" title={[`Step ${count}: ${phase}${endless ? " (the bar shows the current step)" : ""}`, ...run.log.slice(-12)].join("\n")}>
      <div className="rp-text"><span className="rp-phase">{count} {phase}</span><span>{pct} %{eta}</span></div>
      <div className="rp-bar" role="progressbar" aria-label="Simulation progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div className="rp-fill" style={{ width: `${(run.progress ?? 0) * 100}%` }} />
        {run.total_steps > 1 && run.total_steps <= 40 && !run.stopping && <div className="rp-steps" style={{ backgroundSize: `${100 / run.total_steps}% 100%` }} />}
      </div>
    </div>
  );
}

function fmtDms(v: number, pos: string, neg: string): string {
  const s = v >= 0 ? pos : neg;
  v = Math.abs(v);
  const d = Math.floor(v), m = Math.floor((v - d) * 60), sec = Math.round(((v - d) * 60 - m) * 60);
  return `${d}°${String(m).padStart(2, "0")}′${String(sec).padStart(2, "0")}″${s}`;
}
function fmtLoc(t: any): string {
  if (!t) return "";
  if (t.anchor) return t.km ? `${t.km} km ${t.dir} of ${t.anchor}` : t.anchor;
  if (t.between) return `between ${t.between.join(" and ")}`;
  if (t.lat !== undefined) return `${Number(t.lat).toFixed(3)}, ${Number(t.lon).toFixed(3)}`;
  return JSON.stringify(t);
}
const fmtLat = (v: number) => fmtDms(v, "N", "S");
const fmtLon = (v: number) => fmtDms(v, "E", "W");
