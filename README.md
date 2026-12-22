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
M3: AI agents. Each side has a Leader (strategy, statements, notebook) and a Staff (one order per unit)
on a local OpenAI-compatible server (Strata); the God roles are an Adjudicator per active sector (Claude,
bounded by the dice) and a Chronicler. Providers, role routing and budget are set in the GUI (⚙ AI) or in
`config/ai.yaml`; every call is logged (tab "agents"). Any agent that fails falls back to the rules.

Claude needs credentials on the machine that runs the server: `ant auth login` (Anthropic CLI, browser
sign-in to the Claude Console) or the environment variable `ANTHROPIC_API_KEY`; restart the server
afterwards. A key for a local server can be set in ⚙ AI; it is stored in `config/secrets.local.yaml`
(not in git).

M4: fog of war. Code computes observations (sensor ranges by unit type, terrain, weather, activity, size,
long-range reports, combat contact, delivery to headquarters) into each side's knowledge: contacts with
an estimated position, uncertainty, strength estimate, confidence that decays, and occasional false
contacts. Orders target contacts, so attacks and strikes can hit empty ground. Agents receive only their
side's knowledge and an intelligence report (IntelOfficer agent). The GUI shows the world as seen by a
side or a significant unit (contacts, uncertainty circles, grey hexes out of sight), an overlay of a
side's beliefs over the truth, a synchronized split view and an intel tab. All agent roles currently run
on the local model (`config/ai.yaml`).

M5: editing the past. Any step's chronicle, outcome texts, faction orders, intelligence reports and faction
notebooks can be edited in the GUI; edits are logged (undo/redo) and marked ✎, and the steps generated from
the old text are discarded (restorable once). Edited orders are kept when the step is re-run (⟳ Re-run step),
the other sides are generated again (rules or AI). Edited chronicles, reports and notebooks feed the agents
of the next step. The Prompts button shows every agent call with the full prompt and answer.

M6–M7: every campaign starts with a briefing (the world in 2042, a card per side, why war now), composed
from the scenario and rewritable by the Briefer agent or by hand; the faction agents read it. 🎥 Present
switches to a presentation mode for screen recording with OBS (full map, large date, caption of the key
moment or chronicle, legend, playback controls; Esc leaves it); the game itself does not record. Three
catastrophe scenarios: F "The Cascade", A "The Grey Decade" (pandemic: illness and outbreaks) and
B "The Year Without Summer" (volcanic winter: cold summers, frost, crop failures), chosen when a campaign
is created.

M8: AI decides everything, code sets the limits. The Run dialog uses AI agents by default. New agents: the world
(`world.events`; code draws the subject and area, the agent invents the event and picks a bounded effect), the
states outside the war (`faction.minor`; three act per day-long step: trade, aid, diplomacy, sanctions, espionage)
and a God who decides every battle (`god.judge`; the engine supplies odds and dice, limits losses and retreat, and
overrules a victory with less than 8 % chance). States exchange messages that they read next turn. Every unit only
gets orders it can carry out: code computes distances, contacts in range and march targets and puts them into the
JSON schema. If one agent fails the rules replace it; if the model server is not reachable the run stops with a
message instead of silently playing by the rules.

All roles use Gemma 4 26B (`google/gemma-4-26b-a4b-qat`) in LM Studio at `http://localhost:1235/v1`. Start the
LM Studio server; the game loads the model itself with a 40 960-token context (about 18 GB of GPU memory) and leaves
it loaded after the run. A model should have at least 14B parameters,
ideally more than 25B; **Can it play?** in ⚙ AI tries a model on every task of the game and evaluates it.

`tools/ai_step_smoke.py` plays AI steps from the command line (`--steps 7 --ai-steps 2`; `--rules-orders` takes the
orders from the rules). `tools/bench_roles.py` runs the same exam with a detailed print.

A short intro opens at every start until you tick "don't show at start" (Skip or Esc closes it, **?** opens it again). It uses the sample `Campaign 6`, 102 steps
(June 2042 to July 2043) played by Gemma 4 26B, shipped in `samples/` and unpacked into `campaigns/` when the server starts and no campaign of that
name exists. `python tools/export_sample.py "Campaign 6"` packs a campaign again, including all prompts and answers.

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
