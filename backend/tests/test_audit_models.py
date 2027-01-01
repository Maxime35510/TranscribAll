"""Regression tests for audit finding S2: incomplete models and unasked network use."""
import json
import os
import socket

import faster_whisper
import faster_whisper.utils
import pytest

from transcriball import whisper_engine
from transcriball.errors import PipelineError

FILES = {"config.json": "{}", "model.bin": "weights", "tokenizer.json": json.dumps({"version": "1.0"}),
         "vocabulary.txt": "a\nb\n"}


class Cache:
    def __init__(self, folder, downloads):
        self.folder, self.downloads = folder, downloads

    def __truediv__(self, name):
        return self.folder / name


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    """A pretend cached model. Any network connection or model construction fails the test."""
    folder = tmp_path / "snapshot"
    folder.mkdir()
    for name, content in FILES.items():
        (folder / name).write_text(content, encoding="utf-8")
    downloads = []

    def download_model(model, **options):
        if not options.get("local_files_only"):
            downloads.append({"model": model, **options, "telemetry": os.environ.get("HF_HUB_DISABLE_TELEMETRY"),
                              "present": sorted(p.name for p in folder.iterdir())})
            for name, content in FILES.items():
                (folder / name).write_text(content, encoding="utf-8")
        return str(folder)

    def refuse(*args, **kwargs):
        raise AssertionError("unexpected network connection or model construction")

    monkeypatch.setattr(faster_whisper.utils, "download_model", download_model)
    monkeypatch.setattr(faster_whisper, "WhisperModel", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return Cache(folder, downloads)


def status(engine, name="base"):
    return next(m for m in engine.models() if m["name"] == name)


def test_s2_a_complete_model_is_ready(snapshot):
    engine = whisper_engine.WhisperEngine()
    assert engine.is_downloaded("base") and not status(engine)["incomplete"]


@pytest.mark.parametrize("damage", [
    ("tokenizer.json", None), ("config.json", None), ("vocabulary.txt", None), ("model.bin", ""),
    ("tokenizer.json", '{"version": "1.'),
])
def test_s2_an_incomplete_model_is_offered_for_repair_and_never_loaded(snapshot, damage):
    name, content = damage
    if content is None:
        (snapshot / name).unlink()
    else:
        (snapshot / name).write_text(content, encoding="utf-8")
    engine = whisper_engine.WhisperEngine()
    assert not engine.is_downloaded("base")
    assert (status(engine)["downloaded"], status(engine)["incomplete"]) == (False, True)
    with pytest.raises(PipelineError) as caught:
        engine._load("base", "cpu", "int8")
    assert caught.value.category == "model_missing" and name in caught.value.detail
    assert not snapshot.downloads


def test_s2_the_large_models_also_need_their_feature_settings(snapshot):
    engine = whisper_engine.WhisperEngine()
    assert not engine.is_downloaded("large-v3")
    (snapshot / "preprocessor_config.json").write_text("{}", encoding="utf-8")
    assert engine.is_downloaded("large-v3")


def test_s2_an_approved_download_repairs_without_credentials_or_telemetry(snapshot, monkeypatch):
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
    monkeypatch.setenv("HF_TOKEN", "hf_not_for_this")
    (snapshot / "tokenizer.json").write_text("{broken", encoding="utf-8")
    engine = whisper_engine.WhisperEngine()
    engine.start_download("base")
    for thread in __import__("threading").enumerate():
        if thread.name == "download-base":
            thread.join(10)
    [call] = snapshot.downloads
    assert call["use_auth_token"] is False and call["telemetry"] == "1"
    assert "tokenizer.json" not in call["present"], "the damaged file has to be fetched again"
    assert engine.is_downloaded("base")
    from huggingface_hub import constants
    assert constants.HF_HUB_DISABLE_TELEMETRY and constants.HF_HUB_DISABLE_IMPLICIT_TOKEN
