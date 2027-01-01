"""Environment report shown on the Diagnostics page."""
from __future__ import annotations

import importlib.metadata
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from . import hardware


def _version_of(package: str) -> str | None:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def _tool(name: str, flag: str) -> tuple[str | None, str | None]:
    path = shutil.which(name)
    if not path:
        return None, None
    try:
        out = subprocess.run([path, flag], capture_output=True, text=True, timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return path, (out.stdout or out.stderr).splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError, IndexError):
        return path, None


def _check(name: str, status: str, value: str, hint: str | None = None) -> dict:
    return {"name": name, "status": status, "value": value, "hint": hint}


def run_diagnostics(data_dir: Path, engine) -> dict:
    checks = [_check("Python", "ok" if sys.version_info >= (3, 11) else "error",
                     f"{platform.python_version()}"
                     f"{' (isolated virtual environment)' if sys.prefix != sys.base_prefix else ''}")]

    path, version = _tool("ffmpeg", "-version")
    checks.append(_check("FFmpeg", "ok" if path else "warning", version or "Not found",
                         None if path else "Install with: winget install Gyan.FFmpeg"))

    runtimes = [v for v in (_tool("deno", "--version")[1],
                            (lambda p: f"Node.js {p[1]}" if p[0] else None)(_tool("node", "--version"))) if v]
    checks.append(_check("JavaScript runtime (needed by yt-dlp)", "ok" if runtimes else "error",
                         ", ".join(runtimes) or "Not found",
                         None if runtimes else "Install with: winget install OpenJS.NodeJS.LTS"))

    for label, package in (("yt-dlp", "yt-dlp"), ("yt-dlp JavaScript solver", "yt-dlp-ejs"),
                           ("Faster-Whisper", "faster-whisper"), ("CTranslate2", "ctranslate2")):
        version = _version_of(package)
        checks.append(_check(label, "ok" if version else "error", version or "Not installed",
                             None if version else "Run setup.bat"))

    hw = hardware.detect()
    gpus = hw["gpus"]
    checks.append(_check("NVIDIA GPU", "ok" if gpus else "info",
                         ", ".join(f"{g['name']} ({g['vram_total_mb']} MB, {g['vram_free_mb']} MB free, "
                                   f"driver {g['driver']})" for g in gpus) or "None detected (CPU mode)"))
    if hw["cuda_usable"]:
        cuda = _check("CUDA", "ok", "Usable. Compute types: " + ", ".join(hw["cuda_compute_types"]))
    elif hw["cuda_devices"]:
        cuda = _check("CUDA", "warning", "Missing libraries: " + ", ".join(hw["missing_cuda_dlls"]),
                      "Run setup.bat and accept the GPU libraries, or keep using the CPU.")
    else:
        cuda = _check("CUDA", "info", "Not available; transcription uses the CPU")
    checks.append(cuda)

    checks.append(_check("CPU", "ok", f"{hw['cpu']}: {hw['cores']} cores, {hw['threads']} threads"))
    checks.append(_check("Memory", "ok" if hw["ram_total_mb"] >= 7000 else "warning",
                         f"{hw['ram_total_mb'] / 1024:.1f} GB total, {hw['ram_available_mb'] / 1024:.1f} GB available"))

    usage = shutil.disk_usage(data_dir)
    free_gb = usage.free / 2**30
    checks.append(_check("Storage", "ok" if free_gb > 5 else "warning",
                         f"{free_gb:.1f} GB free at {data_dir}"))

    if report := getattr(engine, "status", None):
        state = report()
        disabled = "; ".join(f"GPU off for '{m}': {why}" for m, why in state["gpu_disabled"].items())
        value = ("Running" if state["running"] else "Not running (starts when needed)")
        if state["restarts"]:
            value += f"; restarted {state['restarts']} time(s) after a failure"
        checks.append(_check("Speech recognition process", "warning" if disabled else "ok",
                             f"{value}{'; ' + disabled if disabled else ''}",
                             "Saving the settings lets the GPU be tried again." if disabled else None))

    models = engine.models()
    present = [m["name"] for m in models if m["downloaded"]]
    checks.append(_check("Whisper models", "ok" if present else "warning",
                         ", ".join(present) or "None downloaded",
                         None if present else "Download a model in Settings before using audio transcription."))
    return {"checks": checks, "hardware": hw}
