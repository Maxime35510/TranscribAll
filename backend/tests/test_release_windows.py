"""RC launcher and installer checks. Never run a package manager or create a venv."""
import asyncio
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import uvicorn

from transcriball import __main__ as launcher
from transcriball.main import create_app


async def test_opens_only_after_real_health_and_reuses_existing_server(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("app")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = launcher.LocalServer(uvicorn.Config(create_app(dist=tmp_path), port=port, log_config=None))
        server.open_browser = True
        ready = threading.Event()
        opened = []

        def browser(url):
            opened.append((url, launcher._running_instance(port)))
            ready.set()
            return True

        monkeypatch.setattr(launcher.webbrowser, "open", browser)
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            assert await asyncio.to_thread(ready.wait, 10)
            assert opened == [(f"http://127.0.0.1:{port}", True)]
            monkeypatch.setattr(sys, "argv", ["transcriball", "--port", str(port)])
            assert await asyncio.to_thread(launcher.main) == 0
            assert opened == [(f"http://127.0.0.1:{port}", True)] * 2
        finally:
            server.should_exit = True
            await task


def test_busy_data_or_missing_interface_is_an_actionable_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    monkeypatch.setattr(sys, "argv", ["transcriball", "--port", "42979", "--no-browser"])
    assert launcher.main() == 1
    assert "setup.bat" in capsys.readouterr().out
    (tmp_path / "index.html").write_text("app")
    with launcher._single_instance(launcher.data_dir() / ".lock"):
        assert launcher.main() == 1
        assert "using this data folder" in capsys.readouterr().out


@pytest.mark.skipif(os.name != "nt", reason="Windows cmd dispatch")
@pytest.mark.parametrize("script,failure", [
    ("setup", ""), ("update", ""), ("setup", "pip check"), ("update", "pip check"),
    ("setup", "npm run build"), ("update", "npm run build"), ("update", "yt-dlp[default]"),
    ("update", "requirements-gpu"), ("setup", "import transcriball.main"), ("update", "npm ci"),
])
def test_windows_installer_dispatch_only(tmp_path, script, failure):
    # Copy into an empty directory. Replace executables and the existing-venv
    # presence probe with a batch stub. Keep cmd control flow and command arguments.
    root = Path(__file__).resolve().parents[2]
    bat = (root / f"{script}.bat").read_text()
    for folder in ("backend", "frontend"):
        (tmp_path / folder).mkdir()
    stub = tmp_path / "stub.cmd"
    stub.write_text('@echo off\nexit /b 0\n')
    bat = bat.replace(r'".venv\Scripts\python.exe"', r'".\stub.cmd"')
    bat = bat.replace(r'"..\.venv\Scripts\python.exe"', 'call "..\\stub.cmd"')
    bat = bat.replace(r'".\stub.cmd" -', r'call ".\stub.cmd" -')
    bat = bat.replace("call npm ", 'call "..\\stub.cmd" npm ')
    bat = bat.replace("where npm ", "where cmd ").replace("where nvidia-smi ", "where cmd ")
    bat = bat.replace("%PY% -m venv .venv", "exit /b 99")
    assert "python.exe" not in bat and "call npm " not in bat and " -m venv " not in bat
    lines = bat.splitlines()
    if failure:
        matches = [i for i, line in enumerate(lines) if "stub.cmd" in line and failure in line]
        assert len(matches) == 1
        i = matches[0]
        lines[i] = 'call "%~dp0fail.cmd" ||' + lines[i].split("||", 1)[1]
        (tmp_path / "fail.cmd").write_text("@echo off\nexit /b 1\n")
    (tmp_path / "test.bat").write_text("\n".join(lines) + "\n")
    # Some shells and tools set this; cmd then finds nothing in the current folder without a path.
    result = subprocess.run(["cmd.exe", "/d", "/c", r".\test.bat"], cwd=tmp_path, input=b"\r\n\r\n",
                            env={**os.environ, "NoDefaultCurrentDirectoryInExePath": "1"},
                            capture_output=True, timeout=15)
    assert result.returncode == int(bool(failure)), (result.stdout, result.stderr)
    assert (b"did not finish" if failure else b" complete.") in result.stdout
