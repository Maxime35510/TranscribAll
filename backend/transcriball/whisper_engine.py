"""Faster-Whisper wrapper: explicit model downloads, one cached model, CPU fallback."""
from __future__ import annotations

import gc
import hashlib
import json
import logging
import os
import sys
import threading
from dataclasses import replace
from itertools import chain
from pathlib import Path
from typing import Callable

import numpy as np

from . import audio, hardware
from .captions import Segment
from .errors import Cancelled, PipelineError, classify
from .redact import redact


HUB = "https://huggingface.co"


def _private_hub() -> None:
    """No telemetry, no account token from the environment or a saved sign-in, and models only from
    huggingface.co, whatever download server the environment names."""
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"  # whatever the environment says
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    os.environ.pop("HF_ENDPOINT", None)
    os.environ.pop("HUGGINGFACE_CO_STAGING", None)
    constants = sys.modules.get("huggingface_hub.constants")  # read once, at import
    if constants:
        constants.HF_HUB_DISABLE_TELEMETRY = True
        constants.HF_HUB_DISABLE_IMPLICIT_TOKEN = True
        constants.ENDPOINT = HUB
        constants.HUGGINGFACE_CO_URL_TEMPLATE = HUB + "/{repo_id}/resolve/{revision}/{filename}"


_private_hub()
log = logging.getLogger(__name__)

# Recordings up to this length are decoded and recognised in one piece; longer ones in parts.
LONG_SECONDS = 15 * 60
PART_SECONDS = 10 * 60
SEARCH_SECONDS = 60  # a part ends in the longest pause of its last minute
MAX_SECONDS = 4 * 3600  # unless the settings say otherwise

# Approximate download sizes of the CTranslate2 model repositories.
MODELS = {
    "tiny": {"size_mb": 75, "note": "Fastest, lowest accuracy"},
    "base": {"size_mb": 145, "note": "Lightweight"},
    "small": {"size_mb": 485, "note": "Good everyday balance"},
    "medium": {"size_mb": 1530, "note": "More accurate, much slower on CPU"},
    "large-v3-turbo": {"size_mb": 1620, "note": "Near large-v3, considerably faster"},
    "large-v3": {"size_mb": 3100, "note": "Highest accuracy, slowest"},
}


_checked_json: dict[tuple, bool] = {}


def _readable(file: Path) -> bool:
    """Present, not empty and, for JSON, complete."""
    try:
        stat = file.stat()
        if not file.is_file() or stat.st_size == 0:
            return False
        if file.suffix != ".json":
            return True
        key = (str(file), stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)
        if key not in _checked_json:
            json.loads(file.read_bytes())
            _checked_json[key] = True
        return True
    except (OSError, ValueError):
        return False


_hashed: dict[tuple, str] = {}


def _digest(file: Path, published: dict) -> bool:
    """Whether the content is what the Hub listed: SHA-256 for large files, git's blob id otherwise."""
    expected = published.get("lfs_sha256") or published.get("blob_id")
    if not expected:
        return True
    stat = file.stat()
    key = (str(file), stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size)
    if key not in _hashed:
        if published.get("lfs_sha256"):
            with file.open("rb") as handle:
                _hashed[key] = hashlib.file_digest(handle, "sha256").hexdigest()
        else:
            _hashed[key] = hashlib.sha1(b"blob %d\0" % stat.st_size + file.read_bytes()).hexdigest()
    return _hashed[key] == expected


