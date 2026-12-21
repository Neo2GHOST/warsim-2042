"""HTTP API for the GUI (M1: world, campaigns, steps, state, map operations, undo/redo, trash)."""
from __future__ import annotations

import json
from threading import Lock

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import FICTION_NOTICE, FRONTEND_DIST, WORLD_DIR
from ..core.ops import apply_ops
from ..core.schemas import MARKER_TTL, OpBatch
from ..core.world import LocationError, get_world
from ..scenario import build_initial_state, list_scenarios, load_yaml
from ..storage.campaign import Campaign, CampaignError, DiscardRequired

app = FastAPI(title="WARSIM 2042", version="0.1.0")
_campaigns: dict[str, Campaign] = {}
_lock = Lock()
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
    return {"name": name, "meta": c.meta(), "steps": c.steps(), "trash": c.trash_info()}


@app.get("/api/campaigns/{name}/steps/{step}/state")
def step_state(name: str, step: int):
    c = campaign(name)
    return c.state(step).model_dump(mode="json")


@app.get("/api/campaigns/{name}/steps/{step}/edits")
def step_edits(name: str, step: int):
    return campaign(name).edits(step)


@app.post("/api/campaigns/{name}/steps/{step}/ops")
def step_ops(name: str, step: int, batch: OpBatch):
    c = campaign(name)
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
    c = campaign(name)
    return {"ok": c.undo(step, req.confirm_discard), "steps": c.steps()}


@app.post("/api/campaigns/{name}/steps/{step}/redo")
def redo(name: str, step: int, req: Confirm):
    c = campaign(name)
    return {"ok": c.redo(step, req.confirm_discard), "steps": c.steps()}


@app.post("/api/campaigns/{name}/trash/restore")
def restore(name: str):
    c = campaign(name)
    n = c.restore_trash()
    return {"restored": n, "steps": c.steps(), "trash": c.trash_info()}


# ---------------------------------------------------------------- frontend (built)

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = (FRONTEND_DIST / path).resolve()
        if path and f.is_file() and FRONTEND_DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(FRONTEND_DIST / "index.html")
