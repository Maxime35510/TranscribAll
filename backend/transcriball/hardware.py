"""CPU, memory and NVIDIA GPU detection, and compute-type selection."""
from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import psutil

# Whisper uses matrix products, attention and convolutions: BLAS and both cuDNN kernel libraries.
REQUIRED_DLLS = ("cublas64_12.dll", "cublasLt64_12.dll", "cudnn_ops64_9.dll", "cudnn_cnn64_9.dll")

# Approximate GPU memory needed in MB (model plus working buffers).
VRAM_MB = {
    # base/small/medium: measured peaks on an MX350 (about 180, 500 and 1310 MB above idle, beam 5)
    # plus a margin. The others are unmeasured estimates.
    "int8": {"tiny": 500, "base": 500, "small": 800, "medium": 1600, "large-v3-turbo": 2600, "large-v3": 3800},
    "float16": {"tiny": 900, "base": 1100, "small": 2100, "medium": 4200, "large-v3-turbo": 3800, "large-v3": 5800},
}
# Free memory a model that is already loaded still needs to work (estimated from the same peaks).
WORKSPACE_MB = {"tiny": 200, "base": 200, "small": 350, "medium": 600, "large-v3-turbo": 900, "large-v3": 1200}
GPU_PREFERENCE = ("float16", "int8_float16", "int8_float32", "int8")
CPU_PREFERENCE = ("int8", "int8_float32", "float32")

_dll_dirs_added = False


def add_cuda_dll_dirs() -> None:
    """Make CUDA DLLs from the optional nvidia-* pip packages loadable."""
    global _dll_dirs_added
    if _dll_dirs_added or os.name != "nt":
        return
    _dll_dirs_added = True
    for base in map(Path, sys.path):
        for bin_dir in base.glob("nvidia/*/bin"):
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
            os.add_dll_directory(str(bin_dir))


def missing_cuda_dlls() -> list[str]:
    if os.name != "nt":
        return []
    add_cuda_dll_dirs()
    missing = []
    for name in REQUIRED_DLLS:
        try:
            ctypes.WinDLL(name)
        except OSError:
            missing.append(name)
    return missing


def _nvidia_smi() -> list[dict]:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,driver_version",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 4:
            try:
                gpus.append({"name": parts[0], "vram_total_mb": int(parts[1]),
                             "vram_free_mb": int(parts[2]), "driver": parts[3]})
            except ValueError:
                continue
    return gpus


def _cpu_name() -> str:
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return platform.processor() or "Unknown CPU"


@lru_cache(maxsize=1)
def _static() -> dict:
    add_cuda_dll_dirs()
    info = {"cpu": _cpu_name(), "cores": psutil.cpu_count(logical=False) or os.cpu_count() or 1,
            "threads": os.cpu_count() or 1, "cuda_devices": 0, "cuda_compute_types": [],
            "cpu_compute_types": ["int8"], "error": None}
    try:
        import ctranslate2
        info["cpu_compute_types"] = sorted(ctranslate2.get_supported_compute_types("cpu"))
        info["cuda_devices"] = ctranslate2.get_cuda_device_count()
        if info["cuda_devices"]:
            info["cuda_compute_types"] = sorted(ctranslate2.get_supported_compute_types("cuda"))
    except Exception as exc:  # a broken install must not crash diagnostics
        info["error"] = str(exc)
    return info


def detect() -> dict:
    info = dict(_static())
    memory = psutil.virtual_memory()
    missing = missing_cuda_dlls()
    info.update(ram_total_mb=memory.total // 2**20, ram_available_mb=memory.available // 2**20,
                gpus=_nvidia_smi(), missing_cuda_dlls=missing,
                cuda_usable=bool(info["cuda_devices"]) and not missing)
    return info


def _gpu_memory(hw: dict) -> tuple[int | None, int | None]:
    """(free, total) of the first GPU in MB, None where unknown."""
    gpus = hw.get("gpus") or []
    return (gpus[0].get("vram_free_mb"), gpus[0].get("vram_total_mb")) if gpus else (None, None)


def _need(model: str, compute: str) -> int:
    return VRAM_MB["float16" if compute == "float16" else "int8"].get(model, 6000)


def _gpu_compute(hw: dict) -> str | None:
    return next((c for c in GPU_PREFERENCE if c in hw.get("cuda_compute_types", ())), None)


def choose_device(model: str, preference: str, hw: dict) -> tuple[str, str]:
    """Pick (device, compute_type) for a model that has to be loaded.

    The GPU is only used when its free memory is known to hold the model, also when "cuda" was chosen:
    on Windows an oversized model does not fail but spills into system memory and runs many times slower.
    """
    if preference != "cpu" and hw.get("cuda_usable"):
        free, total = _gpu_memory(hw)
        for compute in GPU_PREFERENCE:
            if compute not in hw["cuda_compute_types"]:
                continue
            need = _need(model, compute)
            if free is not None and free >= need and (total is None or need <= total):
                return "cuda", compute
    for compute in CPU_PREFERENCE:
        if compute in hw.get("cpu_compute_types", ()):
            return "cpu", compute
    return "cpu", "default"


def can_reuse(model: str, hw: dict) -> bool:
    """A model already on the GPU only needs room to work, not room to be loaded again."""
    free, _ = _gpu_memory(hw)
    return bool(hw.get("cuda_usable")) and free is not None and free >= WORKSPACE_MB.get(model, 1500)


def cpu_reason(model: str, hw: dict) -> str:
    """Why the GPU was not chosen."""
    if not hw.get("cuda_usable"):
        return "no usable CUDA GPU"
    free, total = _gpu_memory(hw)
    if free is None:
        return "the free GPU memory could not be read"
    compute = _gpu_compute(hw)
    if compute is None:
        return "the GPU supports none of the usable compute types"
    need = _need(model, compute)
    if total is not None and need > total:
        return f"model '{model}' needs about {need} MB and the GPU has {total} MB"
    return f"model '{model}' needs about {need} MB of GPU memory and {free} MB are free"


def main() -> int:
    """`python -m transcriball.hardware`: whether the GPU can be used, for setup.bat."""
    hw = detect()
    if hw["cuda_usable"]:
        print("GPU ready: the CUDA libraries load.")
        return 0
    print("GPU not usable: " + (f"missing or unloadable: {', '.join(hw['missing_cuda_dlls'])}"
                                if hw["missing_cuda_dlls"] else hw["error"] or "no CUDA device found"))
    return 1


if __name__ == "__main__":
    sys.exit(main())
