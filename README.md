# WARSIM 2042

An AI-generated fictional wargame: AI agents run the factions, a group of "God" agents decides what
really happened, and a large vector map shows it all. Design: [DESIGN.md](DESIGN.md).

> All states, leaders, armed forces and events are invented; only the geography is real.

## Status

M0–M2 done: world base (hex grid, terrain, gazetteer), data model, map operations with validation,
campaign storage (one timeline, undo/redo, discarded-future trash), start map "Dnieper Line" with
scenario F, the GUI with map, layers, inspector and God-mode editor, and the step loop with
rule-based stand-ins for all agents (orders, A* movement, combat, artillery, random events, weather,
chronicle), the Run dialog (advance by / step size / pause on), playback and "regenerate from here".
The AI agents (M3) come next.

## Setup (Windows, PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e "backend[dev]"
.\.venv\Scripts\python.exe tools\build_world.py --fetch
cd frontend; npm install; npx vite build; cd ..
.\.venv\Scripts\warsim.exe serve --open
```

The GUI runs at http://127.0.0.1:8765/. For frontend development run `npx vite` in `frontend/`
(port 5173, proxies `/api` to 8765).

Tests: `cd backend; ..\.venv\Scripts\python.exe -m pytest -q`

## Layout

- `backend/warsim/core` schemas, world base and anchor resolution, map operations
- `backend/warsim/storage` campaign SQLite storage
- `backend/warsim/api` FastAPI app; `scenario.py` loads start maps
- `frontend/` React + MapLibre GUI
- `scenarios/` catastrophe and start-map YAML
- `tools/` `build_world.py` (geodata), `probe_llm.py` (local LLM check)
- `world/` generated geodata (not in git, see `world/PROVENANCE.md`)
- `campaigns/` saved campaigns (not in git)
