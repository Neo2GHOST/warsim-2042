"""Pictures of the most important events of a turn, drawn by a small local image model (stable-diffusion.cpp).

1. `choose` takes the events worth a picture (no ordinary movement and fighting),
2. `describe` lets the language model write one scene for each of them,
3. `draw` unloads the language model, starts the image program, draws, ends it and loads the language model again.
Nothing here may stop the game: a turn without pictures is a complete turn."""
from __future__ import annotations

import base64
import math
import re
import socket
import subprocess
import threading
import time
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from .. import PROJECT_ROOT
from ..core.schemas import WorldState
from ..core.world import haversine_km
from . import gpu
from . import prompts as P
from .llm import LLMError, call_json, lmstudio_load, lmstudio_unload

MODES = ("off", "step", "run")
DEFAULTS = {
    "mode": "step",                  # off | step: after every turn | run: all at once when the run ends
    "max_per_step": 12,              # more only on days with more important events
    "width": 800, "height": 608,
    "steps": 8,
    "need_mb": 10000,                # GPU memory the image model needs
    "program": "imagegen/sd/sd-server.exe",
    "diffusion_model": "imagegen/download/z_image_turbo-Q8_0.gguf",
    "text_encoder": "imagegen/download/Qwen3-4B-Q4_K_M.gguf",
    "vae": "imagegen/download/ae.safetensors",
}
FILES = ("program", "diffusion_model", "text_encoder", "vae")


class PictureError(RuntimeError):
    pass


def settings(cfg: dict | None) -> dict:
    return {**DEFAULTS, **((cfg or {}).get("pictures") or {})}


def missing(s: dict) -> list[str]:
    return [str(s[k]) for k in FILES if not (PROJECT_ROOT / str(s[k])).is_file()]


# ------------------------------------------------------------------ 1. which events

# 'kind' says what the picture shows (SHOW); it is the type of the marker, or what its text is about
BASE = {"nuclear_strike": 100, "biological_attack": 92, "contamination": 72, "flood": 68, "epidemic": 66, "sabotage": 62, "accident": 60, "unrest": 60,
        "desertion": 60, "propaganda": 58, "civilian_casualties": 58, "procession": 58, "fire": 55, "explosion": 55, "destroyed_target": 55, "refugees": 54,
        "storm": 54, "strike_troops": 52, "strike_site": 55, "blight": 52, "other": 52}
WEAPONS = {"missile_strike", "air_sortie", "drone_activity", "artillery_fire"}
NOTHING = ("without effect", "failed", "no target was there", "was stopped", "shot down", "photographed", "intercepted")   # weapons and sabotage without a result
ABOUT = (   # events told by the world, by their label: the first match decides
    ("other", r"discover|found|reopen|truce|concert|exchange"),
    ("sabotage", r"sabotage"),
    ("unrest", r"riot|protest|unrest|uprising|labou?r dispute|work stoppage|transit strike|loot|theft|smuggl|siphon|resign|black market"),
    ("desertion", r"desert(?!ed)|defect|deserter|refused orders|mutin"),
    ("propaganda", r"broadcast|propagand|leaflet|radio signal|hoax|rumou?r"),
    ("procession", r"funeral|pilgrim|procession|vigil"),
    ("epidemic", r"outbreak|infection|patholog|cholera|typh"),
    ("refugees", r"refugee|displace|evacuat"),
    ("accident", r"collaps|explo[sd]|derail|crash|rupture|leak|debris|wreck|structural failure|ordnance|subsidence|substation|transformer|sank|capsiz"),
    ("storm", r"storm|blizzard|tornado|lightning"),
    ("blight", r"blight|locust|famine|harvest|frost|drought"),
)
WORTH = 50
CHILDREN = re.compile(r"\b(schools?|pupils?|youth|kindergarten|summer camp)\b")   # no pictures of children in the war
AGAIN = {"nuclear": "contamination_after", "radiation": "contamination_after", "flood": "flood_after", "epidemic": "epidemic", "biological": "epidemic", "poisoning": "contamination", "fire": "fire"}


