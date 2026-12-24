"""HTTP API for the GUI (M1: world, campaigns, steps, state, map operations, undo/redo, trash)."""
from __future__ import annotations

import json
import random
from threading import RLock

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import FICTION_NOTICE, FRONTEND_DIST, WORLD_DIR
from ..core.ops import apply_ops
from ..core.schemas import MARKER_TTL, OpBatch
from ..core.world import LocationError, get_world
from ..scenario import build_initial_state, list_scenarios, load_yaml
from ..ai.config import has_secret, load_config, save_config, set_secret, validate_config
from ..ai import pictures
from ..ai.exam import GOOD_B, MIN_B, Exam
from ..ai.llm import test_provider
from ..briefing import default_briefing, generate_briefing
from ..engine.runner import STEP_SIZES, Runner
from ..storage.campaign import Campaign, CampaignError, DiscardRequired

app = FastAPI(title="WARSIM 2042", version="0.3.1")
_campaigns: dict[str, Campaign] = {}
_lock = RLock()
LAYERS = {"land", "lakes", "rivers", "urban"}


def campaign(name: str) -> Campaign:
    with _lock:
        if name not in _campaigns:
            try:
                _campaigns[name] = Campaign.open(name)
            except CampaignError as e:
                raise HTTPException(404, str(e))
        return _campaigns[name]


@app.exception_handler(CampaignError)
async def _campaign_error(_, exc: CampaignError):
    if isinstance(exc, DiscardRequired):
        return JSONResponse(status_code=409, content={"detail": str(exc), "later_steps": exc.later_steps,
                                                      "code": "discard_required"})
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# ---------------------------------------------------------------- static world

@app.get("/api/info")
def info():
    w = get_world()
    return {"fiction_notice": FICTION_NOTICE, "extent": w.extent, "h3_res": w.res, "cells": len(w.cells),
            "anchors": len(w.gazetteer), "marker_ttl": MARKER_TTL, "can_draw": not pictures.missing(pictures.settings(load_config())),
            "attribution": "Natural Earth; GeoNames (geonames.org, CC BY 4.0); NOAA ETOPO1"}


@app.get("/api/world")
def world_base():
    p = WORLD_DIR / "world.json"
    return Response(p.read_bytes(), media_type="application/json")


@app.get("/api/gazetteer")
def gazetteer():
    return Response((WORLD_DIR / "gazetteer.json").read_bytes(), media_type="application/json")


@app.get("/api/layers/{name}")
def layer(name: str):
    if name not in LAYERS:
        raise HTTPException(404, "unknown layer")
    return Response((WORLD_DIR / "layers" / f"{name}.geojson").read_bytes(), media_type="application/geo+json")


class ResolveReq(BaseModel):
    spec: dict


@app.post("/api/resolve")
def resolve(req: ResolveReq):
    w = get_world()
    try:
        lat, lon = w.resolve(req.spec)
    except LocationError as e:
        raise HTTPException(400, str(e))
    return {"lat": lat, "lon": lon, "cell": w.cell_of(lat, lon), "describe": w.describe(lat, lon)}


@app.get("/api/describe")
def describe(lat: float, lon: float):
    w = get_world()
    c = w.cell_of(lat, lon)
    return {"describe": w.describe(lat, lon), "cell": c, "terrain": w.base_terrain(c),
            "elev_m": w.elev[w.index[c]] if c in w.index else None}


# ---------------------------------------------------------------- campaigns

@app.get("/api/scenarios")
def scenarios():
    return list_scenarios()


START_MAP = "start_total_war.yaml"


class NewCampaign(BaseModel):
    name: str
    catastrophe: str = "catastrophe_F.yaml"
    seed: int | None = Field(default=None, ge=0, lt=2**31)   # the same number deploys the units the same way; none = by chance


@app.get("/api/campaigns")
def campaigns():
    return Campaign.list()


@app.post("/api/campaigns")
def create_campaign(req: NewCampaign):
    try:
        cat, start = load_yaml(req.catastrophe), load_yaml(START_MAP)
    except FileNotFoundError as e:
        raise HTTPException(404, f"scenario not found: {e}")
    seed = random.randrange(2**31) if req.seed is None else req.seed
    state = build_initial_state(get_world(), start, cat, seed)
    c = Campaign.create(req.name, state, {"catastrophe": cat, "start_map": start["id"], "start_seed": seed,
                                          "start_map_name": start["name"],
                                          "off_map_regions": start.get("off_map_regions", [])})
    with c.lock, c.tx():
        c.put_artifacts(0, {"briefing": default_briefing(get_world(), state, cat, start)}, author="scenario")
    with _lock:
        _campaigns[req.name] = c
    return {"name": req.name, "steps": c.steps()}


