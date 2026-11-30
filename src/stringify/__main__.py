"""Run Stringify: python -m stringify [--port N] [--home DIR] [--no-browser]."""
from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from .server import create_app
from .storage import Store


def _open_when_ready(port: int, url: str) -> None:
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.2)
    webbrowser.open(url)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="stringify", description="Photo to string-art plan")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--home", type=Path, default=None, help="data folder (default ~/Stringify)")
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    args = ap.parse_args(argv)
    app = create_app(Store(args.home))
    url = f"http://127.0.0.1:{args.port}/"
    if not args.no_browser:
        threading.Thread(target=_open_when_ready, args=(args.port, url), daemon=True).start()
    print(f"Stringify is serving {url}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
