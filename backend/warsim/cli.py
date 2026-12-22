"""Command line: `warsim serve` starts the API (and the built GUI) on localhost."""
from __future__ import annotations

import argparse
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser(prog="warsim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="start the local server")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--open", action="store_true", help="open the browser")
    a = ap.parse_args()
    if a.cmd == "serve":
        import uvicorn

        from .storage.sample import install_samples
        for name in install_samples():
            print(f"Sample campaign {name!r} unpacked")
        if a.open:
            webbrowser.open(f"http://{a.host}:{a.port}/")
        uvicorn.run("warsim.api.app:app", host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
