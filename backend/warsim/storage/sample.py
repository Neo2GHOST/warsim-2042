"""Sample campaigns shipped with the game (samples/*.warsim.xz).

One xz stream of JSON lines: a header, then the rows of every table. Similar blobs are written next to each other, which
makes the file about ten times smaller than the database. The content is checked against its hashes when unpacked.
"""
from __future__ import annotations

import json
import lzma
import shutil
import sqlite3
import tempfile
import zlib
from pathlib import Path

from .. import CAMPAIGN_DIR, PROJECT_ROOT
from .campaign import NAME_RE, SCHEMA, CampaignError, _hash

SAMPLE_DIR = PROJECT_ROOT / "samples"
SUFFIX = ".warsim.xz"
TABLES = ("meta", "steps", "edits", "artifacts", "llm_calls")
# order of the blobs: states by day, then texts of one kind, then calls of one role
ORDER = ("SELECT state_hash FROM steps ORDER BY step_no", "SELECT before_hash FROM edits", "SELECT after_hash FROM edits",
         "SELECT blob FROM artifacts ORDER BY kind, step_no", "SELECT blob FROM llm_calls ORDER BY role, id")



def _wanted(db: sqlite3.Connection) -> list[str]:
    """Hashes of all blobs a campaign needs; the pictures are named only inside the lists of their steps."""
    out = [h for q in ORDER for (h,) in db.execute(q)]
    for (data,) in db.execute("SELECT b.data FROM artifacts a JOIN blobs b ON b.hash = a.blob WHERE a.kind = 'pictures' ORDER BY a.step_no").fetchall():
        out += [p["img"] for p in json.loads(zlib.decompress(data))]
    return list(dict.fromkeys(out))


def export_sample(db_path: Path, out: Path) -> None:
    """Pack a campaign (read only; without the discarded future)."""
    src, db = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True), sqlite3.connect(":memory:")
    try:
        src.backup(db)   # a consistent copy even while a run writes new days
        out.parent.mkdir(parents=True, exist_ok=True)
        with lzma.open(out, "wt", encoding="utf-8", newline="\n", preset=9) as f:
            f.write(json.dumps({"warsim_sample": 1}) + "\n")
            for t in TABLES:
                cur = db.execute(f"SELECT * FROM {t}")
                cols = [c[0] for c in cur.description]
                for row in cur:
                    f.write(json.dumps([t, dict(zip(cols, row))]) + "\n")
            for h in _wanted(db):
                data = db.execute("SELECT data FROM blobs WHERE hash = ?", (h,)).fetchone()[0]
                f.write(json.dumps(["blob", zlib.decompress(data).decode()], ensure_ascii=False) + "\n")
    finally:
        src.close()
        db.close()


def unpack_sample(src: Path, db_path: Path) -> None:
    db = sqlite3.connect(db_path)
    try:
        db.executescript(SCHEMA)
        cols = {t: {r[1] for r in db.execute(f"PRAGMA table_info({t})")} for t in TABLES}
        with lzma.open(src, "rt", encoding="utf-8", newline="\n") as f, db:
            if json.loads(f.readline()).get("warsim_sample") != 1:
                raise CampaignError(f"{src.name}: unknown sample format")
            for line in f:
                t, row = json.loads(line)
                if t == "blob":
                    raw = row.encode()
                    db.execute("INSERT INTO blobs VALUES (?, ?)", (_hash(raw), zlib.compress(raw, 6)))
                elif t in cols and set(row) <= cols[t]:
                    db.execute(f"INSERT INTO {t} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
                else:
                    raise CampaignError(f"{src.name}: unexpected row of {t!r}")
        have = {h for (h,) in db.execute("SELECT hash FROM blobs")}
        if any(h not in have for q in ORDER for (h,) in db.execute(q)) or any(h not in have for h in _wanted(db)):
            raise CampaignError(f"{src.name}: incomplete sample")
    finally:
        db.close()


def install_samples(sample_dir: Path | None = None, base_dir: Path | None = None) -> list[str]:
    """Unpack every sample whose campaign does not exist here. An existing campaign is never touched."""
    base, done = base_dir or CAMPAIGN_DIR, []
    for src in sorted((sample_dir or SAMPLE_DIR).glob("*" + SUFFIX)):
        name = src.name[: -len(SUFFIX)]
        if not NAME_RE.match(name) or (base / name).exists():
            continue
        base.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="_sample_", dir=base))
        try:
            unpack_sample(src, tmp / "new.db")
            (base / name).mkdir()
            (tmp / "new.db").replace(base / name / "campaign.db")
            done.append(name)
        except Exception as e:   # the game must start without the sample too
            print(f"Sample campaign {name!r} was not unpacked: {e}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return done
