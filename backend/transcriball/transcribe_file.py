"""Run the Whisper engine on a local audio file (for validation):

    python -m transcriball.transcribe_file recording.wav --model small --language fr
"""
from __future__ import annotations

import argparse
import sys
import time

from .captions import clean_segments, to_text
from .quality import assess
from .whisper_engine import MODELS, WhisperEngine


def main() -> int:
    parser = argparse.ArgumentParser(prog="transcriball.transcribe_file")
    parser.add_argument("audio")
    parser.add_argument("--model", default="small", choices=list(MODELS))
    parser.add_argument("--language", default=None, help="for example en or fr; detected when omitted")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    started = time.monotonic()
    result = WhisperEngine().transcribe(
        args.audio, model=args.model, language=args.language, vad=True, beam_size=5,
        device_preference=args.device, on_progress=lambda *_: None, should_cancel=lambda: False)
    elapsed = time.monotonic() - started
    segments = clean_segments(result["segments"], result["language"])
    report = assess(segments, result["duration"], result["language"], "whisper")
    print(to_text(segments, result["language"]))
    print(f"\nlanguage={result['language']} duration={result['duration']:.1f}s elapsed={elapsed:.1f}s "
          f"device={result['device']}/{result['compute_type']} verdict={report.verdict}")
    for warning in result["warnings"] + report.warnings:
        print("warning:", warning)
    return 0


if __name__ == "__main__":
    sys.exit(main())