def damaged_files(folder: Path, names: list[str] | None = None, hashes: bool = False) -> list[str]:
    """Files of a cached model that differ from the listing saved when it was downloaded.

    The listing comes from the Hub together with the files, so this finds damaged or altered
    files, not a Hub that served something else. Without a listing nothing can be compared.
    """
    try:
        listing = json.loads((folder.parent.parent / "trees" / f"{folder.name}.json").read_text("utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return []
    wrong = []
    for name in names or [p.name for p in folder.iterdir()]:
        published, file = listing.get(name), folder / name
        if not published or not file.is_file():
            continue
        size = published.get("lfs_size", published.get("size"))
        if (size is not None and file.stat().st_size != size) or (hashes and not _digest(file, published)):
            wrong.append(name)
    return wrong


def _inspect(model: str) -> tuple[Path | None, list[str]]:
    """(cached folder or None, files that offline inference needs and that are missing or damaged).

    Without tokenizer.json, Faster-Whisper would fetch a tokenizer from the internet while loading.
    """
    from faster_whisper.utils import download_model
    try:
        path = Path(download_model(model, local_files_only=True))
    except Exception:
        return None, []
    vocabulary = "vocabulary.json" if (path / "vocabulary.json").exists() else "vocabulary.txt"
    required = ["config.json", "model.bin", "tokenizer.json", vocabulary]
    if model.startswith("large"):  # 128 audio features instead of the 80 assumed without this file
        required.append("preprocessor_config.json")
    bad = [name for name in required if not _readable(path / name)]
    return path, bad or damaged_files(path, required)


def _cached_path(model: str) -> Path | None:
    """The folder of a complete model, otherwise None."""
    path, missing = _inspect(model)
    return path if path and not missing else None


def _fingerprint(path: Path) -> str:
    """Revision plus local file identities, including same-revision replacements on repair."""
    state = []
    for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt", "vocabulary.json",
                 "preprocessor_config.json"):
        try:
            stat = (path / name).stat()
        except FileNotFoundError:
            continue
        state.append((name, stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size))
    return path.name + ":" + hashlib.sha256(repr(state).encode()).hexdigest()


def _remove_damaged(model: str) -> None:
    """Delete damaged cache files, so that an approved download fetches them again."""
    from huggingface_hub import constants
    path, missing = _inspect(model)
    if path and not missing:
        missing = damaged_files(path, hashes=True)
    for name in missing:
        file = path / name
        if file.exists():
            target = file.resolve()
            file.unlink()
            if target != file and target.is_relative_to(Path(constants.HF_HUB_CACHE).resolve()):
                target.unlink(missing_ok=True)


def _cache_bytes(model: str) -> int:
    from faster_whisper.utils import _MODELS
    from huggingface_hub import constants
    folder = Path(constants.HF_HUB_CACHE) / f"models--{_MODELS[model].replace('/', '--')}" / "blobs"
    total = 0
    for file in folder.glob("*"):
        try:
            total += file.stat().st_size
        except OSError:
            pass
    return total


def _too_long(seconds: float, limit: float) -> PipelineError:
    return PipelineError("too_long", f"The recording is {seconds / 60:.0f} min or longer; "
                         f"the limit is {limit / 60:.0f} min (Settings).")


def _note(result: dict, message: str) -> None:
    """A remark about how the transcription ran. It is not a doubt about the text."""
    result["warnings"].append(message)
    result.setdefault("info", []).append(message)


class WhisperEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model = None
        self._key: tuple | None = None
        self._loaded_revision = self._loaded_fingerprint = None
        self._cuda_broken: set[str] = set()
        self._downloads: dict[str, dict] = {}
        self.on_event = lambda *event: None  # tells a supervisor where the work runs

    # Model management ---------------------------------------------------------------------------
    def is_downloaded(self, model: str) -> bool:
        return model in MODELS and _cached_path(model) is not None

    def model_revision(self, model: str) -> str | None:
        """The commit of the cached model files: part of what a result depends on."""
        path = _cached_path(model) if model in MODELS else None
        return path.name if path else None

    def model_fingerprint(self, model: str) -> str | None:
        path = _cached_path(model) if model in MODELS else None
        return _fingerprint(path) if path else None

    def models(self) -> list[dict]:
        result = []
        for name, info in MODELS.items():
            state = self._downloads.get(name, {})
            downloading = state.get("status") == "downloading"
            path, missing = (None, []) if downloading else _inspect(name)
            entry = {"name": name, **info, "downloaded": path is not None and not missing,
                     "incomplete": bool(missing), "missing": missing,
                     "status": state.get("status"), "error": state.get("error"), "downloaded_mb": None}
            if downloading:
                entry["downloaded_mb"] = _cache_bytes(name) // 10**6
            result.append(entry)
        return result

    def start_download(self, model: str) -> None:
        """Download only on explicit user request."""
        if model not in MODELS:
            raise ValueError("Unknown model")
        if self._downloads.get(model, {}).get("status") == "downloading":
            return
        self._downloads[model] = {"status": "downloading", "error": None}

        def run() -> None:
            try:
                from faster_whisper.utils import download_model
                from huggingface_hub import constants  # noqa: F401  (imported so it can be configured)
                _private_hub()
                _remove_damaged(model)
                download_model(model, use_auth_token=False)  # public models: never send a token
                self._downloads[model] = {"status": "done", "error": None}
            except Exception as exc:
                log.exception("Model download failed")
                self._downloads[model] = {"status": "error", "error": redact(str(exc))[:500]}

        threading.Thread(target=run, name=f"download-{model}", daemon=True).start()

    # Transcription ------------------------------------------------------------------------------
    def _load(self, model: str, device: str, compute: str):
        key = (model, device, compute)
        path, missing = _inspect(model)
        if path is None:
            raise PipelineError("model_missing", f"Model '{model}' is not downloaded.")
        if missing:
            raise PipelineError("model_missing", f"Model '{model}' is incomplete ({', '.join(missing)}). "
                                "Repair it in Settings.")
        fingerprint = _fingerprint(path)
        if self._key == key and self._loaded_fingerprint == fingerprint:
            return self._model
        self.unload()
        if changed := damaged_files(path, hashes=True):
            raise PipelineError("model_missing", f"Model '{model}' does not match what was downloaded "
                                f"({', '.join(changed)}). Repair it in Settings.")
        from faster_whisper import WhisperModel
        threads = hardware.detect()["cores"] if device == "cpu" else 0
        self._model = WhisperModel(str(path), device=device, compute_type=compute,
                                   cpu_threads=threads, local_files_only=True)
        if _fingerprint(path) != fingerprint:
            self.unload()
            raise PipelineError("model_missing", "Model files changed during loading. Retry after repair.")
        self._key = key
        self._loaded_revision, self._loaded_fingerprint = path.name, fingerprint
        return self._model

    def unload(self) -> None:
        self._model, self._key = None, None
        self._loaded_revision = self._loaded_fingerprint = None
        gc.collect()

    def transcribe(self, audio_path: str, *, model: str, language: str | None, vad: bool, beam_size: int,
                   device_preference: str, on_progress: Callable[[float, str | None], None],
                   should_cancel: Callable[[], bool], preprocessing: str = "level",
                   max_seconds: float | None = None) -> dict:
        limit = max_seconds or MAX_SECONDS
        with self._lock:
            seconds = audio.probe_seconds(audio_path)
            if seconds is not None and seconds > limit:
                raise _too_long(seconds, limit)
            how = dict(model=model, preference=device_preference, vad=vad, beam_size=beam_size,
                       should_cancel=should_cancel, preprocessing=preprocessing)

            def blocks():
                total = 0
                for block in audio.stream_blocks(audio_path, should_cancel):
                    total += len(block)
                    if total > limit * audio.RATE:
                        raise _too_long(total / audio.RATE, limit)
                    yield block

            stream = blocks()
            if seconds is None or seconds > LONG_SECONDS:
                return self._transcribe_parts(stream, seconds, language, on_progress, how)
            try:
                samples = self._prepare(stream)
                if isinstance(samples, np.ndarray) and preprocessing == "level":
                    from .loudness import level_volume
                    samples = level_volume(samples)
            except (Cancelled, PipelineError):
                raise
            except Exception as exc:
                raise self._wrap(exc) from exc
            if should_cancel():
                raise Cancelled
            if not isinstance(samples, np.ndarray):
                return self._transcribe_parts(samples, seconds, language, on_progress, how)
            return self._recognise(samples, language=language, on_progress=on_progress, **how)

    @staticmethod
    def _prepare(blocks):
        """Buffer at most a short recording plus one block. Replay the prefix on overflow."""
        held, total = [], 0
        for block in blocks:
            held.append(block)
            total += len(block)
            if total > LONG_SECONDS * audio.RATE:
                return chain(held, blocks)
        if not held:
            raise PipelineError("audio_failed", "The recording contained no decodable audio.")
        return np.concatenate(held)

    def _transcribe_parts(self, blocks, seconds: float | None, language: str | None,
                          on_progress, how: dict) -> dict:
        """Recognise a long recording part by part; times in the result are those of the recording."""
        cancel, level = how["should_cancel"], how["preprocessing"] == "level"
        merged = {"segments": [], "warnings": [], "info": [], "speech": [], "evidence": {}}
        fingerprint = None
        chosen, done, parts, skipped = language, 0.0, 0, 0.0
        iterator = audio.split_parts(blocks, PART_SECONDS, SEARCH_SECONDS, self._cut_point)
        while True:
            try:
                found = next(iterator, None)
            except (Cancelled, PipelineError):
                raise
            except Exception as exc:
                raise self._wrap(exc) from exc
            if found is None:
                break
            offset, part, before, after = found
            start, length = offset / audio.RATE, len(part) / audio.RATE
            if level:  # with the surroundings, so that the gain does not jump at the cut
                from .loudness import level_volume

                around = np.concatenate([before, part, after])
                part = level_volume(around)[len(before):len(before) + len(part)]
            if cancel():
                raise Cancelled

            def progress(value, heard=None, start=start, length=length):
                if seconds:
                    on_progress(min((start + value * length) / seconds, 0.99), heard)

            result = self._recognise(part, language=chosen, on_progress=progress, **how)
            parts += 1
            done = (offset + len(part)) / audio.RATE

            def absolute(t):
                return min(done, max(start, start + t))

            evidence = result.get("evidence", {})
            if parts > 1 and fingerprint != evidence.get("model_fingerprint"):
                raise PipelineError("model_missing", "The model changed between parts. Retry with one revision.")
            fingerprint = evidence.get("model_fingerprint")
            skipped += evidence.get("skipped_as_silence_seconds", 0.0)
            for segment in result["segments"]:
                left = absolute(segment.start)
                right = max(left, absolute(segment.end))
                merged["segments"].append(replace(segment, start=left, end=right))
            if result.get("speech") is None or merged["speech"] is None:
                merged["speech"] = None
            else:
                merged["speech"] += [[absolute(a), absolute(b)] for a, b in result["speech"]
                                     if absolute(a) < absolute(b)]
            notes = result.get("info", [])
            for message in result["warnings"]:
                if language is None and message.startswith("The audio sounds like"):
                    message = (f"The part from {int(start // 60)} min sounds like another language than "
                               f"'{chosen}', which was detected earlier. Its text may be wrong or translated.")
                if message not in merged["warnings"]:
                    merged["warnings"].append(message)
                    if message in notes:
                        merged["info"].append(message)
            probability = evidence.get("language_probability", 0.0)
            if result["segments"] and (chosen is None and probability >= 0.5 or "language" not in merged):
                merged["language"] = result["language"]
                merged["evidence"] = {**evidence}
                if chosen is None and probability >= 0.5:
                    chosen = result["language"]
            merged["device"], merged["compute_type"] = result.get("device"), result.get("compute_type")
            merged["evidence"].update({k: v for k, v in evidence.items()
                                       if k in ("device", "compute_type", "model_revision", "model_fingerprint", "preprocessing", "vad")})
        merged.setdefault("language", chosen or "en")
        merged["duration"] = done
        merged["evidence"].update(parts=parts)
        if how["vad"]:
            merged["evidence"]["skipped_as_silence_seconds"] = round(skipped, 1)
        return merged

    def _cut_point(self, window) -> int:
        from .loudness import level_volume

        spans = self._speech_spans(level_volume(window.copy()))
        return audio.pause_in(window, None if spans is None else
                              [(int(a * audio.RATE), int(b * audio.RATE)) for a, b in spans])

    def _recognise(self, samples, *, model: str, preference: str, language: str | None, vad: bool, beam_size: int,
                   on_progress, should_cancel, preprocessing: str) -> dict:
        """One stretch of audio, on the GPU if possible and on the CPU if the GPU fails."""
        disabled = model in self._cuda_broken and preference != "cpu"
        if disabled:
            preference = "cpu"
        device, compute, reason = self._place(model, preference)
        if disabled:
            reason = "the GPU failed earlier with this model; restart TranscribAll to try it again"
        self.on_event("placed", device)
        try:
            result = self._run(samples, model, device, compute, language, vad, beam_size,
                               on_progress, should_cancel)
            if preference == "cuda" and device == "cpu":
                _note(result, f"The GPU cannot run this model now ({reason}); the CPU was used instead.")
            elif reason:
                _note(result, f"Ran on the CPU: {reason}.")
        except (Cancelled, PipelineError):
            raise
        except Exception as exc:
            if device != "cuda":
                raise self._wrap(exc) from exc
            log.warning("CUDA transcription failed, retrying on CPU: %s", exc)
            self._cuda_broken.add(model)
            self.on_event("gpu_failed", model, f"{type(exc).__name__}: {redact(str(exc))[:200]}")
            self.unload()
            device, compute = hardware.choose_device(model, "cpu", hardware.detect())
            self.on_event("placed", device)
            try:
                result = self._run(samples, model, device, compute, language, vad, beam_size,
                                   on_progress, should_cancel)
            except (Cancelled, PipelineError):
                raise
            except Exception as retry_exc:
                raise self._wrap(retry_exc) from retry_exc
            _note(result, f"GPU transcription failed; the CPU was used instead ({redact(str(exc))[:200]}).")
        result.setdefault("evidence", {}).update(device=device, compute_type=compute,
                                                 model_revision=self._loaded_revision,
                                                 model_fingerprint=self._loaded_fingerprint)
        return self._describe(result, samples, preprocessing, vad)

    def _place(self, model: str, preference: str) -> tuple[str, str, str | None]:
        """(device, compute type, why not the GPU). A loaded model is reused rather than counted twice."""
        resident = self._key
        if resident and resident[1] == "cuda":
            if resident[0] == model and preference != "cpu" and hardware.can_reuse(model, hardware.detect()):
                return "cuda", resident[2], None
            self.unload()  # measure free memory without it
        hw = hardware.detect()
        device, compute = hardware.choose_device(model, preference, hw)
        reason = hardware.cpu_reason(model, hw) if device == "cpu" and preference != "cpu" else None
        return device, compute, reason

    def _wrap(self, exc: Exception) -> PipelineError:
        self.unload()
        if isinstance(exc, MemoryError):
            return PipelineError("audio_failed", "Not enough RAM for this model or recording.")
        category = classify(exc)
        if category not in ("gpu_memory", "dependency", "disk_full"):
            category = "audio_failed"
        return PipelineError(category, f"{type(exc).__name__}: {exc}")

    def _describe(self, result: dict, samples, preprocessing: str, vad: bool) -> dict:
        """Add what a reader needs to judge the result: speech heard, and how the audio was treated."""
        if preprocessing == "level":
            result["speech"] = self._speech_spans(samples)
        else:  # listen on a levelled copy, so that quiet speech is not mistaken for silence
            from .loudness import level_volume

            result["speech"] = self._speech_spans(level_volume(samples.copy()))
        result.setdefault("evidence", {}).update(preprocessing=preprocessing, vad=vad)
        return result

    @staticmethod
    def _speech_spans(samples) -> list | None:
        """Where a speech detector hears speech, independently of what was recognised. None if unknown.

        More sensitive than the recognition filter, so that quiet speech it dropped is noticed.
        """
        try:
            from faster_whisper.vad import VadOptions, get_speech_timestamps

            found = get_speech_timestamps(samples, VadOptions(threshold=0.4, min_silence_duration_ms=700,
                                                              speech_pad_ms=0))
            return [[round(f["start"] / 16000, 2), round(f["end"] / 16000, 2)] for f in found]
        except Exception:
            log.warning("Speech detection for the completeness check failed", exc_info=True)
            return None

    @staticmethod
    def _check_language(whisper, samples, language: str, vad: bool) -> str | None:
        """A wrong manual selection makes Whisper invent or translate text, so listen first."""
        try:
            detected, probability, _ = whisper.detect_language(samples, vad_filter=vad,
                                                               language_detection_segments=2)
        except (ValueError, IndexError):  # no speech left to judge
            return None
        if detected == language or probability < 0.7:
            return None
        return (f"The audio sounds like '{detected}' ({probability:.0%}) but '{language}' was selected. "
                "The text may be wrong or translated; retry with automatic detection.")

    def _run(self, audio, model, device, compute, language, vad, beam_size, on_progress, should_cancel) -> dict:
        if should_cancel():
            raise Cancelled
        whisper = self._load(model, device, compute)
        warnings = []
        if language is not None:
            mismatch = self._check_language(whisper, audio, language, vad)
            if mismatch:
                warnings.append(mismatch)
        segments_iter, info = whisper.transcribe(
            audio,
            task="transcribe",  # never translate
            language=language,
            beam_size=beam_size,
            vad_filter=vad,
            # Feeding previous text back can make long recordings loop on one phrase.
            condition_on_previous_text=False,
            multilingual=False,
        )
        segments: list[Segment] = []
        for seg in segments_iter:
            if should_cancel():
                raise Cancelled
            flags = []
            if seg.avg_logprob < -1.0 or seg.compression_ratio > 2.4 or (
                    seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.5):
                flags.append("low_confidence")
            segments.append(Segment(seg.start, seg.end, seg.text.strip(), flags))
            if info.duration:
                on_progress(min(seg.end / info.duration, 0.99), info.language)

        if language is None and info.language_probability < 0.5:
            warnings.append(f"Language detection was uncertain ({info.language}, "
                            f"{info.language_probability:.0%}). Consider selecting it manually.")
        evidence = {"language_probability": round(float(info.language_probability), 2)}
        if vad and info.duration:
            evidence["skipped_as_silence_seconds"] = round(float(info.duration - info.duration_after_vad), 1)
        return {"segments": segments, "language": info.language, "duration": info.duration,
                "device": device, "compute_type": compute, "warnings": warnings, "evidence": evidence}