@app.get("/api/campaigns/{name}")
def campaign_info(name: str):
    c = campaign(name)
    with c.lock:
        return {"name": name, "meta": c.meta(), "steps": c.steps(), "trash": c.trash_info(),
                "run": runner(name).snapshot()}


@app.get("/api/campaigns/{name}/steps/{step}/state")
def step_state(name: str, step: int):
    c = campaign(name)
    with c.lock:
        return c.state(step).model_dump(mode="json")


@app.get("/api/campaigns/{name}/tracks")
def campaign_tracks(name: str):
    c = campaign(name)
    with c.lock:
        return c.tracks()


@app.get("/api/campaigns/{name}/steps/{step}/edits")
def step_edits(name: str, step: int):
    c = campaign(name)
    with c.lock:
        return c.edits(step)


@app.get("/api/campaigns/{name}/steps/{step}/artifacts")
def step_artifacts(name: str, step: int):
    c = campaign(name)
    with c.lock:
        return {**c.artifacts(step), "_meta": c.artifact_meta(step)}


@app.get("/api/campaigns/{name}/pictures")
def all_pictures(name: str):
    c = campaign(name)
    with c.lock:
        return c.pictures()


@app.get("/api/campaigns/{name}/pictures/{blob}")
def picture(name: str, blob: str):
    c = campaign(name)
    with c.lock:
        data = c.picture(blob)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.post("/api/campaigns/{name}/steps/{step}/pictures")
def make_pictures(name: str, step: int):
    """Draw (again) the pictures of one step that already exists."""
    c = campaign(name)
    with c.lock:
        if not 1 <= step <= c.last_step():
            raise HTTPException(404, "step not found")
    if _exam.state.get("running"):
        raise HTTPException(409, "a model test is running; wait for its end")
    r = runner(name)
    try:
        r.start_pictures([step])
    except (RuntimeError, ValueError) as e:
        raise HTTPException(409 if isinstance(e, RuntimeError) else 400, str(e))
    return r.snapshot()


def _not_running(name: str) -> None:
    if runner(name).status.running:
        raise HTTPException(409, "a run is in progress; stop it before editing")


@app.post("/api/campaigns/{name}/steps/{step}/ops")
def step_ops(name: str, step: int, batch: OpBatch):
    _not_running(name)
    c = campaign(name)
    with c.lock:
        st = c.state(step)
        res = apply_ops(st, batch.ops, get_world(), strict=batch.author != "user")
        if not res.ok:
            return JSONResponse(status_code=422, content={"ok": False, "errors": res.errors, "warnings": res.warnings})
        ops_json = [json.loads(o.model_dump_json()) for o in batch.ops]
        edit_id = c.record_edit(step, res.state, ops_json, batch.author, batch.note, batch.confirm_discard)
        return {"ok": True, "edit_id": edit_id, "warnings": res.warnings, "steps": c.steps(), "trash": c.trash_info()}


class Confirm(BaseModel):
    confirm_discard: bool = False


@app.post("/api/campaigns/{name}/steps/{step}/undo")
def undo(name: str, step: int, req: Confirm):
    _not_running(name)
    c = campaign(name)
    with c.lock:
        return {"ok": c.undo(step, req.confirm_discard), "steps": c.steps()}


@app.post("/api/campaigns/{name}/steps/{step}/redo")
def redo(name: str, step: int, req: Confirm):
    _not_running(name)
    c = campaign(name)
    with c.lock:
        return {"ok": c.redo(step, req.confirm_discard), "steps": c.steps()}


@app.post("/api/campaigns/{name}/steps/{step}/truncate")
def truncate(name: str, step: int, req: Confirm):
    """Discard every step after this one (to regenerate the future from here)."""
    _not_running(name)
    c = campaign(name)
    with c.lock:
        later = c.later_steps(step)
        if later and not req.confirm_discard:
            raise DiscardRequired(later)
        c.truncate_after(step)
        return {"discarded": later, "steps": c.steps(), "trash": c.trash_info()}


class ArtifactEdit(BaseModel):
    data: object
    confirm_discard: bool = False
    note: str = ""