def _kind(m) -> str:
    text = f"{m.label} {m.description}".lower()
    if m.type in WEAPONS:
        soldiers = sum(v for k, v in (m.casualties or {}).items() if k != "civilian")
        return "strike_troops" if soldiers and not re.search(r"now (damaged|destroyed)", text) else "strike_site"
    if m.type == "military_casualties":
        return "strike_troops"
    if m.type == "recruitment":
        return "unrest" if "uprising" in text else "propaganda"
    if m.type in ("other", "weather"):
        return next((k for k, rx in ABOUT if re.search(rx, m.label.lower())), "other")
    return m.type


def _score(m) -> float:
    text = f"{m.label} {m.description}".lower()
    lost = m.casualties or {}
    if m.type == "political":
        return 98 if "capitulat" in text or "war is over" in text else 78 if "declare" in text and "war" in text or "entered the war" in text \
            else 58 if re.search("mobili[sz]", m.label.lower()) else 0
    if m.type in WEAPONS | {"sabotage"} and any(x in text for x in NOTHING):
        return 0
    if CHILDREN.search(text) and m.type == "other":
        return 0
    kind = _kind(m)
    if m.type == "weather" and kind != "storm" or m.type == "battle":
        return 0   # ordinary weather and fighting
    return (BASE.get(kind, 0) + 30 * (min(m.significance, 0.8) - 0.5) + min(30.0, 10 * math.log10(1 + lost.get("civilian", 0)))
            + min(12.0, 4 * math.log10(1 + sum(v for k, v in lost.items() if k != "civilian"))) + (12 if "now destroyed" in text else 0))


def _event(step: int, name: str, typ: str, lat: float, lon: float, title: str, text: str, score: float, **kw) -> dict:
    """An event without a marker of its own."""
    return {"id": f"p{step}-{name}", "marker": None, "type": typ, "kind": typ, "faction": None, "lat": lat, "lon": lon, "title": title, "text": text,
            "casualties": {}, "score": score, **kw}


def _speeches(state: WorldState, step: int, orders: dict, recent: list[list[dict]], capital, big: bool) -> list[dict]:
    """A leader speaks about every second turn, in the turns between propaganda is seen at work; on days with big events both. The sides take turns."""
    out: list[dict] = []
    for kind in ("statement", "propaganda"):
        before = {x["type"] for r in recent[-1:] for x in r if not x.get("marker")}
        if out and not big or kind in before and not big:
            continue
        said = []
        for f, od in orders.items():
            fac = state.factions.get(f)
            told = [i for i in od.get("information") or [] if i.get("to") == "ALL"]
            if kind == "propaganda":
                told.sort(key=lambda i: i.get("true", True))   # lies first
            text = next((i["text"] for i in told), None) or (kind == "statement" and next((i["text"] for i in od.get("public_statements") or []), None))
            at = capital(f)
            if fac and fac.kind == "state" and text and at and not any(x["faction"] == f for x in out):
                said.append((sum(1 for r in recent for x in r if x["type"] == kind and x["faction"] == f), f, text, at))
        if said:
            _, f, text, at = min(said, key=lambda x: (x[0], x[1]))
            out.append(_event(step, kind, kind, *at, f"{kind.capitalize()} of {state.factions[f].name}", text, 88 if big and kind == "statement" else 58, faction=f))
    return out


def _aftermath(step: int, outcomes: list[dict], recent: list[list[dict]]) -> list[dict]:
    """People who die in areas that were flooded or contaminated earlier; the same area is shown again only after some turns."""
    out = []
    for i, o in enumerate(outcomes):
        if o.get("type") != "disaster" or o.get("result") != "ongoing" or o.get("kind") not in AGAIN or not o.get("pos"):
            continue
        civil = int((o.get("losses") or {}).get("civilian", 0))
        men = sum(int(r.get("lost") or 0) for r in o.get("toll") or [] if r.get("what") == "men")
        n, (lat, lon) = civil + men, o["pos"]
        if n < 2 or any(haversine_km(lat, lon, x["lat"], x["lon"]) < 15 for r in recent[-(2 if n >= 50 else 5):] for x in r if x["type"] not in ("statement", "propaganda")):
            continue
        word = {"nuclear": "the fallout", "radiation": "radiation", "flood": "the flood", "fire": "the fire", "poisoning": "poisoned water"}.get(o["kind"], "the epidemic")
        out.append(_event(step, f"after{i}", "aftermath", lat, lon, f"Victims of {word} near {o.get('place', '')}", o["text"], 50 + min(25.0, 8 * math.log10(1 + n)),
                          kind=AGAIN[o["kind"]], casualties={k: v for k, v in (("civilian", civil), ("soldiers", men)) if v}))
    return out


