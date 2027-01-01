"""Start the server on localhost and open the browser: python -m transcriball"""
from __future__ import annotations

import argparse
import http.client
import json
import logging
import logging.handlers
import os
import socket
import sys
import threading
import webbrowser

import uvicorn

from .config import DEFAULT_PORT, FRONTEND_DIST, data_dir
from .redact import RedactingFormatter


def _running_instance(port: int) -> bool:
    # Check only an occupied port. Never follow a redirect or use a proxy.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/health")
        response = conn.getresponse()
        if response.status != 200:
            return False
        data = json.loads(response.read(4096))
        return isinstance(data, dict) and data.get("app") == "transcriball"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def _open_browser(port: int) -> None:
    url = f"http://127.0.0.1:{port}"
    try:
        if webbrowser.open(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print(f"Could not open the browser. Open {url} manually.", flush=True)


class LocalServer(uvicorn.Server):
    """Open the browser only after lifespan startup and binding have succeeded."""
    open_browser = False

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            port = self.config.port
            print(f"TranscribAll is ready at http://127.0.0.1:{port} (Ctrl+C to stop)", flush=True)
            if self.open_browser:
                threading.Thread(target=_open_browser, args=(port,), daemon=True).start()


def _single_instance(path):
    """Two processes on one database would transcribe everything twice."""
    handle = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def main() -> int:
    parser = argparse.ArgumentParser(prog="transcriball")
    parser.add_argument("--port", type=int, default=os.environ.get("TRANSCRIBALL_PORT", DEFAULT_PORT))
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("Choose a port from 1 to 65535.")
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", args.port))
        except OSError as exc:
            if _running_instance(args.port):
                print("TranscribAll is already running.")
                if not args.no_browser:
                    _open_browser(args.port)
                return 0
            print(f"Cannot use port {args.port} ({exc}). Try start.bat --port 9000.")
            return 1
        if not (FRONTEND_DIST / "index.html").is_file():
            print("The interface is missing. Run setup.bat first.")
            return 1
        root = data_dir()
        lock = _single_instance(root / ".lock")
        if lock is None:
            print("Another TranscribAll process is already using this data folder.")
            return 1
        with lock:
            return _serve(root, args, listener)


def _serve(root, args, listener) -> int:
    (root / "logs").mkdir(exist_ok=True)
    handlers = [logging.StreamHandler(),
                logging.handlers.RotatingFileHandler(root / "logs" / "transcriball.log",
                                                     maxBytes=2_000_000, backupCount=3, encoding="utf-8")]
    for handler in handlers:
        handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=handlers)
    for noisy in ("httpx", "faster_whisper", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    print("Starting TranscribAll. Keep this window open.", flush=True)
    from .main import create_app
    config = uvicorn.Config(create_app(), host="127.0.0.1", port=args.port, log_level="warning",
                            log_config=None, timeout_graceful_shutdown=3)
    server = LocalServer(config)
    server.open_browser = not args.no_browser
    try:
        server.run(sockets=[listener])
    except KeyboardInterrupt:
        return 0
    return 0 if server.started else 1


if __name__ == "__main__":
    sys.exit(main())
