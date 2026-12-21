"""Background run of several steps (design 3.3: Advance by / Step size / Pause on / Budget)."""
from __future__ import annotations

import threading
import time
import traceback
from dataclasses import asdict, dataclass, field

from ..core.world import get_world
from ..storage.campaign import Campaign
from .step import run_step

STEP_SIZES = {"6h": 0.25, "12h": 0.5, "1d": 1, "2d": 2, "3d": 3, "7d": 7}
PAUSE_CHOICES = {"key_moment", "big_battle", "objective_lost", "warning"}


@dataclass
class RunStatus:
    running: bool = False
    phase: str = ""
    done_steps: int = 0
    total_steps: int = 0
    last_step: int | None = None
    message: str = ""
    stop_reason: str = ""
    error: str = ""
    started: float = 0.0
    log: list[str] = field(default_factory=list)


class Runner:
    def __init__(self, campaign: Campaign):
        self.c = campaign
        self.status = RunStatus()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def snapshot(self) -> dict:
        d = asdict(self.status)
        d["log"] = d["log"][-30:]
        return d

    def start(self, advance_days: float, step_size: str, pause_on: list[str], reroll: bool = False) -> None:
        if self.status.running:
            raise RuntimeError("a run is already in progress")
        days = STEP_SIZES.get(step_size)
        if days is None:
            raise ValueError(f"step size must be one of {list(STEP_SIZES)}")
        if advance_days <= 0 or advance_days > 3650:
            raise ValueError("advance_days must be between 0 and 3650")
        n = max(1, round(advance_days / days))
        self._stop.clear()
        self.status = RunStatus(running=True, total_steps=n, started=time.time(), phase="starting")
        self._thread = threading.Thread(target=self._run, args=(n, days, set(pause_on) & PAUSE_CHOICES, reroll), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, n: int, days: float, pause_on: set[str], reroll: bool) -> None:
        s = self.status
        try:
            world = get_world()
            scenario_id = (self.c.meta().get("catastrophe") or {}).get("id", "F")
            for i in range(n):
                if self._stop.is_set():
                    s.stop_reason = "stopped by user"
                    break
                with self.c.lock:
                    last = self.c.last_step()
                    state = self.c.state(last)
                    seed = self.c.step_seed(last + 1, reroll)
                s.phase = f"step {last + 1}: orders, movement, combat"
                res = run_step(world, state, last + 1, days, seed, scenario_id)
                with self.c.lock:
                    n_new = self.c.append_step(res.state, state.date, days, seed, res.artifacts)
                s.done_steps = i + 1
                s.last_step = n_new
                s.log.append(f"step {n_new} {res.state.date}: {len(res.artifacts['outcomes'])} outcomes, "
                             f"{len(res.key_moments)} key moments, {len(res.warnings)} warnings")
                reason = self._pause_reason(res, pause_on)
                if reason:
                    s.stop_reason = reason
                    break
            else:
                s.stop_reason = "finished"
        except Exception as ex:  # noqa: BLE001 - report every failure to the GUI
            s.error = f"{type(ex).__name__}: {ex}"
            s.log.append(traceback.format_exc(limit=4))
            s.stop_reason = "error"
        finally:
            s.running = False
            s.phase = ""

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