def choose(state: WorldState, step: int, art: dict, limit: int, recent: list[list[dict]], capital: Callable[[str], tuple[float, float] | None]) -> list[dict]:
    """The events of this step worth a picture, the most important first. art: artifacts of the step (orders, outcomes).
    recent: pictures of the steps before, the latest last."""
    last_kinds = {x.get("kind") or x["type"] for x in recent[-1]} if recent else set()
    pool = [{"id": f"p{step}-{m.id}", "marker": m.id, "type": m.type, "kind": _kind(m), "faction": m.faction, "lat": m.position.lat, "lon": m.position.lon,
             "title": m.label, "text": m.description, "casualties": dict(m.casualties or {}), "score": s}
            for m in state.markers.values() if m.step == step and (s := _score(m)) > 0]
    out = _speeches(state, step, art.get("orders") or {}, recent, capital, any(x["score"] >= 95 for x in pool))
    pool += _aftermath(step, art.get("outcomes") or [], recent)

    def value(x: dict) -> float:   # the more of a kind, the less each of them is worth
        return x["score"] - (12 if x["kind"] == "refugees" else 4) * sum(o["kind"] == x["kind"] for o in out) - (4 if x["kind"] in last_kinds else 0)
    while pool and len(out) < limit + 2:
        best = max(pool, key=value)
        if value(best) < WORTH:
            break
        pool.remove(best)
        if any(o["type"] not in ("statement", "propaganda") and haversine_km(o["lat"], o["lon"], best["lat"], best["lon"]) < 15 for o in out):
            continue   # the same incident told by another marker
        out.append({**best, "score": round(value(best), 1)})
    return sorted(out, key=lambda x: -x["score"])[:limit]


# ------------------------------------------------------------------ 2. what they show