@app.put("/api/campaigns/{name}/steps/{step}/artifacts/{kind}")
def edit_artifact(name: str, step: int, kind: str, req: ArtifactEdit):
    """Edit a text or the orders of a past step (design 3.2); the future after it is discarded."""
    _not_running(name)
    if kind == "orders":
        _check_orders(req.data)
    c = campaign(name)
    with c.lock:
        data = req.data
        if kind == "orders":   # mark only the sides whose orders really changed
            old = c.artifacts(step).get("orders") or {}
            data = {f: {**od, "edited": bool(od.get("edited")) or _strip(od) != _strip(old.get(f, {}))} for f, od in data.items()}
        eid = c.edit_artifact(step, kind, data, req.confirm_discard, req.note)
        return {"ok": True, "edit_id": eid, "steps": c.steps(), "trash": c.trash_info()}


def _strip(od: dict) -> dict:
    return {k: v for k, v in od.items() if k not in ("edited", "author")}


ORDER_TYPES = ("hold", "defend", "move", "attack", "strike", "resupply", "fetch_supply", "supply", "load", "recon", "patrol", "sabotage", "hide",
               "recruit", "send_team", "rebase")


def _check_orders(data) -> None:
    if not isinstance(data, dict):
        raise HTTPException(400, "orders must be an object: faction -> {orders: [...]}")
    for f, od in data.items():
        if not isinstance(od, dict) or not isinstance(od.get("orders"), list):
            raise HTTPException(400, f"{f}: missing orders list")
        for o in od["orders"]:
            if not isinstance(o, dict) or not o.get("recipients") or o.get("type") not in ORDER_TYPES:
                raise HTTPException(400, f"{f}: each order needs recipients and a type ({', '.join(ORDER_TYPES)})")
            if o.get("target"):
                try:
                    get_world().resolve(o["target"])
                except (LocationError, KeyError, TypeError, ValueError) as e:
                    raise HTTPException(400, f"{f} {o.get('id', '')}: bad target: {e}")


class BriefingReq(BaseModel):
    confirm_discard: bool = False


@app.post("/api/campaigns/{name}/briefing/generate")
def briefing_generate(name: str, req: BriefingReq):
    """Rewrite the briefing with the Briefer agent (role god.briefer). Agents read the briefing, so a change
    with later steps discards them (confirmation needed)."""
    _not_running(name)
    c = campaign(name)
    with c.lock:
        later = c.later_steps(0)
        if later and not req.confirm_discard:
            raise DiscardRequired(later)
        meta = c.meta()
        base = c.artifacts(0).get("briefing") or default_briefing(
            get_world(), c.state(0), meta.get("catastrophe") or {}, {"name": meta.get("start_map_name", "")})
    cfg = load_config()
    data, err = generate_briefing(cfg, base, log=lambda r: _log_call(c, 0, r))
    if not data:
        raise HTTPException(502, f"Briefer agent failed: {err}")
    with c.lock:
        c.edit_artifact(0, "briefing", data, req.confirm_discard, "briefing by the Briefer agent", author="ai")
        return {"briefing": data, "steps": c.steps(), "trash": c.trash_info()}


def _log_call(c: Campaign, step: int, r) -> None:
    with c.lock:
        c.add_call(step, r.log_record())


class RerunReq(BaseModel):
    confirm_discard: bool = False
    use_ai: bool = False
    reroll: bool = False


@app.post("/api/campaigns/{name}/steps/{step}/rerun")
def rerun(name: str, step: int, req: RerunReq):
    """Generate this step again from the previous one; edited (locked) orders of this step are kept."""
    _not_running(name)
    if step < 1:
        raise HTTPException(400, "step 0 is the starting situation")
    c = campaign(name)
    with c.lock:
        info = next((s for s in c.steps() if s["step_no"] == step), None)
        if not info:
            raise HTTPException(404, "step not found")
        later = c.later_steps(step - 1)
        if later > 1 and not req.confirm_discard:
            raise DiscardRequired(later - 1)
        meta = c.artifact_meta(step)
        fixed = None
        if meta.get("orders", {}).get("locked"):
            fixed = {f: od for f, od in c.artifacts(step)["orders"].items() if od.get("edited")} or None
        c.truncate_after(step - 1)
    size = next((k for k, v in STEP_SIZES.items() if abs(v - info["days"]) < 1e-6), "1d")
    r = runner(name)
    r.start(STEP_SIZES[size], size, [], req.reroll, req.use_ai, fixed_orders=fixed)
    return r.snapshot()


