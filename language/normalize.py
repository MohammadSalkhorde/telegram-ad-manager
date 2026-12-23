"""Search-only normalisation. Stored text is never modified."""
from __future__ import annotations

import re
import unicodedata

_MAP = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "أ": "ا", "إ": "ا",
                      "\u200c": " ", "\u200f": " ", "\u200e": " ", "ـ": ""})
_STOP = {"و", "به", "از", "در", "که", "را", "با", "این", "آن", "برای", "است", "یک", "تا", "هم"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(_MAP)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", text).strip().lower()


def tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"\w+", normalize(text)) if len(t) > 1 and t not in _STOP}