# what must be seen, so that a viewer understands the event without reading; of several variants one is drawn by lot
SHOW: dict[str, str | tuple[str, ...]] = {
    "nuclear_strike": "a huge mushroom cloud towering over the horizon, a town flattened and burning below it, collapsed houses, burnt trees, falling ash; survivors with bandaged heads and arms staggering towards the viewer, one screaming, one holding another up",
    "biological_attack": "medics in white protective suits and gas masks running with stretchers, people collapsed on the ground or coughing and gasping for air, a field hospital, warning tape, panic in the faces",
    "contamination_radiation": "a nuclear power plant with its reactor hall torn open, broken walls, smoke and fire over the ruin, a cracked cooling tower; workers in protective suits and gas masks shouting and waving people away, evacuees with bandages",
    "contamination": ("a blown-up waterworks building at a reservoir with foul green water and dead fish, people with empty canisters shouting and pleading, medics tending to the poisoned lying on blankets",
                      "a desperate crowd with buckets fighting for clean water at a tanker truck, soldiers holding them back, a weeping woman kneeling beside a sick man, a ruined water tower behind"),
    "flood": ("roaring brown water rushing between half-sunken houses, only roofs and treetops above it, people on the roofs waving and screaming for help, a rescue boat pulling someone out, floating debris and cars",
              "a broken dam or river bank with a wall of brown water bursting through, a house torn away by the current, soaked people clinging to trees and to each other, rescuers throwing ropes and shouting"),
    "epidemic": ("an overcrowded emergency ward in a school or tent, rows of beds with pale, sweating, feverish patients on drips, exhausted nurses in masks, a relative crying with their head in their hands",
                 "a long desperate queue of sick people in front of a barricaded hospital, a man carrying his unconscious wife in his arms and shouting for help, nurses in masks overwhelmed at the door",
                 "a village street with bodies covered by blankets beside a well, masked helpers carrying a stretcher, a feverish man leaning on a wall, mourners holding each other and crying"),
    "civilian_casualties": ("a street of bombed, half-collapsed apartment buildings with smoke and dust, rescuers digging in the rubble with bare hands, wounded people with bandaged heads and arms, a man carrying an injured woman, others crying and embracing",
                            "the smoking crater in front of a torn-open house with its rooms laid bare, a bandaged man on his knees screaming to the sky, paramedics lifting a wounded woman onto a stretcher, burning cars",
                            "a crowded basement shelter or hospital corridor after an air raid, wounded people with bandaged heads, arms and legs along the walls, a doctor shouting orders, a woman clutching the hand of a man on a stretcher"),
    "strike_troops": ("a military camp in a wood just hit from the air: burning trucks and armoured vehicles, black smoke, soldiers with bandaged heads and arms dragging a comrade away on a stretcher, one shouting for a medic",
                      "a shelled column on a muddy road: wrecked and burning vehicles, a crater, dazed soldiers with bandages helping each other out of a ditch, an officer shouting and pointing at the sky",
                      "a field dressing station minutes after a strike: medics bandaging soldiers on the ground beside smoking wrecks, one soldier crying over a covered stretcher, exhausted faces"),
    "strike_site": ("a military base or industrial plant at the moment of the impact: a fireball rising over collapsing halls, flying debris, workers and guards running away with terrified faces",
                    "the ruin of a big hall or depot after a strike, its roof fallen in, twisted steel and fires, firefighters with hoses, a bandaged worker staring at it in despair",
                    "a destroyed air base, silo or bridge seen from close by, broken concrete, a deep smoking crater, soldiers searching the rubble and calling for help"),
    "destroyed_target": ("a building torn open by an explosion, its front collapsed into the street, smoke and dust, rescuers pulling a person with bandages out of the rubble, a woman crying in front of it",
                         "burnt-out depots and vehicles in a wasteland of rubble, a soot-covered guard with a bandaged arm sitting on the ground, others trying to put out the last fires"),
    "unrest": ("an angry crowd storming a grain depot, people shouting with raised fists and tearing sacks from each other, soldiers with shields pushing them back, overturned cars, smoke",
               "a violent night riot on a square with burning barricades, masked men throwing stones, a bandaged demonstrator being dragged away by friends, police charging",
               "furious workers blocking a factory gate, one speaking from a barrel with a raised fist, women shouting at armed guards, tense faces close together"),
    "desertion": "exhausted soldiers throwing away rifles and helmets in the mud and walking off, an officer shouting at them with a drawn pistol, one deserter with a bandaged head crying, abandoned trucks",
    "propaganda": ("a loudspeaker van on the square of a ruined town, a crowd listening with frightened and angry faces, an agitator on the roof shouting and gesturing, leaflets falling from the sky",
                   "a family in a dark cellar bent over a glowing old radio, the mother covering her mouth in shock, an old man clenching his fist, candlelight on tense faces",
                   "a huge screen over a bombed street with the furious face of a speaker on it, people below staring up, some cheering with raised arms, others turning away in tears",
                   "young volunteers pushing leaflets into the hands of hungry people in a bread queue, two men quarrelling over them, a soldier watching with suspicion"),
    "procession": "a long procession of mourning people with candles through ruined streets, bandaged men on crutches among them, women in black crying and holding each other",
    "storm": "a violent storm over a town, lightning striking a power line in a shower of sparks, roofs flying off, people running for shelter with their arms over their heads",
    "blight": "a farmer on their knees in a dead, blackened grain field, crushing the rotten ears in their hands in despair, a hungry family behind, dark clouds",
    "contamination_after": ("a crowded hospital ward for radiation victims, pale patients with bandaged heads and arms on drips, a nurse in protective clothing holding a dying man's hand, a weeping wife behind a glass wall",
                            "an abandoned town near a ruined nuclear plant, men in protective suits and gas masks carrying a stretcher with a covered body out of a house, an old woman refusing to leave and crying"),
    "flood_after": ("a flooded village street with mud up to the windows, rescuers in waders carrying a covered body on a stretcher, a family crying on the stairs of their ruined house",
                    "survivors wading through brown water among collapsed houses and floating furniture, a man calling a name in despair, a rescue boat with bandaged people"),
    "sabotage": "the moment after an explosion at night: twisted metal, burning trucks or a blown-up installation, soldiers running and shouting with flashlights, a wounded guard with a bandaged head being helped away, sparks and smoke",
    "fire": "a building or factory engulfed in high flames, its walls and roof collapsing, firefighters straining with hoses, workers with bandages and sooty faces shouting and pointing",
    "explosion": "a shattered building and a smoking crater, twisted beams, people with bandages stumbling out of the dust, rescuers calling for help",
    "accident": "the wreck at the centre, broken and smoking, rescuers pulling out a survivor, injured people with bandages sitting on the ground, frightened faces",
    "refugees": "an endless column of exhausted people on a road with carts and bundles, bandaged wounded among them, a burning town behind, fear and tears in the faces",
    "political_end": "a long line of defeated soldiers standing in torn uniforms with bandaged heads and arms, throwing their rifles onto a big pile among ruined buildings, their officer in front with a bowed head and tears on his face, victors watching",
    "political": "a crowded square with a furious or cheering crowd, raised fists, soldiers marching off, relatives embracing them and crying",
    "statement": ("furious: leaning over the lectern and shouting, one fist raised high above the head, veins on the forehead, microphones, aides flinching behind",
                  "grief: eyes full of tears, voice breaking, one hand pressed to the heart, standing in front of a bombed building with rescuers behind, a single microphone",
                  "proud defiance: standing on a balcony or a truck above a crowd with raised arms, chin up, wind in the coat, both arms spread wide, the crowd cheering",
                  "a grim warning: extreme close-up of the face lit from one side, narrowed eyes, clenched teeth, a pointing finger straight at the viewer, dark room",
                  "despair and exhaustion: at a radio microphone in a dim bunker at night, tie or scarf loosened, one hand on the forehead, the other open and pleading, maps and lamps behind",
                  "visiting the wounded: bending over a bandaged soldier in a hospital bed and holding his hand, turning to the cameras with a shaken, angry face and a sweeping gesture"),
}
LEADERS = {   # invented persons who look the same in every picture
    "DNU-PRES": "a woman of about 55 with short silver-grey hair, a narrow face and dark eyebrows, in a dark green wool coat with a plain scarf",
    "EDR-DIR": "a gaunt man of about 65 with a shaved head, deep wrinkles and a grey moustache, in a long black overcoat over a grey roll-neck sweater",
}
SOMEONE = ("a man of about 50 with dark curly hair and round glasses, in a worn black suit", "a woman of about 45 with long red hair tied back, in a grey jacket",
           "a heavy man of about 60 with a white beard, in a brown leather coat", "a tall woman of about 60 with black hair in a bun, in a dark blue uniform-like coat")
