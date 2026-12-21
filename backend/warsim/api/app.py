"""HTTP API for the GUI (M1: world, campaigns, steps, state, map operations, undo/redo, trash)."""
from __future__ import annotations

import json
from threading import RLock

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import FICTION_NOTICE, FRONTEND_DIST, WORLD_DIR
from ..core.ops import apply_ops
from ..core.schemas import MARKER_TTL, OpBatch
from ..core.world import LocationError, get_world
from ..scenario import build_initial_state, list_scenarios, load_yaml
from ..engine.runner import Runner
from ..storage.campaign import Campaign, CampaignError, DiscardRequired

app = FastAPI(title="WARSIM 2042", version="0.1.0")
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
            "anchors": len(w.gazetteer), "marker_ttl": MARKER_TTL,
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


class NewCampaign(BaseModel):
    name: str
    catastrophe: str = "catastrophe_F.yaml"
    start_map: str = "start_dnieper_line.yaml"


@app.get("/api/campaigns")
def campaigns():
    return Campaign.list()


@app.post("/api/campaigns")
def create_campaign(req: NewCampaign):
    try:
        cat, start = load_yaml(req.catastrophe), load_yaml(req.start_map)
    except FileNotFoundError as e:
        raise HTTPException(404, f"scenario not found: {e}")
    state = build_initial_state(get_world(), start, cat)
    c = Campaign.create(req.name, state, {"catastrophe": cat, "start_map": start["id"],
                                          "start_map_name": start["name"],
                                          "off_map_regions": start.get("off_map_regions", [])})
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


@app.get("/api/campaigns/{name}/steps/{step}/edits")
def step_edits(name: str, step: int):
    c = campaign(name)
    with c.lock:
        return c.edits(step)


@app.get("/api/campaigns/{name}/steps/{step}/artifacts")
def step_artifacts(name: str, step: int):
    c = campaign(name)
    with c.lock:
        return c.artifacts(step)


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
    advance_days: float = 1
    step_size: str = "1d"
    pause_on: list[str] = ["key_moment"]
    reroll: bool = False


@app.post("/api/campaigns/{name}/run")
def run_start(name: str, req: RunReq):
    r = runner(name)
    try:
        r.start(req.advance_days, req.step_size, req.pause_on, req.reroll)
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

# ---------------------------------------------------------------- frontend (built)

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = (FRONTEND_DIST / path).resolve()
        if path and f.is_file() and FRONTEND_DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(FRONTEND_DIST / "index.html")
