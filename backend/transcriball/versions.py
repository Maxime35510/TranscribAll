"""Earlier and later transcripts of one video, and what differs between two of them."""
from __future__ import annotations

from difflib import SequenceMatcher

from .db import Database, stored_provenance, stored_warnings

MAX_VERSIONS = 50


def settings_of(key: str) -> dict:
    """The audio settings recorded in a settings key; unknown ones are left out."""
    parts = dict(p.split("=", 1) for p in key.split(";") if "=" in p)
    found = {}
    if "beam" in parts:
        found["beam"] = int(parts["beam"])
    if "vad" in parts:
        found["vad"] = parts["vad"] == "1"
    if "audio" in parts:
        found["preprocessing"] = "none" if parts["audio"] == "none" else "level"
    return found


def list_versions(db: Database, video_id: str) -> list[dict]:
    rows = db.all(
        "SELECT id, method, model, language, requested_language, settings_key, quality, policy, warnings, usable,"
        " verified_at, created_at, json_extract(evidence, '$.provenance') provenance, text FROM transcripts WHERE video_id=? AND hidden=0 ORDER BY id DESC LIMIT ?",
        (video_id, MAX_VERSIONS))
    for row in rows:
        row["provenance"] = stored_provenance(row["provenance"], row["method"], row["policy"])
        row["words"] = len(row.pop("text").split())
        row["settings"] = settings_of(row.pop("settings_key"))
        row["warnings"] = stored_warnings(row["warnings"], row.pop("policy"))
    return rows


def compare(first: str, second: str) -> dict:
    """Word by word. It shows where two attempts differ, not which one is right."""
    a, b = first.split(), second.split()
    changes = [{"op": op, "a": " ".join(a[i:j]), "b": " ".join(b[k:m])}
               for op, i, j, k, m in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()]
    return {"words": [len(a), len(b)], "changes": changes,
            "differing_words": [sum(len(c["a"].split()) for c in changes if c["op"] != "equal"),
                                sum(len(c["b"].split()) for c in changes if c["op"] != "equal")]}