STYLE = ("Dramatic award-winning war press photograph, strong emotions, expressive faces and gestures, dynamic composition, smoke and dust in the air, "
         "contrasting cinematic light, 35 mm lens, realistic, adults only. Injuries only as clean bandages, no blood, no gore, no text, no flags.")
STYLE_SPEECH = ("Dramatic award-winning press portrait, powerful emotion, expressive face and gesture, dynamic composition, contrasting cinematic light, "
                "35 mm lens, realistic, contemporary clothes. No text, no flags, no emblems.")


def _what(x: dict, nth: int = 0) -> str:
    """nth: how many pictures of this kind the turn already has."""
    t, text = x["kind"], f"{x['title']} {x['text']}".lower()
    if t == "contamination" and any(w in text for w in ("radioactive", "radiation", "fallout")):
        t = "contamination_radiation"
    if t == "political" and ("capitulat" in text or "war is over" in text):
        t = "political_end"
    show = SHOW.get(t, "")
    return show if isinstance(show, str) else show[(zlib.crc32(x["id"].split("-")[0].encode()) + nth) % len(show)]


def looks_of(state: WorldState, f: str) -> str:
    e = next((e for e in state.entities.values() if e.kind == "person" and e.faction == f and e.significant and e.activity != "destroyed"), None)
    if e is None:
        return "an exhausted government spokesman of about 40 in a crumpled suit"
    return LEADERS.get(e.id) or SOMEONE[zlib.crc32(e.id.encode()) % len(SOMEONE)]


