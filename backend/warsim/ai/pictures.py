"""Pictures of the most important events of a turn, drawn by a small local image model (stable-diffusion.cpp).

1. `choose` takes the events worth a picture (no ordinary movement and fighting),
2. `describe` lets the language model write one scene for each of them,
3. `draw` unloads the language model, starts the image program, draws, ends it and loads the language model again.
Nothing here may stop the game: a turn without pictures is a complete turn."""
from __future__ import annotations

import base64
import math
import socket
import subprocess
import time
import zlib
from collections.abc import Callable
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
    "max_per_step": 5,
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

BASE = {"nuclear_strike": 100, "biological_attack": 92, "contamination": 70, "flood": 66, "epidemic": 64, "civilian_casualties": 50,
        "sabotage": 48, "fire": 44, "accident": 44, "refugees": 34, "explosion": 32, "missile_strike": 32, "air_sortie": 30,
        "destroyed_target": 28, "drone_activity": 24}
WEAPONS = {"missile_strike", "air_sortie", "drone_activity", "artillery_fire"}
WORTH = 50


def _score(m) -> float:
    text = f"{m.label} {m.description}".lower()
    civil = (m.casualties or {}).get("civilian", 0)
    if m.type == "political":
        return 98 if "capitulat" in text or "war is over" in text else 78 if "declare" in text and "war" in text or "entered the war" in text else 0
    if any(x in text for x in ("without effect", "failed", "no target was there", "was stopped", "shot down")):
        return 0
    if m.type in WEAPONS and not civil and "now destroyed" not in text:
        return 0   # ordinary fighting
    return BASE.get(m.type, 0) + 40 * (m.significance - 0.5) + min(30.0, 10 * math.log10(1 + civil)) + (20 if m.type in WEAPONS and "now destroyed" in text else 0)


def choose(state: WorldState, step: int, orders: dict, limit: int, recent: list[list[dict]], capital: Callable[[str], tuple[float, float] | None]) -> list[dict]:
    """The events of this step worth a picture, the most important first. recent: pictures of the steps before, the latest last."""
    last_types = {x["type"] for x in recent[-1]} if recent else set()
    pool = [(s, m) for m in state.markers.values() if m.step == step and (s := _score(m)) > 0]
    out: list[dict] = []
    big = any(s >= 95 for s, _ in pool)

    speeches = [x for r in recent for x in r if x["type"] == "statement"]
    if not any(x["type"] == "statement" for r in (recent[-1:] if big else recent[-2:]) for x in r):
        said = []
        for f, od in orders.items():
            fac = state.factions.get(f)
            text = next((i["text"] for i in od.get("information") or [] if i.get("to") == "ALL"), None) \
                or next((i["text"] for i in od.get("public_statements") or []), None)
            at = capital(f)
            if fac and fac.kind == "state" and text and at:
                said.append((sum(1 for x in speeches if x["faction"] == f), f, text, at))
        if said:   # the sides take turns
            _, f, text, at = min(said, key=lambda x: (x[0], x[1]))
            out.append({"id": f"p{step}-statement", "marker": None, "type": "statement", "faction": f, "lat": at[0], "lon": at[1],
                        "title": f"Statement of {state.factions[f].name}", "text": text, "casualties": {}, "score": 88 if big else 58})
    while pool and len(out) < limit + 1:
        def value(x):
            s, m = x
            return s - 12 * sum(o["type"] == m.type for o in out) - (12 if m.type in last_types else 0)
        best = max(pool, key=value)
        if value(best) < WORTH:
            break
        pool.remove(best)
        m = best[1]
        if any(o["marker"] and haversine_km(o["lat"], o["lon"], m.position.lat, m.position.lon) < 15 for o in out):
            continue   # the same incident told by another marker
        out.append({"id": f"p{step}-{m.id}", "marker": m.id, "type": m.type, "faction": m.faction, "lat": m.position.lat, "lon": m.position.lon,
                    "title": m.label, "text": m.description, "casualties": dict(m.casualties or {}), "score": round(value(best), 1)})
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


def _what(x: dict) -> str:
    t, text = x["type"], f"{x['title']} {x['text']}".lower()
    if t == "contamination" and any(w in text for w in ("radioactive", "radiation", "fallout")):
        t = "contamination_radiation"
    if t == "political" and ("capitulat" in text or "war is over" in text):
        t = "political_end"
    show = SHOW.get(t) or SHOW["civilian_casualties"]
    return show if isinstance(show, str) else show[zlib.crc32(x["id"].encode()) % len(show)]


def looks_of(state: WorldState, f: str) -> str:
    e = next((e for e in state.entities.values() if e.kind == "person" and e.faction == f and e.significant and e.activity != "destroyed"), None)
    if e is None:
        return "an exhausted government spokesman of about 40 in a crumpled suit"
    return LEADERS.get(e.id) or SOMEONE[zlib.crc32(e.id.encode()) % len(SOMEONE)]


def describe(cfg: dict, state: WorldState, chosen: list[dict], weather: dict, log=None) -> None:
    """Adds scene (for the image model) and caption (for the reader) to each event."""
    if not chosen:
        return
    rows = []
    for i, x in enumerate(chosen, 1):
        cas = ", ".join(f"{v} {k}" for k, v in x["casualties"].items() if v)
        rows.append(f"{i}. {x['title']}. {x['text']}" + (f" Casualties: {cas}." if cas else "")
                    + (f"\n   THE LEADER: {looks_of(state, x['faction'])}" if x["type"] == "statement" else "") + f"\n   MUST SHOW: {_what(x)}")
    ids = [str(i) for i in range(1, len(chosen) + 1)]
    schema = {"type": "object", "additionalProperties": False, "required": ["pictures"], "properties": {"pictures": {
        "type": "array", "minItems": len(ids), "maxItems": len(ids), "items": {
            "type": "object", "additionalProperties": False, "required": ["event", "scene", "caption"],
            "properties": {"event": {"type": "string", "enum": ids}, "scene": {"type": "string"}, "caption": {"type": "string"}}}}}}

    def check(d: dict) -> list[str]:
        got = {p["event"] for p in d["pictures"] if len(p["scene"].split()) >= 20}
        return [f"event {i}: no scene of 45 to 80 words" for i in ids if i not in got]

    user = (f"DATE: {state.date}. SEASON: {weather.get('season', '')}. WEATHER: {weather.get('type', '')}.\nEVENTS:\n" + "\n".join(rows)
            + "\n\nTASK: write one picture for every event.")
    r = call_json(cfg, "god.illustrator", [P.FICTION, P.ILLUSTRATOR], user, schema, validate=check, log=log, max_tokens=2500)
    got = {p["event"]: p for p in (r.data or {}).get("pictures", [])} if r.ok else {}
    for i, x in zip(ids, chosen):
        p = got.get(i)
        x["scene"] = p["scene"].strip()[:900] if p else (f"{looks_of(state, x['faction'])}. " if x["type"] == "statement" else "") + _what(x)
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


FIELDS = ("id", "marker", "type", "faction", "lat", "lon", "title", "text", "caption", "scene")


def record(x: dict, blob: str) -> dict:
    return {**{k: x.get(k) for k in FIELDS}, "img": blob}
