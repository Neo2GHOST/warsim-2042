"""Background run of several steps (design 3.3: Advance by / Step size / Pause on / Budget)."""
from __future__ import annotations

import itertools
import threading
import time
import traceback
from dataclasses import asdict, dataclass, field

from ..ai import pictures
from ..core.world import LocationError, get_world
from ..storage.campaign import Campaign
from ..final_report import war_over, write
from .step import run_step

STEP_SIZES = {"6h": 0.25, "12h": 0.5, "1d": 1, "2d": 2, "3d": 3, "7d": 7}
PAUSE_CHOICES = {"key_moment", "big_battle", "objective_lost", "warning"}

# share of an AI step that is done when a phase starts (measured with a local model: orders take most of the time)
PHASE_AT = {"P1": 0.0, "P3 God decides": 0.60, "P3 God adjudicator": 0.67, "P7": 0.85, "P8": 0.88, "pictures": 0.92, "final report": 0.2}


@dataclass
class RunStatus:
    running: bool = False
    phase: str = ""
    done_steps: int = 0
    total_steps: int = 0         # 0: unlimited, until the user stops the run
    last_step: int | None = None
    message: str = ""
    stop_reason: str = ""
    error: str = ""
    started: float = 0.0
    step_progress: float = 0.0   # 0-1 inside the current step
    progress: float = 0.0        # 0-1 of the whole run
    eta_s: float | None = None   # estimated seconds left
    stopping: bool = False
    use_ai: bool = False
    cost_usd: float = 0.0
    picture_note: str = ""       # why the last pictures are missing
    only_pictures: bool = False  # not a run: pictures for steps that already exist
    log: list[str] = field(default_factory=list)