def describe(cfg: dict, state: WorldState, chosen: list[dict], weather: dict, log=None) -> None:
    """Adds scene (for the image model) and caption (for the reader) to each event; removes those that no picture can show."""
    seen: dict[str, int] = {}
    for x in chosen:
        x["show"] = _what(x, seen.get(x["kind"], 0))
        seen[x["kind"]] = seen.get(x["kind"], 0) + 1
    parts = [chosen[i:i + PER_CALL] for i in range(0, len(chosen), PER_CALL)]
    lock = threading.Lock()

    def safe_log(r) -> None:
        with lock:
            log(r)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda p: _describe(cfg, state, p, weather, log and safe_log), parts))
    chosen[:] = [x for x in chosen if x.get("scene")]


PER_CALL = 4    # events in one question; a long list makes a small model careless
SURE = 70       # so important events always get a picture


def _describe(cfg: dict, state: WorldState, chosen: list[dict], weather: dict, log) -> None:
    rows = []
    for i, x in enumerate(chosen, 1):
        cas = ", ".join(f"{v} {k}" for k, v in x["casualties"].items() if v)
        rows.append(f"{i}. {x['title']}. {x['text']}" + (f" Casualties: {cas}." if cas else "")
                    + (f"\n   THE LEADER: {looks_of(state, x['faction'])}" if x["type"] == "statement" else "")
                    + f"\n   MUST SHOW: {x['show'] or 'what the event itself says; people in the middle of it with strong emotions'}")
    ids = [str(i) for i in range(1, len(chosen) + 1)]
    schema = {"type": "object", "additionalProperties": False, "required": ["pictures"], "properties": {"pictures": {
        "type": "array", "minItems": len(ids), "maxItems": len(ids), "items": {
            "type": "object", "additionalProperties": False, "required": ["event", "drawable", "scene", "caption"],
            "properties": {"event": {"type": "string", "enum": ids}, "drawable": {"type": "boolean"}, "scene": {"type": "string"}, "caption": {"type": "string"}}}}}}

    def check(d: dict) -> list[str]:
        got = {p["event"] for p in d["pictures"] if len(p["scene"].split()) >= 20 or not p["drawable"]}
        return [f"event {i}: no scene of 45 to 80 words" for i in ids if i not in got]

    user = (f"DATE: {state.date}. SEASON: {weather.get('season', '')}. WEATHER: {weather.get('type', '')}.\nEVENTS:\n" + "\n".join(rows)
            + "\n\nTASK: write one picture for every event.")
    r = call_json(cfg, "god.illustrator", [P.FICTION, P.ILLUSTRATOR], user, schema, validate=check, log=log, max_tokens=2500)
    got = {p["event"]: p for p in (r.data or {}).get("pictures", [])} if r.ok else {}
    for i, x in zip(ids, chosen):
        p = got.get(i)
        if p and not p["drawable"] and x["score"] < SURE and x["type"] != "statement":
            continue
        good = p and len(p["scene"].split()) >= 20
        x["scene"] = p["scene"].strip()[:900] if good else x["show"] and (f"{looks_of(state, x['faction'])}. " if x["type"] == "statement" else "") + x["show"]
        if x["type"] == "statement" and good:   # the same look in every picture, also when the scene has forgotten it
            x["scene"] = f"{looks_of(state, x['faction'])}. {x['scene']}"
        x["caption"] = (p["caption"].strip() if p else "")[:140] or x["title"]


