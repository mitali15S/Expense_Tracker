"""Windowless desktop launcher for Budgetly (runs with pythonw.exe)."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
import webbrowser
from pathlib import Path

from backend.server import create_server

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def _find_app_browser() -> str | None:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LocalAppData", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in ("msedge", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _open_app_window() -> None:
    browser = _find_app_browser()
    if browser:
        try:
            subprocess.Popen([browser, f"--app={URL}"], close_fds=True)
            return
        except Exception:
            pass
    webbrowser.open(URL)


def main() -> None:
    if _is_port_open(HOST, PORT):
        _open_app_window()
        return

    server, _ = create_server(host=HOST, port=PORT)
    threading.Timer(0.45, _open_app_window).start()
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