class Runner:
    def __init__(self, campaign: Campaign):
        self.c = campaign
        self.status = RunStatus()
        self._stop = threading.Event()
        self._t0 = 0.0   # when the first step began (without connecting to the models)
        self._thread: threading.Thread | None = None

    def snapshot(self) -> dict:
        d = asdict(self.status)
        d["log"] = d["log"][-30:]
        d["stopping"] = self.status.running and self._stop.is_set()
        # after a stop request only the current step is finished
        total = d["done_steps"] + 1 if d["stopping"] else d["total_steps"]
        done = d["done_steps"] + (d["step_progress"] if self.status.running else 0.0)
        d["progress"] = round(min(1.0, done / total), 4) if total else 0.0
        if self.status.running and not d["total_steps"]:   # unlimited run: progress of the current step
            d["progress"] = round(d["step_progress"], 4)
            total = done if not d["stopping"] else total
        if self.status.running and self._t0 and done >= 0.3:
            d["eta_s"] = round((time.time() - self._t0) / done * (total - done), 1) if total > done else None
        return d

    def start(self, advance_days: float | None, step_size: str, pause_on: list[str], reroll: bool = False, use_ai: bool = False,
              fixed_orders: dict | None = None) -> None:
        """advance_days None: run until stop(). fixed_orders: orders edited by the user for the first step of this run (re-run of an edited step)."""
        if self.status.running:
            raise RuntimeError("a run is already in progress")
        days = STEP_SIZES.get(step_size)
        if days is None:
            raise ValueError(f"step size must be one of {list(STEP_SIZES)}")
        if advance_days is not None and not 0 < advance_days <= 3650:
            raise ValueError("advance_days must be between 0 and 3650")
        n = max(1, round(advance_days / days)) if advance_days is not None else None
        self._stop.clear()
        self._t0 = 0.0
        self.status = RunStatus(running=True, total_steps=n or 0, started=time.time(), phase="starting")
        self.status.use_ai = use_ai
        self._thread = threading.Thread(target=self._run, args=(n, days, set(pause_on) & PAUSE_CHOICES, reroll, use_ai, fixed_orders), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, n: int | None, days: float, pause_on: set[str], reroll: bool, use_ai: bool, fixed_orders: dict | None = None) -> None:
        s = self.status
        try:
            world = get_world()
            meta = self.c.meta()
            scenario_id = (meta.get("catastrophe") or {}).get("id", "F")
            cfg = None
            if use_ai:
                from ..ai.agents import ROLES
                from ..ai.config import load_config
                from ..ai.llm import check_providers
                cfg = load_config()
                s.phase = "connecting to the AI models"
                problems = check_providers(cfg, ROLES)
                if problems:   # do not silently play a whole run by the rules
                    s.error = "AI models are not available: " + "; ".join(problems) + \
                              ". Start the server or change the routing in AI settings, or run without AI agents."
                    s.stop_reason = "error"
                    return
            budget = (cfg or {}).get("budget", {})
            self._t0 = time.time()
            painting = self._pictures_mode(cfg) if use_ai else "off"
            made: list[int] = []
            for i in itertools.count():
                with self.c.lock:
                    last = self.c.last_step()
                    state = self.c.state(last)
                    seed = self.c.step_seed(last + 1, reroll)
                    prev = self.c.artifacts(last).get("chronicle", "") if last > 0 else ""
                    ended = war_over(self.c.artifacts(last)) if last > 0 else []
                # the final report of a war belongs to the run that ended it, also after a stop request
                if self._stop.is_set() and not (ended and i):
                    s.stop_reason = "stopped by user"
                    break
                step_no = last + 1
                if n is not None and i >= n and not ended:
                    s.stop_reason = "finished"
                    break
                if ended and s.total_steps:
                    s.total_steps = i + 1
                s.phase = f"step {step_no}: orders, movement, combat"
                agents = None
                if use_ai:
                    from ..ai.agents import AIAgents

                    first_calls = 2 * sum(f.playable for f in state.factions.values()) + 4   # sides, world, 3 minor states

                    def log(r, step_no=step_no, first_calls=first_calls):
                        if s.step_progress < PHASE_AT["P3 God decides"]:
                            s.step_progress = min(PHASE_AT["P3 God decides"] - 0.01, s.step_progress + PHASE_AT["P3 God decides"] / first_calls)
                        with self.c.lock:
                            self.c.add_call(step_no, r.log_record())
                        s.log.append(f"  {r.role} {r.provider}:{r.model} {'ok' if r.ok else 'FAILED'} "
                                     f"{r.latency_s}s ${r.cost_usd:.3f}" + ("" if r.ok else f" ({r.error[:120]})"))

                    def phase(p, step_no=step_no):
                        s.phase = f"step {step_no}: {p}"
                        s.step_progress = max([s.step_progress] + [v for k, v in PHASE_AT.items() if p.startswith(k)])
                    with self.c.lock:
                        briefing = self.c.artifacts(0).get("briefing")
                    agents = AIAgents(cfg, meta, log, phase, briefing=briefing)
                if ended:   # a side has capitulated: one more turn tells the story of the war, then the game stops
                    s.phase = f"step {step_no}: final report of the war"
                    try:
                        end, art = write(world, self.c, last, agents)
                    except Exception as ex:  # noqa: BLE001 - the war must not stay without its report
                        s.log.append(traceback.format_exc(limit=4))
                        end, art = write(world, self.c, last, None)
                        art["warnings"].append(f"the final report was written by the rules: {type(ex).__name__}: {ex}")
                    if agents is not None:
                        s.cost_usd = round(s.cost_usd + agents.cost, 4)
                        art["agents"] = {"cost_usd": round(agents.cost, 4), "authors": agents.authors, "notes": agents.notes}
                    with self.c.lock:
                        s.last_step = self.c.append_step(end, state.date, 0, seed, art)
                    s.step_progress = 0.0
                    s.done_steps = i + 1
                    s.log.append(f"step {s.last_step}: final report of the war ({art['final_report']['author']})")
                    s.stop_reason = "stopped, the war is over"
                    break
                res = run_step(world, state, step_no, days, seed, scenario_id, agents=agents, prev_chronicle=prev,
                               fixed_orders=fixed_orders if i == 0 else None)
                if agents is not None:
                    s.cost_usd = round(s.cost_usd + agents.cost, 4)
                    res.artifacts["agents"] = {"cost_usd": round(agents.cost, 4), "authors": agents.authors, "notes": agents.notes}
                pics = self._plan(cfg, step_no, res.state, res.artifacts, log) if painting == "step" else []
                self._draw(cfg, step_no, pics)   # the step is shown together with its pictures
                with self.c.lock:
                    n_new = self.c.append_step(res.state, state.date, days, seed, res.artifacts)
                    with self.c.tx():
                        self.c.add_pictures(n_new, pics)
                made.append(n_new)
                s.step_progress = 0.0
                s.done_steps = i + 1
                s.last_step = n_new
                s.log.append(f"step {n_new} {res.state.date}: {len(res.artifacts['outcomes'])} outcomes, "
                             f"{len(res.key_moments)} key moments, {len(res.warnings)} warnings")
                del s.log[:-300]   # an unlimited run can go on for days
                reason = "" if war_over(res.artifacts) else self._pause_reason(res, pause_on)   # the final report comes first
                if agents is not None:
                    if agents.cost > budget.get("max_usd_per_step", 1e9):
                        reason = f"budget: step cost ${agents.cost:.2f} exceeds the per-step limit"
                    elif s.cost_usd > budget.get("max_usd_per_run", 1e9):
                        reason = f"budget: run cost ${s.cost_usd:.2f} exceeds the per-run limit"
                if reason:
                    s.stop_reason = reason
                    break
            if painting == "run" and made:
                self._paint_steps(cfg, made)
        except Exception as ex:  # noqa: BLE001 - report every failure to the GUI
            s.error = f"{type(ex).__name__}: {ex}"
            s.log.append(traceback.format_exc(limit=4))
            s.stop_reason = "error"
        finally:
            s.running = False
            s.phase = ""

    # ------------------------------------------------ pictures of events (warsim.ai.pictures)
    def _pictures_mode(self, cfg: dict) -> str:
        conf = pictures.settings(cfg)
        if conf["mode"] in ("step", "run") and (gone := pictures.missing(conf)):
            self.status.log.append("no pictures of events: the image generator is not installed (missing " + ", ".join(gone) + ")")
            return "off"
        return conf["mode"]

    def _plan(self, cfg: dict, step_no: int, state, art: dict, log, planned: dict[int, list[dict]] | None = None) -> list[dict]:
        """Chooses the events of a step and has their scenes written. planned: steps whose pictures are not drawn yet. Never raises."""
        try:
            with self.c.lock:
                recent = [(planned or {}).get(n) or self.c.artifacts(n).get("pictures") or [] for n in range(max(1, step_no - 6), step_no)]
            world = get_world()

            def capital(f: str):
                try:
                    p = world.place(state.factions[f].capital)
                    return p["lat"], p["lon"]
                except (KeyError, TypeError, AttributeError, LocationError):   # a group without a capital
                    return None
            self.status.phase = f"step {step_no}: pictures, choosing the events"
            self.status.step_progress = max(self.status.step_progress, PHASE_AT["pictures"])
            chosen = pictures.choose(state, step_no, art.get("orders") or {}, pictures.settings(cfg)["max_per_step"], recent, capital)
            weather = art.get("weather")
            pictures.describe(cfg, state, chosen, weather if isinstance(weather, dict) else {}, log)
            return chosen
        except Exception:  # noqa: BLE001 - a turn without pictures is still a turn
            self.status.log.append("no pictures: " + traceback.format_exc(limit=3))
            return []

    def _draw(self, cfg: dict, step_no: int | None, todo: list[dict]) -> None:
        def progress(i: int, n: int) -> None:
            self.status.phase = (f"step {step_no}: " if step_no else "") + f"drawing picture {i} of {n}"
            low = PHASE_AT["pictures"] if step_no else 0.0
            self.status.step_progress = low + (0.99 - low) * i / (n + 1)
        if not todo:
            return
        self.status.phase = (f"step {step_no}: " if step_no else "") + "changing to the image model"
        try:
            note = pictures.draw(cfg, todo, progress, None if step_no else self._stop.is_set)
        except Exception as ex:  # noqa: BLE001
            note = f"no pictures: {type(ex).__name__}: {ex}"
        done = sum("jpeg" in x for x in todo)
        self.status.log.append(f"{done} of {len(todo)} pictures drawn" + (f" ({note})" if note else ""))
        self.status.picture_note = note

    def _paint_steps(self, cfg: dict, steps: list[int]) -> None:
        """Pictures for finished steps: all scenes first, then the models change only once."""
        plans: dict[int, list[dict]] = {}
        for n in steps:
            if self._stop.is_set() and len(steps) > 1 and plans:
                break

            def log(r, n=n):
                with self.c.lock:
                    self.c.add_call(n, r.log_record())
            with self.c.lock:
                state, art = self.c.state(n), self.c.artifacts(n)
            plans[n] = self._plan(cfg, n, state, art, log, plans)
        self._stop.clear()   # a stop ended the run; from here it ends the drawing
        self._draw(cfg, None, [x for p in plans.values() for x in p])
        with self.c.lock, self.c.tx():
            for n, p in plans.items():
                self.c.add_pictures(n, p)   # without a new picture the old ones stay

    def start_pictures(self, steps: list[int]) -> None:
        """Pictures for steps that already exist, on the user's request."""
        if self.status.running:
            raise RuntimeError("a run is already in progress")
        from ..ai.config import load_config
        cfg = load_config()
        if gone := pictures.missing(pictures.settings(cfg)):
            raise ValueError("the image generator is not installed (missing " + ", ".join(gone) + ")")
        self._stop.clear()
        self._t0 = 0.0
        with self.c.lock:
            self.status = RunStatus(running=True, started=time.time(), phase="pictures", last_step=self.c.last_step(), use_ai=True, only_pictures=True)

        def work() -> None:
            s = self.status
            try:
                self._paint_steps(cfg, steps)
                s.stop_reason = "pictures finished"
            except Exception as ex:  # noqa: BLE001
                s.error = f"{type(ex).__name__}: {ex}"
                s.log.append(traceback.format_exc(limit=4))
                s.stop_reason = "error"
            finally:
                s.running = False
                s.phase = ""
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    @staticmethod
    def _pause_reason(res, pause_on: set[str]) -> str:
        if "key_moment" in pause_on and res.key_moments:
            return "key moment: " + res.key_moments[0]
        if "big_battle" in pause_on:
            for o in res.artifacts["outcomes"]:
                if o["type"] == "battle" and sum(o["losses"].values()) >= 500:
                    return "big battle: " + o["text"]
        if "objective_lost" in pause_on and any("passed from" in k for k in res.key_moments):
            return "objective changed hands"
        if "warning" in pause_on and res.warnings:
            return "warning: " + res.warnings[0]
        return ""