# ------------------------------------------------------------------ 3. drawing

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Painter:
    """The image program, running only while pictures are drawn."""

    def __init__(self, s: dict):
        path = {k: PROJECT_ROOT / str(s[k]) for k in FILES}
        self.s, self.port = s, _free_port()
        self.url = f"http://127.0.0.1:{self.port}/sdcpp/v1"
        self.p = subprocess.Popen(
            [str(path["program"]), "--diffusion-model", str(path["diffusion_model"]), "--vae", str(path["vae"]), "--llm", str(path["text_encoder"]),
             "--listen-ip", "127.0.0.1", "--listen-port", str(self.port), "--diffusion-fa"],
            cwd=path["program"].parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.job = gpu.end_with_us(self.p)

    def wait(self, timeout_s: float = 90) -> None:
        end = time.time() + timeout_s
        while time.time() < end:
            if self.p.poll() is not None:
                raise PictureError(f"the image program ended with code {self.p.returncode}")
            try:
                if httpx.get(self.url + "/capabilities", timeout=3).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise PictureError("the image program did not start in time")

    def draw(self, prompt: str, seed: int, timeout_s: float = 90) -> str:
        """JPEG as base64."""
        body = {"prompt": prompt, "width": self.s["width"], "height": self.s["height"], "seed": seed, "batch_count": 1, "embed_image_metadata": False,
                "sample_params": {"sample_steps": self.s["steps"], "guidance": {"txt_cfg": 1.0}}, "output_format": "jpeg", "output_compression": 88}
        res = httpx.post(self.url + "/img_gen", json=body, timeout=20)
        if res.status_code >= 400:
            raise PictureError(f"HTTP {res.status_code}: {res.text[:200]}")
        job, end = res.json()["id"], time.time() + timeout_s
        while time.time() < end:
            j = httpx.get(f"{self.url}/jobs/{job}", timeout=20).json()
            if j["status"] == "completed":
                data = j["result"]["images"][0]["b64_json"]
                if base64.b64decode(data[:8])[:2] != b"\xff\xd8":
                    raise PictureError("the answer is not a JPEG picture")
                return data
            if j["status"] in ("failed", "cancelled"):
                raise PictureError(f"drawing {j['status']}: {str(j.get('error'))[:200]}")
            time.sleep(0.1)
        raise PictureError("drawing took too long")

    def close(self) -> None:
        self.p.terminate()
        try:
            self.p.wait(15)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(15)
        if self.job:
            self.job.close()


def draw(cfg: dict, todo: list[dict], progress: Callable[[int, int], None] | None = None, stop: Callable[[], bool] | None = None) -> str:
    """Adds 'jpeg' to each event that could be drawn. Returns what went wrong, or an empty string. Never raises."""
    s, note = settings(cfg), ""
    if not todo:
        return ""
    if gone := missing(s):
        return "no pictures: missing " + ", ".join(gone)
    with gpu.pictures():
        unloaded: list[dict] = []
        painter = None
        try:
            free = gpu.free_mb()
            if free is None or free < s["need_mb"]:
                lmstudio_unload(cfg, unloaded)
                for _ in range(20):   # the memory is given back a moment later
                    free = gpu.free_mb()
                    if free is None or free >= s["need_mb"]:
                        break
                    time.sleep(0.5)
                else:
                    raise PictureError(f"only {free} MB of GPU memory is free, {s['need_mb']} MB are needed")
            painter = Painter(s)
            painter.wait()
            for i, x in enumerate(todo):
                if stop and stop():
                    break
                if progress:
                    progress(i + 1, len(todo))
                x["jpeg"] = painter.draw(f"{x['scene']} {STYLE_SPEECH if x['type'] == 'statement' else STYLE}", zlib.crc32(x["id"].encode()) % 2**31)
        except (PictureError, LLMError, httpx.HTTPError, OSError, KeyError, ValueError, IndexError) as e:
            note = f"no pictures: {type(e).__name__}: {e}"
        finally:
            if painter:
                painter.close()
            for x in unloaded:   # as it was before, also after a failure
                try:
                    lmstudio_load(x)
                except LLMError as e:
                    note = (note + "; " if note else "") + str(e)
    return note


FIELDS = ("id", "marker", "type", "kind", "faction", "lat", "lon", "title", "text", "caption", "scene")


def record(x: dict, blob: str) -> dict:
    return {**{k: x.get(k) for k in FIELDS}, "img": blob}
