"""Prepare what a fresh copy of the game lacks: map data and the built GUI. Called by start_warsim.bat at every start;
when nothing is missing it only compares a checksum."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"
DIST = FRONT / "dist"
STAMP = DIST / "source.sha256"   # checksum of the sources this build was made from
WORLD_FILES = ["world.json", "gazetteer.json", *(f"layers/{n}.geojson" for n in ("land", "lakes", "rivers", "urban"))]


def source_hash() -> str:
    files = [FRONT / n for n in ("index.html", "package.json", "package-lock.json", "tsconfig.json", "vite.config.ts")]
    files += [p for d in ("src", "public") for p in (FRONT / d).rglob("*") if p.is_file()]
    h = hashlib.sha256()
    for p in sorted(files, key=lambda p: p.relative_to(FRONT).as_posix()):
        h.update(p.relative_to(FRONT).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def world_ready() -> bool:
    return all((ROOT / "world" / n).exists() for n in WORLD_FILES)


def prepare_world() -> bool:
    if world_ready():
        return True
    print("[3/3] Downloading map data (about 80 MB) and building the map...", flush=True)
    if subprocess.run([sys.executable, str(ROOT / "tools" / "build_world.py"), "--fetch"], cwd=ROOT).returncode or not world_ready():
        print("The map could not be built. Check the internet connection and start again; finished downloads are kept.")
        return False
    return True


def prepare_gui() -> bool:
    built = (DIST / "index.html").exists()
    want = source_hash()
    if built and STAMP.exists() and STAMP.read_text().strip() == want:
        return True
    npm = shutil.which("npm")
    if not npm:
        if built:
            print("Note: the GUI is older than its source and Node.js is not installed; the older GUI is used.")
            return True
        print("Node.js 20.19 or newer is needed once to build the GUI. Install it from https://nodejs.org/ and start again,\n"
              "or download the ready-made package from the Releases page on GitHub, which does not need it.")
        return False
    print("[3/3] Building the GUI...", flush=True)
    for cmd in ([npm, "ci", "--no-audit", "--no-fund"], [npm, "run", "build"]):
        if subprocess.run(cmd, cwd=FRONT).returncode:
            print(f"This command failed in {FRONT}: npm {' '.join(cmd[1:])}")
            return False
    STAMP.write_text(want)
    return True


if __name__ == "__main__":
    sys.exit(0 if prepare_world() and prepare_gui() else 1)
