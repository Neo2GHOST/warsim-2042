"""Download the image generator for the pictures of events into imagegen/ (about 11 GB, Windows, NVIDIA GPU; see docs/PICTURES.md).

  .venv/Scripts/python tools/get_image_generator.py [--dry-run]

Fixed versions from the official repositories; every file is checked against its SHA-256. Interrupted downloads continue."""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "imagegen"
HF = "https://huggingface.co/"
SD = "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1300-43c763e/"
FILES = [   # name, address, MB, SHA-256
    ("sd-master-43c763e-bin-win-cuda12-x64.zip", SD, 450, "c0449c418a16f41142dd1846a4511e32bb277765861b7ae6c56169893d6f478d"),
    ("cudart-sd-bin-win-cu12-x64.zip", SD, 563, "fe20366827d357c00797eebb58244dddab7fd9a348d70090c3871004c320f38d"),
    ("z_image_turbo-Q8_0.gguf", HF + "leejet/Z-Image-Turbo-GGUF/resolve/c61c0e422dc8b541b7548cf33a4ef8302b0f8085/", 6580,
     "df1c5baa86d1398c979495a6072dbcee79444fdb884a2445582ba0769c44e9a1"),
    ("Qwen3-4B-Q4_K_M.gguf", HF + "unsloth/Qwen3-4B-GGUF/resolve/22c9fc8a8c7700b76a1789366280a6a5a1ad1120/", 2500,
     "f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a"),
    ("ae.safetensors", HF + "Comfy-Org/Z-Image-Turbo/resolve/6fc90a3b1b653e935a0d175e260736de25b84df5/split_files/vae/", 335,
     "afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38"),
]


def sha256(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(url: str, part: Path) -> None:
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "warsim", **({"Range": f"bytes={have}-"} if have else {})})
    with urllib.request.urlopen(req, timeout=60) as r, part.open("ab" if r.status == 206 else "wb") as f:
        done, total = (have if r.status == 206 else 0), int(r.headers.get("Content-Length") or 0)
        total += done
        while block := r.read(1 << 20):
            f.write(block)
            done += len(block)
            print(f"\r  {done / 1e6:,.0f} of {total / 1e6:,.0f} MB", end="", flush=True)
    print()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="only show what is missing")
    a = ap.parse_args()
    folder = ROOT / "download"
    folder.mkdir(parents=True, exist_ok=True)
    for name, base, mb, want in FILES:
        p, part = folder / name, folder / (name + ".part")
        if p.exists():
            print(f"{name}: checking")
            if sha256(p) == want:
                continue
            print("  is damaged or another version; rename or delete it and start again")
            return 1
        print(f"{name}: {mb} MB from {base}")
        if a.dry_run:
            continue
        for attempt in range(5):
            try:
                fetch(base + name, part)
                break
            except (urllib.error.URLError, OSError) as e:
                print(f"\n  {e}; attempt {attempt + 2} of 5" if attempt < 4 else f"\n  {e}; start the script again later, it continues")
        else:
            return 1
        if sha256(part) != want:
            print("  wrong checksum, the file is not used; delete", part)
            return 1
        part.rename(p)
    if not a.dry_run and not (ROOT / "sd" / "sd-server.exe").exists():
        for name, *_ in FILES[:2]:
            with zipfile.ZipFile(folder / name) as z:
                if any(n.startswith(("/", "\\")) or ".." in n or ":" in n for n in z.namelist()):
                    print("unexpected paths in", name)
                    return 1
                z.extractall(ROOT / "sd")
    print("What is missing is listed above." if a.dry_run else "The image generator is ready. Restart the game.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
