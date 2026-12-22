"""Command line: `warsim serve` starts the API (and the built GUI) on localhost."""
from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser


def _open_when_ready(host: str, port: int) -> None:
    for _ in range(120):
        try:
            socket.create_connection((host, port), timeout=1).close()
        except OSError:
            time.sleep(0.25)
        else:
            webbrowser.open(f"http://{host}:{port}/")
            return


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
            threading.Thread(target=_open_when_ready, args=(a.host, a.port), daemon=True).start()
        uvicorn.run("warsim.api.app:app", host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
