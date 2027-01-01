"""Paths and user-editable settings."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

APP_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = APP_ROOT / "frontend" / "dist"
DEFAULT_PORT = 8765

WhisperModelName = Literal["tiny", "base", "small", "medium", "large-v3-turbo", "large-v3"]
Profile = Literal["fast", "balanced", "high"]


def data_dir() -> Path:
    path = Path(os.environ.get("TRANSCRIBALL_DATA") or APP_ROOT / "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    default_profile: Profile = "balanced"
    default_language: str = Field(default="auto", pattern=r"^(auto|[a-z]{2,3}(-[A-Za-z0-9]{2,8})?)$")
    fast_model: WhisperModelName = "base"
    balanced_model: WhisperModelName = "small"
    high_model: WhisperModelName = "large-v3"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    vad_filter: bool = True
    audio_preprocessing: Literal["level", "none"] = "level"  # see loudness.py

    default_export_folder: str = Field(default="", max_length=1024)
    auto_export: bool = False
    auto_audio_fallback: bool = True

    metadata_workers: int = Field(default=2, ge=1, le=4)
    caption_workers: int = Field(default=2, ge=1, le=4)
    download_workers: int = Field(default=1, ge=1, le=2)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_base_seconds: float = Field(default=5, ge=0, le=600)
    request_interval_seconds: float = Field(default=1.0, ge=0, le=60)
    max_audio_minutes: int = Field(default=240, ge=1, le=720)  # audio transcription only
    min_free_disk_mb: int = Field(default=1024, ge=0, le=1_000_000)

    include_headers: bool = True
    include_timestamps: bool = False

    def model_for(self, profile: str) -> str:
        return {"fast": self.fast_model, "balanced": self.balanced_model, "high": self.high_model}[profile]
