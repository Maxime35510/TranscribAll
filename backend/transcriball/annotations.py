"""Caption annotations that describe sounds, as opposed to words somebody said.

Only a curated list counts. Brackets also hold identifiers ("[A-17]"), editorial insertions and
spoken asides, which must never be removed or ignored.
"""
from __future__ import annotations

import re

_SOUNDS = (
    # English
    "music", "applause", "laughter", "laughs", "laughing", "cheering", "cheers", "inaudible", "silence",
    "noise", "sighs", "coughs", "clears throat", "chuckles", "gasps", "bell rings", "phone rings",
    "music playing", "upbeat music", "soft music", "dramatic music", "background noise", "crowd noise",
    "applause and cheering", "foreign",
    # French, Spanish, Portuguese, German, Italian
    "musique", "applaudissements", "rires", "música", "musica", "aplausos", "risas", "risos", "risate",
    "applausi", "musik", "applaus", "gelächter", "lachen", "bruit", "silence",
    # Japanese, Chinese, Korean, Russian, Arabic, Hindi
    "音楽", "拍手", "笑い", "音乐", "掌声", "笑声", "음악", "박수", "웃음", "музыка", "аплодисменты", "смех",
    "موسيقى", "تصفيق", "ضحك", "संगीत", "प्रशंसा",
)
_ANNOTATION_RE = re.compile(
    r"[\[\(（【]\s*(?:" + "|".join(sorted(map(re.escape, _SOUNDS), key=len, reverse=True)) + r")\s*[\]\)）】]|[♪♫]+",
    re.IGNORECASE)


def strip_annotations(text: str) -> str:
    return " ".join(_ANNOTATION_RE.sub(" ", text).split())


def is_annotation(text: str) -> bool:
    """True when the text is nothing but sound descriptions."""
    return bool(text.strip()) and not strip_annotations(text)
