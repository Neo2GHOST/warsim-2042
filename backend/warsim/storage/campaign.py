"""Campaign storage (design 3): one linear timeline of steps in SQLite.

- blobs: content-addressed, zlib-compressed JSON (states, artifacts), shared between steps
- steps: step_no, dates, status, seed, current state hash
- edits: user/AI edit batches per step with before/after state hashes (undo/redo)
- trash: the last discarded future (one level), restorable until the next discard
"""
from __future__ import annotations

import base64
import hashlib
import json
import random
import re
import sqlite3
import threading
import time
import zlib
from contextlib import contextmanager
from pathlib import Path

from .. import CAMPAIGN_DIR
from ..core.schemas import WorldState
from ..core.world import haversine_km
from .flags import step_flags

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blobs (hash TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS steps (
  step_no INTEGER PRIMARY KEY, date_from TEXT NOT NULL, date_to TEXT NOT NULL, days REAL NOT NULL,
  status TEXT NOT NULL, seed INTEGER NOT NULL, state_hash TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS edits (
  id INTEGER PRIMARY KEY AUTOINCREMENT, step_no INTEGER NOT NULL, author TEXT NOT NULL, note TEXT,
  ops TEXT NOT NULL, before_hash TEXT NOT NULL, after_hash TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS artifacts (
  step_no INTEGER NOT NULL, phase TEXT NOT NULL, kind TEXT NOT NULL, blob TEXT NOT NULL,
  locked INTEGER NOT NULL DEFAULT 0, author TEXT NOT NULL, created REAL NOT NULL,
  PRIMARY KEY (step_no, phase, kind)
);
CREATE TABLE IF NOT EXISTS trash (step_no INTEGER PRIMARY KEY, row TEXT NOT NULL, discarded REAL NOT NULL);
CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, step_no INTEGER NOT NULL, role TEXT NOT NULL, provider TEXT NOT NULL,
  model TEXT, ok INTEGER NOT NULL, error TEXT, usage TEXT, cost_usd REAL, latency_s REAL, attempts INTEGER,
  blob TEXT NOT NULL, created REAL NOT NULL
);
"""

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$")


class CampaignError(RuntimeError):
    pass


class DiscardRequired(CampaignError):
    def __init__(self, later_steps: int):
        super().__init__(f"{later_steps} later step(s) would be discarded")
        self.later_steps = later_steps


def _base() -> Path:
    return CAMPAIGN_DIR


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_FLAGS: dict[tuple, list[dict]] = {}   # (outcomes, key moments, days) -> marks of the timeline


class Campaign:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()   # one connection shared by the API and the run thread
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._pos_cache: dict[str, dict] = {}   # state hash -> positions, for tracks()

    # ------------------------------------------------ creation
    @classmethod
    def create(cls, name: str, initial: WorldState, meta: dict, base_dir: Path | None = None) -> "Campaign":
        if not NAME_RE.match(name):
            raise CampaignError("campaign name: letters, digits, space, _ . - (max 64)")
        d = (base_dir or _base()) / name
        if (d / "campaign.db").exists():
            raise CampaignError(f"campaign {name!r} already exists")
        d.mkdir(parents=True, exist_ok=True)
        c = cls(d / "campaign.db")
        with c.tx():
            for k, v in {"seed": random.randrange(2**31), **meta, "name": name, "created": time.time()}.items():
                c.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (k, json.dumps(v)))
            h = c.put_blob(initial.model_dump(mode="json"))
            c.db.execute("INSERT INTO steps VALUES (0, ?, ?, 0, 'done', ?, ?, ?)",
                         (initial.date, initial.date, random.randrange(2**31), h, time.time()))
        return c

    @classmethod
    def open(cls, name: str, base_dir: Path | None = None) -> "Campaign":
        if not NAME_RE.match(name):
            raise CampaignError("bad campaign name")
        p = (base_dir or _base()) / name / "campaign.db"
        if not p.exists():
            raise CampaignError(f"campaign {name!r} not found")
        return cls(p)

    @staticmethod
    def list(base_dir: Path | None = None) -> list[str]:
        base_dir = base_dir or _base()
        if not base_dir.exists():
            return []
        return sorted(p.parent.name for p in base_dir.glob("*/campaign.db"))

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def tx(self):
        try:
            self.db.execute("BEGIN")
            yield
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    # ------------------------------------------------ blobs
    def put_blob(self, obj) -> str:
        data = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
        h = _hash(data)
        self.db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?)", (h, zlib.compress(data, 6)))
        return h

    def get_blob(self, h: str):
        r = self.db.execute("SELECT data FROM blobs WHERE hash = ?", (h,)).fetchone()
        if not r:
            raise CampaignError(f"missing blob {h}")
        return json.loads(zlib.decompress(r["data"]))

    # ------------------------------------------------ meta / steps
    def meta(self) -> dict:
        return {r["key"]: json.loads(r["value"]) for r in self.db.execute("SELECT key, value FROM meta")}

    def steps(self) -> list[dict]:
        rows = self.db.execute("SELECT step_no, date_from, date_to, days, status, seed, state_hash FROM steps ORDER BY step_no")
        out = []
        for r in rows:
            d = dict(r)
            d["edits"] = self.db.execute("SELECT COUNT(*) FROM edits WHERE step_no = ? AND undone = 0", (r["step_no"],)).fetchone()[0]
            km = self.db.execute("SELECT blob FROM artifacts WHERE step_no = ? AND phase = 'P8' AND kind = 'key_moments'",
                                 (r["step_no"],)).fetchone()
            d["key_moments"] = self.get_blob(km["blob"]) if km else []
            out_blob = self.db.execute("SELECT blob FROM artifacts WHERE step_no = ? AND kind = 'outcomes'", (r["step_no"],)).fetchone()
            key = (out_blob["blob"] if out_blob else "", km["blob"] if km else "", r["days"])
            if key not in _FLAGS:   # blobs never change, so neither do the marks
                _FLAGS[key] = step_flags(self.get_blob(key[0]) if out_blob else [], d["key_moments"], r["days"])
            d["flags"] = _FLAGS[key]
            d["final"] = self.db.execute("SELECT 1 FROM artifacts WHERE step_no = ? AND kind = 'final_report'", (r["step_no"],)).fetchone() is not None
            out.append(d)
        return out

    def step_seed(self, step_no: int, reroll: bool = False) -> int:
        """Deterministic dice per step (design 3.2): same seed when a step is regenerated unless rerolled."""
        if reroll:
            return random.randrange(2**31)
        base = self.meta().get("seed", 12345)
        return int(hashlib.sha256(f"{base}:{step_no}".encode()).hexdigest()[:8], 16)

    # ------------------------------------------------ artifacts (design 3.4)
    PHASE_OF = {"orders": "P1", "minor_states": "P1", "weather": "P2", "events": "P2", "dice": "P2", "outcomes": "P5", "ops": "P5", "tracks": "P5",
                "warnings": "P5", "chronicle": "P8", "key_moments": "P8", "public_news": "P8", "final_report": "P8", "agents": "P9", "pictures": "P9", "observations": "P6", "intel": "P7", "briefing": "P0"}

    def put_artifacts(self, step_no: int, artifacts: dict, author: str = "rules") -> None:
        for kind, data in artifacts.items():
            h = self.put_blob(data)
            self.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?, ?, ?, ?, 0, ?, ?)",
                            (step_no, self.PHASE_OF.get(kind, "P9"), kind, h, author, time.time()))

    EDITABLE = {"orders", "outcomes", "chronicle", "public_news", "key_moments", "intel", "briefing"}

    def edit_artifact(self, step_no: int, kind: str, data, confirm_discard: bool = False, note: str = "",
                      author: str = "user") -> int:
        """User edit of a step artifact (design 3.2): stored locked, logged in the edit history; the future after
        this step is discarded (it was generated from the old text)."""
        if kind not in self.EDITABLE:
            raise CampaignError(f"artifact {kind!r} cannot be edited")
        r = self.db.execute("SELECT state_hash FROM steps WHERE step_no = ?", (step_no,)).fetchone()
        if not r:
            raise CampaignError(f"step {step_no} not found")
        later = self.later_steps(step_no)
        if later and not confirm_discard:
            raise DiscardRequired(later)
        with self.tx():
            if later:
                self._discard_after(step_no)
            self.db.execute("DELETE FROM edits WHERE step_no = ? AND undone = 1", (step_no,))
            old = self.db.execute("SELECT blob FROM artifacts WHERE step_no = ? AND kind = ?", (step_no, kind)).fetchone()
            h = self.put_blob(data)
            self.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?, ?, ?, ?, 1, ?, ?)",
                            (step_no, self.PHASE_OF.get(kind, "P9"), kind, h, author, time.time()))
            cur = self.db.execute(
                "INSERT INTO edits (step_no, author, note, ops, before_hash, after_hash, undone, created) VALUES (?, 'user', ?, ?, ?, ?, 0, ?)",
                (step_no, note or f"edit {kind}", json.dumps([{"op": "edit_artifact", "kind": kind,
                                                              "before": old["blob"] if old else None, "after": h}]),
                 r["state_hash"], r["state_hash"], time.time()))
        return cur.lastrowid

    def add_pictures(self, step_no: int, items: list[dict]) -> list[dict]:
        """items: events with their JPEG (base64) from warsim.ai.pictures. The pictures become blobs, the step gets their list."""
        from ..ai.pictures import record
        out = [record(x, self.put_blob({"jpeg": x["jpeg"]})) for x in items if x.get("jpeg")]
        if out:
            self.put_artifacts(step_no, {"pictures": out}, author="ai")
        return out

    def pictures(self) -> list[dict]:
        """All pictures of the campaign, for the icons of earlier days."""
        rows = self.db.execute("SELECT step_no, blob FROM artifacts WHERE kind = 'pictures' ORDER BY step_no").fetchall()
        return [{"step": r["step_no"], **p} for r in rows for p in self.get_blob(r["blob"])]

    def picture(self, blob: str) -> bytes:
        d = self.get_blob(blob)
        if not isinstance(d, dict) or set(d) != {"jpeg"}:
            raise CampaignError("not a picture")
        return base64.b64decode(d["jpeg"])

    def artifact_meta(self, step_no: int) -> dict:
        rows = self.db.execute("SELECT kind, locked, author FROM artifacts WHERE step_no = ?", (step_no,)).fetchall()
        return {r["kind"]: {"locked": bool(r["locked"]), "author": r["author"]} for r in rows}

    def artifacts(self, step_no: int) -> dict:
        rows = self.db.execute("SELECT kind, blob, locked, author FROM artifacts WHERE step_no = ?", (step_no,)).fetchall()
        return {r["kind"]: self.get_blob(r["blob"]) for r in rows}

    # ------------------------------------------------ AI call log (design 6.8 Agents/Log)
    def add_call(self, step_no: int, rec: dict) -> int:
        """rec: LLMResult.log_record(); prompt and answer go to a blob."""
        h = self.put_blob({k: rec.get(k) for k in ("system", "prompt", "text", "data", "error", "stop_reason", "history")})
        cur = self.db.execute(
            "INSERT INTO llm_calls (step_no, role, provider, model, ok, error, usage, cost_usd, latency_s, attempts, blob, created)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (step_no, rec["role"], rec["provider"], rec.get("model"), int(rec["ok"]), rec.get("error", "")[:2000],
             json.dumps(rec.get("usage", {})), rec.get("cost_usd", 0.0), rec.get("latency_s", 0.0), rec.get("attempts", 1),
             h, time.time()))
        self.db.commit()
        return cur.lastrowid

    def calls(self, step_no: int) -> list[dict]:
        rows = self.db.execute("SELECT id, role, provider, model, ok, error, usage, cost_usd, latency_s, attempts FROM llm_calls"
                               " WHERE step_no = ? ORDER BY id", (step_no,))
        return [{**dict(r), "usage": json.loads(r["usage"] or "{}")} for r in rows]

    def calls_all(self, step: int | None = None, role: str | None = None, ok: bool | None = None,
                  limit: int = 500, offset: int = 0) -> dict:
        """History of AI calls across all steps, newest first, with optional filters."""
        where, args = [], []
        if step is not None:
            where.append("step_no = ?")
            args.append(step)
        if role:
            where.append("role LIKE ?")
            args.append(f"%{role}%")
        if ok is not None:
            where.append("ok = ?")
            args.append(int(ok))
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = self.db.execute(f"SELECT COUNT(*) FROM llm_calls{w}", args).fetchone()[0]
        rows = self.db.execute(
            f"SELECT id, step_no, role, provider, model, ok, error, usage, cost_usd, latency_s, attempts, created FROM llm_calls{w}"
            " ORDER BY id DESC LIMIT ? OFFSET ?", [*args, max(1, min(limit, 2000)), max(0, offset)])
        return {"total": total, "calls": [{**dict(r), "usage": json.loads(r["usage"] or "{}")} for r in rows]}

    def call_detail(self, call_id: int) -> dict:
        r = self.db.execute("SELECT * FROM llm_calls WHERE id = ?", (call_id,)).fetchone()
        if not r:
            raise CampaignError("call not found")
        return {**{k: r[k] for k in r.keys() if k != "blob"}, **self.get_blob(r["blob"])}

    def cost_total(self) -> float:
        return float(self.db.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls").fetchone()[0])

    def truncate_after(self, step_no: int) -> int:
        """Discard all steps after step_no into the trash (regenerate the future from here)."""
        later = self.later_steps(step_no)
        if later:
            with self.tx():
                self._discard_after(step_no)
        return later

    def last_step(self) -> int:
        return self.db.execute("SELECT MAX(step_no) FROM steps").fetchone()[0]

    def state(self, step_no: int) -> WorldState:
        r = self.db.execute("SELECT state_hash FROM steps WHERE step_no = ?", (step_no,)).fetchone()
        if not r:
            raise CampaignError(f"step {step_no} not found")
        return WorldState.model_validate(self.get_blob(r["state_hash"]))

    def raw_state(self, step_no: int) -> dict:
        """State as stored, without validation (fast, for statistics over many steps)."""
        r = self.db.execute("SELECT state_hash FROM steps WHERE step_no = ?", (step_no,)).fetchone()
        if not r:
            raise CampaignError(f"step {step_no} not found")
        return self.get_blob(r["state_hash"])

    def _positions(self, state_hash: str) -> dict:
        d = self._pos_cache.get(state_hash)
        if d is None:
            s = self.get_blob(state_hash)
            pt = lambda x: (x["position"]["lat"], x["position"]["lon"])   # noqa: E731
            d = {"units": {i: (pt(e), [tuple(p) for p in e.get("path") or []]) for i, e in s["entities"].items() if not e.get("off_map_region")},
                 "contacts": {f: {i: (pt(k), k.get("error_km", 0)) for i, k in kn.items()} for f, kn in (s.get("knowledge") or {}).items()}}
            self._pos_cache[state_hash] = d
        return d

    def tracks(self) -> dict:
        """The way every unit and every reported contact came, as one line [step, [[lat, lon], ...]] per step with movement.
        Contacts move only when the new report is further away than its own uncertainty."""
        units: dict[str, list] = {}
        contacts: dict[str, dict[str, list]] = {}
        prev = None
        used = set()
        for r in self.db.execute("SELECT step_no, state_hash FROM steps ORDER BY step_no").fetchall():
            n, cur = r["step_no"], self._positions(r["state_hash"])
            used.add(r["state_hash"])
            if prev is None:
                prev = cur
                last = {f: {i: k[0] for i, k in kn.items()} for f, kn in cur["contacts"].items()}
                continue
            a = self.db.execute("SELECT blob FROM artifacts WHERE step_no = ? AND kind = 'tracks'", (n,)).fetchone()
            way = self.get_blob(a["blob"]) if a else {}
            for i, (pos, path) in cur["units"].items():
                old = prev["units"].get(i)
                if not old or (old[0] == pos and i not in way):
                    continue
                pts = [old[0]]
                for p in [*map(tuple, way.get(i, path)), pos]:
                    if p != pts[-1]:
                        pts.append(p)
                if len(pts) > 1:
                    units.setdefault(i, []).append([n, pts])
            for f, kn in cur["contacts"].items():
                seen = last.setdefault(f, {})
                for i in [i for i in seen if i not in kn]:
                    del seen[i]
                for i, (pos, err) in kn.items():
                    if i not in seen:
                        seen[i] = pos
                    elif haversine_km(*seen[i], *pos) > max(err, 3):
                        contacts.setdefault(f, {}).setdefault(i, []).append([n, [seen[i], pos]])
                        seen[i] = pos
            prev = cur
        self._pos_cache = {h: d for h, d in self._pos_cache.items() if h in used}
        return {"units": units, "contacts": contacts}

    def append_step(self, state: WorldState, date_from: str, days: float, seed: int | None = None,
                    artifacts: dict | None = None, author: str = "rules") -> int:
        n = self.last_step() + 1
        with self.tx():
            h = self.put_blob(state.model_dump(mode="json"))
            self.db.execute("INSERT INTO steps VALUES (?, ?, ?, ?, 'done', ?, ?, ?)",
                            (n, date_from, state.date, days, seed if seed is not None else random.randrange(2**31), h, time.time()))
            if artifacts:
                self.put_artifacts(n, artifacts, author)
        return n

    # ------------------------------------------------ editing (design 3.2)
    def later_steps(self, step_no: int) -> int:
        return self.db.execute("SELECT COUNT(*) FROM steps WHERE step_no > ?", (step_no,)).fetchone()[0]

    def record_edit(self, step_no: int, new_state: WorldState, ops: list[dict], author: str, note: str = "",
                    confirm_discard: bool = False) -> int:
        later = self.later_steps(step_no)
        if later and not confirm_discard:
            raise DiscardRequired(later)
        r = self.db.execute("SELECT state_hash FROM steps WHERE step_no = ?", (step_no,)).fetchone()
        if not r:
            raise CampaignError(f"step {step_no} not found")
        with self.tx():
            if later:
                self._discard_after(step_no)
            before = r["state_hash"]
            after = self.put_blob(new_state.model_dump(mode="json"))
            # a new edit after undo drops the redo chain
            self.db.execute("DELETE FROM edits WHERE step_no = ? AND undone = 1", (step_no,))
            cur = self.db.execute(
                "INSERT INTO edits (step_no, author, note, ops, before_hash, after_hash, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (step_no, author, note, json.dumps(ops), before, after, time.time()))
            self.db.execute("UPDATE steps SET state_hash = ? WHERE step_no = ?", (after, step_no))
        return cur.lastrowid

    def edits(self, step_no: int) -> list[dict]:
        rows = self.db.execute("SELECT id, author, note, ops, undone, created FROM edits WHERE step_no = ? ORDER BY id", (step_no,))
        return [{**dict(r), "ops": json.loads(r["ops"])} for r in rows]

    def undo(self, step_no: int, confirm_discard: bool = False) -> bool:
        r = self.db.execute("SELECT id, before_hash, ops FROM edits WHERE step_no = ? AND undone = 0 ORDER BY id DESC LIMIT 1",
                            (step_no,)).fetchone()
        if not r:
            return False
        later = self.later_steps(step_no)
        if later and not confirm_discard:
            raise DiscardRequired(later)
        with self.tx():
            if later:
                self._discard_after(step_no)
            self.db.execute("UPDATE edits SET undone = 1 WHERE id = ?", (r["id"],))
            self.db.execute("UPDATE steps SET state_hash = ? WHERE step_no = ?", (r["before_hash"], step_no))
            self._artifact_ops(step_no, r["ops"], undo=True)
        return True

    def redo(self, step_no: int, confirm_discard: bool = False) -> bool:
        r = self.db.execute("SELECT id, after_hash, ops FROM edits WHERE step_no = ? AND undone = 1 ORDER BY id ASC LIMIT 1",
                            (step_no,)).fetchone()
        if not r:
            return False
        later = self.later_steps(step_no)
        if later and not confirm_discard:
            raise DiscardRequired(later)
        with self.tx():
            if later:
                self._discard_after(step_no)
            self.db.execute("UPDATE edits SET undone = 0 WHERE id = ?", (r["id"],))
            self.db.execute("UPDATE steps SET state_hash = ? WHERE step_no = ?", (r["after_hash"], step_no))
            self._artifact_ops(step_no, r["ops"], undo=False)
        return True

    def _artifact_ops(self, step_no: int, ops_json: str, undo: bool) -> None:
        """Undo/redo of artifact edits: put back the previous (or the edited) text."""
        for op in json.loads(ops_json or "[]"):
            if op.get("op") != "edit_artifact":
                continue
            h = op["before"] if undo else op["after"]
            kind = op["kind"]
            self.db.execute("DELETE FROM artifacts WHERE step_no = ? AND kind = ?", (step_no, kind))
            if h:
                self.db.execute("INSERT INTO artifacts VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (step_no, self.PHASE_OF.get(kind, "P9"), kind, h, 0 if undo else 1, "rules" if undo else "user", time.time()))

    # ------------------------------------------------ trash (one level)
    def _discard_after(self, step_no: int) -> None:
        self.db.execute("DELETE FROM trash")
        rows = self.db.execute("SELECT * FROM steps WHERE step_no > ?", (step_no,)).fetchall()
        for r in rows:
            n = r["step_no"]
            row = {"step": dict(r),
                   "edits": [dict(e) for e in self.db.execute("SELECT * FROM edits WHERE step_no = ?", (n,))],
                   "artifacts": [dict(a) for a in self.db.execute("SELECT * FROM artifacts WHERE step_no = ?", (n,))]}
            self.db.execute("INSERT INTO trash VALUES (?, ?, ?)", (n, json.dumps(row), time.time()))
        self.db.execute("DELETE FROM edits WHERE step_no > ?", (step_no,))
        self.db.execute("DELETE FROM llm_calls WHERE step_no > ?", (step_no,))
        self.db.execute("DELETE FROM artifacts WHERE step_no > ?", (step_no,))
        self.db.execute("DELETE FROM steps WHERE step_no > ?", (step_no,))
        # remember how the cut step looked, so a restore brings back a consistent timeline
        h = self.db.execute("SELECT state_hash FROM steps WHERE step_no = ?", (step_no,)).fetchone()[0]
        max_edit = self.db.execute("SELECT COALESCE(MAX(id), 0) FROM edits").fetchone()[0]
        undone = [r[0] for r in self.db.execute("SELECT id FROM edits WHERE step_no = ? AND undone = 1", (step_no,))]
        info = {"step": step_no, "state_hash": h, "max_edit_id": max_edit, "undone_ids": undone}
        self.db.execute("INSERT OR REPLACE INTO meta VALUES ('trash_from_step', ?)", (json.dumps(step_no),))
        self.db.execute("INSERT OR REPLACE INTO meta VALUES ('trash_cut', ?)", (json.dumps(info),))

    def trash_info(self) -> dict:
        n = self.db.execute("SELECT COUNT(*) FROM trash").fetchone()[0]
        frm = self.meta().get("trash_from_step")
        return {"steps": n, "after_step": frm}

    def restore_trash(self) -> int:
        """Restore the discarded future. Allowed only while the timeline still ends at the step it was cut at,
        so the restored steps continue from the same point."""
        rows = self.db.execute("SELECT row FROM trash ORDER BY step_no").fetchall()
        if not rows:
            raise CampaignError("nothing to restore")
        meta = self.meta()
        frm, cut = meta.get("trash_from_step"), meta.get("trash_cut")
        if self.last_step() != frm or not cut:
            raise CampaignError("the timeline changed after the discard; the old future cannot be restored")
        with self.tx():
            # put the cut step back as it was when the future was discarded
            self.db.execute("UPDATE steps SET state_hash = ? WHERE step_no = ?", (cut["state_hash"], frm))
            self.db.execute("DELETE FROM edits WHERE step_no = ? AND id > ?", (frm, cut["max_edit_id"]))
            self.db.execute("UPDATE edits SET undone = 0 WHERE step_no = ? AND id <= ?", (frm, cut["max_edit_id"]))
            for eid in cut["undone_ids"]:
                self.db.execute("UPDATE edits SET undone = 1 WHERE id = ?", (eid,))
            for r in rows:
                row = json.loads(r["row"])
                s = row["step"]
                self.db.execute("INSERT INTO steps VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (s["step_no"], s["date_from"], s["date_to"], s["days"], s["status"], s["seed"],
                                 s["state_hash"], s["created"]))
                for e in row["edits"]:
                    self.db.execute("INSERT INTO edits VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                    (e["id"], e["step_no"], e["author"], e["note"], e["ops"], e["before_hash"],
                                     e["after_hash"], e["undone"], e["created"]))
                for a in row["artifacts"]:
                    self.db.execute("INSERT INTO artifacts VALUES (?, ?, ?, ?, ?, ?, ?)",
                                    (a["step_no"], a["phase"], a["kind"], a["blob"], a["locked"], a["author"], a["created"]))
            self.db.execute("DELETE FROM trash")
        return len(rows)