@app.post("/api/campaigns/{name}/trash/restore")
def restore(name: str):
    _not_running(name)
    c = campaign(name)
    with c.lock:
        n = c.restore_trash()
        return {"restored": n, "steps": c.steps(), "trash": c.trash_info()}


# ---------------------------------------------------------------- runs (design 3.3)

_runners: dict[str, Runner] = {}


def runner(name: str) -> Runner:
    with _lock:
        if name not in _runners:
            _runners[name] = Runner(campaign(name))
        return _runners[name]


class RunReq(BaseModel):
    advance_days: float | None = 1   # None: run until the user stops it
    step_size: str = "1d"
    pause_on: list[str] = ["key_moment"]
    reroll: bool = False
    use_ai: bool = False


@app.post("/api/campaigns/{name}/run")
def run_start(name: str, req: RunReq):
    r = runner(name)
    try:
        r.start(req.advance_days, req.step_size, req.pause_on, req.reroll, req.use_ai)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(409 if isinstance(e, RuntimeError) else 400, str(e))
    return r.snapshot()


@app.get("/api/campaigns/{name}/run")
def run_status(name: str):
    return runner(name).snapshot()


@app.post("/api/campaigns/{name}/run/stop")
def run_stop(name: str):
    r = runner(name)
    r.stop()
    return r.snapshot()

# ---------------------------------------------------------------- AI settings and call log (design 5, 6.8)

@app.get("/api/ai/config")
def ai_config():
    cfg = load_config()
    pics = pictures.settings(cfg)
    return {"config": cfg, "has_key": {n: has_secret(n, p) for n, p in cfg["providers"].items()},
            "pictures": {**pics, "missing": pictures.missing(pics)}}


class AIConfigReq(BaseModel):
    config: dict


@app.put("/api/ai/config")
def ai_config_save(req: AIConfigReq):
    try:
        save_config(req.config)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return ai_config()


class SecretReq(BaseModel):
    provider: str
    key: str | None = None


@app.post("/api/ai/secret")
def ai_secret(req: SecretReq):
    cfg = load_config()
    if req.provider not in cfg["providers"]:
        raise HTTPException(404, "unknown provider")
    set_secret(req.provider, req.key)
    return {"ok": True}


class TestReq(BaseModel):
    provider: str
    config: dict | None = None   # settings as shown in the form, not saved yet


def _test_config(req: TestReq) -> dict:
    cfg = req.config or load_config()
    try:
        validate_config(cfg)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if req.provider not in cfg["providers"]:
        raise HTTPException(404, "unknown provider")
    return cfg


@app.post("/api/ai/test")
def ai_test(req: TestReq):
    return test_provider(_test_config(req), req.provider)


_exam = Exam()


@app.get("/api/ai/exam")
def ai_exam_status():
    return {**_exam.state, "min_b": MIN_B, "good_b": GOOD_B}


@app.post("/api/ai/exam")
def ai_exam_start(req: TestReq):
    cfg = _test_config(req)
    if cfg["providers"][req.provider]["type"] != "openai_compatible":
        raise HTTPException(400, "the exam is for local models; it would only cost money with Claude")
    if any(r.snapshot()["running"] for r in list(_runners.values())):
        raise HTTPException(409, "a simulation is running; stop it first, both would share the model")
    if not _exam.start(cfg, req.provider):
        raise HTTPException(409, "an exam is already running")
    return ai_exam_status()


@app.post("/api/ai/exam/stop")
def ai_exam_stop():
    _exam.stop()
    return ai_exam_status()


@app.get("/api/campaigns/{name}/steps/{step}/calls")
def step_calls(name: str, step: int):
    c = campaign(name)
    with c.lock:
        return c.calls(step)


@app.get("/api/campaigns/{name}/calls")
def calls_history(name: str, step: int | None = None, role: str | None = None, ok: bool | None = None,
                  limit: int = 500, offset: int = 0):
    c = campaign(name)
    with c.lock:
        return c.calls_all(step, role, ok, limit, offset)


@app.get("/api/campaigns/{name}/calls/{call_id}")
def call_detail(name: str, call_id: int):
    c = campaign(name)
    with c.lock:
        return c.call_detail(call_id)


# ---------------------------------------------------------------- frontend (built)

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = (FRONTEND_DIST / path).resolve()
        if path and f.is_file() and FRONTEND_DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(FRONTEND_DIST / "index.html")
