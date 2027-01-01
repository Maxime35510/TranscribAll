"""Regression tests for audit finding P2 (GPU admission). The real figures come from the MX350."""
import numpy as np
import pytest

from transcriball import hardware, whisper_engine
from transcriball.captions import Segment

CARD = {"cuda_usable": True, "cuda_compute_types": ["float32", "int8", "int8_float32"],
        "cpu_compute_types": ["int8", "float32"]}
# Free dedicated memory the audit saw without and with medium resident.
FREE_EMPTY, FREE_LOADED = 1922, 1068


class Machine:
    """An engine on a pretend 2 GB card whose free memory depends on what is resident."""

    def __init__(self, monkeypatch, other_use: int = 0, report: bool = True):
        self.engine = whisper_engine.WhisperEngine()
        self.other_use, self.report = other_use, report
        self.loads: list[tuple] = []
        self.devices: list[str] = []
        monkeypatch.setattr(hardware, "detect", self.detect)
        monkeypatch.setattr(self.engine, "_load", self.load)
        monkeypatch.setattr(self.engine, "_run", self.run)
        monkeypatch.setattr(self.engine, "_prepare", lambda path: np.zeros(1600, dtype=np.float32))
        monkeypatch.setattr(self.engine, "_speech_spans", lambda samples: None)

    def detect(self):
        key = self.engine._key
        used = FREE_EMPTY - FREE_LOADED if key and key[1] == "cuda" else 0
        gpus = [{"vram_total_mb": 2048, "vram_free_mb": FREE_EMPTY - used - self.other_use}]
        return {**CARD, "gpus": gpus if self.report else []}

    def load(self, model, device, compute):
        if self.engine._key != (model, device, compute):
            self.loads.append((model, device))
            self.engine._key, self.engine._model = (model, device, compute), object()
        return self.engine._model

    def run(self, audio, model, device, compute, *args):
        self.load(model, device, compute)
        self.devices.append(device)
        return {"segments": [Segment(0, 1, "ok")], "warnings": [], "device": device, "compute_type": compute}

    def transcribe(self, model="medium", preference="auto"):
        return self.engine.transcribe("a.wav", model=model, language=None, vad=True, beam_size=5,
                                      device_preference=preference, on_progress=lambda *_: None,
                                      should_cancel=lambda: False)


def test_p2_a_resident_model_is_reused_instead_of_oscillating(monkeypatch):
    machine = Machine(monkeypatch)
    for _ in range(4):
        machine.transcribe()
    assert machine.devices == ["cuda"] * 4 and machine.loads == [("medium", "cuda")]


def test_p2_a_resident_model_without_room_to_work_moves_to_the_cpu_and_says_why(monkeypatch):
    machine = Machine(monkeypatch)
    machine.transcribe()
    machine.other_use = 900  # another application took most of the card
    result = machine.transcribe()
    assert machine.devices == ["cuda", "cpu"]
    assert any("MB" in note for note in result["info"]) and result["evidence"]["device"] == "cpu"


def test_p2_another_resident_model_is_unloaded_before_memory_is_measured(monkeypatch):
    machine = Machine(monkeypatch)
    machine.transcribe("medium")
    machine.transcribe("small")
    assert machine.devices == ["cuda", "cuda"]


@pytest.mark.parametrize("preference", ["auto", "cuda"])
def test_p2_unknown_gpu_memory_is_not_assumed_to_fit(monkeypatch, preference):
    for model in ("base", "large-v3"):
        machine = Machine(monkeypatch, report=False)
        result = machine.transcribe(model, preference)
        assert machine.devices == ["cpu"]
        assert any("could not be read" in note for note in result["info"])


def test_p2_forcing_the_gpu_does_not_allow_an_almost_full_card(monkeypatch):
    machine = Machine(monkeypatch, other_use=FREE_EMPTY - 80)
    result = machine.transcribe("medium", "cuda")
    assert machine.devices == ["cpu"] and "CPU was used instead" in result["warnings"][0]
