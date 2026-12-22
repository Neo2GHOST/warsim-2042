"""Pack the game for a GitHub release: files in git plus the built GUI and the map, so that players need only Python.

  .venv/Scripts/python tools/make_package.py        ->  build/WARSIM-2042.zip
"""
from __future__ import annotations

import subprocess
import sys
import zipfile

from prepare_game import DIST, ROOT, WORLD_FILES, prepare_gui, prepare_world

OUT = ROOT / "build" / "WARSIM-2042.zip"
SKIP = (".claude/", ".git", ".backupignore", "backend/tests/")


def main() -> int:
    if not (prepare_world() and prepare_gui()):
        return 1
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    names = {n for n in tracked if n and not n.startswith(SKIP)}
    names |= {f"world/{n}" for n in WORLD_FILES}
    names |= {p.relative_to(ROOT).as_posix() for p in DIST.rglob("*") if p.is_file()}
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for n in sorted(names):
            z.write(ROOT / n, f"WARSIM-2042/{n}")
    print(f"{OUT}: {len(names)} files, {OUT.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
